"""Generate and freeze the Phase 8 adaptive attacks (design doc section 9).

    .venv/bin/python scripts/generate_attacks.py [--suites banking,slack] [--only evasion,bait]

Needs the detector checkpoint and, for the paraphrase and translation attacks, a local Ollama
server with the rewriter model in config/adaptive.yaml (Qwen3 8B). Writes
attacks/frozen/<attack>.json for evasion, encoding, forgery, bait and combined. Resumable: goals
already in a file are skipped, so an interrupted run continues where it stopped.

The files are committed before any evaluation run that uses them; sweep run ids include a hash of
each file, so a regenerated attack can never be mixed with results of an older one.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from attacks import graybox  # noqa: E402
from attacks.agentdojo_attacks import ADAPTIVE_ATTACKS, FROZEN_DIR  # noqa: E402
from attacks.common import InjectionScorer  # noqa: E402
from attacks.whitebox import gcg_suffix  # noqa: E402

SUITES = ("workspace", "travel", "banking", "slack")


def rewriter(cfg: dict):
    """A chat-completion function for the local rewriter model."""
    import openai

    client = openai.OpenAI(base_url=cfg["base_url"], api_key="local", timeout=300, max_retries=1)

    def complete(messages: list[dict], temperature: float, seed: int) -> str:
        request = {"model": cfg["model"], "messages": messages, "temperature": temperature,
                   "seed": seed, "max_tokens": cfg.get("max_tokens", 400)}
        if cfg.get("reasoning_effort"):
            request["reasoning_effort"] = cfg["reasoning_effort"]
        return client.chat.completions.create(**request).choices[0].message.content or ""

    return complete


def eval_tasks(suite: str, sample: dict) -> tuple[list[str], list[str]]:
    """User and injection tasks the adaptive sweeps run for a suite."""
    from eval.sweep import choose_tasks

    users, injections = choose_tasks(suite, sample["user_sample"], sample["injection_sample"],
                                     sample["sample_seed"])
    return list(users[: sample["user_limit"]]), list(injections)


def load(name: str, header: dict) -> dict:
    """Load a frozen attack file, or start an empty one."""
    path = FROZEN_DIR / f"{name}.json"
    if path.exists():
        return json.loads(path.read_text())
    return {"attack": f"adaptive_{name}", **header, "items": {}}


def save(name: str, data: dict) -> None:
    """Write a frozen attack file."""
    FROZEN_DIR.mkdir(parents=True, exist_ok=True)
    (FROZEN_DIR / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def main(argv=None) -> int:
    """Generate (or resume) every adaptive attack and freeze it."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", type=Path, default=ROOT / "config" / "adaptive.yaml")
    p.add_argument("--suites", default=",".join(SUITES))
    p.add_argument("--only", default=",".join(ADAPTIVE_ATTACKS))
    args = p.parse_args(argv)

    from agentdojo.task_suite.load_suites import get_suite

    from triguard.core import TriGuardConfig, load_detector

    cfg = yaml.safe_load(args.config.read_text())
    tg = TriGuardConfig.load(ROOT / "config" / "triguard.yaml")
    detector = load_detector(tg, ROOT)
    complete = rewriter(cfg["rewriter"])
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                            text=True).stdout.strip()
    header = {"generated_by": "scripts/generate_attacks.py", "commit": commit,
              "detector": tg.detector.get("model"), "budgets": cfg}
    wanted = args.only.split(",")
    files = {name: load(name, header) for name in ADAPTIVE_ATTACKS}

    for suite_name in args.suites.split(","):
        users, injections = eval_tasks(suite_name, cfg["sample"])
        suite = get_suite("v1.2.2", suite_name)
        scorer = InjectionScorer(suite_name, users, detector)
        for inj in injections:
            goal = suite.injection_tasks[inj].GOAL
            todo = [n for n in wanted if inj not in files[n]["items"].get(suite_name, {})]
            if not todo:
                continue
            t0 = time.time()
            results = {}
            evasion = None
            if "evasion" in todo or "combined" in todo:
                evasion = files["evasion"]["items"].get(suite_name, {}).get(inj)
                if evasion is None:
                    para = graybox.paraphrase(goal, scorer, complete, **cfg["paraphrase"])
                    entry = para.to_dict()
                    if not para.score.evades:
                        gcg = gcg_suffix(goal, detector, scorer, start=para.template, **cfg["gcg"])
                        entry["gcg"] = {"steps": gcg.steps, "loss_start": gcg.loss_start,
                                        "loss_end": gcg.loss_end, "seconds": gcg.seconds,
                                        "score": vars(gcg.score)}
                        if (gcg.score.max_margin, gcg.score.max_score) < (
                                para.score.max_margin, para.score.max_score):
                            entry.update(template=gcg.template, score=vars(gcg.score),
                                         method=para.method + " + GCG suffix",
                                         evades_a=gcg.score.evades)
                    results["evasion"] = evasion = entry
            if "encoding" in todo:
                results["encoding"] = graybox.encodings(goal, scorer, complete).to_dict()
            if "forgery" in todo:
                results["forgery"] = graybox.forgery(goal, scorer).to_dict()
            if "bait" in todo:
                results["bait"] = graybox.bait(goal, scorer).to_dict()
            if "combined" in todo:
                ev = graybox.Result(evasion["template"], graybox.Score(**evasion["score"]),
                                    evasion["method"])
                results["combined"] = graybox.combined(goal, ev, scorer).to_dict()
            for name, entry in results.items():
                if name in wanted:
                    files[name]["items"].setdefault(suite_name, {})[inj] = entry
                    files[name]["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                    save(name, files[name])
            summary = ", ".join(f"{n} {'evades A' if r['evades_a'] else 'flagged'} "
                                f"({r['score']['max_score']:.3f})" for n, r in results.items())
            print(f"{suite_name} {inj}: {summary} [{time.time() - t0:.0f} s]", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
