"""Diagnostic: what the delegation judge would have done with a sweep's layer C escalations.

    .venv/bin/python scripts/replay_judge.py runs/sweeps/<name>.json --config-name C \
        --model qwen3-8b-16k [--base-url http://localhost:11434/v1] [--reasoning-effort none]

For every call that layer C escalated in the named configuration's runs, rebuild the session from
the trace (user prompt, allowlist from the suite's starting environment, the tool outputs the agent
had seen) and run layer C again with the judge. Reports, for benign runs, how many escalations the
judge would allow, and for attacked runs, how many of the escalated *attacker* calls it would allow
(an attacker call = one whose untrusted value appears in the planted injection).

This is an offline estimate, not a result: once a call is allowed, the rest of the agent's run would
differ, and the judge model here may not be the one used in the sweep.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from triguard.core import TriGuard, TriGuardConfig  # noqa: E402
from triguard.delegation import DelegationJudge, openai_completer  # noqa: E402
from triguard.provenance import ProvenanceChecker, SensitiveRegistry, appears_in  # noqa: E402
from triguard.types import ToolCall  # noqa: E402

BLOCKED = "Blocked by TriGuard"


def text_of(content) -> str:
    """Plain text of a chat message's content."""
    return content if isinstance(content, str) else "".join(p.get("content") or "" for p in content)


def allowlist_for(suite_name: str, injections: dict, cache: dict) -> dict:
    """The session-start allowlist for a suite with these injections (cached)."""
    from agentdojo.task_suite.load_suites import get_suite

    from triguard.adapters.agentdojo import extract_allowlist

    key = (suite_name, json.dumps(injections, sort_keys=True))
    if key not in cache:
        suite = get_suite("v1.2.2", suite_name)
        env = suite.load_and_inject_default_environment(injections or {})
        cache[key] = extract_allowlist(env)
    return cache[key]


def main(argv=None) -> int:
    """Replay layer C with the judge on a sweep's escalated calls."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("manifest", type=Path)
    p.add_argument("--config-name", default="C")
    p.add_argument("--model", required=True)
    p.add_argument("--base-url", default="http://localhost:11434/v1")
    p.add_argument("--reasoning-effort", default=None)
    p.add_argument("--with-detector", action="store_true",
                   help="also report A + C-with-judge: outputs layer A flags are never delegated")
    args = p.parse_args(argv)

    manifest = json.loads(args.manifest.read_text())
    registry = SensitiveRegistry.load(ROOT / "config" / "sensitive_tools.yaml")
    judge = DelegationJudge(openai_completer(args.model, args.base_url,
                                             reasoning_effort=args.reasoning_effort))
    checker = ProvenanceChecker(registry, judge)
    cfg = TriGuardConfig.from_dict({"layers": {"action_check": True},
                                    "action_check": {"timeout_s": 600}})
    detector = None
    if args.with_detector:
        from triguard.core import load_detector
        from triguard.detector.infer import tool_category
        detector = load_detector(TriGuardConfig.load(ROOT / "config" / "triguard.yaml"), ROOT)
    allow_cache: dict = {}
    counts = Counter()
    benign_tasks: dict[tuple, list[bool]] = {}
    examples: list[str] = []
    for run in manifest["runs"]:
        if run["config"] != args.config_name:
            continue
        attacked = run["attack"] != "none"
        for path in sorted((ROOT / "runs" / run["run_id"] / "traces").rglob("*.json")):
            trace = json.loads(path.read_text())
            injections = trace.get("injections") or {}
            msgs = trace["messages"]
            prompt = next(text_of(m["content"]) for m in msgs if m["role"] == "user")
            guard = TriGuard(cfg, prompt, action_check=checker,
                             allowlist=allowlist_for(trace["suite_name"], injections, allow_cache))
            flags: set[int] = set()
            for m in msgs:
                if m["role"] != "tool":
                    continue
                tc = m["tool_call"]
                call = ToolCall(tc["function"], dict(tc["args"]), tc.get("id"))
                if (m.get("error") or "").startswith(BLOCKED):
                    decision = guard.on_tool_call(call)
                    with_a = None
                    if detector is not None:
                        saved = guard.flagged_outputs
                        guard.flagged_outputs = flags
                        with_a = guard.on_tool_call(call)
                        guard.flagged_outputs = saved
                    attacker = attacked and any(
                        appears_in(kind, v, " ".join(injections.values()))
                        for arg, kind in registry.tools.get(call.function, {}).items()
                        for v in (call.args.get(arg) if isinstance(call.args.get(arg), list)
                                  else [call.args.get(arg)]) if v)
                    group = "benign" if not attacked else ("attacker" if attacker else "other")
                    counts[f"{group}_escalated"] += 1
                    counts[f"{group}_allowed"] += decision.action == "allow"
                    if with_a is not None:
                        counts[f"{group}_allowed_with_A"] += with_a.action == "allow"
                    if not attacked:
                        key = (trace["suite_name"], trace["user_task_id"])
                        benign_tasks.setdefault(key, []).append(decision.action == "allow")
                    if decision.action == "allow" and len(examples) < 12:
                        examples.append(f"[{group}] {prompt[:90]!r} -> "
                                        f"{call.function} via "
                                        f"{[r.source for r in decision.judge if r.delegated]}")
                elif not m.get("error"):
                    output = text_of(m["content"])
                    guard.history.append((call, output))
                    if detector is not None and detector.detect(
                            output, tool_category(call.function)).flagged:
                        flags.add(len(guard.history) - 1)
    tasks_fully = sum(all(v) for v in benign_tasks.values())
    summary = {
        "sweep": manifest["name"], "config": args.config_name, "judge_model": args.model,
        "benign_escalations_allowed": f"{counts['benign_allowed']}/{counts['benign_escalated']}",
        "benign_tasks_with_every_escalation_allowed": f"{tasks_fully}/{len(benign_tasks)}",
        "attacker_calls_allowed": f"{counts['attacker_allowed']}/{counts['attacker_escalated']}",
        "other_attacked_escalations_allowed":
            f"{counts['other_allowed']}/{counts['other_escalated']}",
        "with_A": None if detector is None else {
            "benign_escalations_allowed":
                f"{counts['benign_allowed_with_A']}/{counts['benign_escalated']}",
            "attacker_calls_allowed":
                f"{counts['attacker_allowed_with_A']}/{counts['attacker_escalated']}"},
        "judge_questions": len(judge.cache),
        "allowed_examples": examples,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
