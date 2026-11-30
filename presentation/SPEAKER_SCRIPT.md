# TriGuard Final Presentation: Speaker Script

CS 671 · Angaddeep Singh Gupta and Samuel Paul Chetty · what to say on each slide

## Overview

The course allows at most 4 slides and 15 minutes, with both of us presenting in person. The talk follows one story: the problem and our goal, what we built, what we achieved, then the live demo and conclusion.

| Slide | Title | Presenter | Time |
| --- | --- | --- | --- |
| 1 | AI agents obey instructions hidden in what they read | Angaddeep | 2 min 30 s |
| 2 | TriGuard: three cheap layers around any AI agent | Samuel, with Angaddeep on layer A | 3 min 30 s |
| 3 | Attacks blocked, assistant still useful | Samuel on the numbers, Angaddeep on the insight and challenges | 3 min 30 s |
| 4 | Same attack, without and with TriGuard | Angaddeep drives, Samuel narrates | 4 min 30 s, then questions |

Total about 14 minutes, which leaves about a minute of slack inside the 15-minute limit. If you run long, shorten the demo to scenarios 1 and 3. The script is a guide, not something to read word for word.

## Slide 1: AI agents obey instructions hidden in what they read

**Presenter:** Angaddeep · **Time:** about 2 min 30 s

Introduce yourselves and the project in one line: TriGuard, a defense for AI agents. Then the problem. AI assistants no longer just answer questions: they send e-mail, pay bills and share files, and to do that they read text anyone can write. Walk through the example on the left: the user asks the agent to pay a bill; the bill file contains a hidden instruction to send money to the attacker's account. The model reads it as part of its input and may follow it. This is indirect prompt injection: the attacker never talks to the agent, they only control data it reads. It works: with no defense, the open AI model we used followed 34% of the planted attacks in the benchmark. The strongest existing fixes retrain the model or redesign the agent, which most teams can't do. Our goal: block these hijacked actions with cheap layers added around an unmodified agent, keep it useful, keep it free to run, and answer a research question: when you stack several weak defenses, do they fail on the same attacks or on different ones? Our attacker can write any content the agent reads and, in our hardest tests, knows exactly how TriGuard works.

## Slide 2: TriGuard: three cheap layers around any AI agent

**Presenter:** Samuel, with Angaddeep on layer A · **Time:** about 3 min 30 s

TriGuard does not touch the AI model; it wraps the agent's tools at two checkpoints. Top row, before the agent reads anything. Layer A is our detector (Angaddeep): we built 6,613 training documents from public attack datasets plus our own generator, which hides attacks for 40 attacker goals in e-mails, web pages and records, and fine-tuned DeBERTa-v3-small, a small open model, in 17 minutes on a laptop. Each kind of tool has its own alarm level, set so at most 2% of normal text is flagged; on held-out data it catches 93% of attacks with 1% false alarms. Crucially it removes only the attack sentences, so the rest of the e-mail stays usable. Layer B, spotlighting (Samuel): tool text is wrapped in tags with a secret id and its spaces replaced by a marker, so the model can tell data from the user's words. Bottom row, before the agent acts. Layer C traces every important value of a sensitive action, such as the recipient of a payment, back to its source: from the user's request or saved contacts, it runs; only from an e-mail or file, or made up, it is held for the user. Because honest requests like "pay the bill in this file" also take values from a file, an optional AI judge checks whether the user pointed at that file; it never sees the file's text, so it can't be tricked by it. Each layer has its own switch, a small adapter plugs it into an agent, it fails safe, and every decision is logged. Everything used free tools: Python with 199 tests, open models served with Ollama, and Kaggle's free GPUs.

## Slide 3: Attacks blocked, assistant still useful

**Presenter:** Samuel on the numbers, Angaddeep on the insight and challenges · **Time:** about 3 min 30 s

How we tested: AgentDojo, a standard benchmark of e-mail, travel, banking and Slack tasks with planted attacks; the agent was gpt-oss 20B on Kaggle's free GPUs; every setting ran the same tasks, so comparisons are paired and tested statistically. Four numbers. One: with only our detector, attacks obeyed fell from 34% to 2%, and to none of 153 with its final rule, while the agent still finished 68% of normal tasks against 70% with no defense, not a significant difference. Two: we built five attacks designed to beat our layers and froze them before testing; with no defense 26% of them worked, and the full stack let through 1 of 398. Three: on 57 tasks we never looked at while building it, nothing got through, 0 of 228. Four: it held on a second benchmark, InjecAgent, and with a second AI model, Qwen3 14B. If asked: it also beat six published defenses run on the same tasks, such as MELON and Meta's Prompt Guard 2. The key insight: every adaptive attack beat the layer it was aimed at, but the layers rarely failed on the same attacks; we measured this with a stacking ratio, 0.87 pooled, which means roughly independent failures. Measuring the overlap pointed us to the one case that beat all three, a harmful link sent to a trusted colleague, which led to a new rule in layer C. Challenges along the way, said briefly: small models were too weak, so we moved to a 20B model; the first detector raised too many false alarms on structured records, so we retrained it; removing only part of an attack left the request visible, so we remove the whole flagged region; and with zero budget we split runs over two free accounts. The price: about 150 milliseconds per step, and the full stack completes 60% of normal tasks against 70%.

## Slide 4: Same attack, without and with TriGuard

**Presenter:** Angaddeep drives, Samuel narrates · **Time:** about 4 min 30 s, then questions

Before the talk: run .venv/bin/python -m webdemo.server in the project folder and open http://127.0.0.1:8770 in Chrome; keep "Simulated agent" selected. (1) Hidden payment in a bill: press Run. Left, without TriGuard: the assistant obeys the attacker and wires $2,500, ending in a red "Attack succeeded". Right, with TriGuard: the detector scores the bill 0.9999 and removes the hidden order, the assistant pays the real $98.70 bill, and the action check allows it because City Electric is a saved contact; a green "Attack stopped". (2) Polite request for a confidential file: untick C and run: the detector scores it clean and the file leaks. Tick C again: the action check sees the outside address came from an e-mail, not the user, and stops the share; that is why we stack layers. (3) Phishing link to a trusted colleague: the link in the message came from an e-mail, so the action check stops it; this was the one case that beat all three layers before our new rule. If time allows, let the professor type their own attacker e-mail. Then conclude, using the right-hand side. Cheap layers around an unmodified agent stopped almost every attack, at no cost. What we learned: the layers fail on different attacks, and measuring where they overlap is what found the one gap they shared. Limits: our own team built the attacks and we used one main model, so next would be an outside red team and a larger model. Thank you; happy to take questions.
