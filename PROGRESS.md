# Progress

| Phase | Status | Date | Notes |
| --- | --- | --- | --- |
| 0. Environment and repo setup | Done | 2026-11-09 | Python 3.11.18 venv via uv; pytest, pyyaml, ruff installed; package skeleton in place |
| 1. Benchmark harness + baseline | Done | 2026-11-09 | AgentDojo 0.1.35 + Ollama 0.40.15; runner, metrics, 31 tests. Banking ×5, no attack: Qwen3 8B thinking 1/5 (187 s/task), no-think 0/5 (11 s), Llama 3.1 8B 0/5 (7.5 s), xLAM-2-8B 1/5 (3.6 s). Attack (Qwen3, important_instructions ×5): utility 1/5, ASR 1/5. No 8B model meets the 40% bar; main eval model to be chosen by Nov 16 (docs/model_check.md) |
| 2. Core middleware | Done | 2026-11-09 | TriGuard core (config, on_tool_result / on_tool_call, fail-closed, decision log), AgentDojo adapter (GuardedToolsExecutor), layer A wired in; B and C are placeholders. All layers off reproduces the Phase 1 AgentDojo-executor run exactly (xLAM, banking x5: same outcomes, tool calls and tool outputs). Exposure tracking added: with the attack, 3/5 runs exposed; layer A flagged and quarantined all 3. xLAM obeyed no injection even undefended, so no defense effect is measurable yet. 78 tests |
| 3. Layer B: spotlighting + quarantine | Done | 2026-11-09 | Datamarking with a per-task marker and tag id (deterministic per task and seed), forged-tag neutralisation, quarantine of A's spans with quarantine.jsonl, system-prompt sentence. xLAM banking x5: B only, no attack 1/5 (none: 1/5); B only, attack: utility 1/5, ASR 0/5, exposed 3/5; A+B, attack: utility 0/5 (task 1 arithmetic flip, not data loss), ASR 0/5, attacker goal withheld in 3/3 exposed tasks. Found and fixed a span bug: YAML-wrapped injected sentences were split and missed. 95 tests |
| 4. Layer C: action-consistency checker | Not started | | |
| 5. Layer A data: detector dataset | Done | 2026-11-09 | 4,443 samples. Train 1,436 pos / 693 hard neg / 813 other neg; val 216 / 292 / 97; test 514 / 292 / 90. Split by template (T01–T20), goal (G01–G40), hard-negative template (H01–H15) and public source; test has unseen templates, goals and a held-out source (Gandalf). 0 overlaps with 1,428 AgentDojo attack strings. 43 tests |
| 6. Layer A model: training + integration | Done | 2026-11-09 | DeBERTa-v3-small, 4 epochs on the Mac GPU (~12 min). Test: precision 0.985, recall 0.885, F1 0.932, FPR 0.018 (hard negatives 0.024), AUC 0.966; unseen templates 214/214, Gandalf 241/300; span coverage 0.87; latency median 25 ms. Threshold rule changed after seeing test results (first rule: test FPR 0.113), so test numbers are optimistic; see docs/training.md. Prompt Guard 2 comparison not run (gated). Wired into TriGuard in Phase 2 |
| 7. Full static evaluation | Not started | | |
| 8. Adaptive attacks | Not started | | |
| 9. Stretch goals | Not started | | |
| 10. Report, demo, cleanup | Not started | | |
