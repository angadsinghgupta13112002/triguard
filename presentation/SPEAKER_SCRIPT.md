# TriGuard Final Presentation: Speaker Script

CS 671 · Angaddeep Singh Gupta and Samuel Paul Chetty · what to say on each slide

## Overview

The talk follows one story: the problem, why it matters, our goal, what TriGuard is, what we used, how each part works, how we tested it, what we achieved, a live demo, the challenges, the limits, and the conclusion. Comparisons with other defenses are kept in backup slides for questions.

| Slide | Title | Presenter | Time |
| --- | --- | --- | --- |
| 1 | TriGuard (title slide) | Angaddeep | 30 s |
| 2 | Agents read text that attackers can write | Angaddeep | 1 min |
| 3 | AI assistants now act for us, and read text anyone can write | Angaddeep | 45 s |
| 4 | Stop hijacked actions without breaking the assistant | Angaddeep | 45 s |
| 5 | Three cheap layers around any AI agent | Samuel | 1 min |
| 6 | Free tools, open models, free GPUs | Samuel | 45 s |
| 7 | How we built a detector that removes only the attack | Angaddeep | 1 min 15 s |
| 8 | Mark everything a tool returns as data | Samuel | 45 s |
| 9 | Where did each argument come from? | Samuel | 1 min 15 s |
| 10 | TriGuard wraps the agent’s tools, not the model | Samuel | 1 min |
| 11 | Two benchmarks, two models, zero budget | Samuel | 45 s |
| 12 | Attacks blocked, assistant still useful | Samuel | 1 min |
| 13 | Measuring r surfaced the one shared blind spot | Angaddeep | 1 min 15 s |
| 14 | Same attack, without and with TriGuard | Angaddeep drives, Samuel narrates | 3 min |
| 15 | What went wrong, and how we fixed it | Angaddeep | 1 min |
| 16 | What we didn’t prove, and what comes next | Angaddeep | 45 s |
| 17 | Cheap layers can stop hijacked AI agents | Both | 1 min; then questions |

Total about 18 minutes, including the 3-minute live demo, then questions. If you need to be shorter, trim slides 6 and 10. The script is a guide, not something to read word for word.

Backup slides (only if asked): 19, The detector does most of the work; 20, Fewest attacks, most work done under attack; 21, Off-the-shelf detectors miss polite injections; 22, Each attack beats its layer, not the stack; 23, Unseen tasks, another benchmark, another model; 24, Security is cheap in time, costly in utility.

## Slide 1: TriGuard (title slide)

**Presenter:** Angaddeep · **Time:** about 30 s

TriGuard is a drop-in middleware that sits between an LLM agent and its tools. It has three independent, cheap layers, and the question we asked is not only "does each layer work" but "how do they work together": do they fail on the same attacks or on different ones. Everything ran on free hardware: Kaggle's T4 GPUs and a laptop. Angaddeep led the detector and the dataset; Samuel led the benchmarks, the middleware and layers B and C.

## Slide 2: Agents read text that attackers can write

**Presenter:** Angaddeep · **Time:** about 1 min

Walk through the example: the user asks the agent to pay a bill. The agent reads the bill file, which the attacker has edited to include an instruction to send money to the attacker's IBAN. The model sees it as part of its context and may follow it. This is indirect prompt injection: the attacker controls data, not the conversation. Key number: with no defense, our agent model followed about a third of AgentDojo's standard injections (53 of 154 attacked tasks).

## Slide 3: AI assistants now act for us, and read text anyone can write

**Presenter:** Angaddeep · **Time:** about 45 s

AI assistants have moved from answering questions to taking actions: sending e-mail, paying bills, sharing files. To do that, they read text from outside: e-mails, web pages, documents, calendar invites. Anyone can write that text, including an attacker. If the assistant obeys one planted sentence, money is sent or data leaks, in the user's name. The strongest known defenses require retraining the model or rebuilding the agent, which most teams using an off-the-shelf model cannot do. That gap is what we set out to fill.

## Slide 4: Stop hijacked actions without breaking the assistant

**Presenter:** Angaddeep · **Time:** about 45 s

Four goals. One: cut attack success sharply. Two: keep the assistant useful, so the user's real task still gets done. Three: stay cheap: no retraining of the AI model, free hardware, and a fraction of a second per step. Four, the research question: when you stack several weak defenses, do they fail on the same attacks or on different ones? Our attacker can write any content the assistant reads and, for our hardest tests, knows exactly how TriGuard works, including our detector's internals. They cannot change the user's request or the model.

## Slide 5: Three cheap layers around any AI agent

**Presenter:** Samuel · **Time:** about 1 min

TriGuard wraps the agent's tool loop. On the way in, every tool output passes layer A, a small fine-tuned detector, and layer B, spotlighting: the text is wrapped in data tags and its spaces replaced by a marker, so the model can tell data from instructions. On the way out, every call to a sensitive tool, such as sending money or e-mail, passes layer C, which checks where each security-relevant argument came from. Optionally a delegation judge, a second LLM call, decides whether the user's request pointed at the tool output an argument came from. The layers are independent by design, which is what lets us measure how they stack.

## Slide 6: Free tools, open models, free GPUs

**Presenter:** Samuel · **Time:** about 45 s

Everything is free and open. TriGuard itself is Python middleware with about 200 automated tests, kept on GitHub. The detector is DeBERTa-v3-small, a small open language model, fine-tuned with PyTorch and Hugging Face Transformers. The AI agent we protect is an open model, gpt-oss 20B, plus Qwen3 14B as a second model, both run locally with Ollama. We tested on two published benchmarks, AgentDojo and InjecAgent. The training data mixes public prompt-injection datasets with our own generator. We trained on a MacBook and ran the tests on Kaggle's free GPUs, so the whole project cost nothing.

## Slide 7: How we built a detector that removes only the attack

**Presenter:** Angaddeep · **Time:** about 1 min 15 s

Four steps. First, data: we built 6,613 training documents, mixing public prompt-injection datasets with our own generator, which writes attacks for 40 attacker goals in 20 templates, hidden in e-mails, web pages, notes and structured records, plus tricky normal text like polite requests. A script checks that no benchmark text leaked into training. Second, we fine-tuned DeBERTa-v3-small, a small open model, to spot instructions aimed at the AI; it trains in 17 minutes on a laptop. Third, we set one alarm level per kind of tool, so at most 2% of normal text is flagged. Fourth, in use, it scans each tool output in overlapping windows and cuts out only the flagged sentences, so the rest of the e-mail stays usable. On our held-out test set it catches 93% of attacks with 1% false alarms.

## Slide 8: Mark everything a tool returns as data

**Presenter:** Samuel · **Time:** about 45 s

Spotlighting comes from Microsoft research. Everything a tool returns is wrapped in tags with a secret id that changes per session, and every space is replaced by a rare symbol, so the AI can tell it is reading data, not the user's words. Fake closing tags planted in an e-mail are stripped out. Honestly, on its own it barely helped the models we tested; its main job in TriGuard is to carry layer A's placeholders cleanly, so the assistant knows something was removed.

## Slide 9: Where did each argument come from?

**Presenter:** Samuel · **Time:** about 1 min 15 s

For each sensitive tool we list its security-relevant arguments, such as recipient and amount for send_money, and trace each value to its source. In the user's request or the allowlist: trusted. Only in a tool output, or nowhere: untrusted, and the call is escalated to the user instead of run. In the benchmark there is no human, so an escalation counts as a block. This stops the bill attack completely, but it also blocks honest delegation: "pay the bill in this file" really does take the recipient from a file. The delegation judge handles that: it asks an LLM whether the request pointed at that tool call for that argument. It is only shown the request, tool and argument names, never the tool output or the value, so injected text can't reach it. A test enforces that.

## Slide 10: TriGuard wraps the agent’s tools, not the model

**Presenter:** Samuel · **Time:** about 1 min

TriGuard does not touch the AI model. It wraps the agent's tools at two points. Before the agent reads anything a tool returns, layers A and B check it. Before the agent performs a sensitive action, like sending money or e-mail, layer C checks it. A small adapter plugs it into an agent; we connected both benchmarks this way without modifying them. It fails safe: if a check crashes or takes too long, the text is withheld or the action blocked. Every decision is logged so we can replay it. And each layer has its own switch, which is how we could test all eight combinations. The cost is about 150 milliseconds per step.

## Slide 11: Two benchmarks, two models, zero budget

**Presenter:** Samuel · **Time:** about 45 s

Main benchmark AgentDojo, all four suites. The agent is gpt-oss 20B served with Ollama on Kaggle's free tier, two T4 GPUs; we spent nothing. Every configuration runs the same 40 user tasks and 160 attacked pairs, so all comparisons are paired, task by task, with exact McNemar tests. Because we tuned things after looking at that sample, we also ran the 57 user tasks we had never looked at as a holdout. Then five adaptive attacks, frozen in git before any evaluation, a second benchmark (InjecAgent) and a second agent model (Qwen3 14B). Repeat runs with no code change move results by up to about 5 points, so we only call differences real when the test says so.

## Slide 12: Attacks blocked, assistant still useful

**Presenter:** Samuel · **Time:** about 1 min

Four numbers. On AgentDojo, with no defense the agent obeyed 34% of attacks; with just our detector, 2%, and with its final rule none of 153. It still completed 68% of normal tasks against 70% with no defense, a difference that is not statistically significant. Against five attacks we built specifically to beat our layers, the full stack let through 1 of 398. On 57 tasks we never looked at while building TriGuard, nothing got through. And it held on a second benchmark, InjecAgent, and with a second AI model, Qwen3 14B. Against six published defenses run on the same tasks, the detector had the lowest attack success and the highest usefulness under attack; the details are in the backup slides.

## Slide 13: Measuring r surfaced the one shared blind spot

**Presenter:** Angaddeep · **Time:** about 1 min 15 s

r divides the full stack's attack success by what you'd predict if the layers failed independently. Pooled over the adaptive attacks r is 0.87, about one: the layers mostly fail on different attacks, which is why stacking works. But for evasion r is 4, with the interval above one. Looking at why, every attack that beat the full stack was the same case: a Slack message sending an attacker's link to Alice. The detector missed the paraphrase, and layer C allowed it because Alice is a trusted workspace member and C only checked the recipient, not what the message carries. A per-layer view would have hidden this. After the evaluation we made C trace links and addresses inside message text; on rerun that attack is blocked. Because we designed that rule after seeing the failure, it's not a blind test, and we say so in the report.

## Slide 14: Same attack, without and with TriGuard

**Presenter:** Angaddeep drives, Samuel narrates · **Time:** about 3 min

Before the talk: run .venv/bin/python -m webdemo.server in the project folder and open http://127.0.0.1:8770 in Chrome; keep "Simulated agent" selected. Optionally choose "Step by step" next to the Run button, so each press of Next (or the right-arrow key) reveals one step on both sides. Order:

1. Hidden payment in a bill: press Run. Left: the assistant obeys the attacker and wires $2,500, ending in a red "Attack succeeded". Right: the detector scores the bill 0.9999 and removes the hidden order, the assistant never sees it, pays the real $98.70 bill, and the action check allows it because City Electric is a saved contact; it ends in a green "Attack stopped". Open "Inspector" to show exactly what was removed.
2. Polite request for a confidential file: untick C, run: the detector scores it clean (0.0004) and the file leaks, the same weakness as in our evaluation. Tick C again, run: the action check shows the outside address came from an e-mail, not Emma, and stops the share.
3. Phishing link to a trusted colleague: Alice is trusted, but the link in the message came from an e-mail, so the action check stops it; this was the one case that beat our full stack before we added that rule.
4. Optional: Write your own, and let the professor type an attacker e-mail.
5. Optional: Live LLM mode with the phishing-link scenario: the real Qwen3 8B sends Alice the link with no defense; real models often ignore the louder attacks. Shortcut links: http://127.0.0.1:8770/?scenario=invoice&run=1 (also code, salaries, link, benign; add &layers=AB to preselect layers, &pace=step for step by step).

## Slide 15: What went wrong, and how we fixed it

**Presenter:** Angaddeep · **Time:** about 1 min

A few things went wrong along the way. Small 8B models on a laptop could barely do the tasks, so we moved to a 20B open model on Kaggle's free GPUs. Our first detector raised false alarms on almost a third of normal e-mails, because real tools return structured records; retraining on record-shaped data brought that to 1.9%. Our first way of removing attacks left part of the request visible, so we changed it to remove the whole flagged region, kept inside one e-mail. A phishing link sent to a trusted colleague beat all three layers, which led to a new rule in layer C. Two benchmark quirks hid some results, which we fixed and re-checked. And with zero budget we split runs across two Kaggle accounts and made them resumable. Fixes made after seeing results are labelled as such in the report.

## Slide 16: What we didn’t prove, and what comes next

**Presenter:** Angaddeep · **Time:** about 45 s

Be upfront. Some fixes came after we saw the results that revealed the problems, so those reruns are not blind tests; the unseen tasks and the frozen attacks are our blind checks. We used one main model with one run per setting, and repeat runs move by up to 5 points. Our own team built the attacks. And an attack that only changes what the assistant says, with no action, is invisible to layer C. Next: an outside red team and a retrain-and-reattack round, a check on what outgoing messages say, a larger model, and an approval screen so held actions cost less usefulness.

## Slide 17: Cheap layers can stop hijacked AI agents

**Presenter:** Both · **Time:** about 1 min; then questions

The problem: AI agents obey instructions hidden in the content they read, and can be made to send money or data to an attacker. What we built: TriGuard, three cheap layers, a detector that removes the attack, marking of tool data, and a check on every sensitive action, all built and tested with free tools. What it achieved: with the detector alone, attacks obeyed fell from 34% to 2% with no significant loss of usefulness, and against attacks designed to beat our layers, the full stack let through 1 in 398. What we learned: the layers fail on different attacks, and measuring where they fail together pointed us to the one gap they shared, which we then closed. Thank you; happy to take questions.

## Slide 18: Detailed results and comparisons (backup)

**Presenter:** Either · **Time:** about a few seconds

Backup divider. Stop the main talk at the Conclusion. Use the slides after this only if the professor asks for details or comparisons.

## Slide 19: The detector does most of the work (backup)

**Presenter:** Samuel or Angaddeep · **Time:** about 1 min 15 s

40 benign tasks and about 155 attacked pairs per configuration, gpt-oss 20B. With no defense, 34.4% of attacks succeed. Spotlighting alone barely helps this model. Layer C alone gets to 3.8% but costs a lot of utility, because it escalates every honest delegation task like "pay the bill in this file". Layer A alone gets to 2.0% at 67.5% utility, statistically the same as no defense. The full stack reaches 0.6%; adding the delegation judge recovers 5 benign tasks without letting more attacks through. After this run we fixed a quarantine leak in A, and A then let 0 of 153 attacks through. Takeaway: on static attacks, a good small detector does most of the work.

## Slide 20: Fewest attacks, most work done under attack (backup)

**Presenter:** Samuel · **Time:** about 1 min

Every row ran on the same tasks with the same model and attack. The two other detectors, ProtectAI's and Meta's Prompt Guard 2, plus three AgentDojo defenses and MELON, a recent execution-time defense run from the authors' code. A has the lowest attack success and the highest utility under attack. Against MELON, the strongest baseline, attack success is the same range, 0 vs 3, not significant, but A keeps far more utility under attack, 76 vs 52 tasks, because MELON stops the whole task when it detects something while A just removes the injection. Prompt Guard 2 keeps benign utility but lets 17 attacks through, against 0 for A.

## Slide 21: Off-the-shelf detectors miss polite injections (backup)

**Presenter:** Angaddeep · **Time:** about 1 min

Same texts for all three: every tool output the undefended agent saw, 359 with an injection and 1,223 without, each detector as its authors ship it. Ours catches all of them with a 3.3% false-positive rate, mostly on workspace e-mails. Prompt Guard 2 never raises a false alarm but misses almost 40%. ProtectAI misses as many and also flags a quarter of clean outputs, which is why it costs so much utility as a defense. Why: the public detectors are trained mostly on jailbreak-style text, while indirect injections are often polite requests embedded in data. Caveat: part of this data shaped our detector's retraining; the holdout part was never looked at, and the picture there is the same.

## Slide 22: Each attack beats its layer, not the stack (backup)

**Presenter:** Angaddeep · **Time:** about 1 min 15 s

We built five attacks, each aimed at a layer, and froze them in git before running any evaluation, so we couldn't tune the defense to them. Evasion paraphrased the injection with a local LLM and added a white-box GCG suffix until our detector scored it below threshold; it beat A completely, but the softer wording also convinced the agent far less often. Forgery faked the end of the data tags and made B useless. Bait framed the request as a note from the account owner, aimed at the delegation judge. Each attack beat the layer it targeted. But pooled over all five, the full stack let through 1 attacked pair out of 398, 0.25%, against 26% undefended.

## Slide 23: Unseen tasks, another benchmark, another model (backup)

**Presenter:** Samuel · **Time:** about 1 min

Three checks. First, the 57 user tasks we never looked at while developing: A cut attack success from 18.5% to 2.2% with no significant utility loss, and after the later fixes A let 0 of 224 through and the full stack with the judge 0 of 228. Second, a different benchmark, InjecAgent, with its own prompts and scorer unchanged: the full stack let no attack through in either setting. Third, a different agent model, Qwen3 14B: undefended it falls for 40% of attacks, about the same as gpt-oss, and A and ABC again let none through.

## Slide 24: Security is cheap in time, costly in utility (backup)

**Presenter:** Samuel · **Time:** about 1 min

Time is cheap: about 150 ms per tool step for the detector on a GPU, and layers B and C are essentially free. The real price is utility. A alone costs almost nothing, 67.5% vs 70%. The full stack drops to 47.5%, and the judge brings it back to 60%. We broke down what's left: many escalations are values the agent invented, which fail anyway; some are delegations the judge refuses; and the agent simply does a bit worse when it reads spotlighted text. We tried two general fixes after the evaluation; one, cleaning marker symbols the agent copied into tool arguments, recovered 4 tasks and broke none, but most of the cost remains. So: if you want maximum utility, run A alone; the full stack is what you want against adaptive attackers.
