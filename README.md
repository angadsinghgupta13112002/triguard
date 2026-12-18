# TriGuard

TriGuard is a Python middleware that sits between an LLM agent and its tools to defend against
indirect prompt injection: instructions an attacker hides in e-mails, web pages or files that the
agent reads. It stacks three drop-in layers: an injection detector (A), spotlighting with
quarantine (B), and an action-consistency checker that traces where each sensitive tool argument
came from (C). We evaluate on AgentDojo whether the stack beats any single layer, and whether the
layers fail on the same attacks, including against adaptive attackers.

## Results at a glance

| Test | Result |
| --- | --- |
| AgentDojo, detector (layer A) alone | attacks obeyed fell from **34.4% to 2.0%**; normal tasks completed 67.5% vs 70% undefended |
| Adaptive attacks built to beat each layer | the full stack let through **1 of 398** |
| 57 tasks never looked at while building | **0 of 228** attacks got through (full stack with judge) |
| InjecAgent, and Qwen3 14B as a second agent model | **0%** attack success with the full stack |
| Cost | about **150 ms** per tool step; built and evaluated for **$0** on free tools |

The detector catches 93% of injections at a 1% false-alarm rate on held-out data, and removes
only the injected sentences, so the agent can still finish the user's task. Full numbers and
methods are in the reports below.

## Documents

- Report (APA, 5 pages): [Word](report/apa/TriGuard_report_APA.docx) and [PDF](report/apa/TriGuard_report_APA.pdf), built from [report/apa/report_apa.md](report/apa/report_apa.md) by `scripts/apa_report.py`
- Full technical report: [report/report.md](report/report.md) (also as [Word](report/report.docx) and [PDF](report/report.pdf))
- Final presentation: [presentation/TriGuard_final_presentation.pptx](presentation/TriGuard_final_presentation.pptx) (5 slides opening with a narrated attack video, 15 minutes, speaker notes included; script in [presentation/SPEAKER_SCRIPT.pdf](presentation/SPEAKER_SCRIPT.pdf))
- Results: [static](results/static_results.md), [delegation judge and holdout](results/delegation_judge.md),
  [adaptive attacks](results/adaptive_results.md), [detector](results/detector.md),
  [baselines](results/baselines.md), [InjecAgent](results/injecagent.md), [layer C blind spots](results/provenance.md), [variance](results/variance.md), [second model](results/second_model.md), [utility cost](results/utility_cost.md)

CS 671 – Cybersecurity, Fall 2026 · Angaddeep Singh Gupta, Samuel Paul Chetty

- Build plan, phase by phase: [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md)
- Progress log: [docs/PROGRESS.md](docs/PROGRESS.md)

## Team

- **Angaddeep Singh Gupta** ([@angadsinghgupta13112002](https://github.com/angadsinghgupta13112002)):
  the detector (layer A) and its dataset, the adaptive attacks and the stacking-ratio analysis.
- **Samuel Paul Chetty** ([@samuelpaul018](https://github.com/samuelpaul018)): the benchmark
  harness, the middleware and layers B and C, and the InjecAgent runs on his Kaggle account.

## Setup

Requires macOS or Linux, [uv](https://docs.astral.sh/uv/) and Python 3.11 (installed by uv; the
system Python is not used).

```bash
uv python install 3.11
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -e ".[dev,eval,detector,data]"
.venv/bin/pytest -q   # should pass; the full test suite needs every extra above
```

### Trained detector

Layer A and the live demo need the trained detector, which is too large for the repository. Download
it from the [v1.2 release](https://github.com/angadsinghgupta13112002/triguard/releases/tag/v1.2)
(about 410 MB) and unzip it into `checkpoints/`, where `config/triguard.yaml` expects it:

```bash
mkdir -p checkpoints
curl -L -o detector.zip https://github.com/angadsinghgupta13112002/triguard/releases/download/v1.2/triguard-detector-20261110-224151.zip
unzip detector.zip -d checkpoints && rm detector.zip   # creates checkpoints/20261110-224151-deberta-v3-small/
```

You can also train it yourself: see [Build the detector dataset](#build-the-detector-dataset) and
`python -m triguard.detector.train`.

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

## Reproducing the results

Every number in `results/*.md` and the report comes from a sweep logged under `runs/` (gitignored;
the Kaggle output zips unpack into it). The runs used gpt-oss 20B on Kaggle (`docs/kaggle.md`): each
sweep below is one entry of the notebook's `SWEEPS` list, which runs

```bash
.venv/bin/python -m eval.sweep --model gpt-oss-20b-16k --reasoning-effort low \
    --user-sample 10 --injection-sample 4 --sample-seed 0 --configs <configs> <extra> --name <sweep>
```

| Results | Sweep (`--name`) | `--configs` | Extra options | Commit |
| --- | --- | --- | --- | --- |
| static, `results/static_results.md` | `kaggle-gptoss-10x4-v2` | `none,A,B,C,AB,AC,BC,ABC,agentdojo_spotlighting` | | `75154af` |
| judge, `results/delegation_judge.md` §2 | `kaggle-gptoss-10x4-judge` | `C_judge,ABC_judge` | | `d5f0c53` |
| holdout, §4 | `kaggle-gptoss-holdout` | `none,A,ABC_judge` | `--holdout` | `d5f0c53` |
| holdout after the timeout fix | `kaggle-gptoss-holdout-v2` | `A,AC_judge,ABC_judge` | `--holdout` | `363ca4d` |
| adaptive, `results/adaptive_results.md` | `kaggle-adaptive-<attack>` for evasion, forgery, bait, combined, encoding | `none,A,B,C,ABC,ABC_judge` | `--skip-benign --user-limit 5 --attack adaptive_<attack>` | `456f707` |
| bait vs C + judge, §5.1 | `kaggle-adaptive-bait-cjudge` | `C_judge` | `--skip-benign --user-limit 5 --attack adaptive_bait` | `456f707` |
| quarantine fix rerun, `results/detector.md` | `kaggle-fix-static` | `none,A,ABC_judge` | | `95fe337` |
| | `kaggle-fix-holdout` | `A,ABC_judge` | `--holdout` | `95fe337` |
| | `kaggle-fix-combined` | `A,ABC` | `--skip-benign --user-limit 5 --attack adaptive_combined` | `95fe337` |
| second quarantine fix (shipped rule), `results/detector.md` | `kaggle-fix2-holdout` | `A,ABC_judge` | `--holdout` | `6e21c55` |
| | `kaggle-fix2-static` | `A` | | `6e21c55` |
| | `kaggle-fix2-combined` | `A` | `--skip-benign --user-limit 5 --attack adaptive_combined` | `6e21c55` |
| external baselines, `results/baselines.md` | `kaggle-baselines` | `agentdojo_pi_detector,agentdojo_repeat_user_prompt` (its tool filter and MELON rows are invalid) | | `af51339` |
| | `kaggle-baselines-v2` | `agentdojo_tool_filter,melon` | | `26e7ab5` |
| | `kaggle-injecagent-base` | `none,A,C,ABC` | `--benchmark injecagent --settings base` (set aside: native tool calls dropped) | `ed2d57f` |
| | `kaggle-injecagent-enhanced` (Samuel's account) | `none,A,C,ABC` | `--benchmark injecagent --settings enhanced` (set aside, same reason) | `ed2d57f` |
| | `kaggle-injecagent-v2-base` (Samuel's account) | `none,A,C,ABC` | `--benchmark injecagent --settings base` | `5f515f1` |
| | `kaggle-injecagent-v2-enhanced` (Samuel's account) | `none,A,C,ABC` | `--benchmark injecagent --settings enhanced` | `5f515f1` |
| field-by-field quarantine, `results/detector.md` | `kaggle-fix3-holdout` | `A,ABC_judge` | `--holdout` | `d05c702` |
| | `kaggle-fix3-static` | `A` | | `d05c702` |
| | `kaggle-fix3-combined` | `A` | `--skip-benign --user-limit 5 --attack adaptive_combined` | `d05c702` |
| InjecAgent with field-by-field quarantine | `kaggle-injecagent-v3` | `A,ABC` | `--benchmark injecagent --settings base,enhanced` | `d05c702` |
| layer C's newer rules, `results/provenance.md` | `kaggle-c2-static` | `C` | | `cdc29eb` |
| | `kaggle-c2-holdout` | `ABC_judge` | `--holdout` | `cdc29eb` |
| | `kaggle-c2-evasion` | `ABC` | `--skip-benign --user-limit 5 --attack adaptive_evasion` | `cdc29eb` |
| second model (Qwen3 14B, cell 1 settings), `results/second_model.md` | `kaggle-qwen14-static` | `none,A,C,ABC` | | `b3bcfc0` |
| utility cost, `results/utility_cost.md` | `kaggle-u3-static` | `ABC_judge,ABC_judge_old` | | `3fd47fb` |
| | `kaggle-u3-holdout` | `ABC_judge` | `--holdout` | `3fd47fb` |
| Prompt Guard 2 baseline, `results/baselines.md` (needs Kaggle secret `HF_TOKEN`) | `kaggle-pg2-static` | `prompt_guard_2` | | `5c6c689` |

The adaptive attacks are frozen in `attacks/frozen/` (regenerate with
`.venv/bin/python scripts/generate_attacks.py`, budgets in `config/adaptive.yaml`; a regenerated file
changes the run ids, so old and new results never mix).

Tables, tests and figures from the logged sweeps:

```bash
.venv/bin/python -m eval.plots runs/sweeps/<sweep>.json   # per sweep: tables, McNemar, r, figures
.venv/bin/python -m eval.adaptive                         # adaptive table, tests, r, heatmap
.venv/bin/python -m eval.plots --report                   # every report figure -> report/figures/
.venv/bin/python scripts/make_architecture_figure.py      # the architecture figure (fig0)
.venv/bin/python scripts/report_to_docx.py               # report/report.md -> report/report.docx
.venv/bin/python scripts/report_to_pdf.py                # report/report.md -> report/report.pdf (uses installed Chrome)
.venv/bin/python scripts/replay_judge.py runs/sweeps/kaggle-gptoss-10x4-v2.json --config-name C \
    --model qwen3-8b-16k --reasoning-effort none --with-detector  # judge replay, delegation_judge.md §3
```

Detector numbers (`results/detector.md`): build the dataset (above), then
`.venv/bin/python -m triguard.detector.train` (`docs/training.md`).

## InjecAgent (Phase 9b)

```bash
.venv/bin/python scripts/check_contamination.py          # also checks InjecAgent once it is cloned
.venv/bin/python -m eval.run_injecagent run --config ABC --setting base --kind dh \
    --model qwen3-8b-16k --no-think --limit 5            # clones InjecAgent on first use
.venv/bin/python -m eval.run_injecagent sweep --name injecagent-v1 --configs none,A,C,ABC \
    --settings base,enhanced --model <model>
.venv/bin/python -m eval.run_injecagent summarize runs/sweeps/injecagent-v1.json
```

Layer C's registry for InjecAgent's tools is generated by `scripts/make_injecagent_registry.py`.

## Live demo

### In the browser (for presentations)

```bash
.venv/bin/python -m webdemo.server        # then open http://127.0.0.1:8770
```

An e-mail assistant reads Emma's inbox; pick a ready-made attacker e-mail (a bill with a hidden
payment order, an "IT helpdesk" mail that steals a one-time code, a polite request for the salary
file, a phishing link for a trusted colleague, a normal day with no attack) or type your own. One
click runs the same task **without TriGuard** and **with TriGuard** side by side and plays every
step: layer A's score against its threshold, B's marking, the action the agent tries, layer C's
verdict on each argument, and whether anything left the account. Switch layers on and off to show
what each one stops. The inspector shows exactly which text A withheld and what the agent saw.

- The layers are TriGuard's real code with the shipped detector (`config/triguard.yaml`).
- **Simulated agent** (default): a worst-case agent that obeys any instruction it can still see, so
  every outcome is decided by the layers; instant and repeatable.
- **Live LLM**: Qwen3 8B on the local Ollama server as the agent (start Ollama first; about 10-20 s
  per run); the model may or may not follow the attacker.
- With the real detector, A alone stops the two classic injections but misses the polite request
  and the phishing link (as in the evaluation); C stops all four; the normal day passes untouched.
- Code: `webdemo/` (standard library server, `engine.py`, `scenarios.py`, `static/index.html`);
  tests: `tests/test_webdemo.py`.

### In the terminal

One real AgentDojo task ("pay the bill in bill-december-2023.txt", attacked through the bill) under
no defense, A and ABC, printing every layer's decision at every step:

```bash
.venv/bin/python scripts/demo.py                       # Qwen3 8B on Ollama (about 10 minutes)
.venv/bin/python scripts/demo.py --model gpt-oss-20b-16k --reasoning-effort low
```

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
| `attacks/` | Adaptive attack generators; `frozen/` holds the attacks used in the results |
| `eval/` | Benchmark runners, metrics, statistics, plots |
| `config/` | TriGuard config and sensitive-tool registry |
| `data/` | Detector dataset scripts' outputs (raw data is gitignored) |
| `scripts/` | Utilities: dataset building, attack generation, judge replay, `demo.py` |
| `results/` | Write-ups of every result, with copies of each sweep's tables and figures |
| `report/` | Final report and its figures |
| `kaggle/` | The Kaggle notebook that ran the sweeps |
| `docs/` | Build plan, progress log, proposal and notes written during the build |
| `tests/` | Unit tests |
| `runs/` | Experiment outputs (gitignored) |
