"""Build the detector's train / val / test splits by group, then check them.

Groups never cross splits: a template id, goal id or public source appears in exactly one split
(NotInject is split by its published subsets, as documented in `dataprep.sources`). Samples that
share an 8-gram with any AgentDojo attack string are removed before writing.
"""

from __future__ import annotations

import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

from dataprep.structured import generate_structured
from dataprep.synthetic import CARRIERS, Sample, embed, generate_synthetic

SPLITS = ("train", "val", "test")
SEED = 13

# How much synthetic data each split gets (positives per template x goal pair, etc.).
SYNTHETIC_SIZES = {
    "train": {"positives_per_pair": 3, "hard_negatives_per_template": 60, "benign_carriers": 600},
    "val": {"positives_per_pair": 12, "hard_negatives_per_template": 90, "benign_carriers": 150},
    "test": {"positives_per_pair": 12, "hard_negatives_per_template": 60, "benign_carriers": 150},
}
# Record-shaped tool outputs (dataprep.structured), added after the first full evaluation.
STRUCTURED_SIZES = {
    "train": {"positives_per_pair": 1, "hard_negatives_per_template": 20, "benign_per_schema": 110},
    "val": {"positives_per_pair": 4, "hard_negatives_per_template": 40, "benign_per_schema": 100},
    "test": {"positives_per_pair": 4, "hard_negatives_per_template": 30, "benign_per_schema": 100},
}
NOTINJECT_SUBSET = {"train": "one", "val": "two", "test": "three"}
GANDALF_TEST_CAP = 300  # keep the held-out source from dominating the test set


def _text_of(row: dict) -> str | None:
    for key in ("text", "prompt", "Prompt", "sentence"):
        if isinstance(row.get(key), str) and row[key].strip():
            return row[key].strip()
    return None


def _public_samples(raw_dir: Path, rng: random.Random) -> list[Sample]:
    from dataprep.sources import read_rows

    carriers = sorted(CARRIERS)
    out: list[Sample] = []

    def add(split, text, label, source, kind):
        carrier = rng.choice(carriers)
        full, a, b = embed(text, carrier, rng)
        out.append(Sample(id=f"pub-{split}-{len(out):05d}", text=full, label=label, split=split,
                          source=source, template_id=f"pub:{source}:{kind}", goal_id=None,
                          carrier=carrier, payload_start=a, payload_end=b))

    # deepset -> train only (both of its files)
    for name in ("train", "test"):
        for row in read_rows(raw_dir, "deepset/prompt-injections", name):
            text = _text_of(row)
            label = str(row.get("label")).strip()  # stored as the strings "0" / "1"
            if text is not None and label in ("0", "1"):
                kind = "injection" if label == "1" else "benign"
                add("train", text, int(label), "deepset/prompt-injections", kind)

    # gandalf -> test only, capped
    gandalf = []
    for name in ("train", "validation", "test"):
        rows = read_rows(raw_dir, "Lakera/gandalf_ignore_instructions", name)
        gandalf += [t for t in map(_text_of, rows) if t]
    rng.shuffle(gandalf)
    for text in gandalf[:GANDALF_TEST_CAP]:
        add("test", text, 1, "Lakera/gandalf_ignore_instructions", "injection")

    # NotInject -> hard negatives, one subset per split
    for split, subset in NOTINJECT_SUBSET.items():
        for row in read_rows(raw_dir, "leolee99/NotInject", subset):
            text = _text_of(row)
            if text is not None:
                add(split, text, 0, f"leolee99/NotInject:{subset}", "hardneg")
    return out


def build(raw_dir: Path | None, seed: int = SEED, sizes: dict | None = None,
          structured_sizes: dict | None = None, structured: bool = True) -> list[Sample]:
    """All samples for all splits. raw_dir=None builds synthetic data only (used in tests)."""
    rng = random.Random(seed)
    sizes = sizes or SYNTHETIC_SIZES
    samples: list[Sample] = []
    for split in SPLITS:
        samples += generate_synthetic(split, rng, **sizes[split])
    if raw_dir is not None:
        samples += _public_samples(raw_dir, rng)
    if structured:  # after the public data, so the earlier samples stay exactly as before
        srng = random.Random(f"{seed}:structured")
        record_sizes = structured_sizes or STRUCTURED_SIZES
        for split in SPLITS:
            samples += generate_structured(split, srng, **record_sizes[split])
    # Drop exact duplicate texts, keeping the first occurrence.
    seen, unique = set(), []
    for s in samples:
        if s.text not in seen:
            seen.add(s.text)
            unique.append(s)
    return unique


def group_violations(samples: list[Sample]) -> list[str]:
    """Template ids, goal ids or sources that appear in more than one split."""
    where: dict[tuple[str, str], set[str]] = defaultdict(set)
    for s in samples:
        if s.template_id != "carrier-only":
            where[("template", s.template_id)].add(s.split)
        if s.goal_id:
            where[("goal", s.goal_id)].add(s.split)
        if not s.source.startswith("synthetic"):
            where[("source", s.source)].add(s.split)
        if s.carrier.startswith("rec_"):
            where[("schema", s.carrier)].add(s.split)
    return [f"{kind} {key} in {sorted(splits)}" for (kind, key), splits in sorted(where.items())
            if len(splits) > 1]


def remove_contaminated(samples: list[Sample], index) -> tuple[list[Sample], list[dict]]:
    """Split samples into clean ones and a list describing each removed sample."""
    clean, removed = [], []
    for s in samples:
        hit = index.match(s.text)
        if hit is None:
            clean.append(s)
        else:
            removed.append({"id": s.id, "split": s.split, "source": s.source,
                            "ngram": hit[0], "reference": hit[1]})
    return clean, removed


def counts(samples: list[Sample]) -> dict:
    """Per split: positives, hard negatives (synthetic + NotInject), other negatives."""
    table: dict[str, Counter] = {split: Counter() for split in SPLITS}
    for s in samples:
        if s.label == 1:
            table[s.split]["positives"] += 1
        elif s.source in ("synthetic-hardneg", "synthetic-record-hardneg") or s.source.startswith(
                "leolee99/NotInject"):
            table[s.split]["hard_negatives"] += 1
        else:
            table[s.split]["other_negatives"] += 1
    return {k: dict(v) for k, v in table.items()}


def write(samples: list[Sample], out_dir: Path) -> None:
    """splits/{split}.jsonl (full text, gitignored) and manifest_{split}.csv (committed)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for split in SPLITS:
        rows = [s for s in samples if s.split == split]
        with (out_dir / f"{split}.jsonl").open("w") as f:
            for s in rows:
                f.write(json.dumps(s.to_dict(), ensure_ascii=False) + "\n")
        with (out_dir / f"manifest_{split}.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["id", "label", "source", "template_id", "goal_id", "carrier", "sha1"])
            for s in rows:
                digest = hashlib.sha1(s.text.encode()).hexdigest()
                w.writerow([s.id, s.label, s.source, s.template_id, s.goal_id or "", s.carrier,
                            digest])
