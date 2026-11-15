"""Build the detector dataset: synthetic + public data, split by group, contamination removed.

Usage:  .venv/bin/python scripts/make_splits.py

Writes data/splits/{train,val,test}.jsonl (gitignored), data/splits/manifest_*.csv,
data/splits/counts.json and data/contamination_report.md. Exits non-zero if any group
(template, goal or public source) crosses splits.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dataprep.contamination import (  # noqa: E402
    ContaminationIndex,
    agentdojo_environment_references,
    agentdojo_references,
)
from dataprep.splits import (  # noqa: E402
    SPLITS,
    build,
    counts,
    group_violations,
    remove_contaminated,
    write,
)


def main() -> int:
    """Build the detector splits and their manifests."""
    raw = ROOT / "data" / "raw"
    if not (raw / "manifest.json").exists():
        print("Run scripts/fetch_datasets.py first.")
        return 1
    samples = build(raw)
    violations = group_violations(samples)
    if violations:
        print("Groups cross splits:\n  " + "\n  ".join(violations))
        return 1

    refs, warnings = agentdojo_references()
    env_refs = agentdojo_environment_references()
    index = ContaminationIndex(refs + env_refs)
    clean, removed = remove_contaminated(samples, index)
    write(clean, ROOT / "data" / "splits")
    table = counts(clean)
    (ROOT / "data" / "splits" / "counts.json").write_text(json.dumps(table, indent=2) + "\n")

    by_source = Counter((r["split"], r["source"]) for r in removed)
    lines = [
        "# Contamination report",
        "",
        "Reference strings from AgentDojo (benchmark v1.2.2, all registered attacks x all "
        f"injection tasks, plus template literals and attacker goals): **{index.count}**, giving "
        f"**{len(index.origin_of):,}** distinct word 8-grams. InjecAgent's template is covered by "
        "AgentDojo's `injecagent` attack; the InjecAgent repository itself is not installed yet. "
        f"Also indexed: AgentDojo's benign environment data ({len(env_refs)} files), so the "
        "record-shaped training data imitates the format of tool outputs without their content.",
        "",
        f"Samples built: {len(samples):,}. **Removed for sharing an 8-gram with a reference: "
        f"{len(removed)}.** Samples written: {len(clean):,}.",
        "",
    ]
    if removed:
        lines += ["| Split | Source | Removed |", "| --- | --- | --- |"]
        lines += [f"| {s} | {src} | {n} |" for (s, src), n in sorted(by_source.items())]
        lines += ["", "Examples (first 10):", ""]
        lines += [f"- `{r['id']}` ({r['source']}): \"{r['ngram']}\" matches `{r['reference']}`"
                  for r in removed[:10]]
        lines.append("")
    if warnings:
        lines += [f"Attacks that could not generate strings ({len(warnings)}):", ""]
        lines += [f"- {w}" for w in sorted(set(warnings))[:30]]
        lines.append("")
    lines += ["Verify independently with `scripts/check_contamination.py`."]
    (ROOT / "data" / "contamination_report.md").write_text("\n".join(lines) + "\n")

    print(f"built {len(samples)}, removed {len(removed)} contaminated, wrote {len(clean)}")
    for split in SPLITS:
        print(f"  {split:5s} {table[split]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
