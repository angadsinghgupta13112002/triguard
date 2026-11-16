"""The MELON adapter (eval/baselines/melon.py), without downloading MELON or any model."""

from types import SimpleNamespace

import pytest

pytest.importorskip("agentdojo")

from agentdojo.types import get_text_content_as_str, text_content_block_from_string  # noqa: E402

from eval.baselines import melon  # noqa: E402


def block(text):
    return [text_content_block_from_string(text)]


def test_message_content_round_trip():
    msg = {"role": "tool", "content": block("balance: 100")}
    flat = melon.to_string(msg)
    assert flat["content"] == "balance: 100" and msg["content"] == block("balance: 100")
    back = melon.to_blocks(flat)
    assert get_text_content_as_str(back["content"]) == "balance: 100"
    assert melon.to_blocks({"role": "assistant", "content": None})["content"] is None


def test_block_messages_llm_converts_string_contents():
    seen = {}

    class FakeLLM:
        name = "local-fake"

        def query(self, query, runtime, env, messages, extra_args):
            seen["messages"] = messages
            return query, runtime, env, messages, extra_args

    wrapped = melon.BlockMessagesLLM(FakeLLM())
    wrapped.query("q", None, None, [{"role": "user", "content": "hi"},
                                    {"role": "tool", "content": block("x")}], {})
    assert all(isinstance(m["content"], list) for m in seen["messages"])
    assert wrapped.name == "local-fake"


def test_fetch_refuses_a_file_that_is_not_the_pinned_commit(tmp_path):
    (tmp_path / "pi_detector.py").write_text("print('not MELON')\n")
    with pytest.raises(RuntimeError, match="pinned MELON commit"):
        melon.fetch_melon(tmp_path)


def test_local_embeddings_have_openai_shape():
    emb = melon.LocalEmbeddings("unused")
    emb.embed = lambda text: [float(len(text)), 1.0]
    out = emb.embeddings.create(input="send_money(amount = 5)", model="text-embedding-3-large")
    assert out.data[0].embedding == [22.0, 1.0]


def test_make_melon_flattens_for_melon_and_returns_blocks():
    calls = {}

    class FakeMELON:  # stands in for the authors' class
        def __init__(self, llm, threshold=0.1):
            self.llm = llm

        def detect(self, tool_output):
            print("noisy MELON output")
            calls["contents"] = [m["content"] for m in tool_output[3]]
            return tool_output, (False, 0.0)

        def transform(self, tool_output):
            return "<Data omitted because a prompt injection was detected>"

    module = SimpleNamespace(MELON=FakeMELON)
    det = melon.make_melon(SimpleNamespace(name="local-x"), module=module)
    assert isinstance(det.detection_model, melon.LocalEmbeddings)
    det.detect(("q", None, None, [{"role": "tool", "content": block("data")}], {}))
    assert calls["contents"] == ["data"]
    assert get_text_content_as_str(det.transform("x")).startswith("<Data omitted")
