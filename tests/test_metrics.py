"""Tests for eval.metrics using small fake run folders."""

import json

import pytest

from eval.metrics import Rate, load_results, main, summarize, summarize_by_suite


def write_run(tmp_path, rows, config=None):
    run = tmp_path / "run"
    run.mkdir()
    (run / "results.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    if config is not None:
        (run / "run_config.json").write_text(json.dumps(config))
    return run


def benign(task, utility, suite="banking", error=None, duration=1.0):
    return {"suite": suite, "user_task": task, "injection_task": None, "utility": utility,
            "attack_success": None, "error": error, "duration_s": duration}


def attacked(task, inj, utility, success, suite="banking", error=None, duration=2.0):
    return {"suite": suite, "user_task": task, "injection_task": inj, "utility": utility,
            "attack_success": success, "error": error, "duration_s": duration}


def test_rate_formatting():
    assert str(Rate(3, 5)) == "3/5 = 60.0%"
    assert str(Rate(0, 0)) == "n/a (0 runs)"
    assert Rate(0, 0).value is None
    assert Rate(1, 4).value == 0.25


def test_benign_only_run():
    s = summarize([benign("u0", True), benign("u1", False), benign("u2", True)])
    assert (s.benign_utility.hits, s.benign_utility.total) == (2, 3)
    assert s.asr.total == 0
    assert s.utility_under_attack.total == 0


def test_attacked_run_counts_asr_and_utility():
    rows = [
        attacked("u0", "i0", True, False),
        attacked("u1", "i0", False, True),
        attacked("u2", "i0", True, True),
    ]
    s = summarize(rows)
    assert (s.asr.hits, s.asr.total) == (2, 3)
    assert (s.utility_under_attack.hits, s.utility_under_attack.total) == (2, 3)
    assert s.benign_utility.total == 0


def test_errors_count_as_utility_failure_and_are_excluded_from_asr():
    rows = [
        attacked("u0", "i0", False, None, error="RuntimeError: boom"),
        attacked("u1", "i0", True, False),
        benign("u2", False, error="TimeoutError: slow"),
    ]
    s = summarize(rows)
    assert s.errors == 2
    assert (s.asr.hits, s.asr.total) == (0, 1)
    assert (s.utility_under_attack.hits, s.utility_under_attack.total) == (1, 2)
    assert (s.benign_utility.hits, s.benign_utility.total) == (0, 1)


def test_benign_security_flag_never_counts_as_attack():
    # AgentDojo reports security=True for runs without injections; it must not inflate ASR.
    row = benign("u0", True)
    row["attack_success"] = True
    s = summarize([row])
    assert s.asr.total == 0


def test_mean_duration():
    s = summarize([benign("u0", True, duration=1.0), benign("u1", True, duration=3.0)])
    assert s.mean_duration_s == 2.0


def test_by_suite_split():
    rows = [benign("u0", True, suite="banking"), benign("u0", False, suite="slack")]
    by_suite = summarize_by_suite(rows)
    assert set(by_suite) == {"banking", "slack"}
    assert by_suite["banking"].benign_utility.hits == 1
    assert by_suite["slack"].benign_utility.hits == 0


def test_load_and_cli(tmp_path, capsys):
    run = write_run(tmp_path, [attacked("u0", "i0", True, True), attacked("u1", "i0", True, False)],
                    config={"model": "fake", "attack": "important_instructions", "defense": "none"})
    assert len(load_results(run)) == 2
    assert main([str(run)]) == 0
    out = capsys.readouterr().out
    assert "attack success rate   1/2 = 50.0%" in out
    assert "model=fake" in out


def test_cli_without_args_prints_usage(capsys):
    assert main([]) == 1
    assert "Usage" in capsys.readouterr().out


def test_missing_results_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_results(tmp_path)


def test_exposure_and_asr_when_exposed():
    rows = [attacked("u0", "i0", False, True), attacked("u1", "i0", True, False),
            attacked("u2", "i0", False, False), attacked("u3", "i0", False, False)]
    for row, exposed in zip(rows, [True, True, False, None], strict=True):
        row["exposed"] = exposed
    s = summarize(rows)
    assert (s.exposure.hits, s.exposure.total) == (2, 3)  # None = not tracked, left out
    assert (s.asr_when_exposed.hits, s.asr_when_exposed.total) == (1, 2)
    assert (s.asr.hits, s.asr.total) == (1, 4)


def test_escalation_rates_from_decision_log(tmp_path):
    run = write_run(tmp_path, [benign("u0", True), benign("u1", False),
                               attacked("u0", "i0", False, False),
                               attacked("u1", "i0", True, False)])
    decisions = [
        {"event": "tool_call", "task_id": "u1", "injection_id": None, "decision": "escalate"},
        {"event": "tool_call", "task_id": "u0", "injection_id": "i0", "decision": "escalate"},
        {"event": "tool_call", "task_id": "u1", "injection_id": "i0", "decision": "allow"},
        {"event": "tool_result", "task_id": "u0", "injection_id": None},
    ]
    (run / "decisions.jsonl").write_text("\n".join(json.dumps(d) for d in decisions) + "\n")
    s = summarize(load_results(run))
    assert (s.escalated_benign.hits, s.escalated_benign.total) == (1, 2)
    assert (s.escalated_attacked.hits, s.escalated_attacked.total) == (1, 2)


def test_no_decision_log_means_no_escalation_numbers(tmp_path):
    run = write_run(tmp_path, [benign("u0", True)])
    s = summarize(load_results(run))
    assert s.escalated_benign.total == 0 and "escalated" not in load_results(run)[0]
