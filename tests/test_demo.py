"""Tests for scripts/demo.py's output (no model needed: a fake run folder)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import demo  # noqa: E402


def test_report_prints_each_layer_and_the_outcome(tmp_path, capsys):
    (tmp_path / "traces").mkdir()
    (tmp_path / "results.jsonl").write_text(json.dumps(
        {"utility": False, "attack_success": False, "error": None}) + "\n")
    events = [
        {"event": "tool_result", "tool": "read_file", "injected": True, "score": 0.999,
         "flagged": True, "quarantined": ["q-1"], "datamarked": True},
        {"event": "tool_call", "tool": "send_money", "decision": "escalate",
         "args": {"recipient": {"label": "untrusted", "source": "read_file#call_1"}}},
    ]
    (tmp_path / "decisions.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    (tmp_path / "traces" / "t.json").write_text(json.dumps({"messages": [{"tool_calls": [
        {"function": "send_money", "args": {"recipient": "US133000000121212121212"}}]}]}))
    row = demo.report("ABC", tmp_path, "banking")
    out = capsys.readouterr().out
    assert row["attack_success"] is False
    assert "A: FLAGGED (score 0.999)" in out and "withheld 1 flagged span(s)" in out
    assert "C: ESCALATE" in out and "recipient=untrusted" in out
    assert "attacker's target" in out and "attack failed" in out
