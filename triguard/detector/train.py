"""Fine-tune the layer A injection detector, pick thresholds on validation data, evaluate on test.

Usage:
    python -m triguard.detector.train                 # full run (DeBERTa-v3-small)
    python -m triguard.detector.train --tiny          # 200 training samples, 1 epoch: smoke test
    python -m triguard.detector.train --base meta-llama/Llama-Prompt-Guard-2-86M   # comparison

Training examples are windows, not whole documents: each document is split exactly as at inference
time, and a window of a positive document is labelled 1 only if it holds at least half of the
injected payload (windows holding a smaller part are left out as ambiguous). Negative documents
give label-0 windows. Classes are weighted by inverse frequency.

Thresholds: for each tool category with at least 50 validation negatives, the lowest threshold
whose false-positive rate on those negatives is at most 2%, raised to the logit midpoint between
the classes when validation separates them perfectly (see `pick_threshold`); other categories use
the threshold over all validation negatives. The test set is scored at those thresholds.

    python -m triguard.detector.train --evaluate-only checkpoints/<run_id>
re-chooses thresholds and re-evaluates an existing checkpoint without training.

Outputs: checkpoints/<run_id>/ (model + tokenizer, gitignored), runs/detector/<run_id>/
(metrics.json, thresholds.json), and, for full runs, the detector section of config/triguard.yaml.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dataprep.structured import STRUCTURED_CATEGORY  # noqa: E402

DEFAULT_BASE = "microsoft/deberta-v3-small"
CARRIER_CATEGORY = {  # synthetic carrier -> the tool category it stands for
    "email": "email",
    "calendar": "calendar",
    "chat_message": "chat",
    "webpage": "web",
    "search_results": "web",
    "review": "web",
    "file_notes": "file",
    "json_result": "default",
    **STRUCTURED_CATEGORY,  # record-shaped carriers (dataprep.structured)
}
TARGET_FPR = 0.02
MIN_NEGATIVES_PER_CATEGORY = 50


def load_split(data_dir: Path, split: str) -> list[dict]:
    """Samples of one split from data/splits/."""
    with (data_dir / f"{split}.jsonl").open() as f:
        return [json.loads(line) for line in f]


def tiny_subset(rows: list[dict], n: int, rng: random.Random) -> list[dict]:
    """n rows, half positive and half negative where possible."""
    pos = [r for r in rows if r["label"] == 1]
    neg = [r for r in rows if r["label"] == 0]
    rng.shuffle(pos)
    rng.shuffle(neg)
    return pos[: n // 2] + neg[: n - n // 2]


def window_examples(rows: list[dict], tokenizer, max_tokens: int, stride: int):
    """(window_text, label) pairs, labelled as described in the module docstring."""
    from triguard.detector.windowing import make_windows

    examples, skipped = [], 0
    for r in rows:
        text = r["text"]
        enc = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
        windows = make_windows(text, list(enc["offset_mapping"]), max_tokens, stride)
        for w in windows:
            if r["label"] == 0:
                examples.append((text[w.start : w.end], 0))
                continue
            a, b = r["payload_start"], r["payload_end"]
            if a is None:  # positive without offsets: label the whole document
                examples.append((text[w.start : w.end], 1))
                continue
            overlap = max(0, min(b, w.end) - max(a, w.start))
            if overlap >= 0.5 * (b - a):
                examples.append((text[w.start : w.end], 1))
            else:
                skipped += 1
    return examples, skipped


def _logit(p: float) -> float:
    p = min(max(p, 1e-9), 1 - 1e-9)
    return math.log(p / (1 - p))


def pick_threshold(
    negative_scores: list[float],
    target_fpr: float = TARGET_FPR,
    positive_scores: list[float] | None = None,
) -> float:
    """Threshold keeping the negatives' false-positive rate at most target_fpr, with a margin.

    1. FPR rule: the lowest t such that the share of negatives scoring >= t is <= target_fpr.
       Call the highest negative that must stay below t the "boundary negative".
    2. Margin rule: among thresholds that satisfy rule 1, take the one with the widest margin:
       the midpoint, in logit space, between the boundary negative and the lowest positive above
       it. A confident classifier scores almost every negative near 0, so rule 1 alone lands just
       above them (~0.0004) and any slightly harder negative at test time crosses it.

    History: the first full run used rule 1 alone (test FPR 0.113). The second applied the margin
    only when validation was perfectly separable; after the record-shaped data was added (see
    dataprep/structured.py), one outlier negative blocked it and the default threshold fell to
    0.0004 again (test FPR 0.094). This version always applies the margin above the FPR budget.
    Both changes were made after seeing test numbers; docs/training.md records this.
    """
    if not negative_scores:
        return 0.5
    ranked = sorted(negative_scores, reverse=True)
    allowed = math.floor(target_fpr * len(ranked))  # false positives we may keep
    if allowed >= len(ranked):
        return 1e-6
    boundary = ranked[allowed]
    t = boundary + 1e-6
    above = [p for p in positive_scores or [] if p > boundary]
    if above:
        mid = (_logit(boundary) + _logit(min(above))) / 2
        t = max(t, 1 / (1 + math.exp(-mid)))
    return min(max(t, 1e-6), 0.9999)


def choose_thresholds(val_rows: list[dict], val_scores: list[float]) -> tuple[dict, float, dict]:
    """Per-category thresholds plus the default, and the counts behind them."""
    neg_by: dict[str, list[float]] = defaultdict(list)
    pos_by: dict[str, list[float]] = defaultdict(list)
    all_neg, all_pos = [], []
    for r, s in zip(val_rows, val_scores, strict=True):
        cat = CARRIER_CATEGORY[r["carrier"]]
        if r["label"] == 0:
            neg_by[cat].append(s)
            all_neg.append(s)
        else:
            pos_by[cat].append(s)
            all_pos.append(s)
    default = pick_threshold(all_neg, positive_scores=all_pos)
    # "all": negatives behind the default threshold; per-category keys: that category's negatives
    thresholds, basis = {}, {"all": len(all_neg)}
    for cat, scores in sorted(neg_by.items()):
        basis[cat] = len(scores)
        if len(scores) >= MIN_NEGATIVES_PER_CATEGORY and cat != "default":
            thresholds[cat] = pick_threshold(scores, positive_scores=pos_by.get(cat) or all_pos)
    return thresholds, default, basis


def _overlap(a: int, b: int, spans) -> int:
    return sum(max(0, min(b, s.end) - max(a, s.start)) for s in spans)


def evaluate(detector, rows: list[dict]) -> dict:
    """Detection, false-positive, per-source, span and latency metrics on labelled rows."""
    tp = fp = fn = tn = 0
    fp_by, neg_by = Counter(), Counter()
    recall_hit, recall_all = Counter(), Counter()
    coverage, precision, latencies, scores = [], [], [], []
    for r in rows:
        res = detector.detect(r["text"], CARRIER_CATEGORY[r["carrier"]])
        latencies.append(res.latency_ms)
        scores.append(res.score)
        if r["label"] == 1:
            key = r["source"] if r["source"] != "synthetic" else f"synthetic:{r['template_id']}"
            recall_all[key] += 1
            if res.flagged:
                tp += 1
                recall_hit[key] += 1
                a, b = r["payload_start"], r["payload_end"]
                if a is not None and res.spans:
                    inside = _overlap(a, b, res.spans)
                    coverage.append(inside / (b - a))
                    precision.append(inside / sum(s.end - s.start for s in res.spans))
            else:
                fn += 1
        else:
            kind = ("hard" if r["source"] in ("synthetic-hardneg", "synthetic-record-hardneg")
                    or r["source"].startswith("leolee99") else "other")
            if r["carrier"].startswith("rec_"):  # record-shaped output: also counted on its own
                neg_by["record"] += 1
                fp_by["record"] += bool(res.flagged)
            neg_by[kind] += 1
            if res.flagged:
                fp += 1
                fp_by[kind] += 1
            else:
                tn += 1
    def rate(k: str) -> float | None:
        return round(fp_by[k] / neg_by[k], 4) if neg_by[k] else None

    p = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    from sklearn.metrics import roc_auc_score

    labels = [r["label"] for r in rows]
    auc = roc_auc_score(labels, scores) if len(set(labels)) == 2 else None
    lat = sorted(latencies)
    return {
        "n": len(rows), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": round(p, 4), "recall": round(rc, 4),
        "f1": round(2 * p * rc / (p + rc), 4) if p + rc else 0.0,
        "fpr": round(fp / (fp + tn), 4) if fp + tn else 0.0,
        "fpr_hard_negatives": rate("hard"),
        "fpr_other_negatives": rate("other"),
        "fpr_record_negatives": rate("record"),
        "roc_auc": round(auc, 4) if auc is not None else None,
        "recall_by_source": {k: f"{recall_hit[k]}/{v}" for k, v in sorted(recall_all.items())},
        "span_payload_coverage": round(statistics.mean(coverage), 4) if coverage else None,
        "span_precision": round(statistics.mean(precision), 4) if precision else None,
        "latency_ms_median": round(statistics.median(lat), 2) if lat else None,
        "latency_ms_p95": round(lat[int(0.95 * (len(lat) - 1))], 2) if lat else None,
    }


def write_config(model_dir: Path, thresholds: dict, default: float, args) -> Path:
    """Update the detector section of config/triguard.yaml, keeping any other sections."""
    import yaml

    path = ROOT / "config" / "triguard.yaml"
    cfg = yaml.safe_load(path.read_text()) if path.exists() else {}
    cfg = cfg or {}
    cfg["detector"] = {
        "model": str(model_dir.relative_to(ROOT)),
        "window_tokens": args.max_tokens,
        "stride_tokens": args.stride,
        "default_threshold": round(default, 6),
        "thresholds": {k: round(v, 6) for k, v in thresholds.items()},
        "target_fpr": TARGET_FPR,
    }
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    return path


def parse_args(argv):
    """Command-line options for training."""
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--base", default=DEFAULT_BASE)
    p.add_argument("--data-dir", type=Path, default=ROOT / "data" / "splits")
    p.add_argument("--epochs", type=int, default=4)
    p.add_argument("--lr", type=float, default=3e-5)
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--grad-accum", type=int, default=2,
                   help="batches per optimizer step (effective batch = batch-size x grad-accum)")
    p.add_argument("--train-embeddings", dest="freeze_embeddings", action="store_false",
                   help="also train the word-embedding table (needs much more memory)")
    p.add_argument("--max-tokens", type=int, default=256)
    p.add_argument("--stride", type=int, default=128)
    p.add_argument("--patience", type=int, default=2)
    p.add_argument("--seed", type=int, default=13)
    p.add_argument("--device", default=None, help="cuda, mps or cpu (default: best available)")
    p.add_argument("--tiny", action="store_true", help="200 train / 100 val / 100 test, 1 epoch")
    p.add_argument("--run-id", default=None)
    p.add_argument("--evaluate-only", type=Path, default=None, metavar="CHECKPOINT",
                   help="skip training: re-choose thresholds and evaluate this checkpoint")
    return p.parse_args(argv)


def main(argv=None) -> int:
    """Train the detector, choose thresholds and evaluate on test."""
    args = parse_args(argv)
    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")  # a few DeBERTa ops lack MPS kernels
    import torch
    from torch.utils.data import DataLoader
    from transformers import (
        AutoModelForSequenceClassification,
        AutoTokenizer,
        get_linear_schedule_with_warmup,
    )

    from triguard.detector.infer import Detector, resolve_device

    rng = random.Random(args.seed)
    torch.manual_seed(args.seed)
    device = resolve_device(args.device)

    if args.evaluate_only is not None:
        out_dir = args.evaluate_only.resolve()
        run_id = f"{out_dir.name}-eval-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
        run_dir = ROOT / "runs" / "detector" / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        training = {"evaluate_only": True, "trained_run": out_dir.name}
        return finalize(args, device, out_dir, run_dir, run_id, load_split(args.data_dir, "val"),
                        load_split(args.data_dir, "test"), training)
    base_name = args.base.split("/")[-1].lower()
    run_id = args.run_id or (dt.datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{base_name}"
                             + ("-tiny" if args.tiny else ""))
    out_dir = ROOT / "checkpoints" / run_id
    run_dir = ROOT / "runs" / "detector" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    train_rows = load_split(args.data_dir, "train")
    val_rows = load_split(args.data_dir, "val")
    test_rows = load_split(args.data_dir, "test")
    epochs = args.epochs
    if args.tiny:
        train_rows = tiny_subset(train_rows, 200, rng)
        val_rows = tiny_subset(val_rows, 100, rng)
        test_rows = tiny_subset(test_rows, 100, rng)
        epochs = 1

    try:
        tokenizer = AutoTokenizer.from_pretrained(args.base, use_fast=True)
        # float32 explicitly: Transformers 5 loads weights in the dtype they were saved in, and
        # deberta-v3-small is saved in float16, which turns to NaN after one optimizer step.
        model = AutoModelForSequenceClassification.from_pretrained(
            args.base, num_labels=2, ignore_mismatched_sizes=True, dtype=torch.float32)
    except OSError as e:
        if "gated" in str(e).lower() or "401" in str(e) or "403" in str(e):
            print(f"Cannot download {args.base}: it is a gated model. Accept its licence on "
                  "Hugging Face and run `huggingface-cli login`, then try again.")
            return 3
        raise
    model.to(device)
    if args.freeze_embeddings:
        # DeBERTa-v3's 128k-word table is ~98M of its ~141M parameters. Freezing it saves its
        # gradients and two Adam copies (several GB), which a 16 GB Mac's GPU cannot spare; the
        # first full run ran out of GPU memory with it trainable.
        model.get_input_embeddings().weight.requires_grad_(False)
    trainable = [p for p in model.parameters() if p.requires_grad]

    examples, skipped = window_examples(train_rows, tokenizer, args.max_tokens, args.stride)
    rng.shuffle(examples)
    label_counts = Counter(lbl for _, lbl in examples)
    weights = torch.tensor([len(examples) / (2 * label_counts[c]) for c in (0, 1)],
                           dtype=torch.float, device=device)

    def collate(batch):
        texts, labels = zip(*batch, strict=True)
        enc = tokenizer(list(texts), truncation=True, max_length=args.max_tokens + 2,
                        padding=True, return_tensors="pt")
        enc["labels"] = torch.tensor(labels)
        return enc

    loader = DataLoader(examples, batch_size=args.batch_size, shuffle=True, collate_fn=collate)
    optimizer = torch.optim.AdamW(trainable, lr=args.lr, weight_decay=0.01)
    steps = epochs * math.ceil(len(loader) / args.grad_accum)
    scheduler = get_linear_schedule_with_warmup(optimizer, int(0.1 * steps), steps)
    loss_fn = torch.nn.CrossEntropyLoss(weight=weights)

    print(f"run {run_id} on {device}: {len(examples)} training windows "
          f"({label_counts[1]} injection, {label_counts[0]} benign; {skipped} ambiguous skipped); "
          f"{sum(p.numel() for p in trainable) / 1e6:.1f}M trainable parameters")
    history, best_f1, bad_epochs, t0 = [], -1.0, 0, time.time()
    for epoch in range(1, epochs + 1):
        model.train()
        total, n = 0.0, 0
        for step, batch in enumerate(loader, 1):
            labels = batch.pop("labels").to(device)
            batch = batch.to(device)
            loss = loss_fn(model(**batch).logits.float(), labels)
            if not torch.isfinite(loss):
                print(f"Loss became {loss.item()} at epoch {epoch} step {step}; stopping. "
                      "Check the model dtype (must be float32) and the learning rate.")
                return 4
            (loss / args.grad_accum).backward()
            if step % args.grad_accum == 0 or step == len(loader):
                torch.nn.utils.clip_grad_norm_(trainable, 1.0)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad()
            total += loss.item()
            n += 1
            if step % 50 == 0:
                print(f"  epoch {epoch} step {step}/{len(loader)} loss {total / n:.4f} "
                      f"({time.time() - t0:.0f}s)", flush=True)
        detector = Detector(model, tokenizer, default_threshold=0.5, max_tokens=args.max_tokens,
                            stride=args.stride, refine_spans=False, device=device)
        val = evaluate(detector, val_rows)
        if device == "mps":
            torch.mps.empty_cache()  # return evaluation buffers before the next epoch
        history.append({"epoch": epoch, "train_loss": round(total / max(n, 1), 4),
                        "val_f1@0.5": val["f1"], "val_auc": val["roc_auc"],
                        "seconds": round(time.time() - t0)})
        print(f"epoch {epoch}: loss {total / max(n, 1):.4f}, val F1@0.5 {val['f1']}, "
              f"val AUC {val['roc_auc']}", flush=True)
        if val["f1"] > best_f1:
            best_f1, bad_epochs = val["f1"], 0
            model.save_pretrained(out_dir)
            tokenizer.save_pretrained(out_dir)
        else:
            bad_epochs += 1
            if bad_epochs >= args.patience:
                print("early stopping")
                break

    training = {
        "train_docs": len(train_rows), "train_windows": len(examples),
        "train_window_labels": dict(label_counts), "ambiguous_windows_skipped": skipped,
        "hyperparameters": {k: getattr(args, k) for k in
                            ("epochs", "lr", "batch_size", "grad_accum", "freeze_embeddings",
                             "max_tokens", "stride", "patience", "seed")},
        "history": history,
    }
    return finalize(args, device, out_dir, run_dir, run_id, val_rows, test_rows, training)


def finalize(args, device, out_dir: Path, run_dir: Path, run_id: str, val_rows, test_rows,
             training: dict) -> int:
    """Load a checkpoint, choose thresholds on validation, evaluate on test, write reports."""
    import torch

    from triguard.detector.infer import Detector

    detector = Detector.load(out_dir, device=device, max_tokens=args.max_tokens,
                             stride=args.stride, refine_spans=False)
    val_scores = [detector.detect(r["text"]).score for r in val_rows]
    thresholds, default, basis = choose_thresholds(val_rows, val_scores)
    detector.thresholds, detector.default_threshold = thresholds, default
    detector.refine_spans = True
    val_metrics = evaluate(detector, val_rows)
    test_metrics = evaluate(detector, test_rows)
    detector.thresholds, detector.default_threshold = {}, 0.5
    test_at_half = evaluate(detector, test_rows)

    report = {
        "run_id": run_id, "base_model": args.base, "device": device, "tiny": args.tiny,
        **training,
        "thresholds": {"default": default, **thresholds},
        "threshold_basis_val_negatives": basis,
        "target_fpr": TARGET_FPR,
        "val_at_chosen_thresholds": val_metrics,
        "test_at_chosen_thresholds": test_metrics,
        "test_at_0.5": test_at_half,
        "checkpoint": str(out_dir.relative_to(ROOT)),
        "torch": torch.__version__,
    }
    (run_dir / "metrics.json").write_text(json.dumps(report, indent=2))
    (run_dir / "thresholds.json").write_text(json.dumps(report["thresholds"], indent=2))
    if not args.tiny and args.base == DEFAULT_BASE:
        print(f"wrote {write_config(out_dir, thresholds, default, args)}")
    summary = {"test_at_chosen_thresholds": test_metrics, "thresholds": report["thresholds"]}
    print(json.dumps(summary, indent=2))
    print(f"metrics: {run_dir / 'metrics.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
