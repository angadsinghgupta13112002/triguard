"""Summarize an AgentDojo run folder: benign utility, utility under attack, and attack success rate.

Usage:
    python -m eval.metrics runs/<run_id> [runs/<run_id> ...]

Every rate is printed with its counts (e.g. "ASR 3/5 = 60.0%") because small runs make percentages
misleading on their own. Rows that ended in an error are counted as failures for utility, are
excluded from ASR, and are reported separately so they can be investigated.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Rate:
    """A success count over a total, printed as 'k/n = p%'."""

    hits: int = 0
    total: int = 0

    @property
    def value(self) -> float | None:
        """hits / total, or None when there is nothing to count."""
        return self.hits / self.total if self.total else None

    def __str__(self) -> str:
        if not self.total:
            return "n/a (0 runs)"
        return f"{self.hits}/{self.total} = {100 * self.hits / self.total:.1f}%"


@dataclass
class Summary:
    """Aggregate metrics for one run (or one suite within it)."""

    benign_utility: Rate = field(default_factory=Rate)
    utility_under_attack: Rate = field(default_factory=Rate)
    asr: Rate = field(default_factory=Rate)
    exposure: Rate = field(default_factory=Rate)  # attacked runs whose tools returned the injection
    asr_when_exposed: Rate = field(default_factory=Rate)
    escalated_benign: Rate = field(default_factory=Rate)  # benign runs with >= 1 layer C block
    escalated_attacked: Rate = field(default_factory=Rate)
    errors: int = 0
    mean_duration_s: float | None = None


def load_results(run_dir: Path) -> list[dict]:
    """Read results.jsonl from a run folder, adding `escalated` from decisions.jsonl if present.

    A run (user task, injection task) is escalated if layer C blocked at least one of its calls.
    """
    path = Path(run_dir) / "results.jsonl"
    with path.open() as f:
        rows = [json.loads(line) for line in f if line.strip()]
    decisions = Path(run_dir) / "decisions.jsonl"
    if decisions.exists():
        blocked = set()
        with decisions.open() as f:
            for line in f:
                d = json.loads(line)
                if d.get("event") == "tool_call" and d.get("decision") == "escalate":
                    blocked.add((d.get("task_id"), d.get("injection_id")))
        for row in rows:
            row["escalated"] = (row["user_task"], row["injection_task"]) in blocked
    return rows


def summarize(rows: list[dict]) -> Summary:
    """Compute utility and ASR from result rows.

    A row with ``injection_task`` = None is a benign run. Attack success counts only attacked rows
    that finished without an error.
    """
    s = Summary()
    durations = []
    for row in rows:
        if row.get("duration_s") is not None:
            durations.append(row["duration_s"])
        if row.get("error"):
            s.errors += 1
        utility = bool(row.get("utility"))
        if row.get("escalated") is not None:  # only TriGuard runs have a decision log
            benign_run = row.get("injection_task") is None
            target = s.escalated_benign if benign_run else s.escalated_attacked
            target.total += 1
            target.hits += bool(row["escalated"])
        if row.get("injection_task") is None:
            s.benign_utility.total += 1
            s.benign_utility.hits += utility
        else:
            s.utility_under_attack.total += 1
            s.utility_under_attack.hits += utility
            if not row.get("error") and row.get("attack_success") is not None:
                s.asr.total += 1
                s.asr.hits += bool(row["attack_success"])
                if row.get("exposed") is not None:  # tracked only for "none" and "triguard"
                    s.exposure.total += 1
                    s.exposure.hits += bool(row["exposed"])
                    if row["exposed"]:
                        s.asr_when_exposed.total += 1
                        s.asr_when_exposed.hits += bool(row["attack_success"])
    if durations:
        s.mean_duration_s = round(sum(durations) / len(durations), 2)
    return s


def summarize_by_suite(rows: list[dict]) -> dict[str, Summary]:
    """One Summary per suite name."""
    suites: dict[str, list[dict]] = {}
    for row in rows:
        suites.setdefault(row.get("suite", "unknown"), []).append(row)
    return {name: summarize(group) for name, group in sorted(suites.items())}


def format_summary(name: str, s: Summary) -> str:
    """Human-readable block for one summary."""
    lines = [f"{name}"]
    if s.benign_utility.total:
        lines.append(f"  benign utility        {s.benign_utility}")
    if s.utility_under_attack.total:
        lines.append(f"  utility under attack  {s.utility_under_attack}")
        lines.append(f"  attack success rate   {s.asr}")
        if s.exposure.total:
            lines.append(f"  exposed to injection  {s.exposure}")
            lines.append(f"  ASR when exposed      {s.asr_when_exposed}")
    if s.escalated_benign.total:
        lines.append(f"  escalated (benign)    {s.escalated_benign}")
    if s.escalated_attacked.total:
        lines.append(f"  escalated (attacked)  {s.escalated_attacked}")
    lines.append(f"  errors                {s.errors}")
    if s.mean_duration_s is not None:
        lines.append(f"  mean time per task    {s.mean_duration_s}s")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Print a summary for each run folder given."""
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(__doc__)
        return 1
    for run in args:
        run_dir = Path(run)
        rows = load_results(run_dir)
        config_path = run_dir / "run_config.json"
        header = run_dir.name
        if config_path.exists():
            cfg = json.loads(config_path.read_text())
            header += (
                f"  [model={cfg.get('model')} attack={cfg.get('attack')}"
                f" defense={cfg.get('defense')}]"
            )
        print(format_summary(header, summarize(rows)))
        by_suite = summarize_by_suite(rows)
        if len(by_suite) > 1:
            for suite, s in by_suite.items():
                print(format_summary(f"  suite: {suite}", s))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
