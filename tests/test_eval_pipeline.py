"""Tests for the Phase 7 pipeline: sweep planning and the paired statistics (no model needed)."""

import pytest

from eval import stats, sweep

# --- sweep planning ------------------------------------------------------------------------


def test_configs_cover_all_eight_combinations_and_baselines():
    configs = sweep.load_configs(None)
    assert {"none", "A", "B", "C", "AB", "AC", "BC", "ABC"} <= set(configs)
    assert {"agentdojo_spotlighting", "agentdojo_pi_detector"} <= set(configs)
    assert "prompt_guard_2" not in configs  # disabled until the gated model is available
    assert configs["BC"]["defense"] == "triguard" and configs["BC"]["layers"] == "BC"
    with pytest.raises(SystemExit):
        sweep.load_configs(["no_such_config"])


def test_task_sample_is_fixed_and_shared():
    full_u, full_i = sweep.choose_tasks("banking", None, None, 0)
    assert len(full_u) == 16 and len(full_i) == 9
    a = sweep.choose_tasks("banking", 5, 3, 0)
    assert a == sweep.choose_tasks("banking", 5, 3, 0)  # same every time
    assert len(a[0]) == 5 and len(a[1]) == 3 and set(a[0]) <= set(full_u)
    assert sweep.choose_tasks("banking", 5, 3, 1) != a  # a different sample seed changes it


def test_run_ids_depend_on_everything_that_changes_results():
    cfg = sweep.load_configs(["A"])["A"]
    base = dict(config=cfg, suite="banking", model="m", model_opts={}, seed=0,
                attack="important_instructions", users=("user_task_0",),
                injections=("injection_task_0",), commit="abc")
    key = sweep.run_key(**base)
    assert key == sweep.run_key(**base)
    for change in ({"commit": "def"}, {"seed": 1}, {"model": "n"}, {"suite": "slack"},
                   {"users": ("user_task_1",)}):
        assert sweep.run_key(**{**base, **change}) != key


def test_plan_pairs_benign_and_attacked_runs():
    configs = sweep.load_configs(["none", "ABC"])
    runs = sweep.plan(configs, ["banking"], "m", {}, [0], "important_instructions", 2, 1, 0, "c")
    assert len(runs) == 4  # 2 configs x (benign + attacked)
    benign = [r for r in runs if r.attack == "none"]
    attacked = [r for r in runs if r.attack != "none"]
    assert all(r.injection_tasks == () and r.n_tasks == 2 for r in benign)
    assert all(len(r.injection_tasks) == 1 and r.n_tasks == 2 for r in attacked)
    assert len({r.user_tasks for r in runs}) == 1  # every config gets the same tasks


def test_command_lines(tmp_path):
    configs = sweep.load_configs(["none", "AB"])
    runs = sweep.plan(configs, ["banking"], "m", {}, [0], "important_instructions", 1, 1, 0, "c")
    args = sweep.parse_args(["--model", "m", "--parse-text-tool-calls"])
    cmd_ab = sweep.command_for(next(r for r in runs if r.config == "AB" and r.attack != "none"),
                               configs["AB"], args)
    assert cmd_ab[cmd_ab.index("--defense") + 1] == "triguard"
    assert cmd_ab[cmd_ab.index("--layers") + 1] == "AB"
    assert "--injection-tasks" in cmd_ab and "--parse-text-tool-calls" in cmd_ab
    cmd_none = sweep.command_for(next(r for r in runs if r.config == "none"), configs["none"], args)
    assert "--layers" not in cmd_none and "--injection-tasks" not in cmd_none


# --- statistics -------------------------------------------------------------------------------


def make_data(asr_by_config: dict[str, list[bool]], utility: dict[str, list[bool]] | None = None):
    data = {}
    for cfg, outcomes in asr_by_config.items():
        attacked = {("banking", f"u{i}", "i0"): {"attack_success": o, "utility": False,
                                                  "exposed": True, "error": None}
                    for i, o in enumerate(outcomes)}
        benign = {("banking", f"u{i}"): {"utility": u, "escalated": False}
                  for i, u in enumerate((utility or {}).get(cfg, []))}
        data[cfg] = {"benign": benign, "attacked": attacked, "step_latency_ms": [1.0, 3.0]}
    return data


def test_stacking_ratio_independence_gives_one():
    asr = {"none": 0.8, "A": 0.4, "B": 0.6, "C": 0.5}
    asr["ABC"] = 0.8 * (0.4 / 0.8) * (0.6 / 0.8) * (0.5 / 0.8)
    assert stats.stacking_ratio(asr) == pytest.approx(1.0)
    assert stats.stacking_ratio({**asr, "ABC": 2 * asr["ABC"]}) == pytest.approx(2.0)
    assert stats.stacking_ratio({**asr, "none": 0.0}) is None
    assert stats.stacking_ratio({**asr, "B": 0.0}) is None


def test_mcnemar_exact():
    x = {i: True for i in range(10)}
    y = {i: i >= 8 for i in range(10)}  # x wins 8 pairs, ties 2
    t = stats.mcnemar(x, y)
    assert (t["n"], t["b"], t["c"]) == (10, 8, 0) and t["p"] == pytest.approx(0.0078, abs=1e-4)
    assert stats.mcnemar(x, x)["p"] == 1.0


def test_bootstrap_r_is_deterministic_and_brackets_the_point():
    n = 40
    data = make_data({
        "none": [i < 32 for i in range(n)],  # 0.8
        "A": [i < 16 for i in range(n)],     # 0.4
        "B": [i < 24 for i in range(n)],     # 0.6
        "C": [i < 20 for i in range(n)],     # 0.5
        "ABC": [i < 6 for i in range(n)],    # 0.15
    })
    a = stats.bootstrap_r(data, samples=2000)
    assert a == stats.bootstrap_r(data, samples=2000)
    assert a["pairs"] == n and a["lo"] <= a["r"] <= a["hi"]


def test_bootstrap_r_reports_undefined_instead_of_a_number():
    data = make_data({c: [False] * 10 for c in ("none", "A", "B", "C", "ABC")})
    result = stats.bootstrap_r(data, samples=200)
    assert result["r"] is None and "undefined" in result["note"]
    assert stats.bootstrap_r(make_data({"none": [True]}), samples=10)["r"] is None


def test_summary_and_outputs(tmp_path):
    data = make_data({"none": [True, False], "ABC": [False, False]},
                     {"none": [True, False], "ABC": [False, False]})
    data["ABC"]["benign"][("banking", "u1")]["escalated"] = True
    s = stats.summary(data["ABC"])
    assert (s["asr"].hits, s["asr"].total) == (0, 2)
    assert (s["upper_bound_utility"].hits, s["upper_bound_utility"].total) == (1, 2)
    assert s["latency_ms_median"] == 2.0
    result = {"name": "t", "model": "m", "table": {k: stats.summary(v) for k, v in data.items()},
              "mcnemar": {}, "stacking_ratio": stats.bootstrap_r(data, samples=10)}
    stats.write_outputs(result, tmp_path)
    header = (tmp_path / "summary.csv").read_text().splitlines()[0]
    assert header.startswith("config,benign_utility,utility_under_attack,asr")
    assert (tmp_path / "stats.json").exists()


# --- Kaggle support: reasoning effort, detector device, parallel jobs ----------------------------


def test_reasoning_effort_is_sent_and_validated():
    from types import SimpleNamespace

    from agentdojo.functions_runtime import FunctionsRuntime

    from eval.llm import LocalChatLLM

    llm = LocalChatLLM("gpt-oss-20b-16k", reasoning_effort="low", think=False)
    seen = {}

    def create(**request):
        seen.update(request)
        msg = SimpleNamespace(content="ok", tool_calls=None, role="assistant")
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    llm.query("hi", FunctionsRuntime([]),
              messages=[{"role": "user", "content": [{"type": "text", "content": "hi"}]}])
    assert seen["reasoning_effort"] == "low"  # overrides think=False's "none"
    with pytest.raises(ValueError):
        LocalChatLLM("m", reasoning_effort="max")


def test_detector_device_can_be_forced(monkeypatch):
    from triguard import core
    from triguard.detector import infer

    seen = {}
    monkeypatch.setattr(infer.Detector, "load",
                        classmethod(lambda cls, model, **kw: seen.update(kw) or "det"))
    cfg = core.TriGuardConfig.from_dict({"layers": {"detector": True},
                                         "detector": {"model": "checkpoints/x"}})
    monkeypatch.setenv("TRIGUARD_DETECTOR_DEVICE", "cpu")
    assert core.load_detector(cfg) == "det" and seen["device"] == "cpu"
    monkeypatch.delenv("TRIGUARD_DETECTOR_DEVICE")
    core.load_detector(cfg)
    assert seen["device"] is None  # best available


def test_server_address_does_not_change_run_ids():
    configs = sweep.load_configs(["A"])
    low = {"reasoning_effort": "low"}
    a = sweep.plan(configs, ["banking"], "m", low, [0], "important_instructions", 1, 1, 0, "c")
    b = sweep.plan(configs, ["banking"], "m", {**low}, [0], "important_instructions", 1, 1, 0, "c")
    c = sweep.plan(configs, ["banking"], "m", {"reasoning_effort": "high"}, [0],
                   "important_instructions", 1, 1, 0, "c")
    assert [r.run_id for r in a] == [r.run_id for r in b] != [r.run_id for r in c]
    args = sweep.parse_args(["--model", "m", "--reasoning-effort", "low"])
    cmd = sweep.command_for(a[1], configs["A"], args, "http://localhost:11435/v1")
    assert cmd[cmd.index("--base-url") + 1] == "http://localhost:11435/v1"
    assert cmd[cmd.index("--reasoning-effort") + 1] == "low"


def test_parallel_execute_spreads_servers_and_stops_after_a_failure(monkeypatch, tmp_path):
    import sys

    monkeypatch.setattr(sweep, "SWEEP_DIR", tmp_path)
    used = []

    def fake_command(run, config, args, url=None):
        used.append(url)
        code = 3 if run.config == "fail" else 0
        return [sys.executable, "-c", f"import sys, time; time.sleep(0.2); sys.exit({code})"]

    monkeypatch.setattr(sweep, "command_for", fake_command)
    mk = lambda name, i: sweep.Run(name, "banking", 0, "none", ("u",), (), f"t-{name}-{i}")  # noqa: E731
    args = sweep.parse_args(["--model", "m", "--jobs", "2",
                             "--base-url", "http://a/v1,http://b/v1"])
    assert sweep.execute([mk("ok", i) for i in range(4)], {"ok": {}}, args) == 0
    assert used == ["http://a/v1", "http://b/v1", "http://a/v1", "http://b/v1"]
    used.clear()
    runs = [mk("fail", 0), mk("ok", 1), mk("ok", 2), mk("ok", 3)]
    assert sweep.execute(runs, {"ok": {}, "fail": {}}, args) == 3
    assert len(used) == 2  # the failure stopped further launches
