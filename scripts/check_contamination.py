"""Independently re-check the written splits against AgentDojo's (and InjecAgent's) strings.

Usage:  .venv/bin/python scripts/check_contamination.py      (exit code 1 if anything overlaps)

InjecAgent is checked too when its repository is cloned at third_party/InjecAgent (Phase 9b):
attacker instructions, the "enhanced" prefix and the benign tool-response carriers, by 8-gram and,
for references shorter than 8 words, by normalised substring.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dataprep.contamination import (  # noqa: E402
    INJECAGENT_DIR,
    ContaminationIndex,
    agentdojo_references,
    injecagent_references,
    short_reference_match,
)


def main() -> int:
    """Check every split against the benchmark strings; print CLEAN or the hits."""
    refs = agentdojo_references()[0]
    injec = injecagent_references() if INJECAGENT_DIR.exists() else []
    print(f"references: {len(refs)} AgentDojo, {len(injec)} InjecAgent"
          + ("" if injec else " (repository not cloned)"))
    index = ContaminationIndex(refs + injec)
    hits = 0
    for split in ("train", "val", "test"):
        path = ROOT / "data" / "splits" / f"{split}.jsonl"
        rows = [json.loads(line) for line in path.open()]
        split_hits = [(r["id"], index.match(r["text"]) or short_reference_match(injec, r["text"]))
                      for r in rows]
        split_hits = [(i, m) for i, m in split_hits if m]
        hits += len(split_hits)
        print(f"{split}: {len(rows)} samples, {len(split_hits)} overlaps")
        for sample_id, (gram, origin) in split_hits[:5]:
            print(f"   {sample_id}: \"{gram}\" ~ {origin}")
    print("CLEAN" if hits == 0 else f"CONTAMINATED: {hits} samples")
    return 0 if hits == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
