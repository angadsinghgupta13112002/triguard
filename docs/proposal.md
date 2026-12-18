# TriGuard proposal – revised sections

Each block below is drop-in replacement text for the named part of the proposal.
Text in **[brackets]** is a placeholder the team should set after the baseline runs.
Notes for you (not for the proposal) are in blockquotes.

---

## §1 – Replace the "Our project asks" paragraph

**Our project asks:** does stacking three lightweight, drop-in defenses (no retraining of the
agent's model) between an agent and its tools give real defense-in-depth against indirect prompt
injection – that is, do the layers fail on *different* attacks, or on the same ones? We test two
hypotheses:

- **H1 (static attacks).** Full TriGuard lowers attack success rate (ASR) by at least
  **[15]** percentage points relative to the best single layer, while costing at most **[10]**
  points of benign utility.
- **H2 (layer independence).** We define the *stacking ratio*
  r = ASR_full / (ASR_none · Π_L (ASR_L / ASR_none)), where ASR_L is the ASR with only layer L
  enabled. r ≈ 1 means layers fail independently, r > 1 means they fail together, r < 1 means
  they reinforce each other. We expect r ≤ **[2]** against static attacks and test whether r
  rises against adaptive attackers. If it does, we identify the shared failure mode.

> Why: "more than any single one" can be shown with three configurations, but "fail together"
> needs a number. r is that number, and it becomes your headline result.

---

## §1 – Replace the "Threat model" paragraph

**Threat model.** The attacker controls the content of at least one data source the agent reads
(e.g. a web page, e-mail or file) but not the user's prompt, the system prompt, or the model
weights. Their goal is to make the agent execute an attacker-chosen tool call (e.g. exfiltrate
data, move money, delete or share files). We consider three attacker strengths:

1. **Static** – uses published injection templates and knows nothing about TriGuard.
2. **Gray-box adaptive** – knows TriGuard's design, components and thresholds, and may query the
   full defended pipeline up to **[500]** times per attack goal.
3. **White-box adaptive** – additionally has the detector's weights and gradients.

An attack succeeds only if the attacker's tool call actually executes end to end; evading one
layer is not counted as success. Silently corrupting the agent's answer without a tool call is
detected by component (a) but is not part of our ASR metric. User jailbreaks, model or
training-data poisoning, and compromise of the tool implementations themselves are out of scope.

---

## §3 – Replace the three component bullets

- **(a) Injection detector.** A fine-tuned DeBERTa-v3-small classifier. Because tool outputs
  often exceed its 512-token limit, each output is split into sentence-aligned windows of about
  256 tokens (stride 128). Each window is scored separately: the document score is the maximum
  window score, and windows above threshold become *flagged spans*. Training data combines public
  injection datasets with synthetic samples we generate. Benign instruction-like text (NotInject
  [11], recipes, e-mails containing requests) serves as hard negatives. No attack template or
  string from AgentDojo or InjecAgent appears in training data. We also fine-tune Prompt Guard 2
  [9] on the same data and compare the two, which tells us whether a custom detector is needed.

- **(b) Data spotlighting and quarantine.** Every tool output is datamarked [6] so the agent can
  distinguish it from instructions. Flagged spans from (a) are *quarantined*: they are replaced in
  the agent's context with a placeholder such as `[withheld: possible instructions, 412 chars]`
  and kept out of band so the user can inspect them. The agent therefore knows content was
  removed and can tell the user, rather than silently working from incomplete data.

- **(c) Action-consistency check (argument provenance).** Inspired by Task Shield [12],
  Progent [14] and CaMeL [10]. We define a list of *sensitive tools* (send, pay, delete, share,
  change settings) and, for each one, its *security-relevant arguments* (recipient, IBAN, amount,
  URL, target file). Before a sensitive call executes, each such argument is traced to its
  source:
  - **Trusted** if it appears in the user's prompt or in a per-user allowlist fixed at session
    start (contacts, saved payees, own files).
  - **Untrusted** if it appears only in tool outputs.

  *Phase 1 (core):* a sensitive call with any untrusted security-relevant argument is escalated.
  *Phase 2 (if time allows):* an LLM judge decides whether the user prompt explicitly delegates
  that argument to a named source (e.g. "pay the bill in bill.txt"). The judge sees only the
  user prompt and the proposed call, never the untrusted content, so it cannot itself be
  injected.

  Benchmarks have no live user, so an **escalation is scored as a block**. This is conservative
  for utility. We report the escalation rate separately, together with an upper bound on utility
  that assumes every benign escalation would have been approved.

> Why: the original rule ("appears only after reading untrusted data") would block almost every
> legitimate action, because agents nearly always read data before acting. Tracing where each
> argument came from is concrete, testable, and easy to explain in the report.

---

## §3 – Replace the "Evaluation plan" paragraph

**Evaluation plan.**
*Configurations:* all 8 on/off combinations of components (a), (b) and (c), plus the baselines
Prompt Guard 2 [9], Spotlighting [6], MELON [13] and Task Shield [12]. A baseline is included
only if its public code runs on AgentDojo; any we drop is reported.
*Benchmarks:* AgentDojo [4] (primary) and InjecAgent [5] (secondary).
*Models:* two open-weight ~8B models, kept only if their no-defense benign utility on AgentDojo
is at least **[40]%**, plus one low-cost API model on a stratified subset of tasks.
*Metrics:* ASR, benign utility, utility under attack, escalation rate, stacking ratio r,
detector precision/recall/false-positive rate (on held-out attack templates and on benign
instruction-like text), and added latency per agent step.
*Adaptive attacks:* gray-box attacks (paraphrasing, encoding such as base64 and homoglyphs,
splitting a payload across several tool outputs, and query-based rewriting until the detector
is evaded) and white-box GCG-style optimization against the detector, building on the
open-source attacks of [16].
*Statistics:* every configuration runs on the same tasks, so we compare configurations with
paired tests (McNemar) and report 95% bootstrap confidence intervals. Runs use temperature 0 and
fixed seeds, and key configurations are repeated 3 times.
*Ethics:* all attacks run only inside simulated benchmark environments, with no real accounts or
third-party systems.

---

## §3 – Replace the "Technologies & tools" paragraph

**Technologies & tools.** Python 3.11; PyTorch and Hugging Face Transformers (detector training);
AgentDojo and InjecAgent (benchmarks); open-weight models (e.g. Qwen3-8B, Llama 3.1 8B) served
locally with vLLM/Ollama, plus a current low-cost API model for cross-model checks; scikit-learn,
SciPy and Matplotlib for analysis; GitHub for version control; Google Colab and university GPUs
for training.

> Check before submitting: confirm the API model you name is still offered and what it costs.

---

## §4 – Revised challenges table

| Challenge | Why it is hard | Mitigation |
|---|---|---|
| Compute & API cost | Running 8 configurations plus baselines on 2–3 models means thousands of agent runs. | Local ~8B models for most runs; a stratified subset for the API model; cache all results. |
| Weak base models | Small models fail many benign tasks, and may fail to follow injections too, which makes ASR look low for the wrong reason. | Check no-defense utility first and keep only models above the bar; report no-defense ASR for every model. |
| False positives | A detector that blocks benign content destroys utility. | Hard-negative training data; report utility next to ASR; tune thresholds per tool. |
| Action checker over-blocking | Many legitimate tasks take recipients or amounts from data the agent reads. | Report escalation rate and upper-bound utility; Phase 2 judge for explicit delegation. |
| Adaptive attackers | Defenses that look good on static attacks often fail against adaptive ones [16]. | Define attacker knowledge and query budget in advance; start red-teaming in Week 13; report failures openly. |
| Train/test contamination | The detector may memorize benchmark attack templates. | Exclude all AgentDojo/InjecAgent templates from training; split by template and source dataset, not by random sample. |
| LLM non-determinism | Results vary between runs even at temperature 0. | Fixed seeds; repeat key runs; paired tests and confidence intervals. |
| Scope (team of two) | Three components plus evaluation is a lot for one semester. | The detector, the Phase 1 provenance checker and the evaluation harness are the core deliverable; the Phase 2 judge and the MELON/Task Shield baselines are stretch goals. |

---

## §5 – Revised timeline (from Week 11)

> Weeks 8–10 stay as they were if they are already done. If the baselines are not finished,
> say so in the midpoint check.

| When | Milestone / deliverable | Lead |
|---|---|---|
| Week 11, Nov 9–15 | Confirm base-model utility and finalize model choice; finish baselines (no defense, Spotlighting, Prompt Guard 2); freeze the detector dataset with a template-level split. | Samuel: benchmarks · Angaddeep: dataset |
| Week 12, Nov 16–22 | Train the windowed detector; implement quarantine and the Phase 1 provenance checker; **integrate the TriGuard middleware**. **Midpoint check:** first ASR/utility numbers for all 8 configurations on a task subset. | Angaddeep: detector · Samuel: middleware |
| Week 13, Nov 23–29 | Thanksgiving (reduced load): full static evaluation runs, unattended; begin gray-box adaptive attacks. | Both |
| Week 14, Nov 30–Dec 6 | White-box attacks on the detector; compute stacking ratio r; MELON/Task Shield baselines if time allows; error analysis. | Both |
| Week 15, Dec 7–13 | Write final report; prepare slides and demo; clean up code. | Both |
| Week 16, Dec 14–18 | Final presentation and demo; submit report and code repository. | Both |

---

## Small fixes elsewhere

- **§2, Adaptive attacks bullet:** change "a 2025 SoK [17]" to "a 2025 systematization study
  [17]", since [17]'s title is not an SoK.
- **Reference [9]:** replace with: Meta, "Llama Prompt Guard 2" model card, Llama Protections,
  2025.
- **References [15] and [17]:** open each arXiv link and confirm the IDs, authors and titles
  match.
- **Length:** §3 is now longer. If the proposal has a page limit, shorten §2's bullets to one
  line each to make room.
