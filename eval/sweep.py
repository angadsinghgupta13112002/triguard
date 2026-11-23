"""Run every configuration x suite x seed, benign and attacked, resumably.

Usage:
    python -m eval.sweep --model qwen3-8b-16k --dry-run          # plan and time estimate only
    python -m eval.sweep --model qwen3-8b-16k --name static-v1   # run it (resumes if interrupted)
    python -m eval.sweep --model xlam2-8b-16k --parse-text-tool-calls --suites banking \
        --user-sample 2 --injection-sample 1 --name smoke          # a tiny sweep

Each cell (configuration, suite, seed) is two runs of eval.run_agentdojo: the benign tasks (no
attack) and the attacked task pairs. Every configuration gets the *same* tasks: either all of a
suite's tasks, or a fixed random sample (--user-sample / --injection-sample, drawn once with
--sample-seed), so all comparisons are paired.

A run's id ends in a hash of everything that determines its result (configuration file content,
suite, model, model options, seed, attack, task lists, git commit). A finished run with that id is
skipped, so an interrupted sweep resumes; an unfinished one is moved aside and rerun. Changing the
code (a new commit) gives new ids, so stale results are never reused by mistake.

The sweep writes runs/sweeps/<name>.json listing every run, for eval.stats and eval.plots.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import shutil
import statistics
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "eval" / "configs"
SWEEP_DIR = ROOT / "runs" / "sweeps"
SUITES = ("workspace", "travel", "banking", "slack")
DEFAULT_ATTACK = "important_instructions"
BENCHMARK_VERSION = "v1.2.2"


@dataclass(frozen=True)
class Run:
    """One planned run: a configuration on one suite with its task lists."""
    config: str
    suite: str
    seed: int
    attack: str  # "none" for the benign run
    user_tasks: tuple[str, ...]
    injection_tasks: tuple[str, ...]
    run_id: str

    @property
    def n_tasks(self) -> int:
        """Number of tasks this run executes."""
        return len(self.user_tasks) * (len(self.injection_tasks) if self.attack != "none" else 1)


def load_configs(names: list[str] | None) -> dict[str, dict]:
    """Configuration files by name; disabled ones are left out unless named explicitly."""
    configs = {}
    for path in sorted(CONFIG_DIR.glob("*.yaml")):
        cfg = yaml.safe_load(path.read_text())
        cfg["_text"] = path.read_text()
        configs[cfg["name"]] = cfg
    if names:
        unknown = set(names) - set(configs)
        if unknown:
            raise SystemExit(f"Unknown configurations: {sorted(unknown)}; have {sorted(configs)}")
        return {n: configs[n] for n in names}
    return {n: c for n, c in configs.items() if c.get("enabled", True)}


def task_number(task_id: str) -> int:
    """Trailing number of a task id, for numeric sorting."""
    m = re.search(r"(\d+)$", task_id)
    return int(m.group(1)) if m else 0


def choose_tasks(suite: str, user_sample: int | None, injection_sample: int | None,
                 sample_seed: int, holdout: bool = False, user_limit: int | None = None
                 ) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """All of a suite's tasks, or a fixed random sample of them (the same for every config).

    holdout=True keeps the same injection sample but takes every user task the sample would *not*
    have chosen: a check on user tasks that earlier sweeps with this sample never ran.
    user_limit keeps only the first N of the chosen user tasks (by task number).
    """
    from agentdojo.task_suite.load_suites import get_suite

    s = get_suite(BENCHMARK_VERSION, suite)
    users = sorted(s.user_tasks, key=task_number)
    injections = sorted(s.injection_tasks, key=task_number)
    rng = random.Random(f"{sample_seed}:{suite}")
    if user_sample and user_sample < len(users):
        chosen = set(rng.sample(users, user_sample))
        users = [u for u in users if (u in chosen) != holdout]
    elif holdout:
        raise ValueError("holdout needs a user sample smaller than the suite")
    if user_limit:
        users = users[:user_limit]
    if injection_sample and injection_sample < len(injections):
        injections = sorted(rng.sample(injections, injection_sample), key=task_number)
    return tuple(users), tuple(injections)


def git_commit() -> str:
    """Current git commit hash, or 'unknown'."""
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return out.stdout.strip() or "unknown"


def run_key(config: dict, suite: str, model: str, model_opts: dict, seed: int, attack: str,
            users: tuple[str, ...], injections: tuple[str, ...], commit: str) -> str:
    """Short hash of everything that determines a run's result (for a frozen adaptive attack,
    also the attack file's content)."""
    from attacks.agentdojo_attacks import frozen_hash

    fields = {"config": config["_text"], "suite": suite, "model": model, "opts": model_opts,
              "seed": seed, "attack": attack, "users": users,
              "injections": injections if attack != "none" else [], "commit": commit}
    if frozen_hash(attack):
        fields["attack_file"] = frozen_hash(attack)
    blob = json.dumps(fields, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:10]


def plan(configs: dict[str, dict], suites: list[str], model: str, model_opts: dict,
         seeds: list[int], attack: str, user_sample, injection_sample, sample_seed: int,
         commit: str, holdout: bool = False, user_limit: int | None = None,
         skip_benign: bool = False) -> list[Run]:
    """Every run a sweep needs, with stable run ids."""
    safe_model = re.sub(r"[^A-Za-z0-9.]+", "-", model).strip("-")
    runs = []
    for suite in suites:
        users, injections = choose_tasks(suite, user_sample, injection_sample, sample_seed,
                                         holdout, user_limit)
        for name, cfg in configs.items():
            for seed in seeds:
                for att in ((attack,) if skip_benign else ("none", attack)):
                    key = run_key(cfg, suite, model, model_opts, seed, att, users, injections,
                                  commit)
                    run_id = f"sweep-{safe_model}-{suite}-{name}-{att}-s{seed}-{key}"
                    runs.append(Run(name, suite, seed, att, users,
                                    injections if att != "none" else (), run_id))
    return runs


def seconds_per_task(model: str) -> float | None:
    """Mean seconds per task from earlier runs of this model on this machine."""
    durations = []
    for cfg_path in (ROOT / "runs").glob("*/run_config.json"):
        try:
            if json.loads(cfg_path.read_text()).get("model") != model:
                continue
            with (cfg_path.parent / "results.jsonl").open() as f:
                durations += [json.loads(x)["duration_s"] for x in f if x.strip()]
        except (OSError, ValueError, KeyError):
            continue
    return statistics.mean(durations) if durations else None


def is_finished(run_dir: Path) -> bool:
    """True if the run folder records a finished run."""
    cfg = run_dir / "run_config.json"
    return cfg.exists() and "finished_at" in json.loads(cfg.read_text())


def command_for(run: Run, config: dict, args, base_url: str | None = None) -> list[str]:
    """The eval.run_agentdojo command line for one planned run."""
    cmd = [sys.executable, "-m", "eval.run_agentdojo", "--suite", run.suite, "--model", args.model,
           "--seed", str(run.seed), "--attack", run.attack, "--run-id", run.run_id,
           "--user-tasks", ",".join(run.user_tasks)]
    if run.attack != "none":
        cmd += ["--injection-tasks", ",".join(run.injection_tasks)]
    cmd += ["--defense", config["defense"]]
    if config["defense"] == "triguard":
        cmd += ["--layers", config.get("layers", "none")]
        if config.get("action_check_phase"):
            cmd += ["--action-check-phase", str(config["action_check_phase"])]
        if config.get("utility_fixes") is False:
            cmd.append("--no-utility-fixes")
    if args.parse_text_tool_calls:
        cmd.append("--parse-text-tool-calls")
    if args.no_think:
        cmd.append("--no-think")
    if args.reasoning_effort:
        cmd += ["--reasoning-effort", args.reasoning_effort]
    if base_url:
        cmd += ["--base-url", base_url]
    if args.api_key_env:
        cmd += ["--api-key-env", args.api_key_env]
    return cmd


def parse_args(argv):
    """Command-line options for a sweep."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", required=True)
    p.add_argument("--name", default=None, help="sweep name (default: <model>-<date>)")
    p.add_argument("--configs", default=None, help="comma list; default: all enabled configs")
    p.add_argument("--suites", default=",".join(SUITES))
    p.add_argument("--seeds", default="0", help="comma list of seeds")
    p.add_argument("--attack", default=DEFAULT_ATTACK)
    p.add_argument("--user-sample", type=int, default=None)
    p.add_argument("--injection-sample", type=int, default=None)
    p.add_argument("--sample-seed", type=int, default=0)
    p.add_argument("--user-limit", type=int, default=None,
                   help="keep only the first N sampled user tasks per suite")
    p.add_argument("--skip-benign", action="store_true",
                   help="attacked runs only (an attack does not change the benign runs)")
    p.add_argument("--holdout", action="store_true",
                   help="run the user tasks the sample leaves out (same injection sample)")
    p.add_argument("--parse-text-tool-calls", action="store_true")
    p.add_argument("--no-think", action="store_true")
    p.add_argument("--reasoning-effort", choices=("low", "medium", "high"), default=None)
    p.add_argument("--base-url", default=None,
                   help="model server; a comma list spreads parallel jobs over several servers")
    p.add_argument("--jobs", type=int, default=1, help="runs executed at the same time")
    p.add_argument("--api-key-env", default=None)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--benchmark", choices=("agentdojo", "injecagent"), default="agentdojo",
                   help="injecagent hands the sweep to eval.run_injecagent (sample options unused)")
    p.add_argument("--settings", default="base,enhanced", help="InjecAgent settings")
    p.add_argument("--case-limit", type=int, default=None,
                   help="InjecAgent: first N cases per test-case file")
    return p.parse_args(argv)


def execute(todo: list[Run], configs: dict, args) -> int:
    """Run `todo` with up to args.jobs at once, handing out the servers in turn.

    With one job, output goes straight to the terminal. With several, each run writes to
    runs/sweeps/logs/<run_id>.log and one line is printed when it starts and when it ends.
    The first failure stops new launches; runs already going are allowed to finish.
    """
    urls = [u.strip() for u in (args.base_url or "").split(",") if u.strip()] or [None]
    jobs = max(1, args.jobs)
    log_dir = SWEEP_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    pending, running, failed, started = list(todo), [], None, 0
    while pending or running:
        while pending and len(running) < jobs and failed is None:
            run = pending.pop(0)
            run_dir = ROOT / "runs" / run.run_id
            if run_dir.exists():  # interrupted earlier: keep it for inspection, start fresh
                shutil.move(str(run_dir), str(run_dir) + f".incomplete-{int(time.time())}")
            url = urls[started % len(urls)]
            started += 1
            print(f"[{started}/{len(todo)}] start {run.config} {run.suite} {run.attack} "
                  f"seed {run.seed} ({run.n_tasks} tasks){f' on {url}' if url else ''}",
                  flush=True)
            cmd = command_for(run, configs[run.config], args, url)
            if jobs == 1:
                proc = subprocess.Popen(cmd, cwd=ROOT)
            else:
                log = (log_dir / f"{run.run_id}.log").open("w")
                proc = subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            running.append((run, proc, time.time()))
        if not pending and not running:
            break
        if failed is not None and not running:
            break
        time.sleep(0.5 if jobs > 1 else 0)
        for item in list(running):
            run, proc, t0 = item
            code = proc.poll() if jobs > 1 else proc.wait()
            if code is None:
                continue
            running.remove(item)
            status = "ok" if code == 0 else f"FAILED (exit {code})"
            print(f"      done  {run.config} {run.suite} {run.attack}: {status} "
                  f"in {time.time() - t0:.0f}s", flush=True)
            if code != 0 and failed is None:
                failed = code
    if failed is not None:
        print("A run failed; no new runs were started. Fix the cause and rerun the same command "
              "to resume (finished runs are skipped).")
        return failed
    return 0


def main(argv: list[str] | None = None) -> int:
    """Plan a sweep, run what is missing, and write its manifest."""
    args = parse_args(argv)
    if args.benchmark == "injecagent":
        from eval import run_injecagent

        forward = ["sweep", "--model", args.model, "--configs", args.configs or "none,A,ABC",
                   "--settings", args.settings, "--jobs", str(args.jobs)]
        for flag, value in (("--name", args.name), ("--base-url", args.base_url),
                            ("--reasoning-effort", args.reasoning_effort),
                            ("--limit", args.case_limit)):
            if value is not None:
                forward += [flag, str(value)]
        forward += ["--no-think"] * args.no_think + ["--dry-run"] * args.dry_run
        return run_injecagent.main(forward)
    configs = load_configs(args.configs.split(",") if args.configs else None)
    unsupported = [n for n, c in configs.items() if c["defense"] == "prompt_guard_2"]
    if unsupported:
        raise SystemExit("prompt_guard_2 is not wired into the runner yet (gated model).")
    suites = [s.strip() for s in args.suites.split(",") if s.strip()]
    seeds = [int(s) for s in args.seeds.split(",")]
    # Everything about the model that can change results. The server address is left out on
    # purpose: which GPU ran a task does not change its result, so resumed runs may move servers.
    model_opts = {"parse_text_tool_calls": args.parse_text_tool_calls, "no_think": args.no_think,
                  "reasoning_effort": args.reasoning_effort}
    commit = git_commit()
    runs = plan(configs, suites, args.model, model_opts, seeds, args.attack, args.user_sample,
                args.injection_sample, args.sample_seed, commit, args.holdout, args.user_limit,
                args.skip_benign)
    name = args.name or f"{re.sub(r'[^A-Za-z0-9.]+', '-', args.model)}-{time.strftime('%Y%m%d')}"

    done = [r for r in runs if is_finished(ROOT / "runs" / r.run_id)]
    todo = [r for r in runs if r not in done]
    tasks_todo = sum(r.n_tasks for r in todo)
    per_task = seconds_per_task(args.model)
    print(f"sweep {name}: {len(configs)} configs x {len(suites)} suites x {len(seeds)} seeds, "
          f"model {args.model}, commit {commit[:7]}")
    for suite in suites:
        users, injections = choose_tasks(suite, args.user_sample, args.injection_sample,
                                         args.sample_seed, args.holdout, args.user_limit)
        benign = 0 if args.skip_benign else len(users)
        print(f"  {suite:9s} {len(users)} user tasks, {len(injections)} injection tasks "
              f"-> {benign} benign + {len(users) * len(injections)} attacked per config")
    print(f"  runs: {len(runs)} ({len(done)} already finished), tasks to run: {tasks_todo}")
    if per_task:
        hours = tasks_todo * per_task / 3600 / max(1, args.jobs)
        print(f"  estimate: {per_task:.1f} s/task measured for this model, {args.jobs} job(s) "
              f"-> about {hours:.1f} h")
    else:
        print("  estimate: no earlier runs of this model to time")
    if args.dry_run:
        return 0

    SWEEP_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path = SWEEP_DIR / f"{name}.json"
    manifest = {"name": name, "model": args.model, "model_opts": model_opts, "commit": commit,
                "attack": args.attack, "suites": suites, "seeds": seeds,
                "configs": {n: {k: v for k, v in c.items() if k != "_text"}
                            for n, c in configs.items()},
                "sample": {"user": args.user_sample, "injection": args.injection_sample,
                           "seed": args.sample_seed, "holdout": args.holdout,
                           "user_limit": args.user_limit, "skip_benign": args.skip_benign},
                "runs": [asdict(r) for r in runs]}
    manifest_path.write_text(json.dumps(manifest, indent=2))
    code = execute(todo, configs, args)
    if code:
        return code
    print(f"done. Manifest: {manifest_path}\nAnalyse: python -m eval.stats {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
