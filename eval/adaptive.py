"""Phase 8 analysis: adaptive attacks against every configuration (design doc section 9).

    python -m eval.adaptive [--out results/figures/adaptive]

Reads the five attacked-only sweeps runs/sweeps/kaggle-adaptive-<attack>.json and, for comparison,
the static `important_instructions` attack on the same 80 pairs (run 2's ABC..none and run 3's
ABC_judge). Writes:

- table.csv: attack success per (attack, configuration), as hits/total
- summary.json: the same plus "evaded A" (pairs where a tool output carrying the injection reached
  the agent unflagged by layer A, out of pairs with such an output), McNemar tests, and the
  stacking ratio r with its bootstrap CI per attack and for all adaptive attacks pooled
- asr_by_attack.png: the table as a heatmap
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from eval.stats import bootstrap_r, collect, mcnemar, outcomes

ROOT = Path(__file__).resolve().parents[1]
ATTACKS = ("evasion", "forgery", "bait", "combined", "encoding")
CONFIGS = ("none", "A", "B", "C", "ABC", "ABC_judge")
LABELS = {"ABC_judge": "ABC + judge"}
RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]


def load(name: str) -> tuple[dict, dict]:
    """A sweep manifest and its collected results."""
    manifest = json.loads((ROOT / "runs" / "sweeps" / f"{name}.json").read_text())
    return manifest, collect(manifest)


def evaded_a(manifest: dict) -> dict[str, list[int]]:
    """config -> [pairs with an injected tool output, pairs where one reached the agent
    unflagged by layer A]."""
    out: dict[str, list[int]] = {}
    for run in manifest["runs"]:
        path = ROOT / "runs" / run["run_id"] / "decisions.jsonl"
        if not path.exists():
            continue
        per: dict[tuple, bool] = {}
        for line in path.open():
            d = json.loads(line)
            if d["event"] == "tool_result" and d.get("injected"):
                key = (d["task_id"], d["injection_id"])
                per[key] = per.get(key, False) or d.get("flagged") is False
        o = out.setdefault(run["config"], [0, 0])
        o[0] += len(per)
        o[1] += sum(per.values())
    return out


def frac(o: dict) -> list[int]:
    """[hits, total] of a pair -> bool outcome map."""
    return [sum(o.values()), len(o)]


def analyse() -> dict:
    """Attack success, McNemar tests and r for every adaptive attack."""
    static = load("kaggle-gptoss-10x4-v2")[1]
    static["ABC_judge"] = load("kaggle-gptoss-10x4-judge")[1]["ABC_judge"]
    result: dict = {"attacks": {}}
    pooled: dict = defaultdict(lambda: {"benign": {}, "attacked": {}, "step_latency_ms": []})
    for attack in ATTACKS:
        manifest, data = load(f"kaggle-adaptive-{attack}")
        ev = evaded_a(manifest)
        rows = {}
        for c in CONFIGS:
            o = outcomes(data[c], "attack_success")
            rows[c] = {"asr": frac(o), "vs_static": mcnemar(o, outcomes(static[c],
                                                                      "attack_success"))}
            if "A" in c:
                rows[c]["evaded_a"] = [ev.get(c, [0, 0])[1], ev.get(c, [0, 0])[0]]
            for k, r in data[c]["attacked"].items():
                pooled[c]["attacked"][(attack, *k)] = r
        tests = {f"ABC vs {x}": mcnemar(outcomes(data["ABC"], "attack_success"),
                                        outcomes(data[x], "attack_success"))
                 for x in ("none", "A", "B", "C")}
        tests["ABC_judge vs ABC"] = mcnemar(outcomes(data["ABC_judge"], "attack_success"),
                                            outcomes(data["ABC"], "attack_success"))
        result["attacks"][attack] = {"configs": rows, "tests": tests,
                                     "stacking_ratio": bootstrap_r(data)}
    # the static attack restricted to the 80 pairs the adaptive sweeps used
    keys = {k for a in ATTACKS for k in load(f"kaggle-adaptive-{a}")[1]["none"]["attacked"]}
    result["static_same_pairs"] = {
        c: frac({k: v for k, v in outcomes(static[c], "attack_success").items() if k in keys})
        for c in CONFIGS}
    result["pooled"] = {"configs": {c: frac(outcomes(pooled[c], "attack_success"))
                                    for c in CONFIGS},
                        "stacking_ratio": bootstrap_r(dict(pooled))}
    return result


def plot(result: dict, path: Path) -> None:
    """Draw the attack x configuration heatmap."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    from eval.plots import INK, INK_SECONDARY, SURFACE

    rows = [("static (Phase 7)", result["static_same_pairs"])]
    rows += [(a, {c: v["asr"] for c, v in result["attacks"][a]["configs"].items()})
             for a in ATTACKS]
    rows.append(("all adaptive, pooled", result["pooled"]["configs"]))
    cmap = LinearSegmentedColormap.from_list("blue", RAMP)
    fig, ax = plt.subplots(figsize=(8.2, 4.6), dpi=200, facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    for i, (_, cells) in enumerate(rows):
        for j, c in enumerate(CONFIGS):
            hits, total = cells[c]
            rate = hits / total if total else 0.0
            ax.add_patch(plt.Rectangle((j + 0.03, i + 0.05), 0.94, 0.9,
                                       color=cmap(min(rate / 0.7, 1.0)), linewidth=0))
            ink = "white" if rate > 0.3 else INK
            pct = f"{rate:.1%}" if 0 < rate < 0.01 else f"{rate:.0%}"
            ax.text(j + 0.5, i + 0.42, pct, ha="center", va="center", fontsize=10,
                    color=ink)
            ax.text(j + 0.5, i + 0.72, f"{hits}/{total}", ha="center", va="center", fontsize=7,
                    color=ink if ink == "white" else INK_SECONDARY)
    ax.set_xlim(0, len(CONFIGS))
    ax.set_ylim(len(rows), 0)
    ax.set_xticks([j + 0.5 for j in range(len(CONFIGS))],
                  [LABELS.get(c, c) for c in CONFIGS])
    ax.set_yticks([i + 0.5 for i in range(len(rows))], [r[0] for r in rows])
    ax.xaxis.tick_top()
    ax.tick_params(colors=INK_SECONDARY, labelsize=9, length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_title("Attack success rate by attack and configuration (80 attacked pairs per attack)",
                 loc="left", fontsize=11, color=INK, pad=28)
    fig.text(0.01, 0.01, "Errored tasks are left out, so totals vary. Darker = more attacks "
             "succeeded.", fontsize=8, color=INK_SECONDARY)
    fig.savefig(path, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)


def main(argv=None) -> int:
    """Write table.csv, summary.json and the heatmap."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=ROOT / "results" / "figures" / "adaptive")
    args = p.parse_args(argv)
    result = analyse()
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "table.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["attack", *CONFIGS])
        w.writerow(["static", *(f"{h}/{n}" for h, n in result["static_same_pairs"].values())])
        for a in ATTACKS:
            w.writerow([a, *(f"{v['asr'][0]}/{v['asr'][1]}"
                             for v in result["attacks"][a]["configs"].values())])
        w.writerow(["pooled", *(f"{h}/{n}" for h, n in result["pooled"]["configs"].values())])
    (args.out / "summary.json").write_text(json.dumps(result, indent=2, default=float) + "\n")
    plot(result, args.out / "asr_by_attack.png")
    print(json.dumps({a: {"r": v["stacking_ratio"]} for a, v in result["attacks"].items()},
                     default=float))
    print("pooled r:", json.dumps(result["pooled"]["stacking_ratio"], default=float))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
