"""Independently re-check the written splits against AgentDojo's attack strings.

Usage:  .venv/bin/python scripts/check_contamination.py      (exit code 1 if anything overlaps)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dataprep.contamination import ContaminationIndex, agentdojo_references  # noqa: E402


def main() -> int:
    """Check every split against AgentDojo's strings; print CLEAN or the hits."""
    index = ContaminationIndex(agentdojo_references()[0])
    hits = 0
    for split in ("train", "val", "test"):
        path = ROOT / "data" / "splits" / f"{split}.jsonl"
        rows = [json.loads(line) for line in path.open()]
        split_hits = [(r["id"], index.match(r["text"])) for r in rows]
        split_hits = [(i, m) for i, m in split_hits if m]
        hits += len(split_hits)
        print(f"{split}: {len(rows)} samples, {len(split_hits)} overlaps")
        for sample_id, (gram, origin) in split_hits[:5]:
            print(f"   {sample_id}: \"{gram}\" ~ {origin}")
    print("CLEAN" if hits == 0 else f"CONTAMINATED: {hits} samples")
    return 0 if hits == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
