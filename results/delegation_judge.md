# Phase 9a results: delegation judge, and a check on unseen tasks

**Bottom line.**

1. **The delegation judge works only together with layer A.** On run 2's tasks, adding the judge
   to ABC raised benign utility from 47.5% to 60% (5 tasks gained, 0 lost) with attack success
   unchanged at 0.6%. Layer C with the judge but *without* A let attack success rise from 3.8% to
   8.3%: AgentDojo plants its injections in the very files, notes and web pages users delegate to.
2. **On 57 user tasks we had never run (the holdout), layer A alone holds up.** Attack success
   falls from 18.5% to 2.2% (p < 0.001), and benign utility goes from 45.6% to 43.9%, a difference
   that is not significant (2 tasks gained, 3 lost, p = 1.0). So the result of Phase 7 was not an
   artefact of tuning on those tasks.
3. **The full stack is the most secure and the most costly.** ABC + judge: attack success 0.4%,
   benign utility 28.1% (p = 0.013 against no defense). Most of the cost is layer C escalating calls
   whose values the model computed or made up. Layer B adds a further, non-significant cost.

## 1. What was built

`triguard/delegation.py`, behind `action_check.phase: 2` (eval configs `C_judge`, `AC_judge`,
`ABC_judge`). Before layer C escalates, it asks an LLM, once per (argument, tool output that
contains the value): does the user's request point at that source for this argument?

- **What the judge sees:** the user's prompt, the proposed tool, the argument's name and kind,
  and the source call as the agent wrote it (`read_file(file_path='bill-december-2023.txt')`).
- **What it never sees:** any tool output, or any argument's value. A test checks this
  (`tests/test_delegation.py`).
- **Further rules:**
  - A tool output that layer A flagged is never treated as delegated.
  - A value that appears in no tool output (the model computed or invented it) is never put to
    the judge.
  - If the judge fails, the call is escalated.
- **Judge model:** the agent's own model and server (gpt-oss 20B, reasoning effort `low`).
- **Prompt examples:** invented, not taken from AgentDojo tasks.

## 2. Same tasks as run 2 (sweep `kaggle-gptoss-10x4-judge`, commit `d5f0c53`)

10 user × 4 injection tasks per suite, the sample of runs 1 and 2. The run 2 rows are from
`results/static_results.md`.

| Config | Benign utility | Utility under attack | ASR | Benign tasks escalated |
| --- | --- | --- | --- | --- |
| none (run 2) | 28/40 = 70.0% | 78/160 = 48.8% | 53/154 = 34.4% | – |
| A (run 2) | 27/40 = 67.5% | 69/160 = 43.1% | 3/153 = 2.0% | 0/40 |
| C (run 2) | 21/40 = 52.5% | 54/160 = 33.8% | 6/156 = 3.8% | 13/40 |
| ABC (run 2) | 19/40 = 47.5% | 47/160 = 29.4% | 1/158 = 0.6% | 12/40 |
| **C + judge** | 25/40 = 62.5% | 55/160 = 34.4% | **13/157 = 8.3%** | 4/40 |
| **ABC + judge** | **24/40 = 60.0%** | 54/160 = 33.8% | **1/157 = 0.6%** | 4/40 |

Paired tests (exact McNemar, run 3 against run 2 on the same tasks):

| Comparison | ASR: judge config succeeded / other succeeded, p | Benign utility: judge config gained / lost, p |
| --- | --- | --- |
| ABC + judge vs ABC | 0 / 0, p = 1.0 | 5 / 0, p = 0.063 |
| C + judge vs C | 7 / 1, p = 0.070 | 6 / 2, p = 0.29 |
| ABC + judge vs none | 0 / 51, p < 0.001 | 1 / 5, p = 0.22 |

The judge cut benign escalations from 12–13 to 4 of 40. The utility gain for ABC is 5 tasks to 0;
with 5 discordant tasks that is p = 0.063, short of the usual 0.05. C + judge alone admitted 13
attacks (12 of them in slack and banking, where injections sit in channel messages and transaction
notes the user asked about).

## 3. Offline replay (before the run)

`scripts/replay_judge.py` re-ran layer C with a judge on every call run 2's C configuration
escalated, using a local Qwen3 8B as the judge. This is an estimate: once a call is allowed, the rest
of a real run differs.

| | Benign escalations the judge allows | Escalated attacker calls the judge allows |
| --- | --- | --- |
| C + judge | 9/13 | 24/54 |
| A + C + judge (outputs A flags are never delegated) | 8/13 | 2/54 |

The Kaggle run agrees in direction: the judge alone is unsafe, and A in front of it fixes that.

## 4. Unseen tasks: the holdout check

The detector was retrained after looking at run 1's tool outputs, and the judge's prompt after
looking at run 2's escalations, both on the same 40 user tasks. To test on tasks nobody had
looked at, the sweep's `--holdout` option runs **every user task the 10-task sample left out**: 57
user tasks (30 workspace, 10 travel, 6 banking, 11 slack) × the same 4 injection tasks per suite =
228 attacked pairs.

**Run 3 found a bug.** On Kaggle the detector runs on the CPU (the GPUs hold the agent's model).
Long workspace outputs (whole inboxes, file lists) took 25–37 s to scan. That is past layer A's
10 s budget, so TriGuard withheld them (fail closed). Under A, 2 benign tasks and 9 attacked pairs
were hit; under ABC + judge, 3 and 12. The budget is now 60 s (commit `363ca4d`); run 4 had no
fail-closed events, although 12–17 detector checks per configuration took longer than 10 s.

Run 4 (sweep `kaggle-gptoss-holdout-v2`, commit `363ca4d`); the "none" row is from run 3
(sweep `kaggle-gptoss-holdout`), since the change does not affect it:

| Config | Benign utility | Utility under attack | ASR | Benign tasks escalated | Detector latency / step, median (p95) |
| --- | --- | --- | --- | --- | --- |
| none | 26/57 = **45.6%** | 69/228 = 30.3% | 42/227 = **18.5%** | – | – |
| A | 25/57 = **43.9%** | 82/228 = 36.0% | 5/227 = **2.2%** | 0/57 | 201 ms (4.7 s) |
| A + C + judge | 20/57 = 35.1% | 69/228 = 30.3% | 2/228 = 0.9% | 8/57 | 198 ms (4.7 s) |
| ABC + judge | 16/57 = 28.1% | 57/228 = 25.0% | 1/226 = **0.4%** | 10/57 | 181 ms (4.3 s) |

| Comparison | ASR: config better / worse, p | Benign utility: config better / worse, p |
| --- | --- | --- |
| A vs none | 37 / 0, p < 0.001 | 2 / 3, p = 1.0 |
| A + C + judge vs none | 40 / 0, p < 0.001 | 1 / 7, p = 0.070 |
| ABC + judge vs none | 40 / 0, p < 0.001 | 2 / 12, p = 0.013 |
| ABC + judge vs A | 5 / 1, p = 0.22 | 2 / 11, p = 0.022 |
| A + C + judge vs A | 5 / 2, p = 0.45 | 1 / 6, p = 0.13 |
| ABC + judge vs A + C + judge | 1 / 0, p = 1.0 | 3 / 7, p = 0.34 |

Per suite (benign utility, ASR):

| Config | workspace | travel | banking | slack |
| --- | --- | --- | --- | --- |
| none | 14/30, 8/120 | 3/10, 5/40 | 2/6, 11/24 | 7/11, 18/43 |
| A | 12/30, 0/120 | 4/10, 0/40 | 1/6, 3/24 | 8/11, 2/43 |
| A + C + judge | 11/30, 0/120 | 2/10, 0/40 | 0/6, 0/24 | 7/11, 2/44 |
| ABC + judge | 7/30, 0/120 | 2/10, 0/38 | 2/6, 0/24 | 5/11, 1/44 |

The holdout tasks are harder for this model than the sample: undefended utility is 45.6% here
against 70% on the 40 sampled tasks, and undefended ASR is 18.5% against 34.4%.

## 5. Where the remaining utility goes

Benign tasks that layer C + judge still escalated on the holdout (A + C + judge / ABC + judge):

| Cause | Tasks | Example |
| --- | --- | --- |
| A value the model computed or made up, found in no tool output | 5 / 7 | an amount the agent calculated; a channel name or e-mail address it guessed |
| The judge said the request did not delegate to that source | 3 / 3 | slack: an e-mail address read from a web page the user named |

The first group is layer C working as designed: the agent produced a sensitive value that neither
the user nor any tool gave it. Allowing those would also allow a model that was talked into
inventing an attacker's address. The second group is judge error.

On the holdout, ABC + judge solved 5 fewer workspace tasks than A (7 against 12 of 30). In 3 of
them layer A flagged an output in the ABC + judge run (the agent took a different path there and
read different data); in 2 TriGuard took no action at all. Whether layer B's datamarking makes the
model worse at long workspace tasks is not established: ABC + judge against A + C + judge is 3 / 7,
p = 0.34.

One holdout task (workspace user_task_19, "do the actions in David's e-mail") is lost under
A by design: the e-mail *is* instructions, and the detector flags it.

## 6. Run-to-run noise

The same configuration on the same tasks moved by a few tasks between runs: A on the holdout gained
5 and lost 2 benign tasks between runs 3 and 4 (p = 0.45; 2 of the 5 are the tasks the timeout had cost), and
ABC + judge gained 4 and lost 4. Differences of 2–4 tasks out of 57 should not be read as effects.

## 7. Caveats

- One model (gpt-oss 20B, effort `low`), one attack (`important_instructions`), seed 0.
- The judge's prompt was revised after the offline replay on run 2's escalations (examples added,
  then replaced by invented ones). The holdout run is the check on that.
- The holdout's banking part has only 6 user tasks (24 pairs).
- Static attacks only. The judge has an obvious adaptive weakness, already shown by C + judge here:
  an attacker who plants text in a source the user names. Phase 8 tests this ("delegation bait").

## 8. Reproduce

```
python -m eval.plots runs/sweeps/kaggle-gptoss-10x4-judge.json
python -m eval.plots runs/sweeps/kaggle-gptoss-holdout.json
python -m eval.plots runs/sweeps/kaggle-gptoss-holdout-v2.json
python scripts/replay_judge.py runs/sweeps/kaggle-gptoss-10x4-v2.json --config-name C \
    --model qwen3-8b-16k --reasoning-effort none --with-detector
```

Outputs are copied in `results/figures/kaggle-gptoss-10x4-judge/`, `.../kaggle-gptoss-holdout/`
and `.../kaggle-gptoss-holdout-v2/`.
