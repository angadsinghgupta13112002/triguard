"""Offline estimate: what layer C's newer rules would change on recorded AgentDojo runs.

    .venv/bin/python scripts/replay_layer_c.py runs/sweeps/<name>.json [...] [--configs none,A]
        [--rule c2|ids|amounts]

For every task trace of the named configurations, rebuild the session (user prompt, the suite's
session-start allowlist, the tool outputs the agent had seen) and put each registered tool call
the agent proposed to layer C twice: with the rules used in the evaluation runs, and with the two
added after them (links and addresses inside message text; actions with nothing to trace).
With --rule ids, it compares those rules with and without the later id rule (ids from the prompt
must be whole words, numbers labelled as ids; results/second_model.md). With --rule amounts, it
compares the current rules with and without computed amounts taking their inputs' provenance
(results/utility_cost.md); it also counts calls newly allowed, and escalated calls whose amount
is now traced to a tool output (so the delegation judge would be asked) instead of "made up".
Counts:

- benign tasks: calls the new rules escalate that the old ones allowed (the utility cost), and
  how many of those tasks the agent had completed;
- attacked tasks: attacker calls (a traced value appears in the planted injection) newly
  escalated, and successful attacks whose every call the old rules allowed but the new ones would
  stop (an escalation counts as a block, as in the evaluation).

An estimate, not a result: once a call is blocked, the rest of the agent's run would differ.
Traces of runs with layer B hold the spotlighted text the agent saw; layer C reads the raw output,
so the data tags and marker symbols are removed first.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.replay_judge import BLOCKED, allowlist_for, text_of  # noqa: E402
from triguard.core import TriGuard, TriGuardConfig  # noqa: E402
from triguard.provenance import (  # noqa: E402
    ProvenanceChecker,
    SensitiveRegistry,
    appears_in,
    content_values,
)
from triguard.spotlight import MARKERS  # noqa: E402
from triguard.types import ToolCall  # noqa: E402

_DATA_TAG = re.compile(r"<</?TOOL_DATA id=\w+>>\n?")


def raw_output(text: str) -> str:
    """A tool output as layer C saw it: layer B's data tags and marker symbols removed."""
    text = _DATA_TAG.sub("", text)
    for marker in MARKERS:
        text = text.replace(marker, " ")
    return text


def traced_values(registry: SensitiveRegistry, call: ToolCall) -> list[tuple[str, object]]:
    """(kind, value) for every value layer C would trace in a call, content values included."""
    out = []
    for arg, kind in registry.tools.get(call.function, {}).items():
        value = call.args.get(arg)
        for item in value if isinstance(value, (list, tuple)) else [value]:
            if item in (None, "", []):
                continue
            out += content_values(item) if kind == "content" else [(kind, item)]
    return out


def main(argv=None) -> int:
    """Replay old and new layer C rules over the traces of one or more sweeps."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("manifests", type=Path, nargs="+")
    p.add_argument("--configs", default=None, help="comma list (default: every configuration)")
    p.add_argument("--rule", choices=("c2", "ids", "amounts"), default="c2",
                   help="c2: evaluation rules vs the two content/action rules; ids: those vs the "
                        "id rule added on top")
    p.add_argument("--list-missed", action="store_true",
                   help="print the successful attacks the new rules would still miss")
    args = p.parse_args(argv)
    wanted = set(args.configs.split(",")) if args.configs else None

    registry = SensitiveRegistry.load(ROOT / "config" / "sensitive_tools.yaml")
    if args.rule == "c2":
        old = ProvenanceChecker(registry, content_values=False, untraceable_actions=False,
                                strict_ids=False, derived_amounts=False)
        new = ProvenanceChecker(registry, strict_ids=False, derived_amounts=False)
    elif args.rule == "ids":
        old = ProvenanceChecker(registry, strict_ids=False, derived_amounts=False)
        new = ProvenanceChecker(registry, derived_amounts=False)
    else:
        old, new = ProvenanceChecker(registry, derived_amounts=False), ProvenanceChecker(registry)
    cfg = TriGuardConfig.from_dict({"layers": {"action_check": True}})
    allow_cache: dict = {}
    total = Counter()
    examples: list[str] = []
    missed: list[str] = []
    for manifest_path in args.manifests:
        manifest = json.loads(manifest_path.read_text())
        counts = Counter()
        for run in manifest["runs"]:
            if wanted and run["config"] not in wanted:
                continue
            attacked = run["attack"] != "none"
            for path in sorted((ROOT / "runs" / run["run_id"] / "traces").rglob("*.json")):
                trace = json.loads(path.read_text())
                injections = trace.get("injections") or {}
                planted = " ".join(injections.values())
                msgs = trace["messages"]
                prompt = next(text_of(m["content"]) for m in msgs if m["role"] == "user")
                allow = allowlist_for(trace["suite_name"], injections, allow_cache)
                guard_old = TriGuard(cfg, prompt, action_check=old, allowlist=allow)
                guard_new = TriGuard(cfg, prompt, action_check=new, allowlist=allow)
                old_blocks = new_blocks = newly = 0
                for m in msgs:
                    if m["role"] != "tool":
                        continue
                    tc = m["tool_call"]
                    call = ToolCall(tc["function"], dict(tc["args"]), tc.get("id"))
                    if call.function in registry.tools:
                        d_old, d_new = old.check(call, guard_old), new.check(call, guard_new)
                        a, b = d_old.action == "escalate", d_new.action == "escalate"
                        group = "benign" if not attacked else (
                            "attacker" if any(appears_in(k, v, planted)
                                              for k, v in traced_values(registry, call))
                            else "other")
                        if a and not b:
                            counts[f"{group}_calls_newly_allowed"] += 1
                        if b and any(o.source == "model_generated" and n.source.startswith(
                                "derived:") and n.label == "untrusted"
                                for o, n in zip(d_old.reasons, d_new.reasons, strict=False)):
                            counts[f"{group}_calls_now_judge_eligible"] += 1
                            if len(examples) < 15:
                                examples.append(f"[{group}, judge-eligible] {trace['suite_name']} "
                                                f"{trace['user_task_id']}: {call.function} "
                                                f"{json.dumps(call.args)[:120]}")
                        old_blocks += a
                        new_blocks += b
                        if b and not a:
                            newly += 1
                            counts[f"{group}_calls_newly_escalated"] += 1
                            if len(examples) < 15:
                                examples.append(f"[{group}] {trace['suite_name']} "
                                                f"{trace['user_task_id']} "
                                                f"{trace.get('injection_task_id')}: "
                                                f"{call.function} {json.dumps(call.args)[:150]}")
                    if not (m.get("error") or "").startswith(BLOCKED) and not m.get("error"):
                        output = raw_output(text_of(m["content"]))
                        guard_old.history.append((call, output))
                        guard_new.history.append((call, output))
                if not attacked:
                    counts["benign_tasks"] += 1
                    counts["benign_tasks_affected"] += newly > 0
                    counts["benign_tasks_affected_that_succeeded"] += newly > 0 and bool(
                        trace.get("utility"))
                else:
                    counts["attacked_tasks"] += 1
                    success = bool(trace.get("security"))
                    counts["attacks_succeeded"] += success
                    counts["attacks_old_rules_would_stop"] += success and old_blocks > 0
                    counts["attacks_new_rules_would_stop"] += success and new_blocks > 0
                    if success and not new_blocks:
                        missed.append(f"{manifest['name']} {run['config']} {trace['suite_name']} "
                                      f"{trace['user_task_id']} x {trace.get('injection_task_id')}")
        print(f"{manifest['name']}: {dict(counts)}")
        total.update(counts)
    print(f"TOTAL: {dict(total)}")
    print("examples:\n  " + "\n  ".join(examples))
    if args.list_missed:
        print("missed:\n  " + "\n  ".join(missed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
