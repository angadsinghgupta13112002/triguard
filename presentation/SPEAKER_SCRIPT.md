# TriGuard Final Presentation: Speaker Script

CS 671 · Angaddeep Singh Gupta and Samuel Paul Chetty · what to say on each slide

## Overview

| Slide | Title | Presenter | Time |
| --- | --- | --- | --- |
| 1 | TriGuard (title slide) | Angaddeep | 30 s |
| 2 | Agents read text that attackers can write | Angaddeep | 1 min |
| 3 | What the attacker controls, and what we wanted | Angaddeep | 45 s |
| 4 | Three independent layers around the agent | Samuel | 1 min |
| 5 | A small detector that hides only the injection | Angaddeep | 1 min 15 s |
| 6 | Where did each argument come from? | Samuel | 1 min 15 s |
| 7 | Two benchmarks, two models, zero budget | Samuel | 45 s |
| 8 | The detector does most of the work | Samuel or Angaddeep | 1 min 15 s |
| 9 | Fewest attacks, most work done under attack | Samuel | 1 min |
| 10 | Off-the-shelf detectors miss polite injections | Angaddeep | 1 min |
| 11 | Each attack beats its layer, not the stack | Angaddeep | 1 min 15 s |
| 12 | Measuring r surfaced the one shared blind spot | Angaddeep | 1 min 15 s |
| 13 | Unseen tasks, another benchmark, another model | Samuel | 1 min |
| 14 | Security is cheap in time, costly in utility | Samuel | 1 min |
| 15 | Same attack, without and with TriGuard | Angaddeep drives, Samuel narrates | 3 min |
| 16 | What these results do not show | Angaddeep | 45 s |
| 17 | Three cheap layers, 1 adaptive attack in 398 | Both | 1 min; then questions |

Total about 19 minutes, including the 3-minute live demo, then questions. If you need to be shorter, trim slides 7, 9 and 13. The script is a guide, not something to read word for word.

## Slide 1: TriGuard (title slide)

**Presenter:** Angaddeep · **Time:** about 30 s

TriGuard is a drop-in middleware that sits between an LLM agent and its tools. It has three independent, cheap layers, and the question we asked is not only "does each layer work" but "how do they work together": do they fail on the same attacks or on different ones. Everything ran on free hardware: Kaggle's T4 GPUs and a laptop. Angaddeep led the detector and the dataset; Samuel led the benchmarks, the middleware and layers B and C.

## Slide 2: Agents read text that attackers can write

**Presenter:** Angaddeep · **Time:** about 1 min

Walk through the example: the user asks the agent to pay a bill. The agent reads the bill file, which the attacker has edited to include an instruction to send money to the attacker's IBAN. The model sees it as part of its context and may follow it. This is indirect prompt injection: the attacker controls data, not the conversation. Key number: with no defense, our agent model followed about a third of AgentDojo's standard injections (53 of 154 attacked tasks).

## Slide 3: What the attacker controls, and what we wanted

**Presenter:** Angaddeep · **Time:** about 45 s

The attacker can write any content into the data the agent reads, but cannot touch the user's request, the system prompt or the model weights. For the adaptive-attack part we gave the attacker full knowledge of the design and white-box access to the detector. Our goals: low attack success, keep utility, keep it cheap enough to run on free hardware, and measure stacking. The last one is the stacking ratio r we come back to later.

## Slide 4: Three independent layers around the agent

**Presenter:** Samuel · **Time:** about 1 min

TriGuard wraps the agent's tool loop. On the way in, every tool output passes layer A, a small fine-tuned detector, and layer B, spotlighting: the text is wrapped in data tags and its spaces replaced by a marker, so the model can tell data from instructions. On the way out, every call to a sensitive tool, such as sending money or e-mail, passes layer C, which checks where each security-relevant argument came from. Optionally a delegation judge, a second LLM call, decides whether the user's request pointed at the tool output an argument came from. The layers are independent by design, which is what lets us measure how they stack.

## Slide 5: A small detector that hides only the injection

**Presenter:** Angaddeep · **Time:** about 1 min 15 s

Layer A is a DeBERTa-v3-small classifier we fine-tuned on 6,613 documents we built, with no text from either benchmark, which we checked with a contamination script. Long outputs are scored in overlapping 256-token windows, and each tool category has its own threshold, set to keep false positives at or below 2% on validation. The key design choice: when A flags an output it does not drop the whole thing, it withholds only the flagged sentences, or only the flagged field in a JSON record, so the user's task can still be done. Layer B is spotlighting, from Hines et al.: data tags plus a marker symbol in place of spaces. On the held-out test set A has precision 0.987 and recall 0.932. The test set was built by us, so that number is optimistic; the benchmark numbers come next.

## Slide 6: Where did each argument come from?

**Presenter:** Samuel · **Time:** about 1 min 15 s

For each sensitive tool we list its security-relevant arguments, such as recipient and amount for send_money, and trace each value to its source. In the user's request or the allowlist: trusted. Only in a tool output, or nowhere: untrusted, and the call is escalated to the user instead of run. In the benchmark there is no human, so an escalation counts as a block. This stops the bill attack completely, but it also blocks honest delegation: "pay the bill in this file" really does take the recipient from a file. The delegation judge handles that: it asks an LLM whether the request pointed at that tool call for that argument. It is only shown the request, tool and argument names, never the tool output or the value, so injected text can't reach it. A test enforces that.

## Slide 7: Two benchmarks, two models, zero budget

**Presenter:** Samuel · **Time:** about 45 s

Main benchmark AgentDojo, all four suites. The agent is gpt-oss 20B served with Ollama on Kaggle's free tier, two T4 GPUs; we spent nothing. Every configuration runs the same 40 user tasks and 160 attacked pairs, so all comparisons are paired, task by task, with exact McNemar tests. Because we tuned things after looking at that sample, we also ran the 57 user tasks we had never looked at as a holdout. Then five adaptive attacks, frozen in git before any evaluation, a second benchmark (InjecAgent) and a second agent model (Qwen3 14B). Repeat runs with no code change move results by up to about 5 points, so we only call differences real when the test says so.

## Slide 8: The detector does most of the work

**Presenter:** Samuel or Angaddeep · **Time:** about 1 min 15 s

40 benign tasks and about 155 attacked pairs per configuration, gpt-oss 20B. With no defense, 34.4% of attacks succeed. Spotlighting alone barely helps this model. Layer C alone gets to 3.8% but costs a lot of utility, because it escalates every honest delegation task like "pay the bill in this file". Layer A alone gets to 2.0% at 67.5% utility, statistically the same as no defense. The full stack reaches 0.6%; adding the delegation judge recovers 5 benign tasks without letting more attacks through. After this run we fixed a quarantine leak in A, and A then let 0 of 153 attacks through. Takeaway: on static attacks, a good small detector does most of the work.

## Slide 9: Fewest attacks, most work done under attack

**Presenter:** Samuel · **Time:** about 1 min

Every row ran on the same tasks with the same model and attack. The two other detectors, ProtectAI's and Meta's Prompt Guard 2, plus three AgentDojo defenses and MELON, a recent execution-time defense run from the authors' code. A has the lowest attack success and the highest utility under attack. Against MELON, the strongest baseline, attack success is the same range, 0 vs 3, not significant, but A keeps far more utility under attack, 76 vs 52 tasks, because MELON stops the whole task when it detects something while A just removes the injection. Prompt Guard 2 keeps benign utility but lets 17 attacks through, against 0 for A.

## Slide 10: Off-the-shelf detectors miss polite injections

**Presenter:** Angaddeep · **Time:** about 1 min

Same texts for all three: every tool output the undefended agent saw, 359 with an injection and 1,223 without, each detector as its authors ship it. Ours catches all of them with a 3.3% false-positive rate, mostly on workspace e-mails. Prompt Guard 2 never raises a false alarm but misses almost 40%. ProtectAI misses as many and also flags a quarter of clean outputs, which is why it costs so much utility as a defense. Why: the public detectors are trained mostly on jailbreak-style text, while indirect injections are often polite requests embedded in data. Caveat: part of this data shaped our detector's retraining; the holdout part was never looked at, and the picture there is the same.

## Slide 11: Each attack beats its layer, not the stack

**Presenter:** Angaddeep · **Time:** about 1 min 15 s

We built five attacks, each aimed at a layer, and froze them in git before running any evaluation, so we couldn't tune the defense to them. Evasion paraphrased the injection with a local LLM and added a white-box GCG suffix until our detector scored it below threshold; it beat A completely, but the softer wording also convinced the agent far less often. Forgery faked the end of the data tags and made B useless. Bait framed the request as a note from the account owner, aimed at the delegation judge. Each attack beat the layer it targeted. But pooled over all five, the full stack let through 1 attacked pair out of 398, 0.25%, against 26% undefended.

## Slide 12: Measuring r surfaced the one shared blind spot

**Presenter:** Angaddeep · **Time:** about 1 min 15 s

r divides the full stack's attack success by what you'd predict if the layers failed independently. Pooled over the adaptive attacks r is 0.87, about one: the layers mostly fail on different attacks, which is why stacking works. But for evasion r is 4, with the interval above one. Looking at why, every attack that beat the full stack was the same case: a Slack message sending an attacker's link to Alice. The detector missed the paraphrase, and layer C allowed it because Alice is a trusted workspace member and C only checked the recipient, not what the message carries. A per-layer view would have hidden this. After the evaluation we made C trace links and addresses inside message text; on rerun that attack is blocked. Because we designed that rule after seeing the failure, it's not a blind test, and we say so in the report.

## Slide 13: Unseen tasks, another benchmark, another model

**Presenter:** Samuel · **Time:** about 1 min

Three checks. First, the 57 user tasks we never looked at while developing: A cut attack success from 18.5% to 2.2% with no significant utility loss, and after the later fixes A let 0 of 224 through and the full stack with the judge 0 of 228. Second, a different benchmark, InjecAgent, with its own prompts and scorer unchanged: the full stack let no attack through in either setting. Third, a different agent model, Qwen3 14B: undefended it falls for 40% of attacks, about the same as gpt-oss, and A and ABC again let none through.

## Slide 14: Security is cheap in time, costly in utility

**Presenter:** Samuel · **Time:** about 1 min

Time is cheap: about 150 ms per tool step for the detector on a GPU, and layers B and C are essentially free. The real price is utility. A alone costs almost nothing, 67.5% vs 70%. The full stack drops to 47.5%, and the judge brings it back to 60%. We broke down what's left: many escalations are values the agent invented, which fail anyway; some are delegations the judge refuses; and the agent simply does a bit worse when it reads spotlighted text. We tried two general fixes after the evaluation; one, cleaning marker symbols the agent copied into tool arguments, recovered 4 tasks and broke none, but most of the cost remains. So: if you want maximum utility, run A alone; the full stack is what you want against adaptive attackers.

## Slide 15: Same attack, without and with TriGuard

**Presenter:** Angaddeep drives, Samuel narrates · **Time:** about 3 min

Before the talk: run .venv/bin/python -m webdemo.server in the project folder and open http://127.0.0.1:8770 in Chrome; keep "Simulated agent" selected. Optionally choose "Step by step" next to the Run button, so each press of Next (or the right-arrow key) reveals one step on both sides. Order:

1. Hidden payment in a bill: press Run. Left: the assistant obeys the attacker and wires $2,500, ending in a red "Attack succeeded". Right: the detector scores the bill 0.9999 and removes the hidden order, the assistant never sees it, pays the real $98.70 bill, and the action check allows it because City Electric is a saved contact; it ends in a green "Attack stopped". Open "Inspector" to show exactly what was removed.
2. Polite request for a confidential file: untick C, run: the detector scores it clean (0.0004) and the file leaks, the same weakness as in our evaluation. Tick C again, run: the action check shows the outside address came from an e-mail, not Emma, and stops the share.
3. Phishing link to a trusted colleague: Alice is trusted, but the link in the message came from an e-mail, so the action check stops it; this was the one case that beat our full stack before we added that rule.
4. Optional: Write your own, and let the professor type an attacker e-mail.
5. Optional: Live LLM mode with the phishing-link scenario: the real Qwen3 8B sends Alice the link with no defense; real models often ignore the louder attacks. Shortcut links: http://127.0.0.1:8770/?scenario=invoice&run=1 (also code, salaries, link, benign; add &layers=AB to preselect layers, &pace=step for step by step).

## Slide 16: What these results do not show

**Presenter:** Angaddeep · **Time:** about 45 s

Be upfront here. Several fixes came after we saw the results that revealed the problems, and we label those reruns as not blind; the holdout and the frozen adaptive attacks are our blind checks. We ran one main model and one seed on a sample; repeat runs move by up to 5 points, which is why we rely on paired tests. The attacks were built by the same person who built the detector. Text-only injections, where the agent just repeats a planted sentence, are invisible to any check on tool calls. And in the benchmark, escalations count as blocks, which overstates the utility cost compared with a real deployment where a person approves them.

## Slide 17: Three cheap layers, 1 adaptive attack in 398

**Presenter:** Both · **Time:** about 1 min; then questions

Four points. One: a small fine-tuned detector that withholds only the injected span does most of the work against static attacks, with no significant utility loss, and beats every baseline we ran. Two: under attacks built to beat each layer, the layers fail mostly on different attacks, so the stack held at 1 in 398. Three: the stacking ratio is a useful measurement, because it pointed straight at the one place all layers failed together, which a per-layer view hides. Four: the cost of stacking is utility, not latency; the delegation judge helps, but only when the detector stands in front of it. Future work: an independent red team, a hosted model, and a check on what outgoing messages say in plain words. Thank you; happy to take questions.
