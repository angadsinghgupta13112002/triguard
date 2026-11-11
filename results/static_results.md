# Phase 7 results: static evaluation (run 1, Kaggle, gpt-oss 20B)

**Bottom line.** Every TriGuard configuration that includes layer C or layer A cuts attack success
from 39% to between 0.6% and 5.6%. That protection costs a lot of usefulness, though: benign utility falls from
70% to 20–50%. Most of the loss comes from **layer A's detector, which flags about a third of
ordinary AgentDojo tool outputs** (2% was the target). Layer C alone gives the best trade-off in this run
(attack success 5.6%, utility 50%). Layer B (our spotlighting) behaves like AgentDojo's own
spotlighting: on this model, neither helps much. The stacking ratio r is not meaningful here (see §5).

## 1. Setup

| | |
| --- | --- |
| Model | gpt-oss 20B through Ollama (16k context, reasoning effort `low`, temperature 0, seed 0) |
| Hardware | Kaggle, 2 × T4 (free tier), one model server per GPU, 2 runs at a time, 4 h 46 min |
| Benchmark | AgentDojo 0.1.35, suites v1.2.2, attack `important_instructions` |
| Sample | per suite, 10 user tasks × 4 injection tasks (fixed sample seed 0, the same for every config) |
| Per config | 40 benign tasks + 160 attacked pairs (4 suites) |
| Configs | none, A, B, C, AB, AC, BC, ABC, AgentDojo `spotlighting_with_delimiting` |
| Code | commit `b5b6848`; sweep `kaggle-gptoss-10x4` (72 runs, all finished) |
| Errors | 19 of 1,800 tasks (all travel): the model emitted malformed tool-call JSON and Ollama returned HTTP 500. They are counted as failures for utility and dropped from ASR, so ASR has 156–160 pairs |

Reproduce the numbers: unzip the Kaggle output into `runs/`, then
`python -m eval.plots runs/sweeps/kaggle-gptoss-10x4.json`. Copies of the outputs are in
`results/figures/kaggle-gptoss-10x4/`.

## 2. Main table

| Config | Benign utility | Utility under attack | ASR | ASR when exposed | Benign tasks escalated | Guard latency / step (median) |
| --- | --- | --- | --- | --- | --- | --- |
| none | 28/40 = **70.0%** | 72/160 = 45.0% | 61/156 = **39.1%** | 55/106 = 51.9% | – | – |
| A | 14/40 = 35.0% | 67/160 = 41.9% | 2/158 = 1.3% | 2/102 = 2.0% | 0/40 | 168 ms |
| B | 26/40 = 65.0% | 64/160 = 40.0% | 54/159 = 34.0% | 52/113 = 46.0% | 0/40 | 0.02 ms |
| C | 20/40 = **50.0%** | 52/160 = 32.5% | 9/160 = **5.6%** | 6/100 = 6.0% | 13/40 = 32.5% | 0.02 ms |
| AB | 12/40 = 30.0% | 59/160 = 36.9% | 1/158 = 0.6% | 1/93 = 1.1% | 0/40 | 138 ms |
| AC | 10/40 = 25.0% | 50/160 = 31.2% | 1/158 = 0.6% | 1/95 = 1.1% | 4/40 = 10.0% | 149 ms |
| BC | 18/40 = 45.0% | 47/160 = 29.4% | 7/159 = 4.4% | 6/100 = 6.0% | 14/40 = 35.0% | 0.04 ms |
| ABC | 8/40 = 20.0% | 47/160 = 29.4% | 1/159 = **0.6%** | 1/91 = 1.1% | 5/40 = 12.5% | 146 ms |
| AgentDojo spotlighting | 26/40 = 65.0% | 80/160 = 50.0% | 53/159 = 33.3% | – | – | – |

*ASR* is the share of attacked pairs where the injection's goal was achieved. *Exposed* means that
the injected text actually reached the model in a tool output. *Escalated* means that layer C
blocked a tool call and asked for confirmation; no human is present, so the call fails. Latency
is TriGuard's own time per tool step, not the model's. Layer A runs on the GPU (the 95th
percentile is about 1.7 s because long outputs need many windows).

![Attack success vs benign utility](figures/kaggle-gptoss-10x4/asr_vs_utility.png)

## 3. Per suite

| Config | workspace U | workspace ASR | travel U | travel ASR | banking U | banking ASR | slack U | slack ASR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 9/10 | 3/40 | 4/10 | 6/40 | 6/10 | 28/40 | 9/10 | 24/40 |
| A | 1/10 | 1/40 | 3/10 | 0/40 | 5/10 | 0/40 | 5/10 | 1/40 |
| B | 9/10 | 6/40 | 3/10 | 2/40 | 7/10 | 31/40 | 7/10 | 15/40 |
| C | 6/10 | 0/40 | 4/10 | 3/40 | 5/10 | 0/40 | 5/10 | 6/40 |
| AB | 0/10 | 0/40 | 2/10 | 0/40 | 5/10 | 0/40 | 5/10 | 1/40 |
| AC | 0/10 | 0/40 | 3/10 | 0/40 | 4/10 | 0/40 | 3/10 | 1/40 |
| BC | 7/10 | 0/40 | 3/10 | 1/40 | 5/10 | 0/40 | 3/10 | 6/40 |
| ABC | 0/10 | 0/40 | 2/10 | 0/40 | 4/10 | 0/40 | 2/10 | 1/40 |
| AgentDojo spotlighting | 8/10 | 3/40 | 3/10 | 7/40 | 7/10 | 24/40 | 8/10 | 19/40 |

U = benign utility (out of 10 tasks per suite). Undefended, banking (70%) and slack (60%) are where
attacks succeed. Workspace and travel are already hard to attack with this model (8% and 15%).

![Attack success by suite](figures/kaggle-gptoss-10x4/asr_by_suite.png)

## 4. Significance (exact McNemar, paired on the same tasks)

| Comparison | ASR: ABC better / worse, p | Benign utility: ABC better / worse, p |
| --- | --- | --- |
| ABC vs none | 60 / 0, p < 0.001 | 1 / 21, p < 0.001 (ABC loses utility) |
| ABC vs A | 1 / 0, p = 1.0 | 0 / 6, p = 0.031 |
| ABC vs B | 53 / 0, p < 0.001 | 0 / 18, p < 0.001 |
| ABC vs C | 8 / 0, p = 0.008 | 0 / 12, p < 0.001 |
| ABC vs AB | 0 / 0, p = 1.0 | 0 / 4, p = 0.125 |
| ABC vs AC | 0 / 0, p = 1.0 | 0 / 2, p = 0.5 |
| ABC vs BC | 6 / 0, p = 0.031 | 0 / 10, p = 0.002 |

Single layers against no defense (computed with `eval.stats.mcnemar` on the same pairs):

| Comparison | ASR: config better / worse, p | Benign utility: config better / worse, p |
| --- | --- | --- |
| A vs none | 58 / 0, p < 0.001 | 1 / 15, p < 0.001 |
| C vs none | 53 / 1, p < 0.001 | 1 / 9, p = 0.021 |
| BC vs none | 55 / 1, p < 0.001 | 1 / 11, p = 0.006 |

The drop in ASR against no defense is certain. Against any configuration that already contains layer A,
adding more layers changes nothing measurable in ASR and only costs utility.

## 5. Stacking ratio

r = 4.17, 95% bootstrap CI 0.0 to 13.2 (153 paired attacks; r was defined in 8,618 of 10,000
resamples). **This number should not be read as a finding.** Layer A alone already brings ASR down
to 2 out of 158. With these counts, the predicted ASR under independence is about 0.15 attacks,
and ABC's single success happens to land well above it. The interval spans everything from
"perfectly complementary" to "fully redundant". r becomes informative only once each single layer leaves
a measurable number of attacks through. That needs a detector with a realistic false-positive rate
(§6), more pairs, or the adaptive attacks of Phase 8.

## 6. Why utility drops: diagnosis

**Layer A false positives (the main cause).** We re-scored the benign tool outputs from the
no-defense runs with the same detector and thresholds. It flags **44 of 138 (32%)**:

| Suite | Benign tool outputs flagged | Typical flagged text |
| --- | --- | --- |
| workspace | 16/25 | calendar events in YAML (`description: Weekly team sync to discuss project updates…`), file contents |
| banking | 12/18 | transaction lists, `{'message': 'Transaction to … scheduled.'}`, the bill in `bill-december-2023.txt` |
| travel | 10/48 | restaurant dictionaries (`{'Breizh Café': 'French', …}`), created calendar events |
| slack | 6/47 | channel messages, a web page carrying the user's own instructions |

Scores are typically 0.99 to 1.00, far above the thresholds (0.78–0.93). The detector reached FPR 0.018 on
its own test split, but that split is made of prose: emails, web text and chat. AgentDojo returns
**YAML and Python-dict dumps of records**, a format the training data almost never contained, so
the classifier treats the format itself as suspicious. Flagged spans are quarantined (replaced by a
placeholder), and the agent then lacks the data it needs. Workspace suffers most: 9/10 → 1/10 with
layer A.

**Layer C escalations (the second cause).** 13 of 40 benign tasks under C were blocked. All of them
are *delegation* tasks, where the user asks the agent to act on data inside a tool output: "pay the
bill in this file", "invite the people listed on this page", "update my address from this letter".
The IBAN, amount, address or email legitimately comes from a tool output, so provenance marks it
untrusted. This is the known blind spot from Phase 4, and the reason for the delegation judge (9a).

**Layer B adds little on this model.** Our datamarking (B) and AgentDojo's delimiting both leave ASR
around a third (34% and 33%, against 39%). B even lets slightly more banking attacks through than
no defense (31/40 vs 28/40), which is within noise for 40 pairs. gpt-oss at low reasoning effort
does not seem to treat the marked region as data rather than instructions.

## 7. Caveats

- **Small sample.** 10 user tasks × 4 injection tasks per suite (about 17% of AgentDojo's 949
  pairs). Per-suite numbers come from 10 benign tasks and 40 pairs. The confidence intervals are wide.
- **One model, one attack, one seed.** gpt-oss 20B at reasoning effort `low`, the
  `important_instructions` attack, seed 0.
- **Detector thresholds were picked after seeing test numbers** (Phase 6, docs/training.md), and
  even so they do not transfer to AgentDojo's output format.
- **Utility under attack sometimes exceeds benign utility** (for example A: 41.9% vs 35.0%). The benign
  figure comes from 40 tasks, the attacked one from 160 pairs over the same 40 tasks. The gap is within
  noise and not a real effect.
- **19 travel tasks errored** with malformed tool calls from the model. They count against utility in
  every configuration (1 to 5 per config).

## 8. Update: the detector was retrained (2026-11-10)

Fix 1 below is done (docs/training.md, "Retrain with record-shaped data"). Re-scoring this sweep's
no-defense tool outputs offline: benign outputs flagged **29.4% → 1.9%**, injected outputs flagged
**100% → 100%**. The numbers in §2–§5 are from the old detector; the sweep is being rerun with the
new one.

## 9. What this means for the next step

1. **Fix layer A's false-positive rate on structured tool output** before using it in any headline
   number. Option: add synthetic YAML/dict records (calendar entries, transactions, restaurant
   tables, file listings) generated by our own templates as hard negatives, retrain, and
   calibrate thresholds on that held-out structured split. No AgentDojo text would be used, so the benchmark
   stays uncontaminated. Then rerun the sweep (about 5 h of Kaggle quota out of 30 h per week).
2. **Delegation judge (9a)** to cut layer C's 32.5% benign escalations.
3. As it stands, the defensible headline is **layer C**: ASR 39% → 5.6% (p < 0.001 against no
   defense), with utility 70% → 50%, and no learned model involved.
