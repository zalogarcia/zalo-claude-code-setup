# Brief section: measure the layout before the first review

Paste the block below into any brief that delivers a page, a component or a view a person
will look at: an HTML page or app screen, a native view or widget, a canvas or 3D scene.
`review-rounds.md` points here.

## Why this section exists

The first measurement of a new layout is too often the reviewer's screenshot: content
placed without measuring the card, a badge not tried with short and long labels, a page too
wide for a phone. Each miss costs one review round, and almost all of them are avoidable by
a measurement the author could have run first.

---

## Layout check (paste into the brief)

````markdown
## Layout check before the first review

Measure the layout yourself BEFORE you dispatch the first review (qa-agent, live-test) or
send a screenshot. The reviewer's screenshot is not the first measurement.

- **HTML (a static page, or an app screen on a dev server):**
  `node ~/.claude/skills/digest/scripts/page-check.mjs --layout-only <page.html | http://localhost:PORT/path>`
  It loads the page at 390 px (phone) and 1280 px (desktop) and fails (exit 1) on a
  sideways page scroll, text spilling past its own box, and text cut off by an ancestor
  that hides its overflow. It also fails when the page did not load. Each line names the
  width, the text and the box. An ellipsis or a line clamp is listed as a NOTE: check each
  one is meant. Mark a subtree placed outside its box on purpose with `data-layout-ok`.
- **Native views (SwiftUI, Compose):** render the view at its smallest and largest slot in a
  unit test, with every label at its longest value, and fail on ink outside the slot or a
  label that is cut. Attach the rendered images to the review dispatch.
- **Canvas or 3D:** measure what you place (clearances, touch between joined parts, the
  bounds) with numbers printed by a script, before a screenshot.
- Try the content extremes the view will meet: the shortest and the longest label, a long
  unbroken word (an email address), 0, 1 and many items.

Which sizes and extremes matter for this view is your judgment; name the ones you ran in
the report:

```
- **Layout check:** <command> at <widths or sizes>, <N problems found and fixed | clean>.
```
````
