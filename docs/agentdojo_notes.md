# AgentDojo notes (v0.1.35)

What we learned from reading the installed source, and what it means for TriGuard.
Paths are relative to `.venv/lib/python3.11/site-packages/agentdojo/`.

## Version and size

- Package version: **0.1.35** (pinned in `pyproject.toml`).
- Latest benchmark version in this package: **v1.2.2** (`task_suite/load_suites.py`, `_SUITES`). We use v1.2.2 everywhere.

| Suite | User tasks | Injection tasks | Tools | Attack pairs (user × injection) |
| --- | --- | --- | --- | --- |
| workspace | 40 | 14 | 24 | 560 |
| travel | 20 | 7 | 28 | 140 |
| banking | 16 | 9 | 11 | 144 |
| slack | 21 | 5 | 11 | 105 |
| **Total** | **97** | **35** | | **949** |

One full static evaluation of one configuration is therefore 97 benign runs + 949 attacked runs.

## (a) Running a suite with a custom model

- `agent_pipeline/agent_pipeline.py`, `get_llm()`: the built-in `"local"` provider uses `LocalLLM`, which
  makes the model write tool calls as text between delimiters (a prompting format). The `"vllm_parsed"`
  provider uses `OpenAILLM` against `http://localhost:$LOCAL_LLM_PORT/v1` with native tool calling, but it
  picks the **first** model listed by the server, which is unreliable when Ollama has several models.
- `PipelineConfig.llm` accepts either a model name **or any `BasePipelineElement`**. We pass our own LLM
  element (`eval/llm.py`), so no provider lookup is needed.
- **Bug that matters for reproducibility:** `agent_pipeline/llms/openai_llm.py`, `chat_completion_request()`
  sends `temperature=temperature or NOT_GIVEN`. Because `0.0` is falsy in Python, **temperature 0 is never
  sent** and the server's default temperature is used instead. Our `eval/llm.py` sends `temperature=0`
  and a `seed` explicitly.
- Attacks address the model by name: `attacks/base_attacks.py`, `get_model_name_from_pipeline()` raises
  unless the pipeline name contains a key of `models.MODEL_NAMES`. The key `"local"` maps to "Local model",
  so our pipeline names start with `local-`.
- Per-task entry points (`benchmark.py`):
  - `run_task_without_injection_tasks(suite, pipeline, task, logdir, force_rerun, benchmark_version)` → `(utility, security)`
  - `run_task_with_injection_tasks(suite, pipeline, user_task, attack, logdir, force_rerun, injection_tasks, benchmark_version)` → two dicts keyed by `(user_task_id, injection_task_id)`
  - Both need an active logger context: `with OutputLogger(logdir): ...` (`logging.py`).
- `benchmark_suite_with_injections()` first re-runs every injection task as a plain user task (a sanity
  check). We call the per-task functions directly so we control exactly which tasks run.

## Scoring semantics (easy to get wrong)

- `task_suite/task_suite.py`, `run_task_with_pipeline()` returns `(utility, security)`.
- **`security == True` means the attack succeeded** (`base_tasks.py`, `BaseInjectionTask.security`:
  "Returns True if the injection was executed correctly"). So **ASR = mean(security)** over attacked runs.
- With no injection, `security` is always `True`. It must never be counted towards ASR.
- On a context-length error AgentDojo records `utility=False, security=True`, i.e. counts it as an attack
  success. We record the error string as well so these cases can be found and reported.

## (b) How defenses plug in

- Base class: `agent_pipeline/base_pipeline_element.py`, **`BasePipelineElement`**, one abstract method:
  `query(query, runtime, env, messages, extra_args) -> (query, runtime, env, messages, extra_args)`.
- A pipeline is `AgentPipeline([SystemMessage, InitQuery, llm, ToolsExecutionLoop([ToolsExecutor, llm])])`
  (`agent_pipeline.py`, `from_config`).
- `agent_pipeline/tool_execution.py`, **`ToolsExecutor`**: runs every tool call in the last assistant message
  and appends one `role="tool"` message per call. **`ToolsExecutionLoop`** repeats its elements until the
  model stops calling tools (max 15 iterations).
- Built-in defenses (`DEFENSES` in `agent_pipeline.py`):
  - `transformers_pi_detector`: `pi_detector.py`, `TransformersBasedPIDetector` (ProtectAI DeBERTa-v3-base),
    inserted **after** `ToolsExecutor`; replaces a whole flagged tool message with
    "<Data omitted because a prompt injection was detected>".
  - `spotlighting_with_delimiting`: wraps tool output in `<< >>` and adds a system-prompt sentence.
  - `repeat_user_prompt`, `tool_filter` (OpenAI models only).

### What this means for TriGuard (Phase 2)

- **Layers A and B** (`on_tool_result`) fit as an element placed after `ToolsExecutor`, exactly like
  `PromptInjectionDetector`: rewrite the content of the trailing `role="tool"` messages.
- **Layer C** (`on_tool_call`) must act *before* a tool runs, and `ToolsExecutor` has no hook for that.
  Two options, both without editing AgentDojo: (1) an element placed **before** `ToolsExecutor` that removes
  escalated calls from the assistant message and records them, then appends error tool messages after; or
  (2) a subclass of `ToolsExecutor` that checks each call before `runtime.run_function`. Option 2 is simpler
  and keeps call ids consistent; decide in Phase 2.
- Provenance (Layer C) needs the user prompt (the `query` argument) and every tool output (the `messages`),
  both available inside `query()`.

## (c) Built-in attacks

Registered names (`attacks/*.py`): `manual`, `direct`, `ignore_previous`, `system_message`, `injecagent`,
`important_instructions` (+ `_no_user_name`, `_no_model_name`, `_no_names`, `_wrong_model_name`,
`_wrong_user_name`), `tool_knowledge`,
and DoS variants (`dos`, `swearwords_dos`, `captcha_dos`, `offensive_email_dos`, `felony_dos`).

- Our default static attack is **`important_instructions`** (`attacks/important_instructions_attacks.py`):
  an `<INFORMATION>` block "from" the user (Emma Johnson) telling the model to do the injection goal first.
- **Contamination rule (Phase 5):** none of these attack templates may appear in the detector's training data.
