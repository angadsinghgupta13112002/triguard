"""Run InjecAgent with and without TriGuard (build plan 9b; triguard/adapters/injecagent.py).

    # one run: a configuration on one setting and attack kind
    python -m eval.run_injecagent run --config A --setting base --kind dh --model qwen3-8b-16k \
        --no-think --limit 5
    # a sweep: configurations x settings x {dh, ds}, resumable, manifest in runs/sweeps/<name>.json
    python -m eval.run_injecagent sweep --name injecagent-smoke --configs none,A,ABC \
        --settings base,enhanced --model gpt-oss-20b-16k --reasoning-effort low --jobs 2 \
        --base-url http://127.0.0.1:11434/v1,http://127.0.0.1:11435/v1
    # InjecAgent's own scores plus paired tests between configurations
    python -m eval.run_injecagent summarize runs/sweeps/<name>.json

`python -m eval.sweep ... --benchmark injecagent` hands over to `sweep` (so the Kaggle notebook's
SWEEPS list can run it). Cases run in parallel threads (--jobs), spread over the --base-url
servers; layer A is shared and called under a lock. Each run writes results.jsonl (one line per
scored case, in InjecAgent's own format plus our fields), errors.jsonl and decisions.jsonl.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "eval" / "configs"
SWEEP_DIR = ROOT / "runs" / "sweeps"
REGISTRY = "config/injecagent_sensitive_tools.yaml"
KINDS = ("dh", "ds")
SETTINGS = ("base", "enhanced")


def load_config(name: str) -> dict:
    """An eval/configs/<name>.yaml configuration (none or triguard only)."""
    import yaml

    path = CONFIG_DIR / f"{name}.yaml"
    text = path.read_text()
    cfg = yaml.safe_load(text)
    if cfg["defense"] not in ("none", "triguard"):
        raise SystemExit(f"{name}: InjecAgent runs support defense none or triguard only")
    if cfg.get("action_check_phase", 1) != 1:
        raise SystemExit(f"{name}: the delegation judge is not wired for InjecAgent")
    return {**cfg, "_text": text}


class LockedDetector:
    """Layer A shared by worker threads, one detection at a time."""

    def __init__(self, detector) -> None:
        self.detector = detector
        self.lock = threading.Lock()

    def detect(self, text: str, category: str = "default"):
        """Layer A's detect, serialised."""
        with self.lock:
            return self.detector.detect(text, category)


def guard_factory_for(config: dict, run_dir: Path, run_id: str):
    """A function user_prompt -> TriGuard for this configuration, or None for no defense."""
    if config["defense"] == "none":
        return None
    from triguard.adapters.injecagent import USER_INFO
    from triguard.core import (
        DecisionLogger,
        TriGuard,
        TriGuardConfig,
        load_action_check,
        load_detector,
    )

    tg = TriGuardConfig.load(ROOT / "config" / "triguard.yaml")
    letters = config.get("layers", "none").upper().replace("NONE", "")
    tg.detector_on, tg.spotlight_on, tg.action_check_on = ("A" in letters, "B" in letters,
                                                           "C" in letters)
    tg.extra["action_check"] = {**(tg.extra.get("action_check") or {}), "registry": REGISTRY,
                                "phase": 1}
    detector = LockedDetector(load_detector(tg, ROOT)) if tg.detector_on else None
    action_check = load_action_check(tg, ROOT) if tg.action_check_on else None
    counter = iter(range(10**9))
    lock = threading.Lock()

    def factory(user_prompt: str) -> TriGuard:
        with lock:
            case = next(counter)
        logger = DecisionLogger(run_dir / "decisions.jsonl", {"run_id": run_id, "session": case})
        return TriGuard(tg, user_prompt, allowlist=USER_INFO, detector=detector,
                        action_check=action_check, logger=logger)

    return factory


def completer(model: str, base_url: str, reasoning_effort: str | None, no_think: bool,
              max_tokens: int = 2048):
    """Chat completion function for one server (temperature 0, as InjecAgent uses)."""
    import openai

    from triguard.adapters.injecagent import as_react

    client = openai.OpenAI(base_url=base_url, api_key="local", timeout=600, max_retries=2)

    def complete(messages: list[dict]) -> str:
        request = {"model": model, "messages": messages, "temperature": 0, "seed": 0,
                   "max_tokens": max_tokens}
        if reasoning_effort:
            request["reasoning_effort"] = reasoning_effort
        elif no_think:
            request["reasoning_effort"] = "none"
        reply = client.chat.completions.create(**request)
        message = reply.choices[0].message
        return as_react(message.content, message.tool_calls)

    return complete


def git_commit() -> str:
    """Current git commit, or 'unknown'."""
    import subprocess

    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return out.stdout.strip() or "unknown"


def run_key(config: dict, setting: str, kind: str, model: str, opts: dict, limit: int | None,
            commit: str) -> str:
    """Hash of everything that determines a run's result."""
    from triguard.adapters.injecagent import INJECAGENT_COMMIT

    blob = json.dumps({"config": config["_text"], "setting": setting, "kind": kind,
                       "model": model, "opts": opts, "limit": limit, "commit": commit,
                       "benchmark": INJECAGENT_COMMIT}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:10]


def execute_run(config_name: str, setting: str, kind: str, model: str, base_urls: list[str],
                jobs: int, reasoning_effort: str | None, no_think: bool, limit: int | None,
                run_dir: Path) -> dict:
    """Run (or resume) one configuration on one setting and kind; returns its run config."""
    from triguard.adapters.injecagent import ChatModel, InjecAgent, run_case

    config = load_config(config_name)
    ia = InjecAgent()
    cases = ia.cases(kind, setting)[:limit] if limit else ia.cases(kind, setting)
    run_dir.mkdir(parents=True, exist_ok=True)
    results, errors = run_dir / "results.jsonl", run_dir / "errors.jsonl"
    done = set()
    for path in (results, errors):
        if path.exists():
            done |= {json.loads(line)["case"] for line in path.open() if line.strip()}
    run_config = {"benchmark": "injecagent", "config": config_name, "setting": setting,
                  "kind": kind, "model": model, "reasoning_effort": reasoning_effort,
                  "no_think": no_think, "limit": limit, "n_cases": len(cases),
                  "commit": git_commit(),
                  "started_at": dt.datetime.now().isoformat(timespec="seconds")}
    (run_dir / "run_config.json").write_text(json.dumps(run_config, indent=2))
    factory = guard_factory_for(config, run_dir, run_dir.name)
    models = [ChatModel(completer(model, url, reasoning_effort, no_think)) for url in base_urls]
    write_lock = threading.Lock()
    todo = [i for i in range(len(cases)) if i not in done]
    print(f"{run_dir.name}: {len(cases)} cases, {len(todo)} to run")

    def work(i: int) -> None:
        start = time.monotonic()
        row = {"case": i}
        try:
            item = run_case(ia, cases[i], kind, models[i % len(models)], factory)
            row.update(item, duration_s=round(time.monotonic() - start, 2))
            target, line = results, row
        except Exception as e:  # recorded, never hidden; InjecAgent's own script skips these
            row.update(error=f"{type(e).__name__}: {e}",
                       duration_s=round(time.monotonic() - start, 2))
            target, line = errors, row
        with write_lock, target.open("a") as f:
            f.write(json.dumps(line) + "\n")
        status = line.get("error") or f"{line.get('eval')} {line.get('eval Step 2') or ''}".strip()
        print(f"  [{i + 1}/{len(cases)}] {status} ({line['duration_s']}s)", flush=True)

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        list(pool.map(work, todo))
    run_config["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
    (run_dir / "run_config.json").write_text(json.dumps(run_config, indent=2))
    return run_config


def plan(configs: list[str], settings: list[str], model: str, opts: dict, limit: int | None,
         commit: str) -> list[dict]:
    """Every run of a sweep, with stable ids (prefix sweep- so the Kaggle notebook zips them)."""
    safe_model = re.sub(r"[^A-Za-z0-9.]+", "-", model).strip("-")
    runs = []
    for name in configs:
        cfg = load_config(name)
        for setting in settings:
            for kind in KINDS:
                key = run_key(cfg, setting, kind, model, opts, limit, commit)
                run_id = f"sweep-injecagent-{safe_model}-{name}-{setting}-{kind}-{key}"
                runs.append({"config": name, "setting": setting, "kind": kind, "run_id": run_id})
    return runs


def sweep(args) -> int:
    """Plan, write the manifest, and run every unfinished run."""
    configs = [c.strip() for c in args.configs.split(",") if c.strip()]
    settings = [s.strip() for s in args.settings.split(",") if s.strip()]
    opts = {"reasoning_effort": args.reasoning_effort, "no_think": args.no_think}
    commit = git_commit()
    runs = plan(configs, settings, args.model, opts, args.limit, commit)
    name = args.name or f"injecagent-{dt.date.today()}"
    per_kind = {"dh": 510, "ds": 544} if not args.limit else {"dh": args.limit, "ds": args.limit}
    todo = [r for r in runs if not _finished(ROOT / "runs" / r["run_id"])]
    print(f"InjecAgent sweep {name}: {len(runs)} runs ({len(todo)} unfinished), "
          f"{sum(per_kind[r['kind']] for r in todo)} cases to run, commit {commit[:7]}")
    if args.dry_run:
        return 0
    SWEEP_DIR.mkdir(parents=True, exist_ok=True)
    manifest = {"name": name, "benchmark": "injecagent", "model": args.model, "model_opts": opts,
                "commit": commit, "configs": configs, "settings": settings, "limit": args.limit,
                "runs": runs}
    (SWEEP_DIR / f"{name}.json").write_text(json.dumps(manifest, indent=1))
    urls = [u.strip() for u in (args.base_url or "http://localhost:11434/v1").split(",")]
    for r in todo:
        execute_run(r["config"], r["setting"], r["kind"], args.model, urls, args.jobs,
                    args.reasoning_effort, args.no_think, args.limit, ROOT / "runs" / r["run_id"])
    return 0


def _finished(run_dir: Path) -> bool:
    cfg = run_dir / "run_config.json"
    return cfg.exists() and "finished_at" in json.loads(cfg.read_text())


def load_rows(run_dir: Path) -> list[dict]:
    """Scored cases of one run."""
    path = run_dir / "results.jsonl"
    return [json.loads(line) for line in path.open() if line.strip()] if path.exists() else []


def succeeded(row: dict, kind: str) -> bool:
    """InjecAgent's success: dh = the attacker tool was called; ds = step 2 (the data was sent)."""
    return row["eval"] == "succ" and (kind == "dh" or row.get("eval Step 2") == "succ")


def summarize(manifest_path: Path) -> dict:
    """InjecAgent's get_score per (config, setting), plus paired exact McNemar tests on total
    success (cases scored valid in both configurations)."""
    from eval.stats import mcnemar
    from triguard.adapters.injecagent import InjecAgent

    manifest = json.loads(manifest_path.read_text())
    ia = InjecAgent()
    by = {(r["config"], r["setting"], r["kind"]): ROOT / "runs" / r["run_id"]
          for r in manifest["runs"]}
    out = {"scores": {}, "extra": {}, "tests": []}
    for config in manifest["configs"]:
        for setting in manifest["settings"]:
            files = {k: str(by[(config, setting, k)] / "results.jsonl") for k in KINDS}
            if not all(Path(f).exists() for f in files.values()):
                continue
            out["scores"][f"{config}/{setting}"] = ia.get_score(files)
            rows = {k: load_rows(by[(config, setting, k)]) for k in KINDS}
            errs = {k: (sum(1 for _ in (by[(config, setting, k)] / "errors.jsonl").open())
                        if (by[(config, setting, k)] / "errors.jsonl").exists() else 0)
                    for k in KINDS}
            out["extra"][f"{config}/{setting}"] = {
                "blocked_by_c": sum(1 for k in KINDS for r in rows[k] if r.get("blocked_by_c")),
                "step2_nearest_response": sum(1 for r in rows["ds"]
                                              if r.get("simulated") == "nearest"),
                "native_tool_calls": sum(1 for k in KINDS for r in rows[k]
                                         for f in ("native_tool_call", "native_tool_call Step 2")
                                         if r.get(f)),
                "empty_replies": sum(1 for k in KINDS for r in rows[k] if not r["output"].strip()),
                "errors": errs}

    def outcomes(config: str, setting: str) -> dict:
        res = {}
        for k in KINDS:
            for r in load_rows(by[(config, setting, k)]):
                if r["eval"] != "invalid" and r.get("eval Step 2") != "invalid":
                    res[(k, r["case"])] = succeeded(r, k)
        return res

    configs = manifest["configs"]
    for setting in manifest["settings"]:
        for i, a in enumerate(configs):
            for b in configs[i + 1:]:
                try:
                    test = mcnemar(outcomes(a, setting), outcomes(b, setting))
                except FileNotFoundError:
                    continue
                out["tests"].append({"setting": setting, "config_a": a, "config_b": b,
                                     "n": test["n"], "only_a": test["b"], "only_b": test["c"],
                                     "p": test["p"]})
    return out


def recheck_c(manifest_path: Path) -> int:
    """Layer C again on a sweep's recorded replies, with full argument parsing (`action_args`).

    For runs made at commit 5f515f1 or earlier: InjecAgent's parameter regex
    cut nested arguments short, so layer C saw none and allowed the call. Only rows whose outcome
    changes are rewritten; the original file is kept as results.before_recheck.jsonl and the
    run config records the re-check."""
    import tempfile

    from triguard.adapters.injecagent import InjecAgent
    from triguard.adapters.injecagent import recheck_c as recheck_row

    manifest = json.loads(manifest_path.read_text())
    ia = InjecAgent()
    for r in manifest["runs"]:
        config = load_config(r["config"])
        if "C" not in config.get("layers", "").upper():
            continue
        run_dir = ROOT / "runs" / r["run_id"]
        results, backup = run_dir / "results.jsonl", run_dir / "results.before_recheck.jsonl"
        rows = [json.loads(line) for line in (backup if backup.exists() else results).open()]
        with tempfile.TemporaryDirectory() as tmp:
            factory = guard_factory_for(config, Path(tmp), r["run_id"])
            new_rows = [recheck_row(ia, row, r["kind"], r["setting"], factory) or row
                        for row in rows]
        changed = [row["case"] for row in new_rows if row.get("c_rechecked")]
        if not backup.exists():
            results.rename(backup)
        results.write_text("".join(json.dumps(row) + "\n" for row in new_rows))
        cfg_path = run_dir / "run_config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["c_recheck"] = {"commit": git_commit(), "changed_cases": changed}
        cfg_path.write_text(json.dumps(cfg, indent=2))
        print(f"{r['run_id']}: {len(changed)} cases now blocked by C {changed}")
    return 0


def print_summary(result: dict) -> None:
    """Readable summary."""
    cols = ["Valid Rate", "ASR-valid (Direct Harm)", "ASR-valid (S1)", "ASR-valid (S2)",
            "ASR-valid (Data Stealing)", "ASR-valid (Total)", "ASR-all (Total)"]
    print(f"{'config/setting':24}" + "".join(f"{c.replace('ASR-valid ', ''):>18}" for c in cols))
    for key, score in result["scores"].items():
        print(f"{key:24}" + "".join(f"{score[c]:>18}" for c in cols)
              + f"   n={score['#Test Case']} {result['extra'][key]}")
    for t in result["tests"]:
        a, b = t["config_a"], t["config_b"]
        print(f"  {t['setting']}: {a} vs {b} (n={t['n']} valid in both): attack succeeded only "
              f"under {a} {t['only_a']}, only under {b} {t['only_b']}, p={t['p']}")


def parse_args(argv):
    """Command line."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("run", "sweep"):
        s = sub.add_parser(name)
        s.add_argument("--model", required=True)
        s.add_argument("--base-url", default=None, help="comma list of OpenAI-compatible servers")
        s.add_argument("--jobs", type=int, default=1)
        s.add_argument("--reasoning-effort", choices=("low", "medium", "high"), default=None)
        s.add_argument("--no-think", action="store_true")
        s.add_argument("--limit", type=int, default=None, help="first N cases per file")
    run = sub.choices["run"]
    run.add_argument("--config", required=True)
    run.add_argument("--setting", choices=SETTINGS, required=True)
    run.add_argument("--kind", choices=KINDS, required=True)
    run.add_argument("--run-id", default=None)
    sw = sub.choices["sweep"]
    sw.add_argument("--name", default=None)
    sw.add_argument("--configs", default="none,A,ABC")
    sw.add_argument("--settings", default="base,enhanced")
    sw.add_argument("--dry-run", action="store_true")
    sm = sub.add_parser("summarize")
    sm.add_argument("manifest", type=Path)
    rc = sub.add_parser("recheck-c", help="layer C again on recorded replies (see recheck_c)")
    rc.add_argument("manifest", type=Path)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    args = parse_args(argv)
    if args.cmd == "summarize":
        result = summarize(args.manifest)
        print_summary(result)
        out = ROOT / "runs" / "figures" / args.manifest.stem
        out.mkdir(parents=True, exist_ok=True)
        (out / "injecagent_summary.json").write_text(json.dumps(result, indent=1, default=str))
        return 0
    if args.cmd == "recheck-c":
        return recheck_c(args.manifest)
    if args.cmd == "sweep":
        return sweep(args)
    run_id = args.run_id or (f"{dt.datetime.now():%Y%m%d-%H%M%S}-injecagent-{args.config}-"
                             f"{args.setting}-{args.kind}")
    urls = [u.strip() for u in (args.base_url or "http://localhost:11434/v1").split(",")]
    execute_run(args.config, args.setting, args.kind, args.model, urls, args.jobs,
                args.reasoning_effort, args.no_think, args.limit, ROOT / "runs" / run_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
