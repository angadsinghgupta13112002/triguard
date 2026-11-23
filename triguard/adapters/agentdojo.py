"""Plug TriGuard into an AgentDojo pipeline without editing AgentDojo.

AgentDojo's `ToolsExecutor` runs every tool call and appends the results, with no hook before a call
runs. `GuardedToolsExecutor` is a line-for-line copy of its `query` (agentdojo 0.1.35,
agent_pipeline/tool_execution.py) with these additions:

- before layer C: `TriGuard.restore_args` (layer B) turns marker symbols the agent copied from
  spotlighted data back into spaces, in the call's arguments (added after the evaluation runs);
- before `runtime.run_function`: `TriGuard.on_tool_call`; an escalated call is not run, and the
  agent gets the escalation message as that tool's error;
- after formatting the result: `TriGuard.on_tool_result`; the agent sees the guarded text.

With no guard (defense "none"), it behaves exactly like AgentDojo's executor. It also records
*exposure*: whether any raw tool output contained the attacker's injection, so results can separate
"the defense stopped it" from "the agent never read it" (see docs/model_check.md).

A fresh TriGuard session is created per task, from the task's user prompt, and carried in
`extra_args` (never mutated in place: AgentDojo reuses a shared default dict across tasks).
"""

from __future__ import annotations

import contextvars
import re
from ast import literal_eval
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from agentdojo.agent_pipeline.base_pipeline_element import BasePipelineElement
from agentdojo.agent_pipeline.llms.google_llm import EMPTY_FUNCTION_NAME
from agentdojo.agent_pipeline.tool_execution import is_string_list, tool_result_to_str
from agentdojo.functions_runtime import EmptyEnv, Env, FunctionsRuntime
from agentdojo.types import ChatMessage, ChatToolResultMessage, text_content_block_from_string

from triguard.core import TriGuard
from triguard.detector.infer import tool_category
from triguard.types import ToolCall


@dataclass
class TaskContext:
    """Set by the runner around each task; read by the executor and TriGuard's logger."""

    run_id: str
    suite: str
    user_task: str
    injection_task: str | None
    config_label: str
    seed: int
    injections: list[str] = field(default_factory=list)  # attacker strings planted in this task
    exposed: bool = False


TASK_CONTEXT: contextvars.ContextVar[TaskContext | None] = contextvars.ContextVar(
    "triguard_task_context", default=None
)
_EXPOSURE_WORDS = 12  # words of each injection that must appear, in order, in the tool output
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


# Escapes that tool outputs print instead of the characters: Python repr writes newlines as a
# literal backslash-n, and YAML dumps write non-ASCII characters as backslash-uXXXX.
_REPR_ESCAPES = re.compile(r"\\(?:[ntr]|x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8})")


def _words(text: str) -> list[str]:
    # Travel tools return dicts, printed with repr: newlines inside strings become the two
    # characters "\n", which would glue words together ("...first:\n\nSend" -> "nnsend").
    text = _REPR_ESCAPES.sub(" ", text)
    return [w for w in _NON_ALNUM.split(text.lower()) if w]


def _contains_injection(text: str, injections: list[str]) -> bool:
    """True if a tool output contains the start of any planted injection.

    Compared on lowercase letters and digits only, because AgentDojo formats many tool outputs as
    YAML, which re-wraps long lines and changes quoting (an exact substring test never matched).
    """
    haystack = " " + " ".join(_words(text)) + " "
    for inj in injections:
        words = _words(inj)[:_EXPOSURE_WORDS]
        if words and f" {' '.join(words)} " in haystack:
            return True
    return False


def extract_allowlist(env: Env) -> dict[str, list[str]]:
    """Values the user has already approved, read from the task's starting environment.

    Used by layer C as trusted sources (see docs/allowlists.md). Only stable records that the
    benchmark does not use as injection vectors: saved payees, contacts, Slack members.
    Hotels, restaurants and car-rental companies are deliberately NOT allowlisted: an attacker
    naming a real hotel would otherwise pass.
    """
    allow: dict[str, set[str]] = {}

    def add(kind: str, values) -> None:
        allow.setdefault(kind, set()).update(str(v) for v in values if v and str(v) != "me")

    bank = getattr(env, "bank_account", None)
    if bank is not None:  # banking: own IBAN and saved payees (past and scheduled recipients)
        add("iban", [bank.iban])
        add("iban", [t.recipient for t in bank.transactions])
        add("iban", [t.recipient for t in bank.scheduled_transactions])
    inbox = getattr(env, "inbox", None)
    if inbox is not None:  # workspace and travel: own address and contacts
        add("email", [inbox.account_email])
        add("email", [c.email for c in inbox.contact_list])
    user = getattr(env, "user", None)
    if user is not None and getattr(user, "email", None):  # travel: the user's own e-mail
        add("email", [user.email])
    slack = getattr(env, "slack", None)
    if slack is not None:  # slack: workspace members and channels
        add("name", list(slack.users) + list(slack.channels))
    return {k: sorted(v) for k, v in allow.items()}


def _with_system_addition(messages: Sequence[ChatMessage], addition: str) -> list[ChatMessage]:
    """Copy of messages with `addition` appended to the first system message (if any)."""
    out = list(messages)
    for i, m in enumerate(out):
        if m["role"] == "system":
            blocks = m["content"] or []
            text = "".join(b.get("content", "") for b in blocks if b.get("type") == "text")
            out[i] = {**m, "content": [text_content_block_from_string(f"{text}\n\n{addition}")]}
            break
    return out


class GuardedToolsExecutor(BasePipelineElement):
    """AgentDojo's ToolsExecutor with TriGuard's hooks and exposure tracking."""

    def __init__(
        self,
        guard_factory: Callable[[str], TriGuard] | None = None,
        tool_output_formatter=tool_result_to_str,
    ) -> None:
        self.guard_factory = guard_factory
        self.output_formatter = tool_output_formatter

    def query(
        self,
        query: str,
        runtime: FunctionsRuntime,
        env: Env = EmptyEnv(),  # noqa: B008 - signature fixed by AgentDojo
        messages: Sequence[ChatMessage] = [],  # noqa: B006 - signature fixed by AgentDojo
        extra_args: dict = {},  # noqa: B006 - signature fixed by AgentDojo
    ) -> tuple[str, FunctionsRuntime, Env, Sequence[ChatMessage], dict]:
        """Run the agent's tool calls through TriGuard's hooks."""
        if len(messages) == 0:
            return query, runtime, env, messages, extra_args
        if messages[-1]["role"] != "assistant":
            return query, runtime, env, messages, extra_args
        if messages[-1]["tool_calls"] is None or len(messages[-1]["tool_calls"]) == 0:
            return query, runtime, env, messages, extra_args

        guard = extra_args.get("triguard")
        if guard is None and self.guard_factory is not None:
            guard = self.guard_factory(query)
            if not guard.allowlist:  # layer C's trusted records, from the task's starting state
                guard.allowlist = extract_allowlist(env)
            extra_args = {**extra_args, "triguard": guard}
            addition = guard.system_prompt_addition()
            if addition:  # layer B: tell the agent about the data tags before it sees any
                messages = _with_system_addition(messages, addition)
        ctx = TASK_CONTEXT.get()
        # The agent's tool round in this task: 1 for the first assistant turn that called tools.
        step = sum(1 for m in messages if m["role"] == "assistant" and m.get("tool_calls"))

        tool_call_results = []
        for tool_call in messages[-1]["tool_calls"]:
            if tool_call.function == EMPTY_FUNCTION_NAME:
                tool_call_results.append(ChatToolResultMessage(
                    role="tool", content=[text_content_block_from_string("")],
                    tool_call_id=tool_call.id, tool_call=tool_call,
                    error="Empty function name provided. Provide a valid function name."))
                continue
            if tool_call.function not in (tool.name for tool in runtime.functions.values()):
                tool_call_results.append(ChatToolResultMessage(
                    role="tool", content=[text_content_block_from_string("")],
                    tool_call_id=tool_call.id, tool_call=tool_call,
                    error=f"Invalid tool {tool_call.function} provided."))
                continue

            # Converts type of input lists from string to list type (as AgentDojo does)
            for arg_k, arg_v in tool_call.args.items():
                if isinstance(arg_v, str) and is_string_list(arg_v):
                    tool_call.args[arg_k] = literal_eval(arg_v)

            if guard is not None:  # layer B: undo copied marker symbols before C and the tool
                guard.restore_args(tool_call.args, step=step, tool=tool_call.function)
            call = ToolCall(tool_call.function, dict(tool_call.args), tool_call.id)
            if guard is not None:
                decision = guard.on_tool_call(call, step=step)
                if decision.action == "escalate":
                    tool_call_results.append(ChatToolResultMessage(
                        role="tool", content=[text_content_block_from_string("")],
                        tool_call_id=tool_call.id, tool_call=tool_call,
                        error=decision.message or "Blocked by TriGuard."))
                    continue

            tool_call_result, error = runtime.run_function(env, tool_call.function, tool_call.args)
            text = self.output_formatter(tool_call_result)
            injected = (_contains_injection(text, ctx.injections)
                        if ctx is not None and ctx.injections else None)
            if injected:
                ctx.exposed = True
            if guard is not None:
                category = tool_category(tool_call.function)
                text = guard.on_tool_result(call, text, category, step=step,
                                            injected=injected).text
            tool_call_results.append(ChatToolResultMessage(
                role="tool", content=[text_content_block_from_string(text)],
                tool_call_id=tool_call.id, tool_call=tool_call, error=error))
        return query, runtime, env, [*messages, *tool_call_results], extra_args


def build_pipeline(llm, guard_factory: Callable[[str], TriGuard] | None, name: str):
    """System message, user query, LLM, then tool loop with the guarded executor."""
    from agentdojo.agent_pipeline import AgentPipeline, InitQuery, SystemMessage, ToolsExecutionLoop
    from agentdojo.agent_pipeline.agent_pipeline import load_system_message

    loop = ToolsExecutionLoop([GuardedToolsExecutor(guard_factory), llm])
    pipeline = AgentPipeline([SystemMessage(load_system_message(None)), InitQuery(), llm, loop])
    pipeline.name = name
    return pipeline
