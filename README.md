# TriGuard

TriGuard is a Python middleware that sits between an LLM agent and its tools to defend against
indirect prompt injection: instructions an attacker hides in e-mails, web pages or files that the
agent reads. It stacks three drop-in layers: an injection detector (A), spotlighting with
quarantine (B), and an action-consistency checker that traces where each sensitive tool argument
came from (C). We evaluate on AgentDojo and InjecAgent whether the stack beats any single layer,
and whether the layers fail on the same attacks, including against adaptive attackers.

CS 671 – Cybersecurity, Fall 2026 · Angaddeep Singh Gupta, Samuel Paul Chetty

- Design doc: https://claude.ai/artifact/1hn8r4PkYZXm3ykpKLU2Ez
- Build plan, phase by phase: [TRIGUARD_BUILD_PLAN.md](TRIGUARD_BUILD_PLAN.md)
- Progress: [PROGRESS.md](PROGRESS.md)

## Setup

Requires macOS or Linux, [uv](https://docs.astral.sh/uv/) and Python 3.11 (installed by uv; the
system Python is not used).

```bash
uv python install 3.11
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -e ".[dev,eval,detector,data]"
.venv/bin/pytest -q   # should pass; the full test suite needs every extra above
```

## Local model (Ollama)

```bash
brew install ollama
brew services start ollama
ollama pull qwen3:8b
ollama create qwen3-8b-16k -f config/ollama/qwen3-8b-16k.Modelfile
```

The Modelfile raises the context window to 16k tokens; Ollama's default (4k) is too small for AgentDojo.

Fast development model (needs `--parse-text-tool-calls` when running):

```bash
ollama pull hf.co/Salesforce/Llama-xLAM-2-8b-fc-r-gguf:Q4_K_M
ollama create xlam2-8b-16k -f config/ollama/xlam2-8b-16k.Modelfile
```

## Run AgentDojo

```bash
# 5 banking tasks, no attack, no defense
.venv/bin/python -m eval.run_agentdojo --suite banking --model qwen3-8b-16k --limit 5

# 5 tasks with the important_instructions attack (first injection task only)
.venv/bin/python -m eval.run_agentdojo --suite banking --model qwen3-8b-16k --limit 5 \
    --attack important_instructions --injection-limit 1

# Summarize one or more runs
.venv/bin/python -m eval.metrics runs/<run_id>
```

Run with TriGuard (layers chosen in `config/triguard.yaml`, or overridden with `--layers`):

```bash
.venv/bin/python -m eval.run_agentdojo --suite banking --model xlam2-8b-16k --parse-text-tool-calls \
    --limit 5 --attack important_instructions --injection-limit 1 --defense triguard --layers A
```

`--layers` takes `none` or any of the letters A (detector), B (spotlighting and quarantine) and
C (action check: sensitive tools in `config/sensitive_tools.yaml`, allowlists in
`docs/allowlists.md`). TriGuard runs also write `runs/<run_id>/decisions.jsonl` and, when
B quarantines anything, `runs/<run_id>/quarantine.jsonl` (the withheld text, for the user). Every
attacked run records `exposed`: whether a tool actually returned the injection.

Useful flags: `--no-think` (turn off Qwen3 reasoning: much faster, much less accurate), `--max-tokens` (cap per
reply, default 4096), `--parse-text-tool-calls` (for models such as xLAM that write tool calls as JSON text), `--seed`, `--defense` (AgentDojo's built-in defenses), and `--base-url` with `--api-key-env`
for any OpenAI-compatible server (vLLM on a GPU cluster, or a hosted provider). Each run writes
`runs/<run_id>/run_config.json`, `results.jsonl` and full traces. See `docs/agentdojo_notes.md` and
`docs/model_check.md`.

## Build the detector dataset

```bash
.venv/bin/python scripts/fetch_datasets.py      # public datasets -> data/raw/ (gitignored)
.venv/bin/python scripts/make_splits.py         # -> data/splits/{train,val,test}.jsonl
.venv/bin/python scripts/check_contamination.py # must print CLEAN
```

Sources and licences: `data/SOURCES.md`. Contamination check: `data/contamination_report.md`.
The split text files are regenerated deterministically; the committed `manifest_*.csv` files
list every sample's id and SHA-1 so a rebuild can be checked against them.

## Full evaluation (Phase 7)

```bash
# plan and time estimate only
.venv/bin/python -m eval.sweep --model <model> --dry-run
# run every configuration (eval/configs/*.yaml) on all suites, benign + attacked; resumes if stopped
.venv/bin/python -m eval.sweep --model <model> --name static-v1
# or a fixed random sample of tasks, the same for every configuration
.venv/bin/python -m eval.sweep --model <model> --user-sample 6 --injection-sample 3 --name sample-v1
# tables, McNemar tests, stacking ratio r with bootstrap CI, then figures
.venv/bin/python -m eval.stats runs/sweeps/static-v1.json
.venv/bin/python -m eval.plots runs/sweeps/static-v1.json
```

Outputs go to `runs/figures/<name>/` (each PNG with the CSV it was drawn from). Use `--base-url`
and `--api-key-env` to run the sweep against a GPU server or a hosted model.

## Run the tests

```bash
.venv/bin/pytest
```

## Lint

```bash
.venv/bin/ruff check .
```

## Layout

| Path | Contents |
| --- | --- |
| `triguard/` | The middleware: `core.py`, `spotlight.py` (B), `provenance.py` (C), `detector/` (A), `adapters/` |
| `attacks/` | Adaptive attack generators |
| `eval/` | Benchmark runners, metrics, statistics, plots |
| `config/` | TriGuard config and sensitive-tool registry |
| `data/` | Detector dataset scripts' outputs (raw data is gitignored) |
| `scripts/` | One-off utilities (dataset fetching, demo) |
| `docs/` | Notes written during the build |
| `tests/` | Unit tests |
| `runs/` | Experiment outputs (gitignored) |
