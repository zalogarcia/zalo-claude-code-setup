---
name: digest
description: Make an explanation easy to digest. Plain text always comes first, in short clear sentences (checked by ste-lint.py). At most ONE extra goes with it, chosen by pick-format.py, an exact boxes-and-arrows diagram PNG (flow, sequence, compare, map) or a self-contained interactive HTML page. Use when you explain a system, a report, a plan or a result, or the user asks to "break this down", "make this easier to digest", "diagram this" or "show it as a page". Not for concept art (infographics) or charts from data.
---

Turn anything the user has to understand into text they read in one pass. When the shape of the content earns it, add ONE extra (a diagram or a page) that saves reading time.

## When to invoke

- The user asks you to explain, break down or summarize a system, a flow, a report, an audit or a plan.
- They ask for a diagram, "as a page", "in HTML", or say something is hard to follow.
- A subagent or a report hands back something long that you must pass on. The text follows the card, with or without an extra.

Skip for: a one-line status, a yes or no, or a quick reply. Those still follow the writing card, but they need no script.

## Step 1: the text (always, first)

1. Write it with the rules card: `~/.claude/skills/digest/ste-card.md`.
   Lead with the answer, and use short sentences, the active voice and numbered steps.
   Write ids exactly, and use no em or en dashes.
2. Lint it: `python3 ~/.claude/skills/digest/scripts/ste-lint.py draft.txt`. Exit 0 is clean. Exit 1 prints `L<line> <rule> <message>`. Fix the findings or accept one on purpose (the card's "80% part").
3. The text stands alone. The extra adds a shape; the text never says "see the diagram" for a fact.

## Step 2: pick the extra (you decide, never ask)

```bash
python3 ~/.claude/skills/digest/scripts/pick-format.py --lines 13 --parts 7 --links 6 --findings 1
# -> text+diagram: 7 parts with 6 links
```

Count the content, not the formatting:

- `--parts`: the things that connect. `--links`: the arrows you would draw.
- `--steps`: plan steps. With `--timeline`, events in time order.
- `--rows`: table rows. `--findings`: audit items.
- `--revisit`: the reader will come back to it. `--kind status|yesno|fact`: text only.

| The content | Verdict |
| --- | --- |
| a status, a yes or no, one fact, or a text under 6 lines | text only |
| 3+ parts with 2+ links (a flow, a pipeline, a system, a root cause chain), a before and after, a timeline of 3+ steps | text + diagram |
| 6+ findings, a plan of 8+ steps, a table over 6 rows, a report of 40+ lines, or a reference the reader will come back to | text + page |
| both shapes at once | one extra only: the page, with the diagram inside it |
| the extra would only repeat the text (`--repeats-text`) | text only |


## Step 3a: the diagram

```bash
node ~/.claude/skills/digest/scripts/diagram.mjs spec.json out.png
# -> diagram: out.png 1080x3247 (flow), html out.diagram.html, clean      (exit 0)
```

- Copy the closest example from `templates/examples/` (`flow`, `sequence`, `compare`, `map`) and change the content. The spec reference is `templates/README.md`.
- Headless Chrome typesets every word from the spec, so the text is exact. Each PNG is 1080 px wide with 30 px+ body text, and it reads on a phone. Dark is the default theme; `"theme": "light"` also works.
- Exit 1 means a layout defect: a label on a box, an arrow through a box, or a word broken across lines.
- Exit 2 means a bad spec, including an em or en dash.
- After exit 1 or 2, fix the spec and render again. Never send a PNG from a run that exited 1.
- Make the node numbers match the numbered steps in your text.
- Keep it under about 2560 px tall when you can. Chat apps shrink taller photos.

## Step 3b: the page

- Start from `templates/examples/page.html`. Replace the content and keep the kit: tokens, signal trace, the radio stepper (Start, Back, Next, Done), the radio tabs, `<details>` and the header.
- **Scripts off rule.** The page must work with JavaScript disabled, because some in-app viewers on phones run CSS and block scripts. A section opens with `<details>`. A stepper or a tab set uses radios or checkboxes with `:checked`. Motion is CSS only. A script is an extra: each element it needs carries `hidden` and `data-js-extra`. The gate below enforces this rule, so a page that needs a script does not ship.
- Use the `frontend-design` skill for the visual pass.
- The page must earn its place. Collapse the detail, the ids and the "how to fix" part into it. Do not repeat the text.
- Keep it to one self-contained file: inline CSS and JS, system fonts, no CDN, no network calls.
- The page travels alone, so a sibling file breaks on a phone. To show the diagram PNG inside the page, write `<img src="out.png">` in `page.src.html`. Then run `python3 ~/.claude/skills/digest/scripts/inline-assets.py page.src.html page.html`. It turns local images, stylesheets and scripts into inline data, and the source copy stays editable.
- Gate it, which also takes the phone screenshot (of the scripts-off load):

```bash
node ~/.claude/skills/digest/scripts/page-check.mjs page.html page.phone.png
# -> page-check: PASS page.html (23 KB), 0 of 0 tap controls and 2 of 2 sections open, scripts off: 137 of 137 texts reachable and 32 of 32 tap controls respond, screenshot page.phone.png 1170x2532 (scripts off)
```

  It fails on these:
  - a script, stylesheet, image or iframe that points at the web or at a sibling file, or a CSS `url()` or `@import` outside the page;
  - `fetch`, XHR or an import in a script, any network request at load or on tap, or a missing phone viewport;
  - an em or en dash in the visible text, or a page error at 390 px;
  - an `aria-expanded` control or a `<details>` section that does not open on tap;
  - with scripts off at 390 px: a text that no tap reaches, a tap control that changes nothing, or a text or picture (`<img>`, a `url()` background) that exists only when scripts run.
  - layout, at 390 and 1280 px: a sideways page scroll, a text or picture spilling past its own box, or a text cut off by an ancestor that hides its overflow (an ellipsis, a line clamp, a fixed height). `page-check.mjs --layout-only <page.html | http(s)://url>` runs only this check, for any HTML deliverable (`~/.claude/brief-sections/layout-check.md`).
- On PASS it writes `page.html.pagecheck.json` next to the page, with the sha256 of the page. On FAIL it removes it. Do not write or copy that file by hand.
- If you edit the page after the check, run page-check again before you share it.
- Do not host it. A public URL is a deploy and needs the user's go-ahead.

## Step 4: hand it over, text first

Give the text first, then the one extra (the PNG or the page, with its path). One extra, never two. If you have a channel of your own (a chat bot, email), send the text first and the file after it.

## Which skill does what

- `digest` makes exact boxes and arrows, and pages, where every word is typeset from text you wrote.
- `infographics` makes illustrative concept art and educational one-pagers as gpt-image-2 images.
- For a chart whose numbers must be exact, use a chart tool, not an image model.

## Anti-patterns (each one happened while this skill was built)

- ❌ Writing the diagram's working HTML as `<name>.html` next to a page called `<name>.html`. The first demo run overwrote the page. `diagram.mjs` now writes `<name>.diagram.html`.
- ❌ Trusting a render because it "looks fine" at thumbnail size. The map example had arrows through a zone title, a word split as "onboardin g-api", and two arrows on one line. Each passed a glance, and each is now a checker warning.
- ❌ Global `white-space: nowrap` on buttons in a page. It also hit the step headers, which are buttons, and clipped their text at 390 px. Look at the phone screenshot every time.
- ❌ Sending the diagram and the page together "to be safe". That doubles the reading. One extra, picked by the rule.
- ❌ Tap controls that need a script. The first kit opened its steps and ran Play, Next and Back from JavaScript. In a phone viewer that blocks scripts the steps did not open. The kit is now CSS only and the gate walks every page with scripts off.
- ❌ A class that sets `display` on a `hidden` script extra. `.btn { display: inline-block }` showed the dead Play button with scripts off. The kit now has `[hidden] { display: none !important; }`, and the gate caught it.

## Files

| Path | What it is |
| --- | --- |
| `ste-card.md` | the writing rules card |
| `scripts/ste-lint.py` (+ `.test.py`) | the text lint |
| `scripts/pick-format.py` (+ `.test.py`) | the extra-format rule |
| `scripts/diagram.mjs`, `templates/diagram.css`, `templates/diagram.js` | the diagram renderer and its layout checker |
| `scripts/render.mjs` | zero-dependency Chrome screenshot (DevTools protocol, Node's built-in WebSocket) |
| `scripts/page-check.mjs` | the page gate (scripts on, then scripts off by taps alone) and phone screenshot |
| `scripts/inline-assets.py` (+ `.test.py`) | pulls local images, CSS and JS into a page |
| `scripts/visual.test.mjs` | tests for the diagram, page and render scripts |
| `templates/examples/` | one worked spec per template, plus the reference page |

Run all the tests:

```bash
cd ~/.claude/skills/digest/scripts && python3 ste-lint.test.py && python3 pick-format.test.py && python3 inline-assets.test.py && node visual.test.mjs
```

## Pair with

- `frontend-design`: the visual pass on a page.
- `infographics`: see the section above on which skill does what.
