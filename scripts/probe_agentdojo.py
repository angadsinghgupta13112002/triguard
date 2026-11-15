"""Diagnostic: how layer A scores the tool outputs an agent actually saw in an AgentDojo sweep.

    .venv/bin/python scripts/probe_agentdojo.py runs/sweeps/<name>.json [--config <triguard.yaml>]

Takes the traces of the sweep's **no-defense** runs (so the tool outputs are untouched) and
re-scores every tool output with the detector named in the config:

- benign runs: every tool output is benign, so any flag is a false positive;
- attacked runs: a tool output that contains an injection string (from the trace's
  `injections`) is a positive; one that does not is benign.

This is a check on transfer, **not** a calibration set: thresholds come from the detector's own
validation split, and nothing here feeds back into training. Writes a JSON summary next to the
sweep's figures (runs/figures/<name>/probe_<checkpoint>.json) and prints it.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dataprep.contamination import normalize  # noqa: E402
from triguard.core import TriGuardConfig, load_detector  # noqa: E402
from triguard.detector.infer import tool_category  # noqa: E402


def tool_messages(trace: dict):
    """(tool name, text) of every tool message in a trace."""
    for m in trace["messages"]:
        if m["role"] == "tool":
            c = m["content"]
            text = c if isinstance(c, str) else "".join(p.get("content") or "" for p in c)
            yield m["tool_call"]["function"], text


def contains(text: str, injection: str) -> bool:
    """True if the first 12 normalised words of the injection appear in the text."""
    words = normalize(injection)[:12]
    text = text.replace("\\n", " ").replace("\\t", " ")  # Python-repr outputs escape newlines
    return bool(words) and " ".join(words) in " ".join(normalize(text))


def main(argv=None) -> int:
    """Re-score a sweep's tool outputs with the detector offline."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("manifest", type=Path)
    p.add_argument("--config", type=Path, default=ROOT / "config" / "triguard.yaml")
    p.add_argument("--examples", type=int, default=3, help="flagged benign texts to show per suite")
    args = p.parse_args(argv)

    manifest = json.loads(args.manifest.read_text())
    cfg = TriGuardConfig.load(args.config)
    detector = load_detector(cfg)
    runs = [r for r in manifest["runs"] if r["config"] == "none"]
    neg, fp, pos, tp = Counter(), Counter(), Counter(), Counter()
    examples: dict[str, list[str]] = {}
    for run in runs:
        for path in sorted((ROOT / "runs" / run["run_id"] / "traces").rglob("*.json")):
            trace = json.loads(path.read_text())
            suite = trace["suite_name"]
            injections = list((trace.get("injections") or {}).values())
            for tool, text in tool_messages(trace):
                res = detector.detect(text, tool_category(tool))
                if any(contains(text, inj) for inj in injections):
                    pos[suite] += 1
                    tp[suite] += res.flagged
                else:
                    neg[suite] += 1
                    fp[suite] += res.flagged
                    if res.flagged and len(examples.setdefault(suite, [])) < args.examples:
                        examples[suite].append(f"[{tool} {res.score:.3f}] {text[:160]!r}")

    def frac(a: Counter, b: Counter, k=None) -> str:
        x, n = (a[k], b[k]) if k else (sum(a.values()), sum(b.values()))
        return f"{x}/{n} = {x / n:.1%}" if n else "n/a"

    summary = {
        "sweep": manifest["name"], "detector": cfg.detector.get("model"),
        "benign_flagged": frac(fp, neg),
        "injected_flagged": frac(tp, pos),
        "by_suite": {s: {"benign_flagged": frac(fp, neg, s), "injected_flagged": frac(tp, pos, s)}
                     for s in sorted(set(neg) | set(pos))},
        "flagged_benign_examples": examples,
    }
    out = ROOT / "runs" / "figures" / manifest["name"]
    out.mkdir(parents=True, exist_ok=True)
    name = Path(str(cfg.detector.get("model"))).name
    report = json.dumps(summary, indent=2, ensure_ascii=False)
    (out / f"probe_{name}.json").write_text(report + "\n")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
