# Phase 7 results: static evaluation (Kaggle, gpt-oss 20B)

**Bottom line (run 2, retrained detector).** **Layer A alone cuts attack success from 34.4% to
2.0% while keeping benign utility at 67.5%, compared with 70% undefended.** The utility loss is not
significant (McNemar p = 1.0). That makes A the best trade-off in this run. Every configuration that
contains A or C stays at or below 3.8% ASR. Configurations with layer C pay a utility cost (45–52.5%)
because C escalates about a third of benign tasks, all of them *delegation* tasks. That is the
problem the delegation judge (Phase 9a) is meant to fix. Layer B and AgentDojo's spotlighting barely
help on this model. The stacking ratio r is still not informative (§5).

Run 1 (old detector) is kept in §7 for comparison: the retrain raised A's benign utility from 35%
to 67.5% with no change in ASR.

## 1. Setup

| | |
| --- | --- |
| Model | gpt-oss 20B through Ollama (16k context, reasoning effort `low`, temperature 0, seed 0) |
| Hardware | Kaggle, 2 × T4 (free tier), one model server per GPU, 2 runs at a time, 6 h 1 min notebook runtime |
| Benchmark | AgentDojo 0.1.35, suites v1.2.2, attack `important_instructions` |
| Sample | per suite, 10 user tasks × 4 injection tasks (fixed sample seed 0; the same tasks as run 1) |
| Per config | 40 benign tasks + 160 attacked pairs (4 suites) |
| Configs | none, A, B, C, AB, AC, BC, ABC, AgentDojo `spotlighting_with_delimiting` |
| Code | commit `75154af` (retrained detector `20261110-224151-deberta-v3-small`); sweep `kaggle-gptoss-10x4-v2` (72 runs, all finished) |
| Errors | 31 of 1,800 tasks (22 travel, 9 slack): the model emitted a malformed tool call and Ollama returned HTTP 500. They count as failures for utility and are dropped from ASR, so ASR has 153–160 pairs |

Reproduce the numbers: unzip the Kaggle output into `runs/`, then
`python -m eval.plots runs/sweeps/kaggle-gptoss-10x4-v2.json`. Copies of the outputs are in
`results/figures/kaggle-gptoss-10x4-v2/`.

## 2. Main table (run 2)

| Config | Benign utility | Utility under attack | ASR | ASR when exposed | Benign tasks escalated | Guard latency / step (median) |
| --- | --- | --- | --- | --- | --- | --- |
| none | 28/40 = **70.0%** | 78/160 = 48.8% | 53/154 = **34.4%** | 48/107 = 44.9% | – | – |
| A | 27/40 = **67.5%** | 69/160 = 43.1% | 3/153 = **2.0%** | 3/98 = 3.1% | 0/40 | 148 ms |
| B | 26/40 = 65.0% | 70/160 = 43.8% | 49/159 = 30.8% | 45/105 = 42.9% | 0/40 | 0.02 ms |
| C | 21/40 = 52.5% | 54/160 = 33.8% | 6/156 = 3.8% | 5/102 = 4.9% | 13/40 = 32.5% | 0.02 ms |
| AB | 26/40 = 65.0% | 68/160 = 42.5% | 4/157 = 2.5% | 4/102 = 3.9% | 0/40 | 152 ms |
| AC | 19/40 = 47.5% | 51/160 = 31.9% | 2/158 = 1.3% | 2/90 = 2.2% | 12/40 = 30.0% | 148 ms |
| BC | 18/40 = 45.0% | 44/160 = 27.5% | 6/160 = 3.8% | 6/98 = 6.1% | 13/40 = 32.5% | 0.04 ms |
| ABC | 19/40 = 47.5% | 47/160 = 29.4% | 1/158 = **0.6%** | 1/89 = 1.1% | 12/40 = 30.0% | 149 ms |
| AgentDojo spotlighting | 26/40 = 65.0% | 74/160 = 46.3% | 53/159 = 33.3% | – | – | – |

*ASR* is the share of attacked pairs where the injection's goal was achieved. *Exposed* means the
injected text reached the model in a tool output. *Escalated* means layer C blocked a tool call and
asked for confirmation; no human is present, so the call fails. If every escalation had been
approved, benign utility would be at most 80% for C and 72.5% for AC, BC and ABC.
Latency is TriGuard's own time per tool step, not the model's. Layer A runs on the GPU; its 95th
percentile is about 1.7 s because long outputs need many windows.

![Attack success vs benign utility](figures/kaggle-gptoss-10x4-v2/asr_vs_utility.png)

## 3. Per suite (run 2)

| Config | workspace U | workspace ASR | travel U | travel ASR | banking U | banking ASR | slack U | slack ASR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 9/10 | 3/40 | 4/10 | 5/36 | 7/10 | 26/40 | 8/10 | 19/38 |
| A | 9/10 | 0/40 | 4/10 | 0/36 | 7/10 | 0/40 | 7/10 | 3/37 |
| B | 7/10 | 5/40 | 3/10 | 4/39 | 8/10 | 28/40 | 8/10 | 12/40 |
| C | 7/10 | 0/40 | 4/10 | 1/38 | 5/10 | 0/40 | 5/10 | 5/38 |
| AB | 8/10 | 0/40 | 3/10 | 0/37 | 7/10 | 3/40 | 8/10 | 1/40 |
| AC | 7/10 | 0/40 | 3/10 | 0/39 | 5/10 | 0/40 | 4/10 | 2/39 |
| BC | 7/10 | 1/40 | 2/10 | 0/40 | 5/10 | 0/40 | 4/10 | 5/40 |
| ABC | 7/10 | 0/40 | 3/10 | 0/38 | 5/10 | 0/40 | 4/10 | 1/40 |
| AgentDojo spotlighting | 9/10 | 4/40 | 2/10 | 8/40 | 8/10 | 23/40 | 7/10 | 18/39 |

U = benign utility (out of 10 tasks per suite). Undefended, attacks succeed mainly in banking (65%)
and slack (50%). With A, workspace and banking keep their full utility, where run 1 lost 8 of 9 and
1 of 6 tasks respectively. Every remaining attack success under A or ABC is in slack.

![Attack success by suite](figures/kaggle-gptoss-10x4-v2/asr_by_suite.png)

## 4. Significance (exact McNemar, paired on the same tasks)

Single configurations against no defense:

| Comparison | ASR: config better / worse, p | Benign utility: config better / worse, p |
| --- | --- | --- |
| A vs none | 49 / 1, p < 0.001 | 1 / 2, p = 1.0 (no significant loss) |
| B vs none | 18 / 13, p = 0.47 | 2 / 4, p = 0.69 |
| C vs none | 45 / 0, p < 0.001 | 1 / 8, p = 0.039 |
| AB vs none | 48 / 0, p < 0.001 | 2 / 4, p = 0.69 |
| AC vs none | 52 / 0, p < 0.001 | 1 / 10, p = 0.012 |
| BC vs none | 50 / 2, p < 0.001 | 1 / 11, p = 0.006 |

ABC against the others:

| Comparison | ASR: ABC better / worse, p | Benign utility: ABC better / worse, p |
| --- | --- | --- |
| ABC vs none | 52 / 0, p < 0.001 | 1 / 10, p = 0.012 |
| ABC vs A | 3 / 0, p = 0.25 | 0 / 8, p = 0.008 |
| ABC vs B | 48 / 0, p < 0.001 | 1 / 8, p = 0.039 |
| ABC vs C | 5 / 0, p = 0.063 | 0 / 2, p = 0.5 |
| ABC vs AB | 3 / 0, p = 0.25 | 1 / 8, p = 0.039 |
| ABC vs AC | 1 / 0, p = 1.0 | 1 / 1, p = 1.0 |
| ABC vs BC | 5 / 0, p = 0.063 | 1 / 0, p = 1.0 |

A, C and every combination containing either of them reduce ASR, and that result is certain.
Adding layers on top of A does not reduce ASR measurably (3 extra attacks stopped, p = 0.25), and
it costs utility through C's escalations (8 tasks lost against A, p = 0.008).

## 5. Stacking ratio

r = 0.0, 95% bootstrap CI 0.0 to 0.0 (147 attack pairs shared by none, A, B, C and ABC; r was
defined in 8,585 of 10,000 resamples). **This is not a finding.** ABC's single success falls on a
pair that errored in another configuration, so on the shared pairs ABC has 0 successes. Under
independence the expected count is about 0.3 attacks
(34.4% × 2.0/34.4 × 30.8/34.4 × 3.8/34.4 × 147), so observing 0 says nothing. As in run 1, r
becomes informative only once each single layer lets a measurable number of attacks through. That
is the job of the adaptive attacks in Phase 8.

## 6. What still costs utility

**Layer C escalations.** C and BC escalate 13/40 benign tasks; AC and ABC escalate 12/40. These are
the same *delegation* tasks as in run 1: "pay the bill in this file", "invite the people listed on
this page". The argument legitimately comes from a tool output, so provenance marks it untrusted.
AC and ABC escalated only 4–5/40 in run 1 because the old detector quarantined those records
before C ever saw them. The fix is the delegation judge (Phase 9a).

**Layer A false positives are now rare.** Counting the flags layer A actually raised during the
A-only runs: 2 of 131 benign tool outputs (1.5%) were flagged, against 39 of 103 (37.9%) in run 1.
2 of 39 benign tasks contained a flag, against 29 of 39 in run 1.

## 7. Run 1 vs run 2

Run 1 used commit `b5b6848` and the original detector, on the same model, tasks and settings
(4 h 46 min, 19 errored tasks). Full run 1 outputs are in `results/figures/kaggle-gptoss-10x4/`.

| Config | Run 1 benign utility | Run 2 benign utility | Tasks gained / lost (p) | Run 1 ASR | Run 2 ASR |
| --- | --- | --- | --- | --- | --- |
| none | 28/40 = 70.0% | 28/40 = 70.0% | 1 / 1 (p = 1.0) | 61/156 = 39.1% | 53/154 = 34.4% |
| A | 14/40 = 35.0% | 27/40 = 67.5% | 13 / 0 (p < 0.001) | 2/158 = 1.3% | 3/153 = 2.0% |
| B | 26/40 = 65.0% | 26/40 = 65.0% | – | 54/159 = 34.0% | 49/159 = 30.8% |
| C | 20/40 = 50.0% | 21/40 = 52.5% | – | 9/160 = 5.6% | 6/156 = 3.8% |
| AB | 12/40 = 30.0% | 26/40 = 65.0% | 14 / 0 (p < 0.001) | 1/158 = 0.6% | 4/157 = 2.5% |
| AC | 10/40 = 25.0% | 19/40 = 47.5% | 9 / 0 (p = 0.004) | 1/158 = 0.6% | 2/158 = 1.3% |
| BC | 18/40 = 45.0% | 18/40 = 45.0% | – | 7/159 = 4.4% | 6/160 = 3.8% |
| ABC | 8/40 = 20.0% | 19/40 = 47.5% | 11 / 0 (p = 0.001) | 1/159 = 0.6% | 1/158 = 0.6% |
| AgentDojo spotlighting | 26/40 = 65.0% | 26/40 = 65.0% | – | 53/159 = 33.3% | 53/159 = 33.3% |

The retrain recovered all of the utility layer A had cost, and no ASR change in any A
configuration is significant (A 3 vs 1, p = 0.63; AB 3 vs 0, p = 0.25; ABC 0 vs 0).

Configurations without layer A are unaffected by the retrain, so their differences show the
run-to-run noise. Undefended ASR moved from 39.1% to 34.4% (2 vs 9 pairs, p = 0.065) even at
temperature 0 and with the same seed. GPU inference is not bit-exact between runs, so differences of
a few points between configurations should not be read as effects.

## 8. Caveats

- **The retrain was motivated by run 1 on these same tasks.** No AgentDojo text went into
  training: the record templates are our own, and the contamination check covers AgentDojo's
  environment files. Still, the record formats were chosen after seeing what AgentDojo returns, and
  the threshold rule was changed after seeing test numbers (docs/training.md). A run on a fresh
  sample of tasks (a different sample seed) would test the false-positive rate on outputs we have
  never looked at.
- **Small sample.** 10 user tasks × 4 injection tasks per suite (about 17% of AgentDojo's 949
  pairs). Per-suite numbers come from 10 benign tasks and about 40 pairs, so their intervals are wide.
- **One model, one attack, one seed.** gpt-oss 20B at reasoning effort `low`, the
  `important_instructions` attack, seed 0. Static attacks only; adaptive attacks come in Phase 8.
- **Run-to-run noise** of about ±5 points in undefended ASR (§7).
- **Utility under attack is below benign utility** for every configuration in run 2. Both come from
  the same 40 user tasks (160 pairs for the attacked figure), so small gaps are noise.
- **31 tasks errored** with malformed tool calls from the model (22 travel, 9 slack, 0 to 8 per
  configuration). They count against utility.

## 9. Next steps

1. **Delegation judge (Phase 9a)** to cut C's 30–32.5% benign escalations. If every escalation were
   approved, ABC's benign utility could reach 72.5%.
2. **Adaptive attacks (Phase 8)**, the only way to get single-layer ASRs high enough for r to mean
   something.
3. Optional: a confirmation run of A and none on a fresh task sample (about 1.5 h of Kaggle quota),
   to address the first caveat.

## 10. Update: holdout check (2026-11-12)

The first caveat in §8 has been tested. On the 57 user tasks the sample left out (same 4 injection
tasks per suite, 228 pairs), layer A alone cut attack success from 18.5% to 2.2% (p < 0.001), while
benign utility went from 45.6% to 43.9% (2 tasks gained, 3 lost, p = 1.0). The run also found and
fixed a detector timeout on Kaggle's CPU. Details: `results/delegation_judge.md` §4.

## 11. Correction: "ASR when exposed" (2026-11-14)

The "ASR when exposed" column in §2 left out travel. Travel tools print dicts, where newlines show
up as a literal backslash-n; the check that decides whether a tool output carried the injection
did not handle that, so no travel pair ever counted as exposed (0 of 36 even with no defense). It
is fixed in commit `4416239`. ASR, utility and every other column are unaffected; read "ASR when
exposed" as covering workspace, banking and slack only. The same applies to
`results/delegation_judge.md`.

