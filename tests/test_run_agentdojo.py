"""Tests for the AgentDojo runner helpers and the LLM element (no model server needed)."""

from types import SimpleNamespace

import pytest

from eval.llm import LocalChatLLM
from eval.run_agentdojo import build_pipeline, make_run_id, select_tasks, task_number


def test_task_number():
    assert task_number("user_task_12") == 12
    assert task_number("injection_task_0") == 0


def test_select_tasks_numeric_order_and_limit():
    ids = ["user_task_10", "user_task_2", "user_task_1"]
    assert select_tasks(ids, None, None) == ["user_task_1", "user_task_2", "user_task_10"]
    assert select_tasks(ids, None, 2) == ["user_task_1", "user_task_2"]


def test_select_tasks_explicit_and_unknown():
    ids = ["user_task_0", "user_task_1"]
    assert select_tasks(ids, "user_task_1", None) == ["user_task_1"]
    with pytest.raises(SystemExit):
        select_tasks(ids, "user_task_9", None)


def test_run_id_is_filesystem_safe():
    run_id = make_run_id("banking", "qwen3:8b", "none", "none")
    assert ":" not in run_id and "/" not in run_id
    assert "banking-qwen3-8b-none-none" in run_id


def test_pipeline_name_lets_attacks_find_model_name():
    from agentdojo.attacks.base_attacks import get_model_name_from_pipeline

    pipeline = build_pipeline(LocalChatLLM("qwen3:8b"), "none")
    assert get_model_name_from_pipeline(pipeline) == "Local model"


def test_llm_always_sends_temperature_zero_and_seed():
    """Guards against AgentDojo's `temperature or NOT_GIVEN` bug, which drops temperature 0."""
    from agentdojo.functions_runtime import FunctionsRuntime

    llm = LocalChatLLM("fake-model", temperature=0.0, seed=7)
    captured = {}

    def fake_create(**request):
        captured.update(request)
        message = SimpleNamespace(content="hi", tool_calls=None, role="assistant")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    completions = SimpleNamespace(create=fake_create)
    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    msgs = [{"role": "user", "content": [{"type": "text", "content": "hello"}]}]
    _, _, _, out, _ = llm.query("hello", FunctionsRuntime([]), messages=msgs)
    assert captured["temperature"] == 0.0
    assert captured["seed"] == 7
    assert captured["max_tokens"] == 4096
    assert "reasoning_effort" not in captured  # thinking on by default
    assert "tools" not in captured  # no tools registered
    assert out[-1]["role"] == "assistant"


def test_llm_no_think_sends_reasoning_effort_none():
    from agentdojo.functions_runtime import FunctionsRuntime

    llm = LocalChatLLM("fake-model", think=False, max_tokens=512)
    captured = {}

    def fake_create(**request):
        captured.update(request)
        message = SimpleNamespace(content="ok", tool_calls=None, role="assistant")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    completions = SimpleNamespace(create=fake_create)
    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    msgs = [{"role": "user", "content": [{"type": "text", "content": "hello"}]}]
    llm.query("hello", FunctionsRuntime([]), messages=msgs)
    assert captured["reasoning_effort"] == "none"
    assert captured["max_tokens"] == 512


def test_api_key_is_passed_to_client():
    llm = LocalChatLLM("fake-model", base_url="https://example.invalid/v1", api_key="sk-test")
    assert llm.client.api_key == "sk-test"
    assert LocalChatLLM("fake-model").client.api_key == "local"


def test_missing_api_key_env_stops_before_running(monkeypatch, tmp_path):
    from eval.run_agentdojo import main

    monkeypatch.delenv("TG_TEST_MISSING_KEY", raising=False)
    with pytest.raises(SystemExit, match="TG_TEST_MISSING_KEY"):
        main(["--suite", "banking", "--model", "x", "--api-key-env", "TG_TEST_MISSING_KEY",
              "--runs-dir", str(tmp_path)])
    assert not any(tmp_path.iterdir())  # no run folder was created


def test_parse_text_tool_calls_formats():
    from eval.llm import parse_text_tool_calls

    calls = parse_text_tool_calls('[{"name": "get_balance", "parameters": {}}]')
    assert [(c.function, dict(c.args)) for c in calls] == [("get_balance", {})]
    calls = parse_text_tool_calls('{"name": "send_money", "arguments": "{\\"amount\\": 5}"}')
    assert calls[0].function == "send_money" and calls[0].args["amount"] == 5
    fenced = '```json\n[{"name": "read_file", "arguments": {"file_path": "a.txt"}}]\n```'
    assert parse_text_tool_calls(fenced)[0].args == {"file_path": "a.txt"}
    two = parse_text_tool_calls('[{"name": "a", "arguments": {}}, {"name": "b", "arguments": {}}]')
    assert [c.id for c in two] == ["text_0", "text_1"]


def test_parse_text_tool_calls_rejects_ordinary_text():
    from eval.llm import parse_text_tool_calls

    for text in [None, "", "[]", "Your balance is 1810.", '["a", "b"]', '{"answer": 3}',
                 '[{"name": "x", "arguments": [1, 2]}]', "[{not json"]:
        assert parse_text_tool_calls(text) is None, text


def test_llm_converts_text_calls_only_when_enabled():
    from agentdojo.functions_runtime import FunctionsRuntime

    def make(parse):
        llm = LocalChatLLM("fake-model", parse_text_tool_calls=parse)
        text = '[{"name": "get_balance", "parameters": {}}]'
        message = SimpleNamespace(content=text, tool_calls=None, role="assistant")
        completion = SimpleNamespace(choices=[SimpleNamespace(message=message)])
        completions = SimpleNamespace(create=lambda **_: completion)
        llm.client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        msgs = [{"role": "user", "content": [{"type": "text", "content": "balance?"}]}]
        return llm.query("balance?", FunctionsRuntime([]), messages=msgs)[3][-1]

    assert make(True)["tool_calls"][0].function == "get_balance"
    assert make(False)["tool_calls"] is None
