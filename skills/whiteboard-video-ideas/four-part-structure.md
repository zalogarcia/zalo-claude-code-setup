# The 4 part structure: WHY, WHAT, HOW, WHAT IF

Locked by Zalo on 2026-10-05. Every whiteboard video teaches in this order, and the bullets and
the board follow it. `scripts/fourpart.py` checks a plan against this page; `write-beats.py` and
`build-pdf.py` refuse a plan that fails.

His words (Telegram, 2026-10-05, dictated): "what I wanna do with my videos and the teachings of
it, it's gonna be the framework of, I wanna teach some more, where it's a why, which is a problem
basically, why, what, how, what if. That's gonna structure what I wanna do. You can look at my
second brain to pull some information from there on how we can make it better and structure it. And
then so that the bullet points that you give me for these are related to that structure. And then
the same with the image that I'm gonna draw in the whiteboard."

"I wanna teach some more" is a voice typing slip for the framework's name. His second brain has no
note that names it. From general knowledge the four questions in this order are the 4MAT teaching
cycle (Bernice McCarthy, 1980). The name is unconfirmed; the four parts are his.

## The viewer

A seven figure owner with no AI knowledge. He wants enough to decide and to trust, not to build.

## The parts, in order

| Part | Its job for this owner | Bullets | Time, in a video of about 8 min | On the board |
| --- | --- | --- | --- | --- |
| Hook | The first 5 seconds. One line that calls him out and names the problem. It opens WHY; it is not a part of its own. | 1 line | 5 s | nothing yet |
| WHY | The problem. Why he should care: the money he loses or the fear he has, in his words. He nods "that is me". | 1 to 2 | about 1 to 1.5 min | he draws the problem: red |
| WHAT | The idea. What it really is, as one picture and plain words. One concept, no jargon. | 1 to 2 | about 1 to 1.5 min | the structure: black, and blue for the customer |
| HOW | The steps. How it works in his business, 2 to 3 steps in order. Not how to build it: he buys, he does not build. | 2 to 3 | about 3 to 4 min | he draws the fix: green |
| WHAT IF | The outcome. What if he does it (the result), what if he does not (the cost), and the one doubt he still has. It ends on the next step. | 1 to 2 | about 1 to 1.5 min | the payoff, the last thing drawn |
| Close | The AI demo, "link below". It answers the last WHAT IF: "do not take my word, try it". No pitch before this line. | 1 line | 15 s | nothing new |

- The order never changes: WHY, WHAT, HOW, WHAT IF.
- Each part has at least 1 bullet and at most 3. A video has 5 to 8 bullets and fits one PDF page.
- A bullet is a line he can say. A number in a bullet carries its source in the same bullet.
- The spec's `why` key is the evidence line (why the video will pull views). It is not the WHY part.

## The board follows the parts

- The draw order runs through the 4 parts in order. The circled numbers go up from WHY to WHAT IF.
- He draws at least one thing in each part. So a board has at least 4 steps.
- The color key maps onto the parts where it fits: red is the problem (WHY), green is the fix (HOW)
  and the payoff (WHAT IF), black and blue are the structure and the customer (mostly WHAT). The
  key stays the law: a black tradesman drawn during WHY stays black.
- The part names are NOT written on the board (default, 2026-10-05). The board keeps about 6 words.
  The plan groups the circled numbers by part instead. Whether the viewer should see the 4 labels
  is an open question for Zalo; do not add them without his word.
- A circled number on a bullet names a draw step of the same part.

## In the spec

Every beat and every draw step carries `"part"`: `"why"`, `"what"`, `"how"` or `"what if"`.

```json
"beats": [{"part": "why", "t": "LEAKS: money drips out in 3 places", "s": "③"}],
"draw":  [{"part": "why", "step": "③", "what": "Two drips at three spots", "marker": "red", "during": "The three leaks"}]
```

Check a plan: `python3 scripts/fourpart.py filming-plan-YYYY-MM-DD.json` (exit 0 pass, 1 fail).
Test the check: `python3 scripts/fourpart.test.py`.

## Where it comes from

Zalo asked for the structure to be improved from his second brain (`~/dev/second-brain`). The vault
has no note on this framework. These notes shaped the table above:

- `wiki/concepts/webinar-content-formula.md`: each teaching step runs context (why it matters),
  vision, strategy (the how), commitment; the how gets less time than presenters think; 3 to 5
  steps at most. Source of: WHY before HOW, HOW capped at 2 to 3 steps, one idea per video.
- `wiki/concepts/webinar-teaching-language.md`: Fladlien's rule that most of the public needs the
  why before the how. Source of: the order. (His figure is a claim from a whisper transcript. Never
  say it in a video.)
- `wiki/summaries/100m-hooks-playbook.md`: a hook is a call out plus a condition for value, and the
  hook dictates the content. Source of: the hook opens WHY.
- `wiki/concepts/webinar-introduction-formula.md`: never argue with an objection (acknowledge,
  reframe, give a target); sell hope when fear rules a market. Source of: WHAT IF takes one doubt
  and ends on the good outcome.
- `wiki/concepts/webinar-transition-formula.md`: the 60 second recap and the two choices. Source
  of: WHAT IF contrasts doing it with not doing it, with the board as the recap. The pitch half of
  that formula is not used: goodwill first.
- `wiki/concepts/private-beta-framework.md`: "Skepticism is the default when you explain; there's
  nothing to argue with when they experience." Source of: the demo close answers the last WHAT IF.
- `wiki/summaries/the-ai-operator-playbook.md`: "The engineer sells HOW; the Operator sells
  WHAT-HAPPENS." Source of: HOW is how it works for the owner, and WHAT IF carries real weight.
- `wiki/summaries/master-any-ai-course.md`: the mental model comes before any method. Source of:
  WHAT is one plain picture.
- `wiki/concepts/webinar-slide-design.md`: one element at a time, sequence is argument. Source of:
  one drawn thing per point, in part order.

The minutes per part are our own split, and they are the same minutes the plan's cover prints
(`FOUR_PARTS` in `scripts/build-pdf.py`): change both together. The vault gives the ratio inside a
webinar step, not a figure for a short video.
