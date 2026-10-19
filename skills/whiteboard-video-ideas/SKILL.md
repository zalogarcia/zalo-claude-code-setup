---
name: whiteboard-video-ideas
description: Produce new whiteboard YouTube video ideas for Zalo Kabche's channel in two stages. Stage 1 picks topics by the locked angle, a business tip first and then AI doing it (from his second brain, his demo data and the owner question research, skipping anything filmed or planned on Linear, so the channel is not only AI receptionist videos) and sends them as ONE Telegram text with Linear Idea cards. Stage 2, only for the ones he picks, writes beats.md, renders a gpt-image-2 board per pick on the photo of his real whiteboard, builds the filming plan PDF ("like last time"), sends it with the boards and moves the cards to Boards ready. Use when Zalo asks for more whiteboard video ideas, picks ideas to shoot, or wants the board or filming plan for a shoot. Not for editing footage (yt-video-edit), thumbnails (yt-thumbnail) or publishing (ship-yt-video).
---

Turns "send me N more video ideas" into a text he can pick from on his phone, then turns his picks into boards he can copy onto his real whiteboard and a filming plan PDF.

**Boards, beats folders, contact sheets and the PDF are never made for ideas he has not picked** (Zalo, 2026-10-02: "next time for the ideas, just send me the text of the 6 ideas here on telegram no need to create the whiteboard, once I pick the 3 ideas then you create the actual pdf with all stuf"). Stage 1 is text only, so do not render boards for all the ideas, however cheap it looks.

## Locked rules (Zalo's decisions, do not re-ask)

- **Audience:** seven figure plus business owners (home services, trades, clinics, legal) with no AI knowledge. Each video leaves them thinking "now I get it", because they want enough to decide and trust, not to build.
- **Goodwill first.** No pitch in the body. Every video ends with the AI demo CTA ("try our demo, link below"); the reel ends with "link in bio to try it".
- **Topic angle (locked 2026-10-05): a business tip first, then AI does it.** This is the default for every ideas batch, so the channel is not only AI receptionist videos. Zalo, on Telegram: "Give me 6 more content ideas that are high level business tips for our ICP then use AI to automate it, we need to wow people with our content. Because if we do only ai receptionist videos it will get repetitive." and, after he picked 3 of them: "Lets save this structure for future content ideas, so is not only ai receptionists. Since there is only so much we can talk about out them without it being repetitive". Each idea has 2 halves: ONE business lever an owner at this size cares about, taught as a tip that is true and useful with no AI at all (quotes that went quiet, old customers, no shows, reviews, the owner as the bottleneck, training the front line, pricing, cash collected, the weekly numbers), then AI doing that same work every time. Each idea names its one "wow": a number from a named source, a claim against what owners believe, or a picture that makes a hidden loss visible. A generic tip ("follow up more") fails. Receptionist ideas are not banned, but they are the minority: at most 1 in a batch of 6, and only from an angle no earlier video used, unless he asks for more (the count is M's reading of "not only"; he can set another mix for a batch). In the 4 parts: WHY is the business problem, WHAT is the tip in one picture, HOW is the tip in 2 to 3 steps by hand and then AI doing those same steps, WHAT IF is the outcome and the one doubt. The close is still the demo line. **Honesty on the AI half:** say that our product does it only where it runs live today (check, do not assume: on 2026-10-05 Delta's lead recovery was in use, and its reactivation, reminder and review workflows existed in code and had not been run live). Everywhere else the beat says "AI can". Never promise a product Black Umbrella does not sell.
- **The 4 part structure (locked 2026-10-05): WHY, WHAT, HOW, WHAT IF, in that order, in every video.** Zalo, dictated on Telegram: "what I wanna do with my videos and the teachings of it, it's gonna be the framework of, I wanna teach some more, where it's a why, which is a problem basically, why, what, how, what if. That's gonna structure what I wanna do. You can look at my second brain to pull some information from there on how we can make it better and structure it. And then so that the bullet points that you give me for these are related to that structure. And then the same with the image that I'm gonna draw in the whiteboard." WHY is the problem, WHAT is the idea in one picture, HOW is how it works in his business in 2 to 3 steps, WHAT IF is the outcome (if he does it, if he does not, the one doubt). The hook opens WHY and the demo close answers the last WHAT IF. Each part has 1 to 3 bullets, a video has 5 to 8. The board's draw order runs through the 4 parts in order and he draws at least one thing in each part; the part names are not written on the board. The full definition, with what came from his second brain, is `four-part-structure.md`: read it before writing beats. `scripts/fourpart.py` enforces it, and `write-beats.py` and `build-pdf.py` refuse a plan that fails.
- **Format:** he teaches at a physical whiteboard. Never propose screen share tutorials; that genre is saturated and deliberately not his.
- **Boards:** one image per board, on the photo of HIS board, numbered in draw order with small circled numbers, very visual, about 6 words max, outlines only. **Color key (locked 2026-09-24):** black = the business and structure, blue = the customer and the call, red = the problem or money lost, green = the fix or booked. An AI box is black because it is the business.
- **gpt-image-2 only** (`images.edit`), never nano-banana or Gemini.
- **No em or en dashes** in anything he reads: Telegram text, captions, beats, PDF. Check with `bash ~/.claude/scripts/dash-check.sh <files>`.
- **The PDF "like last time":** Letter pages, a cover (kicker, date, the shoot order with each reel after its long form, color key swatches, filming guide), then one page per video: kicker, title, hook, the beats grouped under the WHY, WHAT, HOW and WHAT IF labels with circled step markers, close, the board cropped to the writing surface and printed large, a "Board:" caption, the draw order line grouped by part and a boxed reel line. A plan's cover also prints the 4 parts. `scripts/build-pdf.py` renders exactly this; do not hand-build another layout.
- **Stats:** every number carries its source on the evidence line, and seller or vendor numbers are flagged as such. Counts of demo tests are not pass rates.

## Where things live (point at them, do not copy)

- Content root: `~/Documents/Zalo Content/Whiteboard YouTube/` (one `video-NN-<slug>/` folder per picked video).
- Research: `research-2026-09-24.md` there: 30 ranked owner questions with evidence, board idea, board words, a title and the demo bridge each, plus "Already covered to death" and "The gaps nobody explains simply".
- Board photo: `~/dev/claude-telegram-bridge/inbox/1790268071550_photo_18080.jpg` (the default in `gen-board.py`).
- Titles: `~/dev/zalo-kabche-brand/process/packaging/title-structures.md` (a proven pattern on the Formula line, 2 alt titles for the 3 title split test).
- Linear: `bash ~/.claude/scripts/linear.sh list whiteboard | status | comment | create` (ids in memory `linear-content-board.md`).
- Telegram: token `jq -r '.env.TELEGRAM_BOT_TOKEN // .TELEGRAM_BOT_TOKEN' ~/.claude/settings.local.json`, chat `$TELEGRAM_CHAT_ID` (else `jq -r '.env.TELEGRAM_CHAT_ID' ~/.claude/settings.local.json`). Pass text with `--data-urlencode "text@file"` and captions with `-F "caption=<file"`, because shell quoting mangles `$` and apostrophes. Parse each response with `printf '%s' "$r" | jq` and report the message ids.
- History and measured traps: memory `whiteboard-youtube-direction.md`. Scripts: `S=~/.claude/skills/whiteboard-video-ideas/scripts`.

## Stage 1: ideas, text only (the default when he asks for ideas)

1. **Inventory.** `bash ~/.claude/scripts/linear.sh list whiteboard` and `ls` the content root: every topic already filmed or planned, and the next free LF number. Read the research's ranked list and gaps section.
2. **Pick N topics** (6 unless he says otherwise) by the locked topic angle: a business tip first, then AI does it, with a different lever and a different board picture for each idea, and at most 1 receptionist idea in 6. Search his second brain first (book notes, sales and operations frameworks, his own client lessons) and name the note path behind each idea; then his own demo and sales data; then the research file's gaps. Quote nothing you did not read. Per idea: title (proven pattern), hook (first 5 seconds, it carries the wow), a one line why with the tip, the automation, counts and sources, and a reel headline.
3. **Spec.** Write `ideas-YYYY-MM-DD.json` in the content root with `kind`, `kicker`, `date_label`, `intro` and per video at least `num, code, title, hook, why` (or `why_short`, one line), `reel_headline`, and for a tip idea also `tip` (the tip with no AI) and `automation` (what AI does, and whether our product does it live). Stage 2 fills in the rest for the picks only.
4. **Send ONE text message**, no images:
   ```bash
   python3 $S/ideas-message.py ideas-YYYY-MM-DD.json /tmp/ideas.txt --desc-dir /tmp/ideas-desc
   bash ~/.claude/scripts/dash-check.sh /tmp/ideas.txt
   ```
   It ends "Reply with 3 numbers to shoot."; add a line for any boards already waiting. It refuses a text over Telegram's 4096 character cap (exit 2): give the ideas a one line `why_short`.
5. **Linear Idea cards:** `linear.sh create whiteboard "LF7: <title>" /tmp/ideas-desc/LF7.md Idea` per idea.

## Stage 2: after he picks (only the picked ideas)

1. **Linear comment:** `linear.sh comment ABC-N "Picked by Zalo YYYY-MM-DD, shooting today"` for each pick. The rest stay in Idea.
2. **Complete the picks in the spec:** `folder, short, formula, alt_titles, research, beats[{part, t, s}], close, reel_idea, length, board_words, draw[{part, step, what, marker, during}], notes`, and later `board_note`. `part` is `why`, `what`, `how` or `what if` on every beat and every draw step (`four-part-structure.md`); a circled number in a beat's `s` names a draw step of the same part. The spec's `why` key is the evidence line, not the WHY part. A tip idea has no ranked owner question in the research file, and `write-beats.py` prints the `research` value as a research question, so set `research` to a sentence that starts "none. This idea comes from the business tip batch". Optional `board` overrides `<folder>/board.png` (a path relative to the spec dir); optional `beats_file` overrides `beats.md` when a new version must not replace an older one.
3. **Board prompts.** Copy `board-prompt-template.txt` per pick to `<folder>/board-prompt-attempt-1.txt` and `-2.txt`, filling LAYOUT, TEXT, COLORS and the FIT block's lowest element. Quote every word exactly and spell it letter by letter. Number the LAYOUT in part order: the problem first (WHY), then the structure (WHAT), then the fix (HOW), then the payoff (WHAT IF), with at least one numbered element per part.
4. **Generate 2 attempts per board in parallel** in ONE foreground command (12 calls took 102 s on 2026-10-02):
   ```bash
   cd ~/Documents/Zalo\ Content/Whiteboard\ YouTube
   for d in video-07-x video-11-y; do for n in 1 2; do
     python3 $S/gen-board.py "$d/board-prompt-attempt-$n.txt" "$d/board-attempt-$n.png" > "/tmp/gb-$d-$n.log" 2>&1 &
   done; done; wait
   ```
5. **Audit every attempt.** Crop to the writing surface (`92,170,1152,890`), put the two attempts on one image and look. Every word must read exactly as quoted, with no extra text or glyph anywhere (icons included: a `$` once hid in a phone dial). Every circled number must be present, the bottom frame bar must be one unbroken bar with nothing on or below it, and the colors must follow the key. Copy the pass to `<folder>/board.png` and record the pick and the reject reasons in `board_note`. If both fail, regenerate at most twice, then simplify the layout or fix the prompt.
6. **Plan spec and build.** Write `filming-plan-YYYY-MM-DD.json` with `"kind": "plan"`, `kicker` "WHITEBOARD FILMING PLAN", the picks in the order he gave them:
   ```bash
   python3 $S/fourpart.py filming-plan-YYYY-MM-DD.json     # must print 4 PART CHECK PASSED
   python3 $S/write-beats.py filming-plan-YYYY-MM-DD.json
   python3 $S/build-pdf.py filming-plan-YYYY-MM-DD.json filming-plan-YYYY-MM-DD.pdf
   mkdir -p /tmp/pdfcheck && pdftoppm -r 60 -png filming-plan-YYYY-MM-DD.pdf /tmp/pdfcheck/p   # look at EVERY page
   pdftotext filming-plan-YYYY-MM-DD.pdf /tmp/pdfcheck/t.txt && bash ~/.claude/scripts/dash-check.sh /tmp/pdfcheck/t.txt */beats.md
   ```
   Expect one page per pick plus the cover. `build-pdf.py` counts the pages and exits 1 when a pick spills onto a second page: its bullets are too long, so shorten them (about 8 printed lines for the 4 parts). Both scripts exit 2 and write nothing when the plan fails the 4 part check.
7. **Telegram:** the PDF via sendDocument (caption like "Today's 3: #7, #11, #8. Filming plan with boards."), then each board as a photo captioned "#N Title".
8. **Linear status:** `linear.sh status ABC-N "Boards ready"` for each pick, only once its board passed the audit and was sent.

`contact-sheet.py <spec> <out.png> [--cols N]` exists for when he asks to see several boards at once; it is not part of either stage by default.

## Anti-patterns (each one happened)

- ❌ Rendering boards, a contact sheet and a PDF for all 6 ideas before he picked (2026-10-02). He wanted the text only, and 3 of the 6 boards were never used.
- ❌ Beats in board order with no parts (every plan before 2026-10-05). He asked for WHY, WHAT, HOW, WHAT IF, and all 3 boards of that day had to be redrawn because none could be drawn in that order: one had no problem on it, one never showed the AI, one mixed the problem and the fix in every row. Design the board from the 4 parts, not the other way round.
- ❌ A stack of rows under a centered drawing (pipe, drips, icons, a word). The lowest word lands on the bottom frame bar (2 of 2 on 2026-10-05). Put the drawing above the middle and the label in the icon row.
- ❌ Writing on or erasing the bottom frame bar, the most common board defect (4 of 8 in the first run, 3 of 12 on 2026-10-02). The template's FIT block exists for this; never drop it.
- ❌ Asking a fix pass to move several elements. Whole rows shift; for more than one element, re-run from the photo.
- ❌ A list of words without "aligned columns, the same left edge" in the prompt. The words drift out of column.
- ❌ Padding the photo to 2:3. The board frame broke. Use `size=1152x1536`.
- ❌ A vendor study told as proof, or correlation told as cause, in a beat. An outcomes-grader caught both; source every stat.
- ❌ A non streaming `images.edit`. The connection is cut at 60 s; `gen-board.py` streams.
- ❌ Waiting on headless Chrome to exit after `--print-to-pdf`. It writes the PDF and hangs; `build-pdf.py` kills it once the file size is stable. BSD `pkill` reads a pattern starting with `--` as an option, so match `user-data-dir=...` without the dashes.

## Pair with

- `yt-video-edit` to edit the footage (until that skill lands, `content-video-finish` is the editing rail), `yt-thumbnail` for the 3 thumbnails, `ship-yt-video` to publish.
- `telegram` skill for the send mechanics.
