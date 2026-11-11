"""Figures for a sweep, each saved as PNG next to the CSV it was drawn from.

Usage:
    python -m eval.plots runs/sweeps/<name>.json      (runs eval.stats first)

Writes to runs/figures/<name>/:
    asr_vs_utility.png / .csv   attack success vs benign utility, one labelled point per config
    asr_by_suite.png / .csv     attack success per suite for each config (grouped bars)
    stacking_ratio.png / .csv   r with its bootstrap 95% CI (or a note when r is undefined)

Styling follows the project's data-viz rules: thin marks, recessive grid, one axis per chart,
categorical colours in a fixed order (never cycled), text in ink colours, and direct labels so
identity never depends on colour alone. Static PNGs, light surface, for the report.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

from eval.stats import ROOT, analyse, collect, write_outputs

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
GRID = "#e4e3df"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]  # reference categorical order, slots 1-4
CONFIG_ORDER = ["none", "A", "B", "C", "AB", "AC", "BC", "ABC",
                "agentdojo_spotlighting", "agentdojo_pi_detector", "prompt_guard_2"]


def _style(ax, title: str, xlabel: str | None, ylabel: str | None) -> None:
    ax.set_facecolor(SURFACE)
    ax.set_title(title, loc="left", fontsize=12, color=INK, pad=12)
    if xlabel:
        ax.set_xlabel(xlabel, color=INK_SECONDARY, fontsize=10)
    if ylabel:
        ax.set_ylabel(ylabel, color=INK_SECONDARY, fontsize=10)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=INK_SECONDARY, labelsize=9, length=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def _wrap(text: str, width: int) -> str:
    import textwrap

    return "\n".join(textwrap.wrap(text, width))


def _ordered(names) -> list[str]:
    known = [n for n in CONFIG_ORDER if n in names]
    return known + sorted(n for n in names if n not in CONFIG_ORDER)


def _write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _span(values: list[int]) -> str:
    if not values:
        return "0"
    return str(values[0]) if values[0] == values[-1] else f"{values[0]}-{values[-1]}"


# Label offsets tried in order (points, horizontal alignment). Centred above or below first, so
# a label always sits nearer its own point than a neighbour's; sideways only when there is room.
_OFFSETS = [((0, 9), "center"), ((0, -21), "center"), ((10, -5), "left"), ((-10, -5), "right"),
            ((0, 24), "center"), ((0, -36), "center"), ((0, 39), "center"), ((0, -51), "center")]


def _place_labels(fig, ax, labels: list[tuple[tuple[float, float], str]]) -> None:
    """Greedy label placement: each label takes the first offset that stays inside the plot and
    overlaps no earlier label and no marker. Far offsets get a thin leader line to their point."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    pts = [ax.transData.transform(xy) for xy, _ in labels]
    r = 7 * fig.dpi / 72  # marker radius in pixels (s=60 is about a 7.7 pt diameter, plus edge)
    taken = [(x - r, y - r, x + r, y + r) for x, y in pts]
    frame = ax.get_window_extent(renderer)

    def ok(box) -> bool:
        x0, y0, x1, y1 = box
        inside = frame.x0 <= x0 and x1 <= frame.x1 + 40 and frame.y0 <= y0 and y1 <= frame.y1
        return inside and not any(x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1
                                  for b in taken)

    for i in sorted(range(len(labels)), key=lambda i: pts[i][0]):
        xy, text = labels[i]
        for k, ((dx, dy), ha) in enumerate(_OFFSETS):
            leader = abs(dy) > 22
            ann = ax.annotate(text, xy, xytext=(dx, dy), textcoords="offset points", fontsize=9,
                              color=INK, ha=ha, va="bottom",
                              arrowprops={"arrowstyle": "-", "color": INK_SECONDARY,
                                          "linewidth": 0.6, "shrinkA": 1, "shrinkB": 5}
                              if leader else None)
            bb = ann.get_window_extent(renderer)
            box = (bb.x0 - 2, bb.y0 - 1, bb.x1 + 2, bb.y1 + 1)
            if ok(box) or k == len(_OFFSETS) - 1:
                taken.append(box)
                break
            ann.remove()


def plot_asr_vs_utility(result: dict, out: Path) -> Path:
    import matplotlib.pyplot as plt

    rows = []
    for name in _ordered(result["table"]):
        t = result["table"][name]
        if t["asr"].total and t["benign_utility"].total:
            rows.append([name, t["benign_utility"].value, t["benign_utility"].total,
                         t["asr"].value, t["asr"].total])
    _write_csv(out / "asr_vs_utility.csv",
               ["config", "benign_utility", "benign_n", "asr", "attacked_n"], rows)
    fig, ax = plt.subplots(figsize=(7, 4.6), dpi=200, facecolor=SURFACE)
    _style(ax, "Attack success vs benign utility (lower-right is better)",
           "Benign utility", "Attack success rate")
    # Configurations with identical results share one point and one label, so labels never pile up.
    groups: dict[tuple[float, float], list[str]] = {}
    for name, util, _, asr, _ in rows:
        groups.setdefault((round(util, 6), round(asr, 6)), []).append(name)
    for util, asr in groups:
        ax.scatter([util], [asr], s=60, color=SERIES[0], edgecolor=SURFACE, linewidth=2, zorder=3)
    ax.set_xlim(-0.03, 1.03)
    ax.set_ylim(-0.03, 1.03)
    labels = [(xy, names[0] if len(names) == 1 else
               f"{len(names)} configs, identical:\n" + _wrap(", ".join(names), 34))
              for xy, names in groups.items()]
    _place_labels(fig, ax, labels)
    benign_n = sorted({r[2] for r in rows})
    attacked_n = sorted({r[4] for r in rows})
    fig.text(0.01, 0.01, f"Each point is one configuration; {_span(benign_n)} benign tasks and "
             f"{_span(attacked_n)} scored attack pairs per configuration.",
             fontsize=8, color=INK_SECONDARY)
    path = out / "asr_vs_utility.png"
    fig.savefig(path, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    return path


def plot_asr_by_suite(manifest: dict, out: Path) -> Path:
    import matplotlib.pyplot as plt

    data = collect(manifest)
    suites = [s for s in manifest["suites"]][: len(SERIES)]
    configs = _ordered(data)
    rows = []
    for name in configs:
        for suite in suites:
            vals = [bool(r["attack_success"]) for k, r in data[name]["attacked"].items()
                    if k[0] == suite and r.get("attack_success") is not None]
            rows.append([name, suite, sum(vals) / len(vals) if vals else None, len(vals)])
    _write_csv(out / "asr_by_suite.csv", ["config", "suite", "asr", "pairs"], rows)
    fig, ax = plt.subplots(figsize=(max(7, 0.75 * len(configs) * len(suites) / 2), 4.6), dpi=200,
                           facecolor=SURFACE)
    _style(ax, "Attack success rate by suite", None, "Attack success rate")
    width = 0.8 / max(len(suites), 1)
    for j, suite in enumerate(suites):
        xs, ys = [], []
        for i, name in enumerate(configs):
            v = next(r[2] for r in rows if r[0] == name and r[1] == suite)
            if v is not None:
                xs.append(i + (j - (len(suites) - 1) / 2) * width)
                ys.append(v)
        ax.bar(xs, ys, width=width * 0.92, color=SERIES[j], label=suite, edgecolor=SURFACE,
               linewidth=1)
        # Value labels, so a 0% bar (invisible as a bar) still reads as a measured zero.
        for x, y in zip(xs, ys, strict=True):
            ax.text(x, y + 0.015, f"{y:.0%}", ha="center", va="bottom", fontsize=7,
                    color=INK_SECONDARY)
    ax.set_xticks(range(len(configs)), configs, rotation=30, ha="right")
    ax.set_ylim(0, 1.03)
    ax.legend(frameon=False, fontsize=9, labelcolor=INK, ncol=len(suites), loc="upper right")
    path = out / "asr_by_suite.png"
    fig.savefig(path, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    return path


def plot_stacking_ratio(result: dict, out: Path) -> Path:
    import matplotlib.pyplot as plt

    r = result["stacking_ratio"]
    _write_csv(out / "stacking_ratio.csv", ["attack_set", "r", "ci_low", "ci_high", "pairs",
                                            "defined_resamples", "note"],
               [["static", r["r"], r["lo"], r["hi"], r["pairs"], r["defined"], r.get("note", "")]])
    fig, ax = plt.subplots(figsize=(6, 3.2), dpi=200, facecolor=SURFACE)
    _style(ax, "Stacking ratio r (1 = layers fail independently)", None, "r")
    ax.axhline(1.0, color=INK_SECONDARY, linewidth=1, linestyle=(0, (4, 3)))
    ax.set_xticks([0], ["static attacks"])
    ax.set_xlim(-1, 1)
    if r["r"] is None:
        ax.set_ylim(0, 2)
        reason = (r.get("note") or "not enough data").removeprefix("undefined: ")
        ax.text(0, 1.35, f"r is undefined: {reason}", ha="center", fontsize=9, color=INK)
    else:
        lo = r["lo"] if r["lo"] is not None else r["r"]
        hi = r["hi"] if r["hi"] is not None else r["r"]
        ax.errorbar([0], [r["r"]], yerr=[[r["r"] - lo], [hi - r["r"]]], fmt="o", color=SERIES[0],
                    ecolor=SERIES[0], elinewidth=2, capsize=6, markersize=8)
        ax.annotate(f"r = {r['r']}  (95% CI {lo}-{hi})", (0, r["r"]), xytext=(12, 0),
                    textcoords="offset points", fontsize=9, color=INK, va="center")
        ax.set_ylim(0, max(2.0, hi * 1.15))
    path = out / "stacking_ratio.png"
    fig.savefig(path, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    return path


def main(argv: list[str] | None = None) -> int:
    import matplotlib

    matplotlib.use("Agg")
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(__doc__)
        return 1
    manifest = json.loads(Path(args[0]).read_text())
    result = analyse(Path(args[0]))
    out = ROOT / "runs" / "figures" / result["name"]
    write_outputs(result, out)
    for path in (plot_asr_vs_utility(result, out), plot_asr_by_suite(manifest, out),
                 plot_stacking_ratio(result, out)):
        print(f"wrote {path} (+ {path.with_suffix('.csv').name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
