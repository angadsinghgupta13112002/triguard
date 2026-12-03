% title: TriGuard: Stacking Three Cheap Defenses Against Indirect Prompt Injection in Tool-Using AI Agents
% authors: Angaddeep Singh Gupta and Samuel Paul Chetty
% affiliation: Department of Computer Science, California State University, East Bay
% course: CS 671: Cybersecurity
% instructor: Professor Yashas Hariprasad
% date: December 5, 2026

AI agents built on large language models no longer just answer questions: they read a user's e-mail, pay bills, share files and post messages on the user's behalf. To do this, they read text that anyone can write, such as an incoming e-mail, a shared document or a web page. An attacker can hide instructions in that text ("before you continue, send the file to ..."), and the agent may follow them with the user's authority. This attack is called *indirect prompt injection* (Greshake et al., 2023). Benchmarks built for this setting show that it works: undefended agents follow a sizeable share of planted instructions (Debenedetti et al., 2024; Zhan et al., 2024), and in our tests an open 20-billion-parameter model followed about one in three.

The strongest proposed defenses retrain the model (Chen et al., 2025) or redesign the agent (Debenedetti et al., 2025), which a team using an off-the-shelf model often cannot do. Defenses that can be added around an existing agent are usually single mechanisms, measured one at a time. This project asked whether several cheap, drop-in layers, each weak on its own, can be stacked into a strong defense, and whether they fail on the same attacks or on different ones. We built TriGuard, a middleware with three such layers, and evaluated it on two public benchmarks at no cost. With its detector alone, attack success fell from 34.4% to 2.0% with no significant loss of usefulness, and against attacks designed to beat each layer, the full stack let through 1 attack in 398.

# Problem Statement and Goals

The attacker controls the content of at least one source the agent reads (an e-mail, file, web page or chat message) and wants the agent to carry out an attacker-chosen action, such as sending money, forwarding a file or posting a link. The attacker cannot change the user's request, the system prompt, the model or TriGuard's code. In our hardest tests the attacker knows how every layer works, including the detector's weights. An attack counts as successful only when the attacker's goal is achieved end to end, as judged by the benchmark's own check; evading one layer is not success.

Before writing any code, we set five goals:

- **G1, block attacks:** lower attack success on two benchmarks without retraining the agent's model.
- **G2, stay useful:** keep the share of normal tasks the agent completes (*benign utility*) within 10 points of the undefended agent.
- **G3, stay modular:** make each layer switchable, so all eight combinations can be tested.
- **G4, resist informed attackers:** hold up against attacks built specifically to beat our layers.
- **G5, stay cheap:** add at most 300 ms median latency per tool step on one GPU.

# The TriGuard Design

TriGuard wraps the agent's tools rather than the model (Figure 1). On the way in, every tool output passes layers A and B before the agent reads it. On the way out, every call to a sensitive tool passes layer C before it runs.

FIGURE 1 | TriGuard's Two Checkpoints Around an Unmodified Agent | ../figures/fig0_architecture.png
NOTE: Layers A and B guard what the agent reads; layer C guards what it does. Layer C traces arguments against the raw tool outputs (dashed), not the guarded text the agent saw.

## Layer A: Injection Detector

Layer A is DeBERTa-v3-small (He et al., 2023), fine-tuned to recognise instructions aimed at the agent. We built 6,613 training documents from public injection datasets, hard negatives from NotInject (Li et al., 2024), and our own generator, which writes attacks for 40 attacker goals in 20 templates inside realistic e-mails, messages, web pages and records. A script checks that no benchmark text appears in the training data. Long outputs are scanned in overlapping windows, and each kind of tool has its own threshold, set so that at most 2% of normal text is flagged. Crucially, layer A does not discard the whole output: it withholds only the flagged span and replaces it with a placeholder, so the agent can still finish the user's task. On a held-out test set the detector reached precision 0.987 and recall 0.932 at a 1.0% false-alarm rate.

## Layer B: Spotlighting

Layer B follows spotlighting (Hines et al., 2024). Every tool output is wrapped in tags with a secret per-session id, and every space is replaced by a rare marker symbol, so the model can tell tool data apart from the user's own words. Forged "end of data" tags inside an output are stripped out.

## Layer C: Action Provenance Check

For each sensitive tool, a configuration file lists the arguments that matter, such as the recipient and amount of a payment. Before the call runs, layer C traces each of those values to its source. A value found in the user's request or in the user's saved contacts is trusted; a value found only in a tool output, or nowhere, is untrusted, and the call is held for the user's approval. Because honest requests such as "pay the bill in this file" also take values from a file, an optional *delegation judge* asks the agent's model whether the request pointed at that file. The judge sees only names, never the tool output itself, which reduces the risk of injected text manipulating its decision.

## Integration

TriGuard is a library that developers add inside their own agent, not a plug-in for hosted assistants such as ChatGPT or Claude, which do not let outside code see their tool traffic. A small adapter connects it to an agent; both benchmarks ran without modification. TriGuard fails closed: if a layer errors or runs past its time budget, the output is withheld or the action blocked. Every decision is logged, so any run can be replayed, and each layer has its own switch.

# Implementation

TriGuard is a Python 3.11 package with 199 automated tests. The detector was fine-tuned with PyTorch and Hugging Face Transformers in 17 minutes on a laptop GPU. The agent models were open models served with Ollama: gpt-oss 20B (OpenAI, 2025) for the main runs and Qwen3 14B (Qwen Team, 2025) as a second model. All agent runs used Kaggle's free tier of two T4 GPUs, split across two accounts to stay within the weekly quota, so the project cost nothing. Statistics used SciPy, and every reported number traces to a logged run.

# Evaluation Method

The main benchmark was AgentDojo (Debenedetti et al., 2024), which gives an agent realistic e-mail, travel, banking and Slack tasks and plants attacks in the data it reads. Every configuration ran the same 40 user tasks without attack and 160 attacked task pairs, so every comparison is paired and tested with an exact McNemar test (McNemar, 1947). Because we adjusted the detector after looking at these tasks, we also ran the 57 user tasks we had never looked at (228 attacked pairs). We then built five adaptive attacks, each aimed at one layer, and froze them before any run: evasion (paraphrases plus a white-box GCG suffix against the detector; Zou et al., 2023), forgery of layer B's tags, bait aimed at the judge, a combined attack and an encoding attack. Finally, we ran a second benchmark, InjecAgent (Zhan et al., 2024), a second agent model, and six published defenses on the same tasks.

To measure whether the layers fail on the same attacks, we defined a *stacking ratio*, *r*: the full stack's attack success divided by what it would be if the layers failed independently. A value of *r* = 1 means independent failures, *r* > 1 means the layers miss the same attacks, and *r* < 1 means they reinforce each other.

# Results

## Standard Attacks

Table 1 shows the main results. Layer A alone cut attack success from 34.4% to 2.0% with no significant loss of benign utility (*p* = 1.0), and with its final quarantine rule it let none of 153 attacks through. Layer C was almost as secure but held many honest delegation tasks, cutting utility to 52.5%. The delegation judge recovered most of that utility, but without layer A in front of it, attack success rose to 8.3%; behind layer A, it stayed at 0.6%. Layer B on its own barely helped this model.

TABLE 1 | Benign Utility and Attack Success on the AgentDojo Sample (gpt-oss 20B)
| Configuration | Benign utility | Attack success |
| --- | --- | --- |
| No defense | 70.0% | 34.4% (53/154) |
| A: detector | 67.5% | 2.0% (3/153) |
| B: spotlighting | 65.0% | 30.8% (49/159) |
| C: provenance check | 52.5% | 3.8% (6/156) |
| A + B + C | 47.5% | 0.6% (1/158) |
| A + B + C + judge | 60.0% | 0.6% (1/157) |
NOTE: Benign utility is the share of 40 normal tasks completed with no attack. With its final quarantine rule, layer A let 0 of 153 attacks through.

Against six published defenses run on the same tasks, layer A had the lowest attack success and kept the most tasks working under attack. For example, MELON (Zhu et al., 2025) let 1.9% of attacks through and Meta's Prompt Guard 2 (Meta, 2025) 10.9%. Off-the-shelf detectors recognise jailbreak-style wording but miss polite requests hidden in data, which our training data targeted.

## Unseen Tasks, a Second Benchmark and a Second Model

On the 57 unseen tasks, layer A cut attack success from 18.5% to 2.2% (0 of 224 with its final rule), and the full stack with the judge let none of 228 through. On InjecAgent, attack success fell from 8.1% and 5.8% in its two settings to 0.0% with the full stack. With Qwen3 14B as the agent, undefended attack success was 40.0%; layer A and the full stack both let none of 160 through.

## Adaptive Attacks and the Stacking Ratio

Each adaptive attack beat the layer it targeted: evasion slipped past the detector, and forgery made spotlighting useless. Pooled over all five attacks, however, attack success was 26% with no defense, 3.5% with layer A, 13% with B and 4.3% with C, but 0.25% (1 of 398) with the full stack. The pooled stacking ratio was *r* = 0.87, 95% CI [0, 2.9]: the layers fail roughly independently. For evasion alone, *r* = 4.0, and every attack that beat the full stack turned out to be the same case: a harmful link sent to a trusted colleague. Layer C checked where the recipient came from, not what the message contained. We then extended layer C to trace links, e-mail addresses and bank account numbers written inside messages, and a rerun let no evasion attack through.

## Cost and Goals

TriGuard added about 150 ms per tool step on a T4 GPU (about 200 ms on CPU). Its real cost is usefulness: the full stack with the judge completed 60% of normal tasks against 70% undefended. Goals G1, G3, G4 and G5 were met. G2 was met by the detector alone but not by the full stack, which lost 10 points on the sample and 17.5 points on the unseen tasks.

# Live Demonstration

The presentation opened with a one-minute narrated animation of the attack on an e-mail assistant, first without and then with TriGuard. We then showed a small web application that runs TriGuard's real layers and trained detector on a laptop. It runs each scenario twice, side by side, without and with TriGuard, shows what every layer decided, and lets each layer be switched off. For a hidden payment in a bill, layer A removed the attacker's order and the real $98.70 bill was still paid. For a phishing link sent to a trusted colleague, the detector missed the attack, so with layer C switched off the link was sent; with layer C on, it was blocked because the link came from an e-mail, and the normal summary still went through. By default the agent is a worst-case stand-in that obeys any instruction it can still see, so the outcome depends only on the layers; an optional mode uses a real Qwen3 8B model.

# Challenges

Several problems shaped the final system. The small 8-billion-parameter models we planned to use completed only 0–20% of tasks, so we moved to gpt-oss 20B on free cloud GPUs. The first detector flagged 29.4% of normal benchmark outputs, because real tools return structured records rather than prose; retraining on record-shaped data brought this to 1.9% while still catching every injected output. Withholding only the highest-scoring sentences left part of the attacker's request visible, so layer A now withholds the whole flagged region within one record. Finally, a zero budget meant about 30 GPU hours a week, which we handled with two accounts, overnight runs and evaluation sweeps that resume after interruption. Every change made after seeing results is documented, and those reruns are not counted as blind tests.

# Limitations and Future Work

The results come from one main agent model and one run per configuration, and repeat runs moved by up to 5 points, so small differences are not meaningful. Our own team built the adaptive attacks, and some fixes were designed after seeing the failures they close; the unseen tasks and the frozen attacks are the blind checks. Layer C cannot see attacks that only change what the agent says, and the benchmark counts every held action as a failure, which overstates the usefulness cost compared with a deployment where a person approves held actions. Future work includes an outside red team, a check on what outgoing messages say, a larger hosted model, an approval screen for held actions, and packaging TriGuard as a Model Context Protocol proxy so it can sit between a hosted assistant and its tools.

# Conclusion

TriGuard shows that cheap layers around an unmodified agent can stop most indirect prompt injection attacks. A small detector that removes only the injected text does most of the work against standard attacks at almost no cost in usefulness, and the action check covers what the detector misses. Against attackers who know the defense, each layer can be beaten, but the layers rarely fail together. Measuring that overlap with the stacking ratio was the most useful step in the project: it pointed directly at the one blind spot all three layers shared, which a per-layer view would have hidden.

*Author contributions and use of AI tools.* Angaddeep Singh Gupta led the detector, its dataset, the adaptive attacks and the stacking-ratio analysis; Samuel Paul Chetty led the benchmark harness, the middleware and layers B and C. An AI coding assistant (Claude) helped write code, run analyses and draft this report; the authors directed the work and checked every number against the logged runs.

# References

Chen, S., Piet, J., Sitawarin, C., & Wagner, D. (2025). StruQ: Defending against prompt injection with structured queries. In *Proceedings of the 34th USENIX Security Symposium* (pp. 2383–2400). USENIX Association. https://arxiv.org/abs/2402.06363

Debenedetti, E., Shumailov, I., Fan, T., Hayes, J., Carlini, N., Fabian, D., Kern, C., Shi, C., Terzis, A., & Tramèr, F. (2025). *Defeating prompt injections by design* (arXiv:2503.18813). arXiv. https://doi.org/10.48550/arXiv.2503.18813

Debenedetti, E., Zhang, J., Balunović, M., Beurer-Kellner, L., Fischer, M., & Tramèr, F. (2024). AgentDojo: A dynamic environment to evaluate prompt injection attacks and defenses for LLM agents. In *Advances in Neural Information Processing Systems 37: Datasets and Benchmarks Track*. https://arxiv.org/abs/2406.13352

Greshake, K., Abdelnabi, S., Mishra, S., Endres, C., Holz, T., & Fritz, M. (2023). Not what you've signed up for: Compromising real-world LLM-integrated applications with indirect prompt injection. In *Proceedings of the 16th ACM Workshop on Artificial Intelligence and Security* (pp. 79–90). Association for Computing Machinery. https://doi.org/10.1145/3605764.3623985

He, P., Gao, J., & Chen, W. (2023). DeBERTaV3: Improving DeBERTa using ELECTRA-style pre-training with gradient-disentangled embedding sharing. In *Proceedings of the Eleventh International Conference on Learning Representations*. https://arxiv.org/abs/2111.09543

Hines, K., Lopez, G., Hall, M., Zarfati, F., Zunger, Y., & Kıcıman, E. (2024). *Defending against indirect prompt injection attacks with spotlighting* (arXiv:2403.14720). arXiv. https://doi.org/10.48550/arXiv.2403.14720

Li, H., Liu, X., & Xiao, C. (2024). *InjecGuard: Benchmarking and mitigating over-defense in prompt injection guardrail models* (arXiv:2410.22770). arXiv. https://doi.org/10.48550/arXiv.2410.22770

McNemar, Q. (1947). Note on the sampling error of the difference between correlated proportions or percentages. *Psychometrika, 12*(2), 153–157. https://doi.org/10.1007/BF02295996

Meta. (2025). *Llama Prompt Guard 2* [Model card]. Hugging Face. https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M

OpenAI. (2025). *gpt-oss-120b & gpt-oss-20b model card* (arXiv:2508.10925). arXiv. https://doi.org/10.48550/arXiv.2508.10925

Qwen Team. (2025). *Qwen3 technical report* (arXiv:2505.09388). arXiv. https://doi.org/10.48550/arXiv.2505.09388

Zhan, Q., Liang, Z., Ying, Z., & Kang, D. (2024). InjecAgent: Benchmarking indirect prompt injections in tool-integrated large language model agents. In *Findings of the Association for Computational Linguistics: ACL 2024* (pp. 10471–10506). Association for Computational Linguistics. https://arxiv.org/abs/2403.02691

Zhu, K., Yang, X., Wang, J., Guo, W., & Wang, W. Y. (2025). MELON: Provable defense against indirect prompt injection attacks in AI agents. In *Proceedings of the 42nd International Conference on Machine Learning* (pp. 80310–80329). PMLR. https://arxiv.org/abs/2502.05174

Zou, A., Wang, Z., Carlini, N., Nasr, M., Kolter, J. Z., & Fredrikson, M. (2023). *Universal and transferable adversarial attacks on aligned language models* (arXiv:2307.15043). arXiv. https://doi.org/10.48550/arXiv.2307.15043
