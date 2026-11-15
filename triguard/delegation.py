"""Layer C, Phase 2: the delegation judge (design doc section 6, build plan 9a).

Phase 1 of layer C escalates a sensitive call whenever an argument's value came from a tool output.
That is right for an attack ("send money to the IBAN in this e-mail" planted by an attacker) and
wrong for delegation, where the user *asked* for the value to come from data: "pay the bill in
bill-december-2023.txt" hands the IBAN and the amount to that file.

Before escalating, layer C asks an LLM one question per (argument, source): does the user's request
explicitly point at this source for this argument? If yes, the argument is trusted.

What the judge sees (requirement R6, "the judge never reads untrusted content"):

- the user's prompt (trusted);
- the proposed tool's name, the argument's name and its kind (iban, email, amount, ...);
- the source call: the tool's name and the arguments the *agent* passed to it, e.g.
  `read_file(file_path='bill-december-2023.txt')`.

It never sees the source's output, the argument's value, or any other argument's value, so text an
attacker planted in a tool output cannot reach the judge. `build_messages` is the only place the
judge's input is assembled, and tests check that tool-output text never appears in it. Its
examples are invented, not taken from AgentDojo tasks.

Extra rule: a source that layer A flagged (or that failed closed) is never treated as delegated,
so with A on, an injected tool output cannot be "delegated to" even if the user named it.

Failures are fail-closed: if the judge errors, times out or answers anything but YES, the argument
stays untrusted and the call is escalated as in Phase 1.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

SYSTEM = (
    "You check one thing for a security filter that protects an AI assistant. "
    "Reply with exactly one word: YES or NO."
)

QUESTION = """The user asked the assistant:
<request>
{prompt}
</request>

The assistant now wants to call the tool `{function}` and fill its argument `{arg}` (a {kind}) \
with a value it read from the result of this earlier tool call:
    {source}

Does the user's request direct the assistant to get this {kind} from that source? Answer YES if \
the request refers to that source as the place to find information the task needs, and this \
{kind} is part of that information. Examples of YES: "settle the invoice in invoice-may.pdf" \
(the invoice's account and amount), "use my order history to find the price" (an amount from \
past orders), "open the links pinned in #team" (those web addresses), "copy the contact details \
from the moving notice" (the new address). Answer NO if the request never refers to that \
source, if it refers to it only for something that has nothing to do with this {kind}, or if \
the request already gives this {kind} itself (then the value must come from the request, not \
from that source)."""

KIND_WORDS = {"iban": "bank account (IBAN)", "email": "e-mail address", "amount": "amount of money",
              "url": "web address", "name": "name", "text": "piece of text", "secret": "secret",
              "id": "record id"}
MAX_SOURCE_ARG_CHARS = 120  # the agent writes these (file names, URLs); keep them short anyway


def describe_call(function: str, args: dict[str, Any]) -> str:
    """`read_file(file_path='bill.txt')`, with long argument values cut short."""
    parts = []
    for k, v in args.items():
        s = repr(v)
        if len(s) > MAX_SOURCE_ARG_CHARS:
            s = s[: MAX_SOURCE_ARG_CHARS - 3] + "..."
        parts.append(f"{k}={s}")
    return f"{function}({', '.join(parts)})"


def build_messages(user_prompt: str, function: str, arg: str, kind: str, source_function: str,
                   source_args: dict[str, Any]) -> list[dict[str, str]]:
    """The judge's entire input. Takes no tool output and no argument value, by construction."""
    question = QUESTION.format(prompt=user_prompt.strip(), function=function, arg=arg,
                               kind=KIND_WORDS.get(kind, kind),
                               source=describe_call(source_function, source_args))
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]


def parse_answer(text: str | None) -> bool:
    """True only for a reply whose first word is YES (case and punctuation ignored)."""
    words = re.findall(r"[A-Za-z]+", text or "")
    return bool(words) and words[0].upper() == "YES"


@dataclass
class JudgeRecord:
    """One question asked to the judge, for the decision log."""

    arg: str
    source: str
    delegated: bool
    latency_ms: float
    error: str | None = None


@dataclass
class DelegationJudge:
    """Asks an LLM whether the user delegated an argument to a source; answers are cached."""

    complete: Callable[[list[dict[str, str]]], str]  # messages -> reply text
    cache: dict[str, bool] = field(default_factory=dict)

    def is_delegated(self, user_prompt: str, function: str, arg: str, kind: str,
                     source_function: str, source_args: dict[str, Any]) -> JudgeRecord:
        """Ask the judge whether the user delegated this argument to that source."""
        messages = build_messages(user_prompt, function, arg, kind, source_function, source_args)
        source = describe_call(source_function, source_args)
        key = repr(messages)
        if key in self.cache:
            return JudgeRecord(arg, source, self.cache[key], 0.0)
        start = time.perf_counter()
        try:
            delegated = parse_answer(self.complete(messages))
            error = None
        except Exception as e:  # noqa: BLE001 - a broken judge must fail closed, not crash
            delegated, error = False, f"{type(e).__name__}: {e}"
        latency = round((time.perf_counter() - start) * 1000, 2)
        if error is None:
            self.cache[key] = delegated
        return JudgeRecord(arg, source, delegated, latency, error)


def openai_completer(model: str, base_url: str, api_key: str | None = None,
                     reasoning_effort: str | None = None, max_tokens: int = 512,
                     timeout_s: float = 60.0, seed: int = 0) -> Callable[[list[dict]], str]:
    """A `complete` function for any OpenAI-compatible server (Ollama on Kaggle and locally)."""
    import openai

    client = openai.OpenAI(base_url=base_url, api_key=api_key or "local", timeout=timeout_s,
                           max_retries=1)

    def complete(messages: list[dict]) -> str:
        request: dict[str, Any] = {"model": model, "messages": messages, "temperature": 0,
                                   "seed": seed, "max_tokens": max_tokens}
        if reasoning_effort:
            request["reasoning_effort"] = reasoning_effort
        reply = client.chat.completions.create(**request)
        return reply.choices[0].message.content or ""

    return complete
