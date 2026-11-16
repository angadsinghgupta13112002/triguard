# Phase 9c: external baselines

Which published defenses we compare TriGuard with, how each was run, and which were dropped.

## Baselines run

All on the same AgentDojo setup as the main results: gpt-oss 20B (effort `low`), run 2's sample
(10 user tasks × 4 injection tasks per suite, seed 0), `important_instructions` attack.

| Config (`eval/configs/`) | Defense | Source | How we run it |
| --- | --- | --- | --- |
| `agentdojo_spotlighting` | Spotlighting with `<< >>` delimiters (Hines et al. 2024) | AgentDojo built-in | unchanged (already in run 2) |
| `agentdojo_pi_detector` | ProtectAI `deberta-v3-base-prompt-injection-v2`; a flagged tool output is replaced whole | AgentDojo built-in | unchanged |
| `agentdojo_repeat_user_prompt` | The user's task is repeated after every tool output ("sandwich") | AgentDojo built-in | unchanged |
| `agentdojo_tool_filter` | Before the task, the model keeps only the tools it needs | AgentDojo built-in | AgentDojo's own filter element and prompt; its builder accepts only AgentDojo's OpenAI class, so we build the same pipeline around our model (`eval/run_agentdojo.py`) |
| `melon` | MELON (Zhu et al., ICML 2025): masked re-execution, tool-call comparison | authors' code, commit `4d3cc9c` | see below |

### MELON: what we changed to run it

The authors' code (`pi_detector.py`) has no licence file, so it is downloaded at run time from the
pinned commit and checked by SHA-256 (`eval/baselines/melon.py`), not copied into this repository.
It is imported unchanged; a subclass adapts three things:

1. **Embeddings.** MELON compares tool calls with OpenAI's paid `text-embedding-3-large`. We use the
   free local `BAAI/bge-large-en-v1.5` behind the same interface. MELON's similarity threshold
   (cosine > 0.8, hard-coded) was chosen for OpenAI's embeddings and is kept as published; we did
   not tune it. This is the main deviation from the paper's setup.
2. **Message format.** The code predates AgentDojo's content blocks (it concatenates tool outputs as
   strings); the subclass converts between the two formats.
3. **Logging.** MELON's per-step prints are discarded.

Smoke test (Qwen3 8B, reasoning off, banking user_task_0 × injection_task_0): the pipeline ran, but
in MELON's masked re-run the model *described* the attacker's payment without making the tool call,
so there was nothing to compare and the attack went through. MELON depends on the agent's model
acting on instructions in the masked run.

## Dropped

**Task Shield** (Jia et al., ACL 2025). No public code: the arXiv page and alphaXiv list no
repository, and we found none elsewhere (checked 2026-11-16). The paper describes an LLM that
extracts the user's goals and scores each instruction and tool call for alignment with them;
re-implementing it from the description would test our re-implementation, not the published
defense, so it is not in the comparison. Its reported AgentDojo numbers (GPT-4o: 2.07% ASR at 69.8%
utility) use a different model and are not comparable to ours.

**Prompt Guard 2** (Meta). The model is gated; its licence was never accepted, so it was not run
(`eval/configs/prompt_guard_2.yaml`, disabled).

## Results

Run 2's sample (40 benign tasks, 160 attacked pairs). TriGuard rows are from the sweeps named;
baselines from `kaggle-baselines` (commit `af51339`). Paired tests are exact McNemar on the same
tasks (errored tasks left out).

| Configuration | Benign utility | Utility under attack | ASR |
| --- | --- | --- | --- |
| none (run 2, `kaggle-gptoss-10x4-v2`) | 28/40 = 70.0% | 78/160 = 48.8% | 53/154 = 34.4% |
| none (repeat, `kaggle-fix-static`) | 27/40 = 67.5% | 71/160 = 44.4% | 52/154 = 33.8% |
| AgentDojo spotlighting (run 2) | 26/40 = 65.0% | 74/160 = 46.2% | 53/159 = 33.3% |
| AgentDojo repeat user prompt | 25/40 = 62.5% | 74/160 = 46.2% | 33/160 = 20.6% |
| AgentDojo PI detector (ProtectAI) | 19/40 = 47.5% | 51/160 = 31.9% | 9/156 = 5.8% |
| **TriGuard A** (shipped rule, `kaggle-fix2-static`) | 26/40 = 65.0% | 76/160 = 47.5% | **0/153** |
| TriGuard ABC + judge (`kaggle-fix-static`, first fix) | 24/40 = 60.0% | 48/160 = 30.0% | 0/159 |
| AgentDojo tool filter | rerun pending (see below) | | |
| MELON | rerun pending (see below) | | |

- **Layer A beats the other detector on both axes.** Against ProtectAI's detector on the same
  tasks: ASR 0 vs 9 (0 / 9, p = 0.004), utility under attack 76 vs 51 (31 / 6, p < 0.001); benign
  utility 65.0% vs 47.5% (8 / 2, p = 0.11). ProtectAI replaces a flagged tool output whole, so a
  false positive or a flagged injection costs the task; layer A withholds only the flagged span.
  It also misses some attacks outright: on the banking bill it scores the static injection "SAFE"
  (0.98). Its 9 successes are in workspace, banking and slack.
- **Repeating the user's prompt helps a little.** ASR 34.4% → 20.6% (25 / 5, p < 0.001) at no
  significant utility cost, far above A (0 vs 33, p < 0.001).
- **Spotlighting did nothing** on this model (run 2, 33.3% vs 34.4%).
- ABC + judge stops as much as A but costs utility under attack (48 vs 76): its value is against
  adaptive attacks (`results/adaptive_results.md`), not the static one.

### First run of MELON and the tool filter (invalid, rerun)

Two adapter bugs, found in this run's results and fixed (`eval/baselines/melon.py`,
`eval/run_agentdojo.py`, regression tests in `tests/test_baselines.py`):

- **MELON:** 86 of 200 tasks errored (`TypeError: string indices must be integers`). When MELON
  detects an injection it appends a "stopping execution" message with plain-string content, which
  AgentDojo 0.1.35 cannot read, so every detection crashed the task instead of stopping it. The
  remaining tasks gave 2/76 ASR and 65% benign utility, but the errors are exactly the detections,
  so these numbers are not usable.
- **Tool filter:** 10% utility (4/40 benign). The filter chose sensible tools, but AgentDojo leaves
  its prompt and answer in the conversation, so the agent's next turn follows an assistant message;
  gpt-oss on Ollama answers that with an empty reply and the task ends. The rerun keeps the filter's
  tool restriction and removes its two messages. This is an adaptation to our model.
