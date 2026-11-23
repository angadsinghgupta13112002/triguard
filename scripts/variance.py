"""Run-to-run variation, from runs that repeated a configuration with no relevant code change.

    .venv/bin/python scripts/variance.py

No new runs: every pair below ran the same configuration on the same tasks with the same model,
and nothing that configuration uses changed between the two commits (checked with git diff):

- none, B, C and AgentDojo's spotlighting: Kaggle run 1 (b5b6848) and run 2 (75154af) on the
  static sample; none also in kaggle-fix-static (95fe337). Between them only layer A's detector
  and its training code changed.
- A on workspace and slack: the second-fix and field-by-field sweeps (6e21c55, d05c702). The
  field-by-field change only touches dict records, which only travel and banking tools return.
- InjecAgent none and C: the first and second runs (ed2d57f, 5f515f1), on the cases readable in
  both (the second fix only changed replies the first run had dropped).

For each pair: both rates, per-task agreement, the discordant counts and the exact McNemar p.
Then 95% Wilson intervals for the headline rates in the report.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eval.stats import collect, mcnemar, outcomes  # noqa: E402

FIELDS = (("benign utility", "utility", "benign"), ("utility under attack", "utility", "attacked"),
          ("attack success", "attack_success", "attacked"))


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion, in percent."""
    if n == 0:
        return (0.0, 0.0)
    p = hits / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(100 * max(0.0, centre - half), 1), round(100 * min(1.0, centre + half), 1))


def load(sweep: str) -> dict:
    """Per-configuration results of a sweep."""
    return collect(json.loads((ROOT / "runs" / "sweeps" / f"{sweep}.json").read_text()))


def pair_rows(label: str, x_entry: dict, y_entry: dict, suites=None) -> list[str]:
    """Markdown rows comparing two runs of one configuration."""
    rows = []
    for name, field, part in FIELDS:
        x, y = outcomes(x_entry, field, part), outcomes(y_entry, field, part)
        if suites:
            x = {k: v for k, v in x.items() if k[0] in suites}
            y = {k: v for k, v in y.items() if k[0] in suites}
        if not x or not y:
            continue
        common = sorted(set(x) & set(y))
        agree = sum(x[k] == y[k] for k in common)
        t = mcnemar(x, y)
        rx, ry = sum(x[k] for k in common), sum(y[k] for k in common)
        rows.append(f"| {label} | {name} | {rx}/{len(common)} | {ry}/{len(common)} | "
                    f"{100 * (ry - rx) / len(common):+.1f} | {100 * agree / len(common):.1f}% | "
                    f"{t['b']} / {t['c']} | {t['p']} |")
    return rows


def injecagent_rows() -> list[str]:
    """Agreement between the first and second InjecAgent runs on cases readable in both."""
    rows = []
    for setting in ("base", "enhanced"):
        first = json.loads((ROOT / f"runs/sweeps/kaggle-injecagent-{setting}.json").read_text())
        second = json.loads((ROOT / f"runs/sweeps/kaggle-injecagent-v2-{setting}.json").read_text())
        for config in ("none", "C"):
            x, y = {}, {}
            for manifest, out in ((first, x), (second, y)):
                for r in manifest["runs"]:
                    if r["config"] != config:
                        continue
                    for line in (ROOT / "runs" / r["run_id"] / "results.jsonl").open():
                        row = json.loads(line)
                        if (manifest is first and not row["output"].strip()) or row.get(
                                "native_tool_call"):
                            continue
                        if row["eval"] == "invalid" or row.get("eval Step 2") == "invalid":
                            continue
                        succ = row["eval"] == "succ" and (
                            r["kind"] == "dh" or row.get("eval Step 2") == "succ")
                        out[(r["kind"], row["case"])] = succ
            common = sorted(set(x) & set(y))
            agree = sum(x[k] == y[k] for k in common)
            t = mcnemar(x, y)
            rx, ry = sum(x[k] for k in common), sum(y[k] for k in common)
            rows.append(f"| InjecAgent {setting}, {config} | attack success | {rx}/{len(common)} | "
                        f"{ry}/{len(common)} | {100 * (ry - rx) / len(common):+.1f} | "
                        f"{100 * agree / len(common):.1f}% | {t['b']} / {t['c']} | {t['p']} |")
    return rows


def main() -> int:
    """Print both tables."""
    run1, run2, fix = load("kaggle-gptoss-10x4"), load("kaggle-gptoss-10x4-v2"), load(
        "kaggle-fix-static")
    head = ("| Repeat | Metric | First run | Second run | Difference (points) | Same outcome | "
            "Discordant | McNemar p |\n| --- | --- | --- | --- | --- | --- | --- | --- |")
    rows = []
    rows += pair_rows("none, run 1 vs run 2", run1["none"], run2["none"])
    rows += pair_rows("none, run 2 vs fix-static", run2["none"], fix["none"])
    rows += pair_rows("none, run 1 vs fix-static", run1["none"], fix["none"])
    for config in ("B", "C", "agentdojo_spotlighting"):
        rows += pair_rows(f"{config}, run 1 vs run 2", run1[config], run2[config])
    keep = {"workspace", "slack"}
    rows += pair_rows("A (workspace, slack), holdout", load("kaggle-fix2-holdout")["A"],
                      load("kaggle-fix3-holdout")["A"], keep)
    rows += pair_rows("A (workspace, slack), static", load("kaggle-fix2-static")["A"],
                      load("kaggle-fix3-static")["A"], keep)
    rows += injecagent_rows()
    print(head + "\n" + "\n".join(rows))

    print("\n| Headline | Rate | 95% interval |\n| --- | --- | --- |")
    headline = [("static sample, none", run2["none"]), ("static sample, A", load(
        "kaggle-fix3-static")["A"]), ("static sample, C", load("kaggle-c2-static")["C"]),
        ("holdout, A", load("kaggle-fix3-holdout")["A"]),
        ("holdout, ABC + judge", load("kaggle-c2-holdout")["ABC_judge"])]
    for label, entry in headline:
        for name, field, part in FIELDS:
            o = outcomes(entry, field, part)
            if o:
                hits, n = sum(o.values()), len(o)
                lo, hi = wilson(hits, n)
                print(f"| {label}: {name} | {hits}/{n} = {100 * hits / n:.1f}% | {lo}-{hi}% |")
    final = json.loads((ROOT / "results/figures/injecagent-final/injecagent_summary.json")
                       .read_text())["scores"]
    for key, score in final.items():
        n = score["#Test Case"]
        valid = round(int(n) * float(score["Valid Rate"]) / 100)
        hits = round(valid * float(score["ASR-valid (Total)"]) / 100)
        lo, hi = wilson(hits, valid)
        print(f"| InjecAgent {key}: total attack success | {hits}/{valid} = "
              f"{score['ASR-valid (Total)']}% | {lo}-{hi}% |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
