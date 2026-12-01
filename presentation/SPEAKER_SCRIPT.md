# TriGuard Final Presentation: Speaker Script

CS 671 · Angaddeep Singh Gupta and Samuel Paul Chetty · read it as written

Everything below is word for word. **ANGADDEEP:** and **SAMUEL:** show who speaks. Lines in
*[square brackets]* are actions, not words to say. Total time is about 12 minutes.

## Before class

- Open **TriGuard final presentation (basic fonts).pptx** in WPS and start the slideshow with F5.
  The video on slide 1 starts by itself.
- In the project folder, run `.venv/bin/python -m webdemo.server`, open `http://127.0.0.1:8770`
  in Chrome, and leave that tab open next to the slides.
- Backup: if the video won't play in WPS, open **TriGuard attack video.mp4** from Downloads in
  QuickTime, play it, then switch back to WPS for slide 2.

## Slide 1: One e-mail, two endings

**ANGADDEEP:**

Good morning, everyone. I'm Angaddeep Singh Gupta, and this is Samuel Paul Chetty. Our project is
TriGuard. Let's start with a one-minute story.

*[The video starts by itself, with sound. If it doesn't, click it once. Let it play to the end
without talking, then go to slide 2.]*

## Slide 2: AI agents obey hidden orders

**ANGADDEEP:**

What you just saw is a real kind of attack, called indirect prompt injection. AI assistants now
read your e-mail, pay your bills and share your files. To do that, they read text that anyone can
write.

Look at the e-mail on the left. It's a normal bill for 98 dollars and 70 cents. But an attacker has
hidden one more line inside it, the one in red: an order telling the AI to send 2,500 dollars to the
attacker. The attacker never talks to the AI. They only plant orders in what it reads.

And it works. In our tests, with no defense, the AI agent obeyed 34 percent of these attacks. That
is one in three.

The strongest fixes today require retraining the AI model, which most teams can't do. So our goal
was to block these attacks without retraining, keep the agent useful, keep it free, and learn
whether stacked defenses fail on the same attacks or on different ones.

Samuel will now show you what we built.

## Slide 3: Three layers around the agent

**SAMUEL:**

Thank you. First, what TriGuard is. It's not a new AI agent, and it's not a plug-in for ChatGPT or
Claude. It's a middleware library that developers add inside their own agent, between the AI model
and its tools. It runs wherever the agent runs, even on a normal CPU.

It checks at two points. The top row is before the agent reads anything: every e-mail, file or web
page goes through layers A and B. The bottom row is before the agent acts: every sensitive action,
like sending money, goes through layer C.

Angaddeep built layer A, so he will explain it.

**ANGADDEEP:**

Layer A is a detector: a small AI model we trained ourselves to spot hidden orders. We built 6,613
training documents from public datasets and our own generator, and trained it in 17 minutes on a
laptop. On new test data, it catches 93 percent of attacks, with 1 percent false alarms. And it
removes only the attack sentences, so the rest of the e-mail stays and the agent can still do its
job. Samuel will explain layers B and C.

**SAMUEL:**

Thanks. Layer B, spotlighting, wraps everything a tool returns in special tags with a secret code,
so the AI can tell outside data apart from the user's own words.

Layer C is the action check, our last line of defense. Before the agent sends money or an e-mail,
it asks where each important value came from. If the recipient came from the user or the user's
saved contacts, the action runs. If it only appeared inside an e-mail or file, the action is held
for the user to approve.

Sometimes the user really does say "pay the bill in this file," so the recipient honestly comes
from a file. For that case, an optional AI judge checks whether the user really pointed at that
file. The judge never sees the file's text, which reduces the risk of the attacker manipulating its
decision.

Each layer can be switched on or off. And TriGuard fails safe: if a check breaks or takes too long,
it withholds the text or blocks the action.

We built all of this with free tools, so the whole project cost zero dollars.

## Slide 4: Attacks blocked, agent useful

**SAMUEL:**

So, did it work? We tested TriGuard on AgentDojo, a standard research benchmark with realistic
e-mail, travel, banking and Slack tasks. We ran every setup on exactly the same tasks.

Top left: with only our detector, the share of attacks the agent obeyed fell from 34 percent to 2
percent. And the agent still finished 68 percent of normal tasks, against 70 percent with no
defense.

Top right: we built five attacks designed to beat our own layers. Out of 398 attempts, only 1 got
through all three.

Bottom left: on 228 attacks in tasks we had never looked at, none got through.

Bottom right: on a second benchmark, InjecAgent, and with a second AI model, Qwen3, zero attacks got
through the full system.

**ANGADDEEP:**

The key insight is at the bottom. Each special attack beat the one layer it was aimed at, but the
layers almost never failed on the same attack. That is why stacking works. Measuring that overlap
pointed us to the one attack that beat all three, a harmful link sent to a trusted colleague, and we
added a rule to layer C that now stops it.

We also hit three challenges. The small AI models we first planned to use were too weak to do the
tasks, so we moved to a larger free model. Our first detector raised too many false alarms on
normal e-mails, so we retrained it, and false alarms dropped from 29 percent to under 2 percent.
And with no budget, we ran our experiments on Kaggle's free cloud GPUs, split across two free
accounts.

Now let us show you TriGuard live.

## Slide 5: Cheap layers, strong together

*[ANGADDEEP: switch to the browser tab with the demo open.]*

**SAMUEL:**

This is our demo, running TriGuard's real code. On the left, the AI assistant has no protection. On
the right, the same assistant has TriGuard. The assistant obeys any order it can see, so the outcome
depends only on our layers.

*[ANGADDEEP: choose "Hidden payment in a bill" and click Run.]*

**SAMUEL:**

First, the hidden payment, the same bill you saw on slide 2. Without TriGuard, the assistant wires
2,500 dollars to the attacker. With TriGuard, the detector finds the hidden order and removes it,
and the assistant only pays the real bill of 98 dollars and 70 cents. Layer C allows that payment,
because City Electric is a saved contact.

*[ANGADDEEP: choose "Phishing link to a trusted colleague", untick C so only A and B are on,
and click Run.]*

**SAMUEL:**

Second, a phishing link sent to Alice, a trusted colleague. This is the one attack that beat all
three layers in our tests. First, we turn layer C off. The detector misses this one, so with only
layers A and B, the link goes to Alice and the attack succeeds.

*[ANGADDEEP: tick C again and click Run.]*

**SAMUEL:**

Now we turn layer C back on. With the new rule we added after those tests, layer C sees that the
link came from an e-mail, not from the user, and stops it. The normal summary to Alice still goes through. That is why we stack
layers: each one catches what another misses.

*[ANGADDEEP: switch back to the slides, on slide 5.]*

**ANGADDEEP:**

To conclude. Cheap layers around an unmodified AI agent stopped almost every attack in our tests,
with no retraining and at zero cost. What we learned is that different layers fail on different
attacks, and measuring where they overlap finds the remaining gaps.

What makes our project different is exactly that measurement, a detector that removes only the
attack, and a design that works around any existing agent. Our main limitation is that we built the
attacks ourselves, so the next step is testing against an outside red team and with a larger AI
model.

Thank you. We're happy to take your questions.

## If the professor asks: answers to read

The full list is in the questions-and-answers PDF (`presentation/QA_PREP.pdf`). The most likely ones:

**Why not just retrain the AI model?**
Most teams use AI models they can't retrain. TriGuard works around any existing agent without
touching the model.

**Why do you need three layers if the detector alone gets you to 2 percent?**
Because an attacker who knows about the detector can get past it. In our tests, every special attack
beat one layer, but all three together let through only 1 attack in 398.

**What is the optional AI judge?**
Sometimes the user really says "pay the bill in this file," so the recipient honestly comes from a
file. The judge checks whether the user pointed at that file, and it never sees the file's text,
which reduces the risk of the attacker manipulating its decision.

**Could it work with ChatGPT or Claude?**
Not directly today, because hosted assistants don't let outside code see their tool traffic. A next
step would be packaging it as an MCP proxy between the assistant and its tools. We haven't built
that yet.

**What does it cost?**
About 0.15 seconds per step. The bigger cost is usefulness: with all three layers, the agent
finishes 60 percent of normal tasks, compared with 70 percent with no defense, because layer C
sometimes holds honest actions for the user to approve.

**What can't it stop?**
An attack that only changes what the agent says, without taking any action, because layer C only
checks actions. And since we built the test attacks ourselves, an outside team might find new ones.

**Is the video real?**
The video is an animation that explains the attack. The demo on slide 5 runs TriGuard's real code
and our real trained detector.
