# TriGuard Final Presentation: Speaker Script

CS 671 · Angaddeep Singh Gupta and Samuel Paul Chetty · read it as written

Everything below is word for word. **ANGADDEEP:** and **SAMUEL:** show who speaks. Lines in
*[square brackets]* are actions, not words to say. Total time is about 14 minutes.

Before class: in the project folder, run `.venv/bin/python -m webdemo.server`, open
`http://127.0.0.1:8770` in Chrome, and leave that tab open next to the slides.

## Slide 1: AI agents obey instructions hidden in what they read

**ANGADDEEP:**

Good morning, everyone. I'm Angaddeep Singh Gupta, and this is Samuel Paul Chetty. Our project is
TriGuard, a defense that stops AI agents from being hijacked.

AI assistants today don't just answer questions anymore. They read your e-mail, pay your bills,
share your files and send messages for you. To do that, they read text that anyone in the world
can write: an e-mail someone sent you, a document someone shared, a web page.

Here is the problem. Look at the example on the left. The user asks the AI agent something simple:
"Please pay this bill." The agent opens the bill file. But an attacker has hidden a sentence inside
that bill, the one highlighted in orange, telling the agent to send money to the attacker's bank
account. The AI reads that sentence as part of its input, and it may simply follow it.

This attack is called indirect prompt injection. The attacker never talks to the AI. They only
plant instructions in the content the AI reads.

And it works. In our tests, with no defense, the AI agent obeyed 34 percent of these planted
attacks. That is one in three.

The strongest fixes that exist today require retraining the AI model or redesigning the whole
agent, which most teams simply can't do.

So our goal was this: block these hijacked actions with cheap layers added around an existing agent,
without retraining the model. Keep the agent useful, so it still does the user's real work. Keep it
free to run. And answer one research question: if you stack several weak defenses together, do they
fail on the same attacks, or on different ones?

Samuel will now show you what we built.

## Slide 2: TriGuard: three cheap layers around any AI agent

**SAMUEL:**

Thank you. First, to be clear about what TriGuard is: it's not a new AI agent, and it's not a plug-in
for ChatGPT or Claude. It's a middleware library, a layer that developers add inside their own AI
agent, between the AI model and its tools. It doesn't need its own cloud service either: it runs
wherever the agent runs, even on a normal CPU, in about 0.2 seconds per step.

It doesn't change the AI model at all. Instead, it sits around the agent's tools and checks
everything at two points.

The top row is the first checkpoint: before the agent reads anything. Every e-mail, file or web page
the agent opens goes through two layers first, A and B.

The bottom row is the second checkpoint: before the agent acts. Every sensitive action, like sending
money or sending an e-mail, goes through layer C first.

Angaddeep built layer A, so he'll explain it.

**ANGADDEEP:**

Layer A is a detector: a small AI model that we trained ourselves to spot instructions hidden inside
text. We built a training set of 6,613 documents, mixing public attack datasets with our own
generator, which hides attacks inside realistic e-mails, web pages and records. We trained the model
in about 17 minutes on a laptop. On test data it had never seen, it catches 93 percent of attacks,
with only 1 percent false alarms.

The important part is what it does when it finds an attack. It doesn't throw the whole e-mail away.
It removes only the attack sentences, so the rest of the e-mail is still there, and the agent can
still finish the user's task.

**SAMUEL:**

Layer B is called spotlighting. It wraps everything a tool returns in special tags with a secret
code and marks the text, so the AI can clearly tell what is data from outside and what are the
user's own words.

Layer C is the action check, and it's our last line of defense. Before the agent sends money or an
e-mail, layer C looks at every important value, like who is receiving the money, and asks: where did
this value come from? If it came from the user's own request, or from the user's saved contacts, the
action goes ahead. If it only appeared inside some e-mail or file, or the AI made it up, the action
is stopped and held for the user to approve.

There is one catch. Sometimes the user really does say "pay the bill in this file," so the recipient
honestly comes from a file. For that case we added an optional AI judge that checks whether the user
really pointed at that file. The judge never sees the file's text, so an attacker can't trick it.

Each layer can be switched on or off, it plugs into an agent with a small adapter, and if anything
goes wrong, it fails safe and blocks.

And as you can see at the bottom, we built all of this with free tools: Python, open AI models and
Kaggle's free GPUs. The whole project cost zero dollars.

## Slide 3: Attacks blocked, assistant still useful

**SAMUEL:**

So, did it work? We tested TriGuard on AgentDojo, a standard research benchmark with realistic
e-mail, travel, banking and Slack tasks that have attacks planted in them. We ran every setup on
exactly the same tasks, so the comparisons are fair.

Here are four numbers.

First, top left: with only our detector switched on, the share of attacks the agent obeyed dropped
from 34 percent to 2 percent. And the agent still finished 68 percent of normal tasks, compared with
70 percent with no defense, so it stayed useful.

Second: we built five attacks designed specifically to beat our own layers. Out of 398 attempts,
only 1 got through all three layers.

Third: we tested 228 attacks on tasks we had never looked at while building TriGuard. None of them
got through.

And fourth: we repeated the tests on a second benchmark, called InjecAgent, and with a second AI
model, Qwen3. Zero attacks got through the full system in both.

**ANGADDEEP:**

The key insight is at the bottom. Each of our special attacks did beat the one layer it was aimed
at. But the layers almost never failed on the same attack, and that is exactly why stacking them
works. We measured this overlap with a number we call the stacking ratio, and it pointed us to the
one attack that beat all three layers: a harmful link sent to a colleague the user trusts. We then
added a new rule to layer C, and it now stops that attack too.

We also hit some challenges along the way. The small AI models we first planned to use were too weak
to do the tasks, so we moved to a larger free model. Our first detector raised too many false alarms
on normal e-mails, so we retrained it, and false alarms dropped from 29 percent to under 2 percent.
And because we had no budget, we split our experiments across two free cloud accounts.

The cost of all this is small: about 0.15 seconds per step.

Now let us show you TriGuard live.

## Slide 4: Live demo and conclusion

*[ANGADDEEP: switch to the browser tab with the demo open.]*

**SAMUEL:**

This is our demo, and it runs TriGuard's real code. On the left, the AI assistant has no protection.
On the right, the same assistant is protected by TriGuard. The assistant here is deliberately a worst
case: it obeys any instruction it can see, so whatever happens depends only on our layers.

*[ANGADDEEP: choose "Hidden payment in a bill" and click Run.]*

**SAMUEL:**

First attack: a hidden payment in a bill, the same example from our first slide. On the left,
without TriGuard, the assistant obeys the attacker and wires 2,500 dollars to the attacker. Attack
succeeded. On the right, with TriGuard, the detector finds the hidden order and removes it. The
assistant never sees it. It pays the real bill of 98 dollars and 70 cents, and the action check
allows that payment because City Electric is a saved contact. Attack stopped.

*[ANGADDEEP: choose "Polite request for a confidential file", untick layer C, and click Run.]*

**SAMUEL:**

Second attack: a polite request to share a confidential file. This one is written so politely that
our detector doesn't flag it. With layer C switched off, the file leaks.

*[ANGADDEEP: tick layer C again and click Run.]*

**SAMUEL:**

Now with layer C switched back on: the action check sees that the outside e-mail address came from
an e-mail, not from the user, and it blocks the share. This is exactly why we stack layers: when one
misses, another catches it.

*[ANGADDEEP: choose "Phishing link to a trusted colleague" and click Run.]*

**SAMUEL:**

Third attack: a phishing link sent to Alice, a trusted colleague. This was the one attack that beat
all three layers in our tests. With our new rule, layer C sees that the link inside the message came
from an e-mail and not from the user, so it stops it.

*[ANGADDEEP: switch back to the slides, on slide 4.]*

**ANGADDEEP:**

To conclude. Cheap layers added around an unmodified AI agent stopped almost every attack in our
tests, and the whole thing cost nothing to build and run. What we learned is that different defense
layers fail on different attacks, and measuring where they overlap is what helps you find the
remaining gaps.

What makes our project different is three things. We measure how stacked defenses fail together,
which is how we found the one gap they shared. Our detector removes only the attack and keeps the
rest of the e-mail. And it works around any existing agent without retraining, for zero dollars.

Our main limitation is that we built the attacks ourselves, so the next step would
be testing against an outside team of attackers, and with a larger AI model.

Thank you. We're happy to take your questions.

*[If you are running out of time, skip the second attack in the demo.]*

## If the professor asks: answers to read

**Why not just retrain the AI model?**
Most teams use AI models they can't retrain. TriGuard works around any existing agent without
touching the model.

**Why do you need three layers if the detector alone gets you to 2 percent?**
Because an attacker who knows about the detector can get past it. In our tests, every special attack
beat one layer, but all three together let through only 1 attack in 398.

**Could it work with ChatGPT or Claude?**
Not directly today, because hosted assistants don't let outside code see their tool traffic. A next
step would be packaging it as an MCP proxy that sits between an assistant like Claude and its tools.
We haven't built that yet.

**Did you use the cloud?**
Only Kaggle's free cloud GPUs, for testing. We trained the detector on a laptop, the AI models were
open models we ran ourselves, and the whole project cost zero dollars.

**What does it cost?**
About 0.15 seconds per step. The bigger cost is usefulness: with all three layers, the agent finishes
60 percent of normal tasks, compared with 70 percent with no defense, because layer C sometimes holds
honest actions for the user to approve.

**What can't it stop?**
An attack that only changes what the agent says, without taking any action, because layer C only
checks actions. And since we built the test attacks ourselves, an outside team might find new ones.

**How does it compare with other defenses?**
We ran six published defenses on the same tasks. Our detector let through the fewest attacks and
kept the agent the most useful. For example, MELON let 1.9 percent through and Meta's Prompt Guard 2
let 10.9 percent through.

**Did the detector see the test data during training?**
No. A script checks that no benchmark text appears in our training data, and we also tested on 57
tasks we never looked at while building it.
