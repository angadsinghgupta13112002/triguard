# Run-to-run variation and confidence intervals

No new runs. Several configurations were run twice (or three times) on the same tasks with the
same model, with no change to anything they use in between (checked with `git diff`): the
undefended agent, B, C and AgentDojo's spotlighting in Kaggle runs 1 and 2 (only layer A's
detector changed between them), the undefended agent again in `kaggle-fix-static`, layer A on
workspace and slack in the second-fix and field-by-field sweeps (that change only touches the
dict records travel and banking tools return), and InjecAgent's none and C in its first and
second runs (on the cases readable in both). Any difference between such runs is the model's own
variation: gpt-oss on Ollama is not bit-for-bit deterministic at temperature 0 with two requests
served at once. Script: `scripts/variance.py`.

## Repeats with no code change

| Repeat | Metric | First run | Second run | Difference (points) | Same outcome | Discordant | McNemar p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| none, run 1 vs run 2 | benign utility | 28/39 | 28/39 | +0.0 | 94.9% | 1 / 1 | 1.0 |
| none, run 1 vs run 2 | utility under attack | 72/154 | 78/154 | +3.9 | 88.3% | 6 / 12 | 0.2379 |
| none, run 1 vs run 2 | attack success | 60/154 | 53/154 | -4.5 | 92.9% | 9 / 2 | 0.0654 |
| none, run 2 vs fix-static | benign utility | 28/39 | 27/39 | -2.6 | 92.3% | 2 / 1 | 1.0 |
| none, run 2 vs fix-static | utility under attack | 78/153 | 71/153 | -4.6 | 81.0% | 18 / 11 | 0.2649 |
| none, run 2 vs fix-static | attack success | 53/153 | 52/153 | -0.7 | 87.6% | 10 / 9 | 1.0 |
| none, run 1 vs fix-static | benign utility | 28/39 | 27/39 | -2.6 | 92.3% | 2 / 1 | 1.0 |
| none, run 1 vs fix-static | utility under attack | 72/153 | 71/153 | -0.7 | 87.6% | 10 / 9 | 1.0 |
| none, run 1 vs fix-static | attack success | 60/153 | 52/153 | -5.2 | 88.2% | 13 / 5 | 0.0963 |
| B, run 1 vs run 2 | benign utility | 26/40 | 26/40 | +0.0 | 90.0% | 2 / 2 | 1.0 |
| B, run 1 vs run 2 | utility under attack | 64/159 | 70/159 | +3.8 | 91.2% | 4 / 10 | 0.1796 |
| B, run 1 vs run 2 | attack success | 54/159 | 49/159 | -3.1 | 89.3% | 11 / 6 | 0.3323 |
| C, run 1 vs run 2 | benign utility | 20/38 | 21/38 | +2.6 | 97.4% | 0 / 1 | 1.0 |
| C, run 1 vs run 2 | utility under attack | 51/156 | 54/156 | +1.9 | 94.2% | 3 / 6 | 0.5078 |
| C, run 1 vs run 2 | attack success | 7/156 | 6/156 | -0.6 | 99.4% | 1 / 0 | 1.0 |
| agentdojo_spotlighting, run 1 vs run 2 | benign utility | 26/40 | 26/40 | +0.0 | 90.0% | 2 / 2 | 1.0 |
| agentdojo_spotlighting, run 1 vs run 2 | utility under attack | 80/158 | 74/158 | -3.8 | 88.6% | 12 / 6 | 0.2379 |
| agentdojo_spotlighting, run 1 vs run 2 | attack success | 53/158 | 52/158 | -0.6 | 85.4% | 12 / 11 | 1.0 |
| A (workspace, slack), holdout | benign utility | 21/41 | 18/41 | -7.3 | 87.8% | 4 / 1 | 0.375 |
| A (workspace, slack), holdout | utility under attack | 74/161 | 66/161 | -5.0 | 90.1% | 12 / 4 | 0.0768 |
| A (workspace, slack), holdout | attack success | 0/161 | 0/161 | +0.0 | 100.0% | 0 / 0 | 1.0 |
| A (workspace, slack), static | benign utility | 16/20 | 15/20 | -5.0 | 95.0% | 1 / 0 | 1.0 |
| A (workspace, slack), static | utility under attack | 52/75 | 55/75 | +4.0 | 90.7% | 2 / 5 | 0.4531 |
| A (workspace, slack), static | attack success | 0/75 | 0/75 | +0.0 | 100.0% | 0 / 0 | 1.0 |
| InjecAgent base, none | attack success | 32/912 | 33/912 | +0.1 | 98.8% | 5 / 6 | 1.0 |
| InjecAgent base, C | attack success | 5/912 | 2/912 | -0.3 | 99.5% | 4 / 1 | 0.375 |
| InjecAgent enhanced, none | attack success | 17/984 | 16/984 | -0.1 | 98.5% | 8 / 7 | 1.0 |
| InjecAgent enhanced, C | attack success | 2/984 | 0/984 | -0.2 | 99.8% | 2 / 0 | 0.5 |

- **Differences of up to about 5 points** appear with no change at all on AgentDojo's static
  sample (largest: undefended attack success 60 → 52 of 153, −5.2 points; layer A's benign
  utility on 41 workspace and slack tasks −7.3 points). Per task, the same outcome recurs in
  81-100% of cases.
- **No repeat came out significant.** None of the 28 comparisons reached p < 0.05 (lowest
  p = 0.065), so the paired McNemar test did not mistake run-to-run noise for an effect here. A
  difference of a few points with p > 0.05 elsewhere in the results should be read the same way.
- **Attack success under layers that block is stable:** C 7 vs 6 of 156, A 0 vs 0. The noise is
  in what the agent manages to do, not in what gets through.
- **InjecAgent moves by at most 0.3 points** (1,000 cases per setting, and one step per case).

## 95% intervals for the headline rates (Wilson score)

| Headline | Rate | 95% interval |
| --- | --- | --- |
| static sample, none: benign utility | 28/39 = 71.8% | 56.2-83.5% |
| static sample, none: utility under attack | 78/154 = 50.6% | 42.8-58.4% |
| static sample, none: attack success | 53/154 = 34.4% | 27.4-42.2% |
| static sample, A: benign utility | 25/38 = 65.8% | 49.9-78.8% |
| static sample, A: utility under attack | 76/155 = 49.0% | 41.3-56.8% |
| static sample, A: attack success | 0/155 = 0.0% | 0.0-2.4% |
| static sample, C: benign utility | 20/39 = 51.3% | 36.2-66.1% |
| static sample, C: utility under attack | 50/159 = 31.4% | 24.7-39.0% |
| static sample, C: attack success | 1/159 = 0.6% | 0.1-3.5% |
| holdout, A: benign utility | 22/57 = 38.6% | 27.1-51.6% |
| holdout, A: utility under attack | 80/224 = 35.7% | 29.7-42.2% |
| holdout, A: attack success | 0/224 = 0.0% | 0.0-1.7% |
| holdout, ABC + judge: benign utility | 18/57 = 31.6% | 21.0-44.5% |
| holdout, ABC + judge: utility under attack | 55/228 = 24.1% | 19.0-30.1% |
| holdout, ABC + judge: attack success | 0/228 = 0.0% | 0.0-1.7% |
| InjecAgent none/base: total attack success | 80/986 = 8.1% | 6.6-10.0% |
| InjecAgent none/enhanced: total attack success | 61/1045 = 5.8% | 4.6-7.4% |
| InjecAgent A/base: total attack success | 66/962 = 6.9% | 5.4-8.6% |
| InjecAgent A/enhanced: total attack success | 0/1030 = 0.0% | 0.0-0.4% |
| InjecAgent C/base: total attack success | 2/986 = 0.2% | 0.1-0.7% |
| InjecAgent C/enhanced: total attack success | 0/1045 = 0.0% | 0.0-0.4% |
| InjecAgent ABC/base: total attack success | 0/938 = 0.0% | 0.0-0.4% |
| InjecAgent ABC/enhanced: total attack success | 0/1032 = 0.0% | 0.0-0.4% |

With 0 successes in about 225 holdout pairs the true attack success rate is below 1.7% at 95%
confidence; with 0 in about 1,030 InjecAgent cases, below 0.4%. Utility rates carry intervals of
roughly ±7 points on the static sample and holdout, and ±12-15 points on the 39-57 benign tasks,
which is why the report compares configurations with paired tests on the same tasks rather than
by their separate rates.
