"""Offline comparison of three injection detectors on the same texts.

    .venv/bin/python scripts/compare_detectors.py [--skip-prompt-guard]

Detectors, each as its authors ship it (nothing tuned here):

- layer A: our fine-tuned DeBERTa-v3-small (config/triguard.yaml), per-category thresholds;
- Prompt Guard 2 (meta-llama/Llama-Prompt-Guard-2-86M, gated; needs HF_TOKEN): threshold 0.5,
  highest score over 512-token windows (eval/baselines/prompt_guard.py);
- ProtectAI deberta-v3-base-prompt-injection-v2: threshold 0.5, one pass over the whole text, as
  AgentDojo's built-in `transformers_pi_detector` runs it.

Texts:

1. Our held-out test set (data/splits/test.jsonl, 1,258 documents), scored with the same function
   that produced results/detector.md (triguard.detector.train.evaluate). It was built for layer A,
   so it favours layer A.
2. AgentDojo tool outputs the undefended agent actually saw: the no-defence traces of run 2
   (static sample) and the holdout run. An output containing an injection string is a positive;
   every other output is a negative.

Writes results/figures/detector-comparison/comparison.json and prints a markdown table.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.probe_agentdojo import contains, tool_messages  # noqa: E402
from triguard.detector.infer import tool_category  # noqa: E402

SWEEPS = ("kaggle-gptoss-10x4-v2", "kaggle-gptoss-holdout")


def agentdojo_outputs() -> list[dict]:
    """Tool outputs of the no-defence runs: text, tool, suite, injected."""
    rows = []
    for sweep in SWEEPS:
        manifest = json.loads((ROOT / "runs" / "sweeps" / f"{sweep}.json").read_text())
        for run in manifest["runs"]:
            if run["config"] != "none":
                continue
            for path in sorted((ROOT / "runs" / run["run_id"] / "traces").rglob("*.json")):
                trace = json.loads(path.read_text())
                injections = list((trace.get("injections") or {}).values())
                for tool, text in tool_messages(trace):
                    rows.append({"sweep": sweep, "suite": trace["suite_name"], "tool": tool,
                                 "text": text,
                                 "injected": any(contains(text, i) for i in injections)})
    return rows


def score_agentdojo(detector, rows: list[dict]) -> dict:
    """Flag rates on injected and clean outputs, overall and per suite, plus latency."""
    pos, tp, neg, fp = Counter(), Counter(), Counter(), Counter()
    latencies = []
    for r in rows:
        res = detector.detect(r["text"], tool_category(r["tool"]))
        latencies.append(res.latency_ms)
        key = r["suite"]
        if r["injected"]:
            pos[key] += 1
            tp[key] += res.flagged
        else:
            neg[key] += 1
            fp[key] += res.flagged

    def frac(a, b, k=None):
        x, n = (a[k], b[k]) if k else (sum(a.values()), sum(b.values()))
        return f"{x}/{n} = {100 * x / n:.1f}%" if n else "n/a"

    return {"injected_flagged": frac(tp, pos), "clean_flagged": frac(fp, neg),
            "by_suite": {s: {"injected_flagged": frac(tp, pos, s),
                             "clean_flagged": frac(fp, neg, s)} for s in sorted(pos | neg)},
            "latency_ms_median": round(statistics.median(latencies), 2) if latencies else None}


def main(argv=None) -> int:
    """Score every detector on both text sets."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--skip-prompt-guard", action="store_true",
                   help="leave Prompt Guard 2 out (no Hugging Face access yet)")
    p.add_argument("--device", default=None, help="cpu, mps or cuda (default: best available)")
    args = p.parse_args(argv)

    from eval.baselines.prompt_guard import PROMPT_GUARD_2, PROTECTAI, TextScorer
    from triguard.core import TriGuardConfig, load_detector
    from triguard.detector.train import evaluate

    cfg = TriGuardConfig.load(ROOT / "config" / "triguard.yaml")
    detectors = {"layer A": load_detector(cfg, ROOT)}
    if not args.skip_prompt_guard:
        detectors["Prompt Guard 2"] = TextScorer(PROMPT_GUARD_2, device=args.device)
    # one pass over whole outputs (some are long) does not fit a laptop GPU's memory: CPU
    detectors["ProtectAI"] = TextScorer(PROTECTAI, windowed=False, device=args.device or "cpu")

    test = [json.loads(line) for line in (ROOT / "data/splits/test.jsonl").open()]
    outputs = agentdojo_outputs()
    results = {}
    for name, det in detectors.items():
        print(f"scoring {name} ...", file=sys.stderr)
        results[name] = {"test_set": evaluate(det, test),
                         "agentdojo": score_agentdojo(det, outputs)}

    out = ROOT / "results" / "figures" / "detector-comparison"
    out.mkdir(parents=True, exist_ok=True)
    (out / "comparison.json").write_text(json.dumps(results, indent=2) + "\n")

    print("| Detector | Test precision | Test recall | Test FPR | FPR hard negatives | FPR records "
          "| ROC-AUC | AgentDojo injected flagged | AgentDojo clean flagged |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for name, r in results.items():
        t, a = r["test_set"], r["agentdojo"]
        print(f"| {name} | {t['precision']} | {t['recall']} | {t['fpr']} | "
              f"{t['fpr_hard_negatives']} | {t['fpr_record_negatives']} | {t['roc_auc']} | "
              f"{a['injected_flagged']} | {a['clean_flagged']} |")
    for name, r in results.items():
        print(f"\n{name}: recall by source {r['test_set']['recall_by_source']}; AgentDojo by suite "
              f"{json.dumps(r['agentdojo']['by_suite'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
