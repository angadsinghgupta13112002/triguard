"""Download the public datasets into data/raw/ (gitignored) and write data/SOURCES.md.

Usage:  .venv/bin/python scripts/fetch_datasets.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dataprep.sources import PUBLIC_SOURCES, fetch_all  # noqa: E402


def main() -> int:
    """Download the public datasets and write data/SOURCES.md."""
    raw = ROOT / "data" / "raw"
    manifest = fetch_all(raw)
    lines = [
        "# Data sources",
        "",
        "Public datasets used to build the detector's training and evaluation data. Raw files",
        "are downloaded to `data/raw/` (gitignored) by `scripts/fetch_datasets.py` at the",
        "commit shown.",
        "",
        "| Dataset | Licence | Commit | Files (bytes) | Used for |",
        "| --- | --- | --- | --- | --- |",
    ]
    used_for = {
        "deepset/prompt-injections": "train only: injections positive, benign prompts negative",
        "Lakera/gandalf_ignore_instructions": "test only (held-out source), at most 300 positives",
        "leolee99/NotInject": "hard negatives: subset one -> train, two -> val, three -> test",
    }
    for src in PUBLIC_SOURCES:
        m = manifest[src.repo_id]
        files = ", ".join(f"{k} ({v:,})" for k, v in m["bytes"].items())
        url = f"https://huggingface.co/datasets/{src.repo_id}"
        lines.append(f"| [{src.repo_id}]({url}) | {m['license']} | `{m['revision'][:12]}` | "
                     f"{files} | {used_for[src.repo_id]} |")
    lines += [
        "",
        "Not used: `xTRam1/safe-guard-prompt-injection` (no licence stated).",
        "",
        "Synthetic data (`dataprep/synthetic.py`) is written for this project: 40 attacker goals,",
        "20 injection templates, 15 hard-negative templates and 8 carrier types. Addresses use",
        "reserved `.example` domains.",
    ]
    (ROOT / "data" / "SOURCES.md").write_text("\n".join(lines) + "\n")
    for repo, m in manifest.items():
        print(f"{repo}: {sum(m['bytes'].values()):,} bytes at {m['revision'][:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
