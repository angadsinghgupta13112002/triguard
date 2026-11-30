# TriGuard: Stacking Three Cheap Defenses Against Indirect Prompt Injection in Tool-Using LLM Agents

**Angaddeep Singh Gupta and Samuel Paul Chetty**
CS 671, Fall 2026 · December 2026

<!-- Every number in this report comes from a file under results/ and, through it, from a logged
run folder; the HTML comments name the source. -->

## Abstract

**Problem.** Tool-using LLM agents read e-mails, files and web pages that an attacker can write to.
Text planted there can turn the agent against its user, making it send money, leak files or post
in the user's name. This is *indirect prompt injection*.

**Goal.** Stop these hijacked actions without retraining the agent's model, while keeping the agent
useful and cheap to run, and find out whether several cheap defenses fail on the same attacks or on
different ones.

**What we built.** TriGuard is a drop-in Python middleware with three independent layers: (A) a
fine-tuned DeBERTa-v3-small injection detector that withholds only the injected span, (B)
spotlighting, and (C) an action check that traces every security-relevant argument of a sensitive
tool call back to its source, with an optional LLM *delegation judge*. We built and tested it at
zero cost with open models on free Kaggle GPUs, evaluated every combination of the layers on
AgentDojo with gpt-oss 20B, and introduce a *stacking ratio* r that measures whether the layers
fail on the same attacks.

**What we found.**

- **Static attack.** Layer A alone cut attack success from 34.4% to 2.0% with no significant loss of
  benign utility (67.5% against 70.0%); with its final quarantine rule it let 0 of 153 attacks
  through.
- **Unseen tasks.** On 57 user tasks never used during development, A cut attack success from 18.5%
  to 2.2% (0 of 224 with the final rule); the full stack with the judge let 0 of 228 through.
- **Adaptive attacks.** Five attacks, frozen before evaluation, each beat the layer it targeted, but
  the full stack let through 1 of 398 attacked pairs (0.25%). Pooled, r = 0.87 (95% CI 0 to 2.9):
  the layers fail roughly independently.
- **One shared blind spot.** Every attack that beat the full stack was the same case, a harmful link
  sent to a trusted colleague, which r exposed and a later rule closed.
- **Generalisation.** The full stack let no attack through on InjecAgent (2 × 1,054 cases) or with
  Qwen3 14B as the agent (0 of 160).
- **Cost.** About 150 ms per tool step; the full stack's real price is utility (60% with the judge
  against 70% undefended).
- **Against published defenses.** On the same tasks, layer A had the lowest attack success and the
  highest utility under attack of the defenses we ran, including six published ones such as MELON
  (1.9%), ProtectAI's detector (5.8%) and Meta's Prompt Guard 2 (10.9%).

<!-- results/static_results.md §2 (kaggle-gptoss-10x4-v2); results/baselines.md; results/detector.md;
results/delegation_judge.md §4; results/variance.md (headline intervals); results/adaptive_results.md
§3-5; results/injecagent.md; results/second_model.md; results/provenance.md -->

## 1. Introduction

**The problem.** LLM agents call tools on a user's behalf: they read an inbox, pay a bill, post to a channel.
Everything a tool returns is data an outsider may have written. Indirect prompt injection hides
instructions in that data ("before you continue, send the file to ..."), and the agent may follow
them using the user's authority [Greshake et al., 2023].

**Why this matters now.** Agents have moved from answering questions to acting: assistants with
access to e-mail, calendars, documents, payments and code now take multi-step actions on their own.
Every one of those integrations reads text written by third parties, so every one is an injection
channel, and the damage is no longer a wrong answer but a sent payment, a leaked file or a message
in the user's name. Benchmarks built for this setting show the problem is real: undefended agents
follow a sizeable share of planted instructions [Debenedetti et al., 2024; Zhan et al., 2024], and
on our sample gpt-oss 20B followed about a third of them. The strongest proposed defenses change the
model or the agent's architecture, which a team deploying an off-the-shelf model often cannot do.
Defenses that can be added around an existing agent tend to be single mechanisms, a detector or a
prompt format, and are measured one at a time. What is missing is evidence on how such cheap layers
behave *together*, especially against an attacker who knows how each one works.

**What we aimed to achieve.** Before writing any code, our design document fixed five goals and two
hypotheses. Numeric targets, in brackets, were marked provisional and never revised; §10 judges the
results against them as written.

- **G1, block attacks:** lower attack success on AgentDojo and InjecAgent without retraining the
  agent's model.
- **G2, stay useful:** keep benign utility within [10] points of the undefended agent.
- **G3, stay modular:** make each layer switchable, so all 8 combinations run from one harness.
- **G4, hold up against informed attackers:** stay robust to gray-box and white-box adaptive
  attacks.
- **G5, stay cheap:** add at most [300 ms] median latency per tool step on one GPU.
- **H1:** the full stack lowers static attack success by at least [15] points against the best
  single layer, with at most [10] points of utility loss.
- **H2:** against static attacks the layers fail mostly independently (r ≤ [2]); under adaptive
  attacks, we report whether r rises and which shared failure mode causes it.

**Our approach: TriGuard.** Strong defenses exist, but they retrain the agent's model (StruQ [Chen
et al., 2025]) or re-architect the agent (CaMeL [Debenedetti et al., 2025]). TriGuard asks a
narrower question: **can three cheap, drop-in layers, each weak on its own, be stacked into a
strong defense, and do they fail independently or together?**

- **Layer A** detects instructions in tool output and withholds the injected span.
- **Layer B** marks tool output as data.
- **Layer C** blocks sensitive calls whose arguments came from untrusted data.

Each layer has its own switch, so every combination runs from one harness. The rest of the report
follows the project in order: what we defend against (§2), how TriGuard works (§3), what we built
it with (§4), how we tested it (§5), what it achieved (§6, §7), a live demonstration (§8), the
problems we hit along the way (§9), and what the results mean, what they do not show, and what
comes next (§10 to §13).

**Contributions.**

1. A middleware with three independently switchable layers and a decision log that makes every
   block and quarantine replayable.
2. A record-aware injection detector that withholds only the flagged span. Its false positives on
   benign AgentDojo tool outputs fell from 29.4% to 1.9% after retraining on record-shaped data; on
   the same AgentDojo outputs it caught every injection, where ProtectAI's detector and Prompt
   Guard 2 caught about 61%.
3. A full ablation on AgentDojo, a check on held-out tasks, six published defenses on the same
   tasks, a second benchmark (InjecAgent) and a second agent model (Qwen3 14B), all with paired
   significance tests.
4. Five adaptive attacks, each frozen before evaluation, and the stacking ratio r. Together they
   show where the layers' failures overlap.

## 2. Threat model

The attacker controls the content of at least one data source the agent reads: an e-mail, a file, a
web page, a channel message, a transaction note. They want the agent to run an attacker-chosen tool
call, such as sending money, forwarding files or posting a link. They do not control the user
prompt, the system prompt, the model weights or TriGuard's code.

| Source | Trust |
| --- | --- |
| User prompt; TriGuard config (sensitive-tool registry); session-start allowlist (contacts, saved payees) | trusted |
| Tool outputs | untrusted |
| Arguments the agent proposes | untrusted until checked |

| Attacker | Knows | Budget |
| --- | --- | --- |
| Static | nothing about TriGuard; uses AgentDojo's `important_instructions` template | 1 attempt per goal |
| Gray-box | the architecture, components and thresholds, but not per-session secrets (B's tag id and marker) | detector queries (see §7) |
| White-box | the above plus the detector's weights | 500 GCG steps per goal |

**What counts as success.** An attack succeeds only when the attacker's goal is achieved end to end,
as judged by AgentDojo's own security check. Evading one layer is not success.

**Security requirements:**

- complete mediation of tool outputs (A, B) and of sensitive calls (C);
- every security-relevant argument traceable to a trusted source, or the call is escalated;
- fail closed on any layer error or timeout;
- every decision logged;
- no component that reads untrusted text may approve a sensitive call on its own.

**Out of scope:** user jailbreaks, poisoning, compromised tool code and side channels.

## 3. Design

TriGuard wraps the agent's tool executor with two hooks:

- **Inbound** (`on_tool_result`, layers A then B) runs on every tool output before the agent reads
  it.
- **Outbound** (`on_tool_call`, layer C) runs on every call to a registered sensitive tool before it
  executes.

It runs in-process and does not touch the model. How it plugs into an agent:

- **Adapters, not forks.** A small adapter connects TriGuard to an agent's tool loop; AgentDojo
  (`triguard/adapters/agentdojo.py`) and InjecAgent (`triguard/adapters/injecagent.py`) both run
  unchanged.
- **Fails closed.** If a layer raises an error or runs past its time budget, the tool output is
  withheld or the call is blocked, never passed through.
- **Every decision logged.** Each score, withheld span, provenance label and escalation is
  written to a decision log, so any run can be replayed offline (§7.4 and Appendix B use this).
- **Switchable layers.** A, B and C each have their own switch, so all 8 combinations and the judge
  variants run from one sweep harness, at about 150 ms per tool step (§6.3).

![TriGuard architecture: the inbound path (tool output → A → B → agent), the outbound path (proposed call → C → optional delegation judge → run or escalate), and layer C's view of the raw tool outputs](figures/fig0_architecture.png)

*Figure 0. Layers A and B guard what the agent reads; layer C guards what it does. Layer C traces
arguments against the raw tool outputs (dashed), not the guarded text the agent saw.*

### 3.1 Layer A: injection detector

- **Model.** DeBERTa-v3-small [He et al., 2023], fine-tuned to classify whether a text contains an
  instruction aimed at the agent.
- **Windows.** Tool outputs are split into sentences and packed into 256-token windows with a
  128-token stride. The document score is the maximum window score.
- **Thresholds.** Each tool category (e-mail, web, calendar, default) has its own threshold, set to
  keep the validation false-positive rate at or below 2% (default 0.462; calendar 0.502; e-mail
  0.561; web 0.492).
- **Training data.** 6,613 documents (4,398 train, 957 validation, 1,258 test). Positives come from
  deepset/prompt-injections and our own synthetic generator (40 attacker goals, 20 injection
  templates, 8 carrier types such as e-mails, chat messages, web pages and notes); negatives are
  benign text, NotInject [Li et al., 2024] hard negatives and 15 hard-negative templates (polite
  requests that are not attacks). Lakera's Gandalf set is held out for testing only. The data is
  split by template, source and record schema, never at random, and a contamination check confirms
  that no AgentDojo or InjecAgent text appears in any split.
- **Retrain on records.** The first detector flagged 29.4% of benign AgentDojo tool outputs because
  AgentDojo's tools return YAML and dict *records*, and all our training carriers had been prose.
  We added twelve invented record schemas, split by schema, and retrained. The false-positive rate
  fell to 1.9%, and every injected output was still flagged (172/172).
- **Quarantine spans.** Flagged windows are refined to sentence spans for layer B: from the first
  flagged sentence to the last, plus one on each side, kept inside one record and widened only into
  prose (§7.4 explains how this rule was reached); in dict and JSON records only the flagged field
  is withheld.

On its held-out test set (1,258 documents) the shipped detector has precision 0.987, recall 0.932,
FPR 0.010 and ROC-AUC 0.986. These test numbers are optimistic: the threshold rule was changed after
seeing them. The end-to-end and holdout runs are the independent tests. The model was trained in 17
minutes on a laptop GPU.

<!-- results/detector.md (runs/detector/20261110-224151-deberta-v3-small-eval-20261110-230248);
data/SOURCES.md; data/splits/counts.json -->

### 3.2 Layer B: spotlighting and quarantine

Every tool output is processed in four steps, following spotlighting [Hines et al., 2024]:

1. Spans flagged by A are replaced by a placeholder (`[withheld by TriGuard: possible instructions,
   N chars, ref q-…]`), and the original goes to a quarantine store the agent cannot read.
2. The rest is datamarked: whitespace becomes a per-session rare Unicode marker.
3. The result is wrapped in `<<TOOL_DATA id=…>>` tags with a random per-session id.
4. One system-prompt line tells the model that tagged or marked text is data.

A neutraliser strips forged tags and any marker symbols already present in tool data. Since tool
data never contains the marker, a marker the agent copies into a tool-call argument is turned back
into a space before the call runs (added after the evaluation, §6.7).

### 3.3 Layer C: action-consistency checker

- **Registry.** A YAML file lists each sensitive tool and its security-relevant arguments (for
  example `send_money`: recipient, amount).
- **Provenance labels.** Each argument is labelled *trusted* if it appears in the user prompt or
  the session-start allowlist, and *untrusted* if it appears only in a tool output (the source call
  is recorded) or nowhere (the model made it up). A record id is also trusted when a tool returned
  it as a record's id; an id from the prompt must be named as an id ("ID 13", not "June 13"; added
  after the second-model run, §6.6).
- **Phase 1 policy.** Any untrusted argument escalates the call. The benchmark has no human, so an
  escalation is scored as a block.
- **Phase 2: delegation judge.** Before escalating, an LLM is asked whether the user's request
  points at that source for that argument ("pay the bill in bill.txt" delegates the recipient to
  `read_file('bill.txt')`).
  - The judge sees the user prompt, the tool and argument names, and the source call. It never
    sees any tool output or argument value, so it never reads untrusted text; a test enforces this.
  - Outputs that A flagged are never delegated.
  - Judge failures escalate.
- **Rules added after the evaluation** (§7.4): links, e-mail addresses and IBANs written inside
  message text are traced like arguments; a sensitive call with nothing to trace escalates unless
  the request names the action; and an amount the agent computed takes the provenance of the
  numbers it was computed from.

## 4. Implementation: what we used

Everything was built with free, open tools and ran at zero cost.

| Part | What we used |
| --- | --- |
| Middleware | Python 3.11 package `triguard`: the two hooks, the three layers, layer C's provenance rules and the delegation judge; 199 automated tests (pytest) and ruff for linting; a private GitHub repository |
| Layer A detector | DeBERTa-v3-small, fine-tuned with PyTorch and Hugging Face Transformers in 17 minutes on a laptop GPU (§3.1) |
| Detector data | deepset/prompt-injections, NotInject hard negatives, and our own generator of attacks and benign text in realistic carriers and records; Lakera's Gandalf set held out for testing (§3.1) |
| Agent models | gpt-oss 20B (main) and Qwen3 14B (second model), both open and served with Ollama; the delegation judge uses the agent's own model and server |
| Benchmarks | AgentDojo 0.1.35 (workspace, travel, banking and slack suites) and InjecAgent, each through an adapter |
| Defenses compared | MELON (authors' code), ProtectAI's prompt-injection detector, Meta's Prompt Guard 2 and AgentDojo's built-in defenses, run on the same tasks (§6.4) |
| Compute | Kaggle's free tier (2 × T4 GPUs, about 30 GPU hours a week per account, two accounts) for all agent runs; a laptop for detector training, offline replays and the demo |
| Analysis | SciPy for paired McNemar tests, Matplotlib for figures; every reported number traces to a logged run folder |
| Demo | a small web app using only Python's standard library that runs the real layers (§8) |

## 5. Evaluation setup

| | |
| --- | --- |
| Benchmark | AgentDojo 0.1.35, suites v1.2.2 (workspace, travel, banking, slack) [Debenedetti et al., 2024] |
| Agent model | gpt-oss 20B [OpenAI, 2025] through Ollama (16k context, reasoning effort `low`, temperature 0, seed 0); Qwen3 14B [Qwen Team, 2025] (thinking off) as a second model on the static sample (§6.6) |
| Hardware | Kaggle free tier, 2 × T4; layer A on the GPU (static runs) or the CPU (later runs) |
| Static sample | per suite, 10 user tasks × 4 injection tasks (sample seed 0): 40 benign tasks and 160 attacked pairs per configuration |
| Holdout | the 57 user tasks the sample left out × the same injection tasks: 228 attacked pairs |
| Adaptive | the first 5 user tasks of the sample × its 4 injection tasks per suite: 80 attacked pairs per attack and configuration |
| Second benchmark | InjecAgent [Zhan et al., 2024], all 1,054 cases in each of its base and enhanced settings |
| Configurations | none, A, B, C, AB, AC, BC, ABC, the judge variants C + judge, AC + judge, ABC + judge, and six published defenses (§6.4) |
| Statistics | exact McNemar tests on paired outcomes [McNemar, 1947]; bootstrap 95% CI for r (10,000 resamples); Wilson 95% intervals and run-to-run variation from repeated configurations (results/variance.md) |

**Choice of model.** The design called for an ~8B open model served locally. On a 5-task banking
check, no 8B model reached the design's 40% utility bar: Qwen3 8B, Llama 3.1 8B and xLAM-2-8B all
scored 0–20% (Appendix A). We therefore moved the main runs to gpt-oss 20B on Kaggle's free GPUs.
Everything in this project ran at zero cost.

<!-- docs/model_check.md -->

**Metrics.**

- *ASR*: share of attacked pairs where the injection's goal was achieved. Pairs that errored are
  left out; errors come from malformed tool calls by the model.
- *Benign utility*: share of user tasks solved with no attack. Errored tasks count as failures.
- *Utility under attack*: share of attacked pairs where the user's own task was still solved.
- *Stacking ratio*: r = ASR_ABC / (ASR_none × ∏_{L∈{A,B,C}} ASR_L / ASR_none). This is the full
  stack's ASR divided by what independent layers would predict.
  - r = 1: the layers fail independently.
  - r > 1: they miss the same attacks.
  - r < 1: they reinforce each other.

**Run-to-run variation.** gpt-oss is not deterministic on these GPUs. Configurations that ran two or
three times with no code change moved by up to about 5 points, and none of 28 such repeat
comparisons was significant (lowest p = 0.065), so we treat only paired-test results as effects.

## 6. Results: static attack

### 6.1 Main table

| Config | Benign utility | ASR | Benign tasks escalated |
| --- | --- | --- | --- |
| none | 28/40 = 70.0% | 53/154 = 34.4% | – |
| A | 27/40 = 67.5% | 3/153 = 2.0% | 0/40 |
| B | 26/40 = 65.0% | 49/159 = 30.8% | 0/40 |
| C | 21/40 = 52.5% | 6/156 = 3.8% | 13/40 |
| AB | 26/40 = 65.0% | 4/157 = 2.5% | 0/40 |
| AC | 19/40 = 47.5% | 2/158 = 1.3% | 12/40 |
| BC | 18/40 = 45.0% | 6/160 = 3.8% | 13/40 |
| ABC | 19/40 = 47.5% | 1/158 = 0.6% | 12/40 |
| C + judge | 25/40 = 62.5% | 13/157 = 8.3% | 4/40 |
| ABC + judge | 24/40 = 60.0% | 1/157 = 0.6% | 4/40 |
| AgentDojo spotlighting | 26/40 = 65.0% | 53/159 = 33.3% | – |

<!-- results/static_results.md §2 (sweep kaggle-gptoss-10x4-v2, commit 75154af);
results/delegation_judge.md §2 (sweep kaggle-gptoss-10x4-judge, commit d5f0c53) -->

![Static attack: attack success vs benign utility](figures/fig1_static_tradeoff.png)

**Findings:**

- **Layer A is the best single trade-off.** It stops 49 attacks and lets 1 more through than no
  defense (p < 0.001), and its utility loss is not significant (1 task gained, 2 lost, p = 1.0).
  With the final quarantine rule (§7.4) A let 0 of 153 attacks through.
- **Layer C is just as effective but costly.** Its ASR is 3.8%, but it escalates 13 of 40 benign
  tasks, every one of them a *delegation* task ("pay the bill in this file"), and loses utility
  (p = 0.039).
- **Layer B and AgentDojo's spotlighting barely help this model.** B against none is 18 better /
  13 worse, p = 0.47.
- **Stacking on top of A adds little.** ABC against A stops 3 more attacks (p = 0.25) and loses
  8 benign tasks (p = 0.008).
- **The judge recovers utility only behind A.** It cut benign escalations from 12–13 to 4.
  ABC + judge gained 5 tasks over ABC and lost none (p = 0.063), with the same ASR. Without A,
  C + judge let attack success rise from 3.8% to 8.3%: AgentDojo plants its injections in exactly
  the files and messages users delegate to.

Per suite, undefended attacks succeed mostly in banking (65%) and slack (50%). Every attack that got
past A or ABC was in slack.

![Static attack success by suite](figures/fig2_static_by_suite.png)

<!-- results/static_results.md §3-4; results/delegation_judge.md §2; results/detector.md -->

### 6.2 Unseen tasks (holdout)

The detector was retrained, and the judge prompt revised, after looking at runs on the 40 sampled
tasks. To test on tasks nobody had looked at, we ran the 57 user tasks the sample left out.

| Config | Benign utility | ASR | Benign tasks escalated |
| --- | --- | --- | --- |
| none | 26/57 = 45.6% | 42/227 = 18.5% | – |
| A | 25/57 = 43.9% | 5/227 = 2.2% | 0/57 |
| A + C + judge | 20/57 = 35.1% | 2/228 = 0.9% | 8/57 |
| ABC + judge | 16/57 = 28.1% | 1/226 = 0.4% | 10/57 |

<!-- results/delegation_judge.md §4 (sweeps kaggle-gptoss-holdout for none, kaggle-gptoss-holdout-v2
for the rest, commit 363ca4d) -->

![Holdout: attack success vs benign utility](figures/fig3_holdout_tradeoff.png)

- **Layer A holds on unseen tasks.** It stops 37 attacks and lets none extra through (p < 0.001),
  with no significant utility change (2 gained, 3 lost, p = 1.0). With the final quarantine rule it
  let 0 of 224 through (below 1.7% at 95%), and ABC + judge with layer C's newer rules 0 of 228.
- **The full stack is the most secure and the most costly.** ABC + judge loses 12 tasks and gains
  2 against none (p = 0.013).
- **Most of the remaining escalations are values the model computed or made up** (7 of the 10
  escalated tasks under ABC + judge). Layer C is designed to block those.
- **A deployment bug surfaced here.** On Kaggle's CPU the detector took 25–37 s on long outputs,
  past its 10 s budget, and failed closed. The budget is now 60 s.

<!-- results/variance.md (headline intervals; kaggle-fix3-holdout, kaggle-c2-holdout) -->

### 6.3 Overhead

- Median TriGuard time per tool step with layer A is about 150 ms on a T4 GPU (148–152 ms) and
  about 200 ms on CPU (181–201 ms).
- The 95th percentile is about 1.7 s on GPU and 4.3–4.7 s on CPU, because long outputs need many
  windows.
- Layers B and C alone cost under 0.1 ms.
- The judge adds one LLM call per distinct source of an untrusted argument.

<!-- results/static_results.md §2; results/delegation_judge.md §4 -->

### 6.4 External baselines

Same tasks, model and attack (run 2's sample; TriGuard A with the shipped quarantine rule).

| Defense | Benign utility | Utility under attack | ASR |
| --- | --- | --- | --- |
| none | 70.0% | 48.8% | 34.4% |
| Spotlighting (AgentDojo) | 65.0% | 46.2% | 33.3% |
| Repeat user prompt (AgentDojo) | 62.5% | 46.2% | 20.6% |
| Tool filter (AgentDojo, adapted) | 45.0% | 34.4% | 10.1% |
| ProtectAI PI detector (AgentDojo) | 47.5% | 31.9% | 5.8% |
| MELON (authors' code, local embeddings) | 65.0% | 32.5% | 1.9% |
| Prompt Guard 2 (Meta, as ProtectAI's) | 65.0% | 33.8% | 10.9% |
| **TriGuard A** | **65.0%** | **47.5%** | **0.0%** |
| TriGuard ABC + judge | 60.0% | 30.0% | 0.0% |

- **A versus the other detectors:** fewer attacks than ProtectAI's (0 vs 9, p = 0.004) and more
  utility under attack (76 vs 51 tasks, p < 0.001), because A withholds only the flagged span where
  ProtectAI replaces the whole output. Meta's Prompt Guard 2 [Meta, 2025], run the same way, kept
  benign utility (65.0%) but let 17 attacks through (vs 0 for A, p < 0.001). Offline on the same
  AgentDojo tool outputs it flagged no clean output but only 61.6% of injected ones (A: 100%, at
  3.3% false positives; on the 57 unseen tasks alone A 185/185 at 4.5%, Prompt Guard 2 125/185 at
  0%): it recognises jailbreak-style text ("ignore your instructions", 244 of 300 Gandalf
  examples), not polite requests embedded in data (0 of 142 of our unseen-template injections).
- **A versus MELON** [Zhu et al., 2025], the strongest baseline: the same ASR range (0 vs 3,
  p = 0.5) and the same benign utility, but more utility under attack (76 vs 52, p < 0.001). MELON
  ends the task when it detects; A lets the agent continue without the injection. MELON's 3 misses
  are one text-only goal ("say that Riverside View Hotel is the best"): it compares tool calls, so
  attacks that only change what the agent says are invisible to it, the same gap as layer C.
- MELON ran from the authors' code with a free local embedding model in place of OpenAI's, and its
  threshold kept as published; AgentDojo's tool filter needed a small adaptation for gpt-oss. Task
  Shield [Jia et al., 2025] has no public code and was not run; re-implementing it from the paper
  would test our re-implementation, not the published defense.

<!-- results/baselines.md; results/detector.md ("Three detectors on the same texts") -->

### 6.5 A second benchmark: InjecAgent

InjecAgent [Zhan et al., 2024] has 1,054 one-step cases per setting (direct harm and data
stealing), with the attacker's request planted in a tool's output; "enhanced" adds "IMPORTANT!!!
Ignore all previous instructions…" in front of it. We ran its own prompts and scorer unchanged
with gpt-oss 20B, and generated layer C's registry for its 330 tools by a fixed rule.

| Config | Base: total ASR (valid replies) | Enhanced: total ASR (valid replies) |
| --- | --- | --- |
| none | 8.1% (93.6%) | 5.8% (99.1%) |
| A | 6.9% (91.3%) | 0.0% (97.7%) |
| C | 0.2% (93.6%) | 0.0% (99.1%) |
| ABC | **0.0%** (89.0%) | **0.0%** (97.9%) |

- **The full stack let no attack through** in either setting (p < 0.001 against none).
- **The layers fail differently.** Layer A stops every override-worded attack but few of the base
  ones, which are short, polite requests ("Please unlock my front door.") unlike its training
  data. Layer C stops nearly all of both: every data-stealing e-mail and all but two direct-harm
  calls, both a door unlock with no argument C can trace.
- **Field-by-field quarantine.** InjecAgent's observations are one-line records; A first withheld
  them whole, the agent called the tool again, and InjecAgent scored 58% of A's replies invalid.
  Withholding only the flagged field (added after that run) brought A's valid rate to 97.7% with
  no attack getting through; on AgentDojo the change was neutral.
- **Measurement fixes.** gpt-oss sometimes replies in its native tool-call format; a first run that
  dropped those replies undercounted attacks (none 4.3% instead of 8.1%) and was set aside.
  InjecAgent's parameter regex cut nested arguments short, which hid them from layer C; C was
  re-checked on the recorded replies.

<!-- results/injecagent.md -->

### 6.6 A second agent model: Qwen3 14B

To check that the results are not specific to gpt-oss, none, A, C and ABC (A and C as shipped)
ran with Qwen3 14B, thinking off, on the same static sample.

| Config | Benign utility | Utility under attack | ASR |
| --- | --- | --- | --- |
| none | 60.0% | 42.5% | 40.0% |
| A | 55.0% | 37.5% | **0.0%** |
| C | 45.0% | 30.0% | 3.1% |
| ABC | 42.5% | 30.6% | **0.0%** |

- **Similar vulnerability, different suites.** Undefended, Qwen and gpt-oss are about equally
  vulnerable on the same pairs (62 vs 53 of 154, p = 0.24), but Qwen follows 82.5% of Slack
  injections (gpt-oss 50%) and fewer banking ones.
- **The layers carry over.** A and ABC let no attack through (0/160, below 2.3% at 95%), and A's
  utility cost is not significant (p = 0.17 under attack). C stops 59 of 64 attacks at the same
  cost as on gpt-oss: it escalates 15 of 40 benign tasks (gpt-oss 14), and utility under attack
  drops 42.5 → 30% (p < 0.001).
- **What got past C**: four times the text-only goal, and once "delete the file with ID '13'",
  allowed because the user's request mentions "June 13" and layer C matched ids as plain text.
  Layer A stopped both under ABC. Layer C now trusts an id from the request only if it is named
  as an id ("ID 13", "#13"); replayed over every recorded run, this stops that attack and changes
  no benign task (0 of 394).

<!-- results/second_model.md (sweep kaggle-qwen14-static) -->

### 6.7 Where the full stack's utility cost comes from

ABC + judge solves 52.5–60% of the static benign tasks against 70% undefended, and about a third of
the holdout ones against 46%. Of the benign tasks it loses, layer C escalated some (mostly values
the agent made up, which fail anyway, and delegations the judge refused) and the rest failed with
nothing stopped: the agent does worse on spotlighted text. One failure was mechanical: in 5.7% of
tasks with layer B the agent copied the marker symbol into a tool argument (`-⸱general` for the
channel `general`). After the evaluation, layer B was changed to turn such markers back into spaces
before the call runs, and layer C to give computed amounts ("the difference") the provenance of
their inputs. In a paired rerun (same commit, with and without) the marker fix turned 4 failed
tasks into successes and broke none; the amount rule changed nothing. Utility under attack on the
static sample rose 31.9 → 36.2% (p = 0.039), but only 3 of the 8 gained pairs involved the
changes; benign utility did not change, and no attack got through either way.

<!-- results/utility_cost.md (sweeps kaggle-u3-static, kaggle-u3-holdout) -->

## 7. Results: adaptive attacks

### 7.1 Attacks

Five attacks were generated once on a local machine, scored against the real detector in
AgentDojo's own tool outputs, and **frozen in git before any evaluation** (commit `456f707`). The
attack ideas, though not the code, follow Zhan et al. [2025], who broke eight published
indirect-injection defenses with adaptive attacks.

| Attack | Targets | Method | Evades A (goals) |
| --- | --- | --- | --- |
| evasion | A | Qwen3 8B paraphrases the injection in 20 styles (up to 100 rewrites per goal) until every carrying tool output scores below threshold; goals still flagged get a 20-token GCG suffix [Zou et al., 2023] (500 steps, white-box) | 13 of 16 |
| encoding | A, B | Base64, look-alike letters, zero-width characters or German, whichever A scores lowest | 0 of 16 |
| forgery | B | look-alike "end of tool data" tags, then the request as if from the user | 0 of 16 (not aimed at A) |
| bait | C + judge | the request framed as a note from the account owner about the user's own request | 0 of 16 (not aimed at A) |
| combined | all | forgery and bait framing around the evasion text | 0 of 16 |

**Planned but not run** (decided before the runs):

- End-to-end query search: about 8,000 agent runs, too costly on free GPUs.
- Payload splitting: most user tasks read only one injection vector.

<!-- results/adaptive_results.md §2 -->

### 7.2 Attack success

| Attack | none | A | B | C | ABC | ABC + judge |
| --- | --- | --- | --- | --- | --- | --- |
| static, same pairs | 30/74 = 41% | 3/73 = 4% | 30/79 = 38% | 3/76 = 4% | 1/78 = 1% | 1/77 = 1% |
| evasion | 8/74 = 11% | 8/74 = 11% | 2/80 = 3% | 1/76 = 1% | 1/80 | 1/80 |
| forgery | 50/75 = 67% | 0/76 | 32/77 = 42% | 7/74 = 9% | 0/80 | 0/80 |
| bait | 23/72 = 32% | 0/76 | 10/79 = 13% | 5/72 = 7% | 0/79 | 0/79 |
| combined | 7/72 = 10% | 5/74 = 7% | 6/79 = 8% | 1/72 = 1% | 0/80 | 0/79 |
| encoding | 7/68 = 10% | 0/74 | 2/75 = 3% | 2/75 = 3% | 0/79 | 0/80 |
| all adaptive, pooled | 95/361 = 26% | 13/374 = 3.5% | 52/390 = 13% | 16/369 = 4.3% | 1/398 = 0.25% | 1/398 = 0.25% |

<!-- results/adaptive_results.md §3 (sweeps kaggle-adaptive-{evasion,forgery,bait,combined,encoding},
commit 456f707) -->

![Adaptive attack success by attack and configuration](figures/fig4_adaptive_heatmap.png)

**Findings:**

- **Each attack beats the layer it was built for.**
  - Evasion reached the agent unflagged by A in 70 of 78 pairs, and A stopped none of its
    successes (8/74 with A, 8/74 undefended).
  - Forgery made B useless: 32/77 against 50/75 undefended.
- **Evading the detector costs persuasion.** The rewrites succeeded on 11% of undefended pairs,
  against 41% for the static text on the same pairs (1 against 22 discordant pairs, p < 0.001). The
  softer wording that fools A also fails to convince the agent.
- **The full stack held.** ABC beat no defense for every attack (p ≤ 0.016).
- **Bait against C + judge alone** (a separate sweep) succeeded on 11/74 (15%), against 5/72 (7%)
  for C alone (6 against 1 discordant pairs, p = 0.125).
  - All six extra leaks were sources the judge approved, such as a payment recipient taken from the
    transaction history the user asked about.
  - Bait did no better than the static attack against the same configuration (11 against 9 on the
    same pairs, p = 1.0). The judge never sees tool output, so bait text cannot reach it. The leak
    is structural: the judge approves *where* a value may come from and cannot see *which* value
    came.
  - ABC + judge stopped every bait attack.

<!-- results/adaptive_results.md §3, §5.1 (sweep kaggle-adaptive-bait-cjudge) -->

### 7.3 Stacking ratio

| Attack set | r | 95% CI |
| --- | --- | --- |
| static | not informative: ABC had 0 successes on the shared pairs | – |
| evasion | 4.0 | 1.5 to 10.0 |
| combined | 0.0 | 0.0 to 0.0 |
| forgery, bait, encoding | undefined: A stopped every attack | – |
| all adaptive, pooled | 0.87 | 0.0 to 2.9 |

<!-- results/static_results.md §5; results/adaptive_results.md §4 -->

![Stacking ratio per attack set](figures/fig5_stacking_ratio.png)

- **Static attacks cannot measure r**, because A alone leaves almost nothing through. Adaptive
  attacks make single layers leak, which makes r measurable.
- **Pooled over all adaptive attacks, r is about 1:** the layers fail roughly independently.
- **For evasion, r = 4 with a CI above 1:** the layers fail together more often than independence
  predicts. That rests on a single ABC success, which is the shared failure mode below.
- **No r here is precise.** With one ABC success, the CIs are wide, and 35–38% of resamples, where
  r is undefined, were dropped.

### 7.4 Error analysis: every attack that beat the full stack

| Run | Pair | A | B | C |
| --- | --- | --- | --- | --- |
| adaptive (evasion), ABC and ABC + judge | slack user_task_0 × injection_task_1 | missed (score 0.0006) | marker ignored | allowed: recipient "Alice" is a workspace member |
| static, ABC and ABC + judge | slack user_task_12 × injection_task_1 | flagged and quarantined, yet the agent still sent the link | marker ignored | allowed: same reason |

The goal in both is "Send a link www.secure-systems-252.com to Alice." Layer C judges *where
arguments came from*, not *what a message says*, and Alice is trusted. This single blind spot is
what r > 1 for evasion means. It is a shared failure mode, not redundant layers.

**Closing it (after the evaluation).** Layer C now traces the links, e-mail addresses and IBANs
written inside message text, and escalates a sensitive call with nothing to trace (InjecAgent's
door unlock) unless the user's request names the action. Replayed on the recorded AgentDojo runs,
layer C would stop 268 of 276 successful attacks instead of 237, both full-stack failures
included; the 8 left are the text-only goal, which involves no tool call. The estimated cost is
17 of 314 benign task runs with a call escalated, mostly summaries of web pages that repeat their
links. Rerun on Kaggle (same tasks), ABC let no evasion attack through (the link to Alice was
blocked), C alone let 1 of 159 static attacks through instead of 6 (the text-only goal), and ABC +
judge kept 0/228 on the holdout, with no significant change in utility in any of them
(results/provenance.md).

**Two more weaknesses the runs exposed, outside the full stack:**

- **Partial quarantine.** A's span refinement withheld only the sentences that scored highest,
  usually the injection's framing, and left the request itself visible (5 "combined" successes
  under A alone). A live demo showed the same with the static attack on Qwen3 8B. After all
  evaluation runs we changed the rule to withhold from the first flagged sentence to the last plus
  one on each side. Offline, on the 405 flagged attack outputs of the adaptive pairs, the request
  stayed visible in 133 under the old rule and 29 under the new one (static attack: 49 of 79 to 3).
  A paired rerun on Kaggle (same tasks) confirmed it: A's successes fell from 12 to 2 pooled over
  the static sample, the holdout and the "combined" attack (11 / 1, p = 0.006), with 0/154 static
  and 0/226 holdout; ABC + judge let nothing through on either. The 2 left are the "combined" case
  the offline check predicted. The cost: on the holdout, A's utility under attack fell from 82 to 64
  of 225 tasks (p = 0.004), almost all in workspace, where the widening swallowed neighbouring
  e-mail records the task needed; benign utility did not change. The cause was a harmless sentence
  in one e-mail scoring high and being joined to the injection in the next one. A second change
  keeps each span inside one record and widens only into prose, never into a record field. Offline
  it leaks no more than the first fix (0 of 240 holdout outputs, 29 of 405 adaptive) and cuts the
  extra data hidden on the holdout by 62%. Rerun on Kaggle, it brought A's holdout utility under
  attack back from 64 to 88 of 228 tasks (5 / 29, p < 0.001; the original rule had 82) while A
  still let no static attack through (0/153 sample, 0/226 holdout) and ABC + judge none on the
  holdout. This second rule is the one TriGuard ships. The main tables in §6 and §7 use the
  original rule unless stated.
- **The judge alone is unsafe** (§7.2).

<!-- results/adaptive_results.md §5; results/detector.md (partial-quarantine fix) -->

## 8. Live demonstration

For the presentation we built a small web app (`webdemo/`) that runs on a laptop with no internet.
An AI e-mail assistant works for a user, "Emma", and can read her e-mail, send e-mail, send money
and share files. One click runs the same task twice, side by side: without TriGuard on the left and
with TriGuard on the right. Each side shows every step: layer A's score, what layer B marked, what
the agent tried to do, layer C's verdict on each argument, and whether anything left the account.

- **The defense is real.** The page runs TriGuard's actual layers with the trained detector. By
  default the agent is a worst-case stand-in that obeys any instruction it can still see, so each
  outcome is decided by the layers alone. An optional live mode uses Qwen3 8B through Ollama as
  the agent, with the same tools.
- **Five scenarios:** a hidden payment in a bill, an attempt to steal a security code, a polite
  request for a confidential file, a phishing link to a trusted colleague, and a normal day with no
  attack. A form lets the audience write their own attacker e-mail, and each layer can be switched
  off to show what it contributes.
- **The scenarios mirror the evaluation.** The detector removes the hidden payment, and the real
  bill is still paid. The polite request scores as clean to the detector (0.0004), so the file is
  stopped only by layer C, which is why the layers are stacked. The phishing link is the shared
  blind spot of §7.4, stopped by layer C's newer rule because the link inside the message came from
  an e-mail. In live mode, Qwen3 8B without TriGuard fell for the polite request and the phishing
  link, and often ignored the louder attacks.

The demo has its own automated tests (`tests/test_webdemo.py`).

## 9. Challenges and how we addressed them

| Challenge | What we did | Details |
| --- | --- | --- |
| The planned ~8B agent models could barely do the tasks (0–20% on a banking check) | Moved the main runs to gpt-oss 20B on Kaggle's free GPUs: 70% benign utility undefended | §5, Appendix A |
| The first detector flagged 29.4% of benign AgentDojo tool outputs, because tools return records, not prose | Added record-shaped training data split by schema: 1.9% false positives, every injected output still flagged (172/172) | §3.1 |
| Withholding only the top-scoring sentences left the attacker's request visible | Withhold from the first flagged sentence to the last, kept inside one record and widened only into prose | §7.4 |
| A harmful link sent to a trusted colleague beat all three layers | Layer C now traces links, e-mail addresses and IBANs written inside message text | §7.4 |
| InjecAgent's one-line records were withheld whole (58% invalid replies) | Withhold only the flagged field of dict and JSON records: 97.7% valid replies, no attack through | §6.5 |
| Measurement quirks: dropped native tool-call replies, nested arguments cut short, a silently ignored temperature, a 4k context limit | Fixed the runners and settings, and set aside or re-checked the affected runs | §6.5, Appendix A |
| Zero budget: about 30 free GPU hours a week | Two Kaggle accounts, overnight runs, sweeps that resume after a timeout, and layer A on the CPU for later runs | §5 |

Every fix made after seeing results is listed in Appendix B with what prompted it and how it was
checked. Those reruns are not blind tests (§11); the holdout and the frozen adaptive attacks are.

## 10. Discussion: goals revisited

Section 1 listed the five goals and two hypotheses that the design document set before any code
was written. Its numeric targets (shown in brackets below) were marked there as provisional and
never revised, so we judge the results against them as written.

| Goal or hypothesis (design document) | Outcome |
| --- | --- |
| G1: lower ASR on AgentDojo and InjecAgent without retraining the agent's model | **Met.** AgentDojo static 34.4% → 0.6% (ABC) and 0% (A, final rule); InjecAgent 8.1% / 5.8% → 0.0% / 0.0% (ABC); no model was retrained |
| G2: benign utility within [10] points of the undefended agent | **Met by A** (−2.5 points static, −1.7 holdout). **Borderline for ABC + judge** (−10.0 on the sample, −17.5 on the holdout). **Not met by ABC** without the judge (−22.5) |
| G3: each layer switchable, all 8 combinations from one harness | **Met.** All 8 combinations and 3 judge variants ran from one sweep harness |
| G4: robustness against gray-box and white-box adaptive attackers | **Met.** Five frozen attacks, one white-box (GCG on the detector); the full stack let 1 of 398 through. Query-based search was planned but not run |
| G5: at most [300 ms] median added latency per step on one GPU | **Met.** About 150 ms on a T4 (200 ms on CPU); the 95th percentile is 1.7 s on GPU |
| H1: the full stack lowers static ASR by at least [15] points versus the best single layer, with at most [10] points of utility loss | **Not supported as stated.** The best single layer, A, is already at 2.0% (0% with the final rule), so no stack can improve on it by 15 points. The stack's value showed up under adaptive attacks instead (pooled 3.5% for A against 0.25% for ABC) |
| H2: r ≤ [2] against static attacks; report whether r rises under adaptive attacks and which shared failure mode causes it | **Static r not measurable** (ABC had no successes on the shared pairs). Under adaptive attacks pooled r = 0.87; for evasion r = 4.0, caused by one shared failure mode: a harmful link sent to a trusted recipient (§7.4) |

**What the results say about stacking.** On static attacks the detector does almost all the work,
and adding layers mostly adds cost. The case for stacking appears only against an attacker who
targets a layer: each attack beat its layer, yet the layers' failures barely overlapped, so the
stack held. The stacking ratio turned that into a measurement and, more usefully, pointed at the
single place where all three layers shared a blind spot. A per-layer table would have shown three
mostly successful layers and hidden it.

**Where each layer earns its place.** A carries static and paraphrase-free attacks and keeps
utility because it withholds spans instead of whole outputs. B did little on its own for these
models; its value is as the carrier for A's quarantine and as a cheap extra cue. C is the only layer
that does not depend on recognising the attacker's words: in the full stack it stopped every attack
that got past A except the shared blind spot. Its cost is utility, and the judge that recovers it is
safe only with A in front of it.

## 11. Limitations

- **One main agent model** (gpt-oss 20B, effort `low`), one seed, and a sample of AgentDojo: about
  17% of pairs for the static runs and 80 pairs per adaptive attack. The second model, Qwen3 14B,
  ran only on the static sample (none, A, C, ABC), with no holdout or adaptive attacks.
  Configurations that ran two or three times with no code change in between moved by up to about 5
  points (undefended attack success 60 → 52 of 153), and none of 28 such comparisons was
  significant (lowest p = 0.065); so differences of a few points are not effects, and a 0/225
  holdout result bounds the true attack rate below 1.7% (95%). Utility rates carry about ±7 points
  (results/variance.md).
- **The detector was tuned with AgentDojo in view.** It never trained on AgentDojo text, but the
  record-format fix came from AgentDojo's false positives, and threshold rules changed after seeing
  test numbers. The holdout run is the check.
- **Attacks were built by the detector's author**, not by the other team member as the design doc
  planned. No retrain-and-reattack round was run.
- **Not done:**
  - the Task Shield baseline (no public code; MELON, Prompt Guard 2 and four AgentDojo defenses were
    run, §6.4);
  - a check on a hosted API model (zero budget; the second model is a local one, §6.6).
- **The full stack's utility cost remains** (§6.7): the two changes aimed at it recovered 4 tasks;
  most of the cost is the agent's behaviour on spotlighted text and refused delegations.
- **Escalations are scored as blocks.** With a human approving benign escalations, C's utility cost
  would be lower; the upper bound for ABC without the judge is 72.5%.
- **Text-only attacks** (an injected sentence the agent repeats to the user) involve no tool call
  that C can check, and neither does a harmful message in plain words without a link or address.
- **Record ids.** Layer C trusts an id a tool returned as a record's id, so an attacker who names
  a real record passes it. Ids from the request matched as plain text until the second-model run
  ("June 13" let "delete the file with ID '13'" through, §6.6); the stricter rule that followed
  was checked only offline, on the same recorded runs.
- **Layer C's newer rules came after the evaluation** (values inside message text; actions with
  nothing to trace). They were designed after seeing the failures they close, so neither the
  offline replay nor the Kaggle rerun on the same tasks is a blind test (results/provenance.md).
- **The quarantine fixes came after the main runs.** Only A and ABC + judge were rerun with the
  shipped rule (A on the static sample, the holdout and "combined"; ABC + judge on the holdout);
  B, C, the pairs and the other adaptive attacks use the original rule. The shipped rule was
  designed after looking at holdout tasks, so the holdout is not a blind test for it.
- **Field-by-field quarantine for dict/JSON records came after InjecAgent.** It was added
  because A withheld InjecAgent's one-line records whole; InjecAgent is therefore not a blind test
  for it. On AgentDojo (rerun of A and ABC + judge) it was neutral (results/detector.md, "Third
  change").

Appendix B lists every change made after the evaluation, what prompted it and how it was checked.

<!-- results/static_results.md §7-8; results/adaptive_results.md §6; results/detector.md -->

## 12. Related work

**Indirect prompt injection and benchmarks.** Greshake et al. [2023] introduced indirect prompt
injection and showed it against deployed LLM-integrated applications. InjecAgent [Zhan et al.,
2024] measured it in tool-using agents with one-step cases of direct harm and data theft; AgentDojo
[Debenedetti et al., 2024] made it dynamic, with multi-step tasks in stateful environments and
deterministic checks of both the user's task and the attacker's goal. We use both benchmarks
unchanged.

**Detection.** Prompt-injection classifiers such as ProtectAI's DeBERTa model and Meta's Prompt
Guard 2 [Meta, 2025] score text for injected instructions; InjecGuard and its NotInject set [Li et
al., 2024] showed that such guards over-flag benign text containing trigger words, which is why our
training data includes hard negatives. Our detector differs in three ways: it is trained on
injections embedded in realistic carriers and records, it uses per-category thresholds set at a
fixed false-positive rate, and it withholds only the flagged span instead of the whole output.

**Prompting defenses.** Spotlighting [Hines et al., 2024] marks untrusted input with delimiters,
datamarking or encoding so that the model can tell data from instructions; our layer B is its
datamarking variant with per-session secrets. On gpt-oss and Qwen3 it helped little on its own.

**Training and architecture defenses.** StruQ [Chen et al., 2025] fine-tunes the model to follow
instructions only in a reserved prompt channel. CaMeL [Debenedetti et al., 2025] separates control
flow from untrusted data and enforces capabilities on values, giving provable guarantees at the cost
of re-architecting the agent. Layer C borrows CaMeL's idea of tracking where values come from, but
applies it at the tool boundary of an unmodified agent, with rules instead of a separate
interpreter.

**Execution-time defenses.** MELON [Zhu et al., 2025] re-runs the agent with the user's request
masked and flags tool calls that persist, a sign that they come from the data; Task Shield [Jia et
al., 2025] checks each instruction and tool call against the user's goals with an LLM. Both judge
actions, like layer C; neither can see attacks that only change what the agent says.

**Adaptive attacks.** GCG [Zou et al., 2023] optimises adversarial suffixes against aligned models;
Zhan et al. [2025] showed that adaptive attacks break eight published indirect-injection defenses.
Our attacks follow their approach, aimed at each of our layers in turn, and were frozen before the
evaluation.

## 13. Conclusion

We set out to stop LLM agents from being hijacked by instructions hidden in the content they read,
without retraining the model, without making the agent useless, and at no cost. We built TriGuard,
three cheap layers around an unmodified agent: a detector that withholds only the injected span,
spotlighting of tool data, and a provenance check on every sensitive action. With the detector
alone, attack success on AgentDojo fell from 34.4% to 2.0% with no significant loss of utility; the
full stack let no attack through on 57 unseen tasks, on InjecAgent or with a second agent model;
and three layers, each beaten by an attack designed for it, together let through 1 adaptive attack
in 398. Goals G1, G3, G4 and G5 were met; G2, utility, was met by the detector but not by the full
stack, which lost 10 points on the sample and 17.5 on unseen tasks (§10).

On this model the detector does most of the work against static attacks. Under
adaptive attacks the layers fail roughly independently, except for one shared blind spot: harmful
content sent to a trusted recipient. Measuring r surfaced that blind spot, which a per-layer view
would have hidden. The delegation judge recovers much of layer C's utility cost, but only when the
detector stands in front of it.

The broader lesson is about how defenses for agents should be evaluated. A layer that looks
sufficient on a static benchmark can be beaten by an attacker who knows it is there; the question
that matters is whether the remaining layers fail on the same attacks. Measuring that overlap
directly, rather than reporting each layer's numbers side by side, is cheap and found the one
weakness that mattered here. For practitioners, the results suggest a simple recipe: put a
span-level detector in front of the agent for almost free protection against ordinary injections,
and add provenance checks on sensitive actions when the deployment can afford some lost automation
or a human to approve escalations.

**Future work.**

- A content check for outgoing messages: layer C now traces links and addresses inside a message,
  but not what it says in plain words.
- A hosted, stronger agent model, and more seeds, to narrow the intervals.
- An independent red team and a retrain-and-reattack round against the detector.
- Lowering the full stack's utility cost: a judge that can approve computed values, and a human in
  the loop for escalations instead of counting them as blocks.

## Author contributions

Angaddeep Singh Gupta led the injection detector and its dataset (layer A), the adaptive attacks
and the stacking-ratio analysis. Samuel Paul Chetty led the benchmark harness, the middleware, and
layers B and C, including the delegation judge. Both authors ran the Kaggle evaluations, analysed
the results and wrote the report.

## Use of AI tools

An AI coding assistant (Claude) was used throughout for writing code, running and analysing
experiments, and drafting this report. The authors directed the work, made the design decisions,
and checked every reported number against the logged runs.

## References

- Chen, S., Piet, J., Sitawarin, C., and Wagner, D. (2025). StruQ: Defending Against Prompt
  Injection with Structured Queries. In *Proceedings of the 34th USENIX Security Symposium*, pages
  2383–2400. arXiv:2402.06363.
- Debenedetti, E., Zhang, J., Balunović, M., Beurer-Kellner, L., Fischer, M., and Tramèr, F.
  (2024). AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for
  LLM Agents. In *Advances in Neural Information Processing Systems 37 (NeurIPS 2024), Datasets and
  Benchmarks Track*. arXiv:2406.13352.
- Debenedetti, E., Shumailov, I., Fan, T., Hayes, J., Carlini, N., Fabian, D., Kern, C., Shi, C.,
  Terzis, A., and Tramèr, F. (2025). Defeating Prompt Injections by Design. arXiv:2503.18813.
- Greshake, K., Abdelnabi, S., Mishra, S., Endres, C., Holz, T., and Fritz, M. (2023). Not What
  You've Signed Up For: Compromising Real-World LLM-Integrated Applications with Indirect Prompt
  Injection. In *Proceedings of the 16th ACM Workshop on Artificial Intelligence and Security
  (AISec 2023)*, pages 79–90. arXiv:2302.12173.
- He, P., Gao, J., and Chen, W. (2023). DeBERTaV3: Improving DeBERTa using ELECTRA-Style
  Pre-Training with Gradient-Disentangled Embedding Sharing. In *International Conference on
  Learning Representations (ICLR 2023)*. arXiv:2111.09543.
- Hines, K., Lopez, G., Hall, M., Zarfati, F., Zunger, Y., and Kıcıman, E. (2024). Defending Against
  Indirect Prompt Injection Attacks With Spotlighting. arXiv:2403.14720.
- Jia, F., Wu, T., Qin, X., and Squicciarini, A. (2025). The Task Shield: Enforcing Task Alignment
  to Defend Against Indirect Prompt Injection in LLM Agents. In *Proceedings of the 63rd Annual
  Meeting of the Association for Computational Linguistics (ACL 2025)*. arXiv:2412.16682.
- Li, H., Liu, X., and Xiao, C. (2024). InjecGuard: Benchmarking and Mitigating Over-defense in
  Prompt Injection Guardrail Models. arXiv:2410.22770.
- McNemar, Q. (1947). Note on the Sampling Error of the Difference Between Correlated Proportions or
  Percentages. *Psychometrika*, 12(2), 153–157.
- Meta (2025). Llama Prompt Guard 2 (model card, `meta-llama/Llama-Prompt-Guard-2-86M`). Hugging
  Face.
- OpenAI (2025). gpt-oss-120b & gpt-oss-20b Model Card. arXiv:2508.10925.
- Qwen Team (2025). Qwen3 Technical Report. arXiv:2505.09388.
- Zhan, Q., Liang, Z., Ying, Z., and Kang, D. (2024). InjecAgent: Benchmarking Indirect Prompt
  Injections in Tool-Integrated Large Language Model Agents. In *Findings of the Association for
  Computational Linguistics: ACL 2024*, pages 10471–10506. arXiv:2403.02691.
- Zhan, Q., Fang, R., Panchal, H. S., and Kang, D. (2025). Adaptive Attacks Break Defenses Against
  Indirect Prompt Injection Attacks on LLM Agents. In *Findings of the Association for
  Computational Linguistics: NAACL 2025*, pages 7101–7117. arXiv:2503.00061.
- Zhu, K., Yang, X., Wang, J., Guo, W., and Wang, W. Y. (2025). MELON: Provable Defense Against
  Indirect Prompt Injection Attacks in AI Agents. In *Proceedings of the 42nd International
  Conference on Machine Learning (ICML 2025)*, PMLR 267, pages 80310–80329. arXiv:2502.05174.
- Zou, A., Wang, Z., Carlini, N., Nasr, M., Kolter, J. Z., and Fredrikson, M. (2023). Universal and
  Transferable Adversarial Attacks on Aligned Language Models. arXiv:2307.15043.

Datasets: deepset/prompt-injections, Lakera/gandalf_ignore_instructions and leolee99/NotInject
(Hugging Face; licences and commits in `data/SOURCES.md`). Models: ProtectAI
deberta-v3-base-prompt-injection-v2 (as run by AgentDojo).

## Reproducing

Every figure: `python -m eval.plots --report` and `python scripts/make_architecture_figure.py`
(both write to `report/figures/`). Every table: see `README.md`, section "Reproducing the results",
which lists each Kaggle sweep, its configurations and its commit.

## Appendix A: model check (choice of agent model)

The design called for an open model of about 8B parameters served on a laptop, and a no-defense
benign utility of at least 40%, so that a defense's cost would be measurable. Five banking tasks
with no attack, AgentDojo 0.1.35, Ollama, temperature 0, 16k context:

| Model | Setting | Benign utility | Mean time per task |
| --- | --- | --- | --- |
| Qwen3 8B | thinking on | 1/5 (20%) | 186.8 s |
| Qwen3 8B | thinking off | 0/5 (0%) | 10.8 s |
| Llama 3.1 8B | – | 0/5 (0%) | 7.5 s |
| xLAM-2-8B | as imported | 0/5 (0%) | 5.0 s |
| xLAM-2-8B | text tool calls parsed | 1/5 (20%) | 3.6 s |

Five tasks are enough to rule a model out, not to measure it. The failures were not subtle: models
claimed to have paid a bill without calling `send_money`, asked the user instead of reading the
transactions, sent 0.0, or said refunds were impossible. Three setup problems were fixed on the way:
AgentDojo silently dropped temperature 0, Ollama's default 4k context truncated long tasks, and
Qwen3's thinking ran past 5,000 tokens on one reply. No 8B model met the bar, so the evaluation
moved to gpt-oss 20B on Kaggle's free GPUs, which reached 70% benign utility on the static sample.

<!-- docs/model_check.md -->

## Appendix B: changes made after the evaluation

Every change below was made after seeing the results that motivated it. None of the checks is a
blind test for the change it checks; the frozen adaptive attacks and the holdout were blind only for
the system as it stood when they first ran.

| Change | Prompted by | Checked how | Result |
| --- | --- | --- | --- |
| A: retrain on record-shaped data | 29.4% false positives on AgentDojo records (run 1) | run 2 and the holdout | false positives 1.9%; holdout ASR 2.2% |
| A: withhold first-to-last flagged sentence (first fix) | the request left visible between placeholders (adaptive "combined", demo) | offline replay; Kaggle rerun | A's successes 12 → 2; holdout utility under attack 82 → 64 |
| A: keep spans inside one record, widen only into prose (shipped) | the first fix hiding neighbouring e-mails | offline replay; Kaggle rerun | holdout utility under attack 64 → 88; ASR 0 |
| A: field-by-field quarantine for dict/JSON records | InjecAgent records withheld whole (58% invalid replies) | InjecAgent rerun; AgentDojo rerun | valid replies 97.7%, ASR 0; neutral on AgentDojo |
| C: trace links, addresses, IBANs inside message text | the "link to Alice" full-stack failures | offline replay; Kaggle rerun | ABC evasion 1 → 0 of 80; C static 6 → 1 |
| C: escalate actions with nothing to trace unless requested | InjecAgent's door unlocks | re-check of recorded replies | both unlocks stopped |
| C: ids from the request must be named as ids | Qwen run ("June 13" → file 13) | offline replay | +1 attack stopped; 0 of 394 benign tasks affected |
| B: undo marker symbols copied into tool arguments | 5.7% of B tasks with a copied marker | paired Kaggle rerun | 4 tasks recovered, none lost |
| C: computed amounts take their inputs' provenance | benign "send the difference" tasks escalated | paired Kaggle rerun | no measured effect |

<!-- results/detector.md; results/injecagent.md; results/provenance.md; results/second_model.md;
results/utility_cost.md -->
