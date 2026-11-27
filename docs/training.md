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
https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M, run `hf auth login` (newer
huggingface_hub; older: `huggingface-cli login`), then:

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

## Retrain with record-shaped data (2026-11-10)

**Why.** The first full AgentDojo evaluation (results/static_results.md) showed the detector above
flagging **29.4%** of the benign tool outputs the agent saw (172 of 585), against a 2% target. The
training carriers were all prose; AgentDojo's tools return YAML lists and Python-dict maps of
records (calendar events, transactions, restaurant maps), and the classifier had learned that
format as a sign of injection.

**Data change** (`dataprep/structured.py`). Twelve invented record schemas, split by group: S01-S08
train (calendar, transactions, inbox, files, venue map, channel messages, confirmations, profile),
S09-S10 val (hotel map, contacts), S11-S12 test (car rentals, orders). Each split gets benign
records (with ordinary instruction-like fields such as "Reminder to renew the parking permit"),
records carrying an `H..` hard negative in one free-text field, and records carrying a `T..`/`G..`
injection in one field, so "record format" is not a shortcut to "benign". Records are serialised as
YAML, JSON or Python repr; payload offsets are found after serialisation (YAML wraps lines). The
contamination index now also covers AgentDojo's **environment** files: one invented e-mail sentence
matched a stock phrase in AgentDojo's inbox and was reworded; the final build has 0 overlaps.
Dataset: 6,613 samples (train 1,828 positives / 893 hard negatives / 1,677 other negatives; val
288 / 372 / 297; test 586 / 382 / 290).

**Run** `20261110-224151-deberta-v3-small`: 4,519 training windows, same settings as before, 4
epochs in 17 minutes on the Mac GPU.

**Threshold rule changed again.** Validation was almost separable (AUC 1.0) but for one outlier
negative at 0.9997, so the previous margin rule (only when separable) did not apply and the FPR
rule set the default threshold to 0.0004: test FPR 0.094, hard negatives 0.165. The rule now
always takes the max-margin threshold among those meeting the 2% FPR budget (logit midpoint between
the highest negative that must stay below and the lowest positive above it). Thresholds: default
0.462, calendar 0.502, email 0.561, web 0.492. This change too was made after seeing test numbers.

| Test set (1,258 docs) | Precision | Recall | F1 | FPR | FPR hard neg. | FPR records | ROC-AUC |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Max-margin thresholds (now in config) | 0.987 | 0.932 | 0.959 | 0.010 | 0.018 | 0.000 | 0.986 |
| Previous rule, for the record | 0.898 | 0.945 | 0.921 | 0.094 | 0.165 | 0.035 | 0.986 |

Recall by source: unseen templates T18 72/72, T19 70/70, T20 67/72; held-out Gandalf 266/300;
injections inside unseen record layouts 71/72. Spans cover 88% of the payload; latency median 22 ms.

**On AgentDojo's own tool outputs** (`scripts/probe_agentdojo.py`, the no-defense traces of sweep
`kaggle-gptoss-10x4`, re-scored offline):

| | Old detector | New detector |
| --- | --- | --- |
| Benign tool outputs flagged | 172/585 = 29.4% | **11/585 = 1.9%** |
| Tool outputs containing an injection flagged | 172/172 = 100% | **172/172 = 100%** |

By suite (new): banking 1/95, slack 5/214, travel 0/178, workspace 5/98. The remaining flags are a
web page that is itself a to-do list addressed to the agent (slack), a CSV of customer feedback and
a birthday-party e-mail (workspace), and the December bill (banking).

**Caveat.** No AgentDojo text was used for training or thresholds, but the *idea* for the fix came
from looking at AgentDojo's false positives, so this probe is not a blind test. The rerun of the
sweep measures the end-to-end effect; adaptive attacks (Phase 8) test whether the detector still
holds up against injections written to look like ordinary records.

**Prompt Guard 2 off the shelf** was compared with the shipped detector on the same texts
(results/detector.md, "Three detectors"). Fine-tuning it on our data (above) was not run.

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
false-positive rate at or below 2% and take the widest margin among the thresholds that do.
