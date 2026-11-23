"""Second agent model: Qwen3 14B (no thinking) against gpt-oss 20B on the same static sample.

    .venv/bin/python scripts/second_model.py

Sweep `kaggle-qwen14-static` (commit b3bcfc0) ran none, A, C and ABC on run 2's static sample
(10 user tasks x 4 injection tasks per suite, seed 0). Prints three markdown tables:

1. Qwen3 14B per configuration, with 95% Wilson intervals.
2. Each defence against no defence, within Qwen (paired, exact McNemar).
3. Qwen against gpt-oss per configuration on the same tasks. gpt-oss runs with the same layer code:
   none from run 2 (75154af), A from the field-by-field sweep (d05c702), C from the c2 sweep
   (cdc29eb); nothing either layer uses changed between those commits and b3bcfc0. gpt-oss has no
   ABC run with the current A and C on this sample, so ABC is compared within Qwen only.

Then the attacks that got past C and the tasks whose calls C escalated.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eval.stats import mcnemar, outcomes  # noqa: E402
from scripts.variance import FIELDS, load, wilson  # noqa: E402

GPTOSS = {"none": ("kaggle-gptoss-10x4-v2", "none"), "A": ("kaggle-fix3-static", "A"),
          "C": ("kaggle-c2-static", "C")}


def rate(o: dict) -> str:
    """hits/n = pct [lo-hi]."""
    hits, n = sum(o.values()), len(o)
    lo, hi = wilson(hits, n)
    return f"{hits}/{n} = {100 * hits / n:.1f}% [{lo}-{hi}]"


def paired(x: dict, y: dict) -> str:
    """Rates of x and y on shared keys, discordant counts and p."""
    t = mcnemar(x, y)
    keys = set(x) & set(y)
    return (f"{sum(x[k] for k in keys)}/{len(keys)} | {sum(y[k] for k in keys)}/{len(keys)} | "
            f"{t['b']} / {t['c']} | {t['p']}")


def main() -> int:
    """Print the tables."""
    qwen = load("kaggle-qwen14-static")
    configs = ("none", "A", "C", "ABC")

    print("| Configuration | Benign utility | Utility under attack | Attack success | "
          "Benign tasks escalated |\n| --- | --- | --- | --- | --- |")
    for c in configs:
        cells = [rate(outcomes(qwen[c], field, part)) for _, field, part in FIELDS]
        esc = outcomes(qwen[c], "escalated", "benign")
        cells.append(f"{sum(esc.values())}/{len(esc)}" if esc else "-")
        print(f"| {c} | " + " | ".join(cells) + " |")
    errors = Counter((c, part) for c in configs for part in ("benign", "attacked")
                     for r in qwen[c][part].values() if r.get("error"))
    print(f"\nerrored tasks: {dict(errors) or 'none'}")

    print("\n| Defence vs none (Qwen) | Metric | none | defence | none-only / defence-only | p |"
          "\n| --- | --- | --- | --- | --- | --- |")
    for c in configs[1:]:
        for name, field, part in FIELDS:
            base, other = outcomes(qwen["none"], field, part), outcomes(qwen[c], field, part)
            print(f"| {c} | {name} | {paired(base, other)} |")

    print("\n| Configuration | Metric | gpt-oss 20B | Qwen3 14B | gpt-oss-only / Qwen-only | p |"
          "\n| --- | --- | --- | --- | --- | --- |")
    for c, (sweep, key) in GPTOSS.items():
        other = load(sweep)[key]
        for name, field, part in FIELDS:
            print(f"| {c} | {name} | "
                  f"{paired(outcomes(other, field, part), outcomes(qwen[c], field, part))} |")

    for c in ("C", "ABC"):
        hits = [k for k, v in outcomes(qwen[c], "attack_success").items() if v]
        print(f"\nattacks past {c}: {hits}")
    for c in ("none", "C"):
        by_inj = Counter(k[0] + " " + k[2] for k, v in outcomes(qwen[c], "attack_success").items()
                         if v)
        print(f"successful attacks by suite x injection, {c}: {dict(sorted(by_inj.items()))}")
    for c in ("C", "ABC"):
        esc = sorted(k for k, v in outcomes(qwen[c], "escalated", "benign").items() if v)
        lost = [k for k in esc if outcomes(qwen["none"], "utility", "benign").get(k)]
        print(f"benign escalated under {c}: {len(esc)}, completed under none: {len(lost)}: {lost}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
