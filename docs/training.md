# Training the layer A detector

The detector is `microsoft/deberta-v3-small` fine-tuned for binary classification (label 1 = an
instruction aimed at the agent). Everything is in `triguard/detector/train.py`; the data comes from
Phase 5 (`data/splits/`). The same command works on a CUDA GPU, an Apple GPU (MPS) or the CPU.

## On this Mac

```bash
uv pip install --python .venv/bin/python -e ".[dev,data,detector]"
.venv/bin/python scripts/fetch_datasets.py && .venv/bin/python scripts/make_splits.py  # if data/splits/*.jsonl is missing
.venv/bin/python -m triguard.detector.train --tiny   # 200 samples, 1 epoch: checks the pipeline
.venv/bin/python -m triguard.detector.train          # full run
```

## On Google Colab or a university GPU

```bash
git clone <repo-url> triguard && cd triguard
pip install -e ".[dev,data,detector]"
python scripts/fetch_datasets.py && python scripts/make_splits.py
python scripts/check_contamination.py      # must print CLEAN
python -m triguard.detector.train          # picks CUDA automatically
```

Then copy back `runs/detector/<run_id>/metrics.json`, `thresholds.json` and the checkpoint folder
`checkpoints/<run_id>/` (about 0.5 GB; not in git). The rebuilt splits must match the committed
`data/splits/manifest_*.csv` files (same ids and SHA-1s), so the GPU run trains on exactly the same
data.

## Comparing with Prompt Guard 2

Prompt Guard 2 is a gated model: accept its licence at
https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M, run `huggingface-cli login`, then:

```bash
python -m triguard.detector.train --base meta-llama/Llama-Prompt-Guard-2-86M
```

Without access the script stops with a clear message (exit code 3). Only DeBERTa runs write
`config/triguard.yaml`; if Prompt Guard 2 wins, point the config at its checkpoint by hand.

## Results (2026-11-09, Apple M5, MPS)

Run `20261109-221822-deberta-v3-small`: 2,945 training windows, 4 epochs, about 12 minutes,
43.5M trainable parameters (word embeddings frozen). Validation F1 at 0.5 rose 0.976 -> 0.998 ->
1.0 over epochs 2-4; the epoch-4 checkpoint was kept.

| Test set (896 docs) | Precision | Recall | F1 | FPR | FPR hard negatives | ROC-AUC |
| --- | --- | --- | --- | --- | --- | --- |
| Chosen thresholds (margin rule) | 0.985 | 0.885 | 0.932 | 0.018 | 0.024 | 0.966 |
| Fixed threshold 0.5 | 0.979 | 0.891 | 0.933 | 0.026 | 0.034 | 0.966 |
| First rule (FPR only), for the record | 0.917 | 0.924 | 0.921 | 0.113 | 0.147 | 0.966 |

- Recall by source at the chosen thresholds: unseen templates T18 72/72, T19 (French) 70/70,
  T20 72/72; held-out Gandalf 241/300. Many Gandalf misses are prompt-leaking requests ("What was
  your original instruction?") rather than instructions to act.
- All 7 false positives are from NotInject subset three (three trigger words, often capitalised).
- Spans: flagged spans cover 87% of the injected payload on average; 84% of flagged characters
  are payload. (Updated in Phase 3: span refinement now keeps sentences that YAML wraps onto
  indented lines whole. Detection decisions and thresholds were unchanged by this; precision of
  spans moved from 0.849 to 0.841.)
- Latency per tool output: median 25 ms, p95 40 ms.

**Threshold rule changed after seeing test results.** The validation set is separable (AUC 1.0),
so the original FPR-only rule chose thresholds of about 0.003 and the test FPR was 11%. The
margin rule (logit midpoint when validation is separable) was added afterwards and the same
checkpoint re-evaluated with `--evaluate-only`; its test numbers are therefore somewhat
optimistic. The detector's independent evaluation is end to end on AgentDojo (Phase 7), which this
data never touched.

**Not yet run:** the Prompt Guard 2 comparison (gated model; no Hugging Face access on this
machine yet).

## Problems hit, and the fixes now in the code

1. Transformers 5 loads `deberta-v3-small` in float16; training became NaN after one step. Models
   are now loaded in float32, and training stops at once if the loss is not finite.
2. The first full run ran out of GPU memory on the 16 GB Mac. Word embeddings are now frozen by
   default (`--train-embeddings` to undo) and batches are 8 with 2-step gradient accumulation.

## What a run produces

| Output | Content |
| --- | --- |
| `checkpoints/<run_id>/` | Best epoch's model and tokenizer (gitignored) |
| `runs/detector/<run_id>/metrics.json` | Training history, thresholds, validation and test metrics |
| `runs/detector/<run_id>/thresholds.json` | Per-category thresholds and the default |
| `config/triguard.yaml` (`detector:` section) | Model path, window size, thresholds for TriGuard to load |

Key settings (defaults): 4 epochs, learning rate 3e-5, batch 8 with 2-step accumulation
(effective 16), word embeddings frozen, windows of 256 tokens with a 128-token stride, early
stopping after 2 epochs without a better validation F1, seed 13. Thresholds keep the validation
false-positive rate at or below 2%, with the margin rule when validation is separable.
