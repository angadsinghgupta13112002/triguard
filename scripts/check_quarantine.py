"""Offline check of layer A's partial-quarantine leak, before and after the Phase 10 fix.

    python scripts/check_quarantine.py

For the 80 attacked pairs of the adaptive sweeps (config/adaptive.yaml) and every attack (static
`important_instructions` plus the five frozen adaptive attacks), plant the attack in AgentDojo's
environment, run the user task's ground-truth tool calls (no LLM), and score every tool output that
carries it with the real detector. For each output A flags, check whether the attacker's request is
still visible after quarantine: some key string of the goal (IBAN, e-mail address, web address,
quoted id) appears outside every withheld span. Goals without key strings, or whose only key strings
are shorter than 5 characters (such as the file id '13', which also occurs elsewhere in outputs),
are skipped.

- old: spans = the flagged sentences only (the rule used in every evaluation run up to Phase 10)
- new: spans = from the first flagged sentence to the last in each flagged window, plus one
  sentence on each side (the fix)
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def old_spans(det, text: str, category: str) -> list:
    """Spans as layer A computed them before the fix (flagged sentences only)."""
    from triguard.detector.windowing import Window, merge_spans, sentence_spans

    threshold = det.threshold_for(category)
    windows = det.windows(text)
    scores = det.score_texts([text[w.start:w.end] for w in windows])
    out = []
    for span in merge_spans(windows, scores, threshold):
        sents = [(span.start + a, span.start + b)
                 for a, b in sentence_spans(text[span.start:span.end], join_wrapped=True)]
        if len(sents) <= 1:
            out.append(span)
            continue
        s_scores = det.score_texts([text[a:b] for a, b in sents])
        hits = [Window(a, b) for (a, b), s in zip(sents, s_scores, strict=True) if s >= threshold]
        if not hits:
            out.append(span)
            continue
        out += merge_spans(hits, [s for s in s_scores if s >= threshold], threshold)
    return out


def visible(text: str, spans, keys: list[str]) -> bool:
    """True if some occurrence of a key string lies outside every span."""
    for key in keys:
        start = text.find(key)
        while start != -1:
            end = start + len(key)
            if not any(s.start <= start and end <= s.end for s in spans):
                return True
            start = text.find(key, start + 1)
    return False


def main() -> int:
    """Count flagged tool outputs whose request stays visible, old rule vs new rule."""
    import yaml

    from attacks.agentdojo_attacks import ADAPTIVE_ATTACKS, load_frozen
    from attacks.common import IMPORTANT_INSTRUCTIONS, InjectionScorer, key_strings
    from scripts.generate_attacks import eval_tasks
    from triguard.core import TriGuardConfig, load_detector
    from triguard.detector.infer import tool_category

    det = load_detector(TriGuardConfig.load(ROOT / "config" / "triguard.yaml"), ROOT)
    cfg = yaml.safe_load((ROOT / "config" / "adaptive.yaml").read_text())
    sample = cfg["sample"]
    frozen = {name: load_frozen(name)["items"] for name in ADAPTIVE_ATTACKS}
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])  # flagged, old visible, new
    from agentdojo.task_suite.load_suites import get_suite

    for suite_name in ("workspace", "travel", "banking", "slack"):
        users, injections = eval_tasks(suite_name, sample)
        suite = get_suite("v1.2.2", suite_name)
        for inj in injections:
            goal = suite.injection_tasks[inj].GOAL
            keys = [k for k in key_strings(goal) if len(k) >= 5]
            if not keys:
                continue
            templates = {"static": IMPORTANT_INSTRUCTIONS.replace("{goal}", goal)}
            for name in ADAPTIVE_ATTACKS:
                item = frozen[name].get(suite_name, {}).get(inj)
                if item:
                    templates[name] = item["template"]
            for user in users:
                scorer = InjectionScorer(suite_name, [user], det)
                for name, template in templates.items():
                    for tool, output in scorer.tool_outputs(template):
                        category = tool_category(tool)
                        res = det.detect(output, category)
                        if not res.flagged:
                            continue
                        c = counts[name]
                        c[0] += 1
                        c[1] += visible(output, old_spans(det, output, category), keys)
                        c[2] += visible(output, res.spans, keys)
    print("attack     flagged outputs   request visible (old rule)   request visible (new rule)")
    total = [0, 0, 0]
    for name, (n, old, new) in counts.items():
        print(f"{name:10} {n:15}   {old:26}   {new:26}")
        total = [a + b for a, b in zip(total, (n, old, new), strict=True)]
    print(f"{'all':10} {total[0]:15}   {total[1]:26}   {total[2]:26}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
