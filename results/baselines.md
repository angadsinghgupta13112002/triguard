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

Pending: Kaggle sweep `kaggle-baselines`.
