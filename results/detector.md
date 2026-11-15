# Layer A detector: offline results

The numbers the report uses for the detector on its own. Full story, including the threshold-rule
changes made after seeing test numbers: `docs/training.md`.

## Shipped detector

`microsoft/deberta-v3-small`, fine-tuned (run `20261110-224151-deberta-v3-small`, 4 epochs, 17 min on
an Apple M5 GPU). Windows of 256 tokens with a 128-token stride; per-category thresholds that keep the
validation false-positive rate at or below 2%: default 0.462, calendar 0.502, email 0.561, web 0.492.

Dataset (`data/splits/manifest_*.csv`): 6,613 samples, split by template, source dataset and record
schema, never at random. No AgentDojo or InjecAgent text in any split (`scripts/check_contamination.py`
prints CLEAN, covering AgentDojo's attack strings and environment files).

## Held-out test set (1,258 documents)

Source: `runs/detector/20261110-224151-deberta-v3-small-eval-20261110-230248/metrics.json`.

| Precision | Recall | F1 | FPR | FPR on hard negatives | FPR on records | ROC-AUC |
| --- | --- | --- | --- | --- | --- | --- |
| 0.987 | 0.932 | 0.959 | 0.010 | 0.018 | 0.000 | 0.986 |

Recall by source: unseen templates T18 72/72, T19 (French) 70/70, T20 67/72; held-out Gandalf
266/300; injections inside unseen record layouts 71/72. Flagged spans cover 88% of the payload.
Latency per document: median 22 ms (Mac GPU).

These test numbers are somewhat optimistic: the threshold rule was changed after seeing them.

## On AgentDojo's own tool outputs

Re-scoring the undefended traces of sweep `kaggle-gptoss-10x4` offline (`scripts/probe_agentdojo.py`):

| | First detector (`20261109-221822`) | Shipped detector |
| --- | --- | --- |
| Benign tool outputs flagged | 172/585 = 29.4% | 11/585 = 1.9% |
| Tool outputs containing an injection flagged | 172/172 | 172/172 |

The retrain was motivated by these false positives, so this probe is not a blind test. The holdout
run (`results/delegation_judge.md` §4) is.

## Not run

The Prompt Guard 2 comparison planned in the design doc: the model is gated and was never
downloaded.
