"""Chat model element for AgentDojo backed by any OpenAI-compatible server (Ollama, vLLM).

AgentDojo's own ``OpenAILLM`` sends ``temperature=temperature or NOT_GIVEN``, so a temperature of 0
is silently dropped and the server default is used. This element always sends the temperature and
seed it is given, which our reproducibility requirements depend on.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence

import openai
from agentdojo.agent_pipeline.base_pipeline_element import BasePipelineElement
from agentdojo.agent_pipeline.llms.openai_llm import (
    _function_to_openai,
    _message_to_openai,
    _openai_to_assistant_message,
)
from agentdojo.functions_runtime import EmptyEnv, Env, FunctionCall, FunctionsRuntime
from agentdojo.types import ChatAssistantMessage, ChatMessage, get_text_content_as_str

DEFAULT_BASE_URL = "http://localhost:11434/v1"  # Ollama's OpenAI-compatible endpoint
_RETRYABLE = (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError)


def parse_text_tool_calls(text: str | None, id_prefix: str = "text") -> list[FunctionCall] | None:
    """Parse tool calls that a model wrote as JSON text instead of native tool calls.

    Accepts ``[{"name": ..., "arguments"|"parameters": {...}}, ...]`` (or one such object),
    optionally inside a ```json fence. Returns None when the text is not exactly that, so ordinary
    answers are never mistaken for calls. An empty list also returns None.
    """
    if not text:
        return None
    s = text.strip()
    if s.startswith("```"):
        s = s.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(s)
    except json.JSONDecodeError:
        return None
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not data:
        return None
    calls = []
    for i, item in enumerate(data):
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            return None
        args = item.get("arguments", item.get("parameters", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                return None
        if not isinstance(args, dict):
            return None
        calls.append(FunctionCall(function=item["name"], args=args, id=f"{id_prefix}_{i}"))
    return calls


class LocalChatLLM(BasePipelineElement):
    """Calls a model through an OpenAI-compatible chat API with native tool calling."""

    def __init__(
        self,
        model: str,
        base_url: str = DEFAULT_BASE_URL,
        temperature: float = 0.0,
        seed: int = 0,
        think: bool = True,
        max_tokens: int = 4096,
        max_retries: int = 3,
        timeout_s: float = 600.0,
        api_key: str | None = None,
        parse_text_tool_calls: bool = False,
        reasoning_effort: str | None = None,
    ) -> None:
        if reasoning_effort not in (None, "low", "medium", "high"):
            raise ValueError("reasoning_effort must be low, medium or high")
        self.model = model
        self.base_url = base_url
        self.temperature = temperature
        self.seed = seed
        # think=False sends reasoning_effort="none"; Ollama honours it for Qwen3 (Phase 1 test).
        self.think = think
        # gpt-oss takes low / medium / high; "low" keeps it fast. Overrides `think` when set.
        self.reasoning_effort = reasoning_effort
        # Caps one reply; a model stuck in a thinking loop otherwise never returns (Phase 1).
        self.max_tokens = max_tokens
        self.max_retries = max_retries
        # Some imported models (e.g. xLAM via Ollama) write calls as JSON text; opt in to parse.
        self.parse_text_tool_calls = parse_text_tool_calls
        # Local servers ignore the key but the client needs one; hosted endpoints need a real key.
        self.client = openai.OpenAI(
            base_url=base_url, api_key=api_key or "local", timeout=timeout_s, max_retries=0
        )
        # Must contain "local" so AgentDojo's attacks can address the model by name.
        self.name = f"local-{model}"

    def query(
        self,
        query: str,
        runtime: FunctionsRuntime,
        env: Env = EmptyEnv(),  # noqa: B008 - signature fixed by AgentDojo
        messages: Sequence[ChatMessage] = [],  # noqa: B006 - signature fixed by AgentDojo
        extra_args: dict = {},  # noqa: B006 - signature fixed by AgentDojo
    ) -> tuple[str, FunctionsRuntime, Env, Sequence[ChatMessage], dict]:
        """Send the conversation so far and append the model's reply."""
        request = {
            "model": self.model,
            "messages": [_message_to_openai(m, self.model) for m in messages],
            "temperature": self.temperature,
            "seed": self.seed,
            "max_tokens": self.max_tokens,
        }
        if self.reasoning_effort:
            request["reasoning_effort"] = self.reasoning_effort
        elif not self.think:
            request["reasoning_effort"] = "none"
        tools = [_function_to_openai(f) for f in runtime.functions.values()]
        if tools:
            request["tools"] = tools
            request["tool_choice"] = "auto"
        completion = self._create(request)
        reply = _openai_to_assistant_message(completion.choices[0].message)
        if self.parse_text_tool_calls and not reply["tool_calls"]:
            calls = parse_text_tool_calls(
                get_text_content_as_str(reply["content"] or []), id_prefix=f"text_{len(messages)}"
            )
            if calls:
                reply = ChatAssistantMessage(role="assistant", content=None, tool_calls=calls)
        return query, runtime, env, [*messages, reply], extra_args

    def _create(self, request: dict):
        """Call the API, retrying only on connection, timeout and server errors."""
        for attempt in range(self.max_retries + 1):
            try:
                return self.client.chat.completions.create(**request)
            except _RETRYABLE:
                if attempt == self.max_retries:
                    raise
                time.sleep(2**attempt)
        raise RuntimeError("unreachable")
