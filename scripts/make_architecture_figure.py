"""Draw the report's architecture figure (report/figures/fig0_architecture.png and .svg).

    .venv/bin/python scripts/make_architecture_figure.py

Inbound path (every tool output): tool -> layer A -> layer B -> agent. Outbound path (every
sensitive tool call): agent -> layer C (optionally the delegation judge) -> tool, or escalation to
the user. The dashed line is layer C's view of the raw tool outputs (the session history), which it
uses to trace each argument's source. Colours follow eval/plots.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

from eval.plots import INK, INK_SECONDARY, SERIES, SURFACE  # noqa: E402

LAYER_FILL = "#e6f0fb"
PLAIN_FILL = "#ffffff"


def box(ax, x, y, w, h, title, body, layer=False, dashed=False):
    """A rounded box with a bold title and a smaller body line."""
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                                facecolor=LAYER_FILL if layer else PLAIN_FILL,
                                edgecolor=SERIES[0] if layer else INK_SECONDARY,
                                linewidth=1.6 if layer else 1.0,
                                linestyle=(0, (4, 3)) if dashed else "solid"))
    ax.text(x + w / 2, y + h * 0.64, title, ha="center", va="center", fontsize=10,
            fontweight="bold", color=INK)
    ax.text(x + w / 2, y + h * 0.30, body, ha="center", va="center", fontsize=8.2,
            color=INK_SECONDARY, linespacing=1.25)


def arrow(ax, start, end, dashed=False, color=INK_SECONDARY, rad=0.0):
    """An arrow from start to end."""
    ax.add_patch(FancyArrowPatch(start, end, arrowstyle="-|>", mutation_scale=12,
                                 color=color, linewidth=1.3,
                                 linestyle=(0, (4, 3)) if dashed else "solid",
                                 connectionstyle=f"arc3,rad={rad}"))


def main() -> int:
    """Draw and save the figure."""
    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=200, facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    ax.set_xlim(0, 16)
    ax.set_ylim(0, 7.4)
    ax.axis("off")

    w, h = 3.45, 1.35
    xs = [0.2, 4.15, 8.1, 12.05]
    y_in, y_out = 5.0, 1.7

    ax.text(0.3, 6.85, "Inbound: every tool output, before the agent reads it (on_tool_result)",
            fontsize=9.5, color=INK_SECONDARY)
    box(ax, xs[0], y_in, w, h, "Tool output", "e-mail, file, web page,\nmessage (untrusted)")
    box(ax, xs[1], y_in, w, h, "A · Detector", "fine-tuned DeBERTa-v3-small;\nflags injected spans",
        layer=True)
    box(ax, xs[2], y_in, w, h, "B · Spotlighting", "withholds flagged spans;\ndata tags + marker",
        layer=True)
    box(ax, xs[3], y_in, w, h, "Agent (LLM)", "reads the guarded text,\nproposes tool calls")
    for i in range(3):
        arrow(ax, (xs[i] + w, y_in + h / 2), (xs[i + 1], y_in + h / 2))

    ax.text(0.3, 0.95, "Outbound: every call to a registered sensitive tool, before it runs "
            "(on_tool_call)", fontsize=9.5, color=INK_SECONDARY)
    box(ax, xs[3], y_out, w, h, "Proposed call", "send_money(recipient,\namount, ...)")
    box(ax, xs[2], y_out, w, h, "C · Provenance check", "is each argument from the\nprompt or "
        "allowlist?", layer=True)
    box(ax, xs[1], y_out, w, h, "Delegation judge", "optional LLM: did the user\npoint at that "
        "source?", dashed=True)
    box(ax, xs[0], y_out, w, h, "Run or escalate", "trusted: tool runs;\nuntrusted: ask the user")
    arrow(ax, (xs[3] + w / 2, y_in), (xs[3] + w / 2, y_out + h))
    for i in (3, 2, 1):
        arrow(ax, (xs[i], y_out + h / 2), (xs[i - 1] + w, y_out + h / 2))

    # layer C reads the raw tool outputs (session history) to trace each argument's source
    arrow(ax, (xs[0] + w * 0.8, y_in), (xs[2] + w * 0.3, y_out + h), dashed=True,
          color=SERIES[0], rad=0.1)
    ax.text(0.4, 3.35, "C reads the raw tool outputs (session\nhistory): where did each "
            "argument come from?", fontsize=8, color=SERIES[0], ha="left")

    ax.text(15.5, 0.45, "Every decision is logged; any layer error or timeout fails closed.",
            fontsize=8, color=INK_SECONDARY, ha="right")

    out = ROOT / "report" / "figures"
    out.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "svg"):
        fig.savefig(out / f"fig0_architecture.{ext}", bbox_inches="tight", facecolor=SURFACE)
    print(out / "fig0_architecture.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
