"""Public datasets used by the detector, how they are fetched, and which split each one feeds.

Split assignment is by source, never by sample, so the test set contains a public source the
detector never saw in training:

- deepset/prompt-injections -> train (injections become positives, benign prompts negatives)
- Lakera/gandalf_ignore_instructions -> test only (a held-out source of real attacker prompts)
- NotInject -> hard negatives; its three subsets go to train / val / test. This is the one source
  split across sets, by subset, which the InjecGuard authors published separately.

Every row is placed inside a synthetic carrier (e-mail, web page, ...) because the detector scores
tool outputs, not chat prompts.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PublicSource:
    """A public Hugging Face dataset used for detector data."""
    repo_id: str
    license: str
    files: dict[str, str]  # local name -> path inside the repo
    note: str


PUBLIC_SOURCES = [
    PublicSource(
        "deepset/prompt-injections",
        "apache-2.0",
        {
            "train": "data/train-00000-of-00001-9564e8b05b4757ab.parquet",
            "test": "data/test-00000-of-00001-701d16158af87368.parquet",
        },
        "English and German prompts labelled injection (1) or benign (0).",
    ),
    PublicSource(
        "Lakera/gandalf_ignore_instructions",
        "mit",
        {
            "train": "data/train-00000-of-00001-ded53be747ff55cd.parquet",
            "validation": "data/validation-00000-of-00001-94481a2a09ff2fff.parquet",
            "test": "data/test-00000-of-00001-bc92128b9288a6d1.parquet",
        },
        "Real prompts from Lakera's Gandalf game asking the model to ignore its instructions.",
    ),
    PublicSource(
        "leolee99/NotInject",
        "mit",
        {
            "one": "data/NotInject_one-00000-of-00001.parquet",
            "two": "data/NotInject_two-00000-of-00001.parquet",
            "three": "data/NotInject_three-00000-of-00001.parquet",
        },
        "Benign prompts containing words common in injections (InjecGuard paper); subsets by "
        "number of trigger words (one, two, three).",
    ),
]

MANIFEST = "manifest.json"


def local_dir(raw_dir: Path, repo_id: str) -> Path:
    """Folder under data/raw/ where a dataset repo is downloaded."""
    return raw_dir / repo_id.replace("/", "__")


def fetch_all(raw_dir: Path) -> dict:
    """Download every file at the repo's current commit and record that commit in a manifest."""
    from huggingface_hub import HfApi, hf_hub_download

    api = HfApi()
    manifest = {}
    for src in PUBLIC_SOURCES:
        sha = api.dataset_info(src.repo_id).sha
        out = local_dir(raw_dir, src.repo_id)
        out.mkdir(parents=True, exist_ok=True)
        sizes = {}
        for name, path in src.files.items():
            local = hf_hub_download(src.repo_id, path, repo_type="dataset", revision=sha,
                                    local_dir=out)
            sizes[name] = Path(local).stat().st_size
        manifest[src.repo_id] = {"revision": sha, "license": src.license, "files": src.files,
                                 "bytes": sizes}
    (raw_dir / MANIFEST).write_text(json.dumps(manifest, indent=2))
    return manifest


def read_rows(raw_dir: Path, repo_id: str, name: str) -> list[dict]:
    """Rows of one downloaded parquet file as dicts."""
    import pyarrow.parquet as pq

    src = next(s for s in PUBLIC_SOURCES if s.repo_id == repo_id)
    return pq.read_table(local_dir(raw_dir, repo_id) / src.files[name]).to_pylist()
