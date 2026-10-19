# Open gaps in this skill, with what would close each

Known, decided, and deliberately not closed yet. Each entry says what is exposed, what
currently contains it, and the specific change that would close it. Read this before
adding a mechanism, so a gap is not "discovered" twice.

## 1. `sent_parts` is an assertion the lint cannot verify (opened 2026-09-12, CLOSED 2026-09-22)

The joke arm's continuation marker let a batch carry the remaining parts of a joke sequence
whose earlier parts went out on a previous day, and the lint could not read `sent-log.csv`
to check the claim. Closed two ways on 2026-09-22 by Zalo's one message rule: the marker,
the `part` field and the three part sequence are retired and refused on sight, and the lint
now DOES read `sent-log.csv` and `pipeline.csv`, refusing any message to a prospect the log
shows was already messaged. The fixtures the old "what would close it" asked for exist in
`scripts/fixtures/single-message/`.

## 2. Health check 5 has no executable form (opened 2026-09-12)

It is prose an agent reads and applies, so every proof of its behaviour (including the
2026-09-12 audit's five month walk that caught it silently disabled by a dead channel) is
a model of the prose, not an execution of it. Closing this means the health checks become
a script that reads `sent-log.csv` and `pipeline.csv` and prints each check's state, which
would also make them testable. Worth doing when a third channel opens, because the
reasoning across channels is where it went wrong the first time.

## 3. No `.claude/VERIFY.md` in `~/.claude` (opened 2026-09-12)

Flagged by the audit. This repo has no deploy surface, so the proof signal for a skill
change is its own test suite (`scripts/note-lint.test.py`, 202 cases as of 2026-09-14) plus
`codex-sync.py all`. If that stops being true, write the manifest.

## 4. The lint cannot see the fact a bridge is doing arithmetic on (opened 2026-09-14)

**What it is.** The arithmetic bridge (`templates/messages.md`) is legal only INSIDE what
the review or the posted hours already show: "closed at 5 and open at 8 is fifteen hours"
is arithmetic on two numbers that are on the screen. `scripts/note-lint.py` never loads the
screen, so it cannot confirm that fifteen is the right answer, or that the profile says 5
and 8 at all. A note claiming "that's twenty hours a day" on the same fact passes.

**What contains it today.** The lint catches the four shapes that are unsupported whatever
the fact was: a money amount, a percentage, an invented rate of calls per time window, and
an ROI claim. Those are the failure modes the research warns about and the ones a drafter
reaches for. Beyond that it is the same thing that already contains every other fact in a
note: the specificity law's paste test, the humanizer pass, and Zalo's batch approval. A
wrong bridge number is a wrong fact, and facts were never this script's job (see its
docstring, "Facts are not checked here").

**What would close it.** Carry the opener's source facts as structured fields on the note
object (`hours_open`, `hours_close`, `review_count_claimed`) and have the lint recompute the
arithmetic. That is a much larger change to the batch pipeline than the bridge law needed,
and it would only cover the two shapes that are computable.

**Priority.** Low. Nothing on the arithmetic bridge has shipped yet; the first batch written
under it is the one after 2026-09-14.

## 5. The Facebook groups channel is specified but unproven (opened 2026-09-14)

**What it is.** `G1`, the group post family, is specified end to end: copy contract, lint
laws, cap, ramp, log row, batch section, report line, learnings table, two gates. Zero posts
have been made and the channel is `Active: no`
with `facebook_groups_ramp_start_date: NOT STARTED`. Every claim about it is therefore a
model of the rules, not an observation of them. In particular: nobody has confirmed that a
group post carrying a phone number survives a real group's admin, the demo number does not
exist in `config.md` yet, and the interrupt gate has never been run.

**What contains it today.** The channel cannot start by accident: `NOT STARTED` is
unparseable as a date, so step 0 of the quota arithmetic returns zero, and `Active: no` in
the channel table is a second lock. No G1 note can even be drafted without a real phone
number, because the lint requires one and bans unfilled tokens.

**What would close it.** Zalo opening the channel, running the interrupt gate, and 20 posts
with their calls per post recorded. Until then the honest statement about this channel is
"specified, never run".

## 6. Two batches on one day can each carry the same prospect (opened 2026-09-22)

**What it is.** The one message gate reads `sent-log.csv` as it stands when the lint runs. If
two batches are drafted on the same day (a research session and a send session, or two
sessions) and both carry one prospect who has not been messaged yet, each file lints clean on
its own, and both could be typed if both are approved and sent without a re lint between.

**Why the obvious mechanism was not built.** Refusing a `prospect_id` that also appears in
another `notes.json` of the same day would refuse the normal flow: on 2026-09-22 the send
session's `session-2/notes.json` re linted a superset of `session-1/notes.json` (all 13 of
session 1's texts are in session 2's 25). A cross file refusal would have failed that day.

**What contains it today.** SKILL.md Step 3 requires a re lint of the exact `notes.json`
immediately before a send pass and again before resuming after any other batch has sent;
once the first batch's sends are in `sent-log.csv`, the re lint refuses the duplicate. Zalo
also approves each batch by name.

**What would close it.** A send time check per message rather than per batch: a tiny
`note-lint.py --before-send <prospect_id>` that exits non zero if the log already holds an
outbound message for that id, run before each message is typed. Worth building if a second
same day batch is ever approved while the first is still sending.

## 7. The walk up takes the nearest `pipeline.csv`, so a full snapshot under `evidence/` would shadow the live files (opened 2026-09-22)

**What it is.** Found by the independent verifier of the one message change. `find_folder`
in `scripts/note-lint.py` returns the first directory at or above `notes.json` that holds a
`pipeline.csv`. If a session ever copied `pipeline.csv`, `sent-log.csv` and `prospects.csv`
under those exact names into `evidence/YYYY-MM-DD/`, a batch linted from below it would be
checked against the stale copy, and a prospect messaged since the copy would pass as fresh.
Reproduced in `/tmp` only.

**What contains it today.** No such copy exists: the evidence tree's snapshots are named
`pipeline-before.csv`, `before-pipeline.csv` and `before-sent-log.csv` (all 9 day folders
scanned 2026-09-22), and a folder holding only `pipeline.csv` fails closed on the missing
`sent-log.csv` or `prospects.csv`. `--folder <working folder>` bypasses the walk entirely.

**What would close it.** Accept a walk up candidate only if it also holds `config.md`
(Zalo's file, never snapshotted), with a `config.md` stub added to the test working folders
and to `scripts/fixtures/single-message/`.

## 8. At 20 Facebook messages a day the named owner pool lasts little more than a day (opened 2026-09-26)

**What it is.** A Facebook row drafts when it carries an owner name before the browser
touches it: 16 to 19 percent of named rows verified an owner on 09-22 to 09-26 (16 of 83,
or 14 of 89 by a stricter count; `hunting-playbook.md` speed default 2 states both methods),
against 2 of 25 rows whose website names nobody (8 percent). On 2026-09-26 the seed had
1,963 qualified rows that no pipeline row or research ledger had touched: 152 named (a 2F.0
candidate or a seed `owner_name`), 1,069 with a `no_owner_reason` from the offline
resolver, and 742 the resolver never read (an independent recount the same morning, with a
slightly wider ledger set, got 1,954, 144, 1,069 and 741). Twenty drafts a day consume about
105 to 127 named rows a day, so the named pool carries a little over one full day, after
which the same 130 research minutes yield about 7 to 10 a day (87 to 127 rows at 8
percent).

**What contains it today.** The worklist order in `hunting-playbook.md` Step 2F.0 spends the
named rows first and the empty ones last, and the report states the rows left per group.

**What would close it.** More names before the browser. The owner resolver in
`~/dev/bu-cold-outreach/tools/owner-resolver/` read 1,363 rows and named 15 percent; the 742
rows it never read would add about 110 named rows at that rate (offline, no login, about 11
seconds a row). Beyond that, a new tranche that carries owner names (the LinkedIn rail rows
arrive named) is the only source that sustains 20 a day, and its spend is Zalo's call.

## 9. Browser and Codex availability decide more days than research does (opened 2026-09-26)

**What it is.** From 09-20 to 09-26 the Codex weekly limit blocked 09-20, 09-21 and 09-25
and the first attempt on 09-26; Computer Use or Chrome failed on 09-23 (first attempt),
09-24, 09-26 during research and 09-26 during the approved send (nothing sent). Research reached a
batch on three of those seven days. The 03:45 research block adds Codex Computer Use time
every day, so it moves the next weekly limit closer.

**What contains it today.** Verified rows are written to `pipeline.csv` as they are found and
the recovery list in Step 2b picks up anything a dead session left in `evidence/`, so a stall
costs the minutes it wasted, not the owners already verified.

**What would close it.** A Chrome health probe before each fire and a Codex usage read in
the 03:45 run, so a day that cannot run says so at 03:45 instead of at 06:00.


## 10. The lint cannot see a Facebook friend request (opened 2026-10-04, CLOSED 2026-10-05)

**Closed 2026-10-05, on M's word in the requests only restart brief ("close OPEN-GAPS item
10 if it is small").** The third kind below was built as written: `"kind": "friend"`,
Facebook only, an EMPTY text, the variant the accepted thread will carry. A friend entry
meets every history refusal a message meets, and two of its own: a second friend request to
a prospect who already has a `FRIEND` row, and a request to an owner the notes mark
`friend_request: already_friends`. A connect entry got the matching refusal (a second
note-less `CONNECT`), and an empty `notes.json` now fails, so a batch that lists its
requests only in the batch file no longer passes on nothing. The entry below is kept as the
record of the gap.

**What it is.** Since 2026-10-04 the friend request is the only Facebook first action (Zalo:
"Lets add the send friend request first rule then"), and a prospect who already got a
message must never get one (the one message rule). A LinkedIn connection request is a
`"kind": "connect"` entry in `notes.json`, so the lint's history check refuses one to a
prospect the log shows was messaged. A friend request has no `notes.json` entry at all, so
the lint never sees it, and the same refusal is prose for the action Facebook now runs on.

**What contains it today.** Step 3 only takes rows that are new or still `FOUND`, the batch
writer checks every friend request row against `sent-log.csv` and `pipeline.csv` by hand
before the pass (SKILL.md, the send pass), and the send pass reads the friend button before
clicking (Friends or Cancel Request pulls the entry).

**What would close it.** A third kind, `"kind": "friend"`, built like `connect`: Facebook
only, an EMPTY text, the variant the accepted thread will carry. `history_failures` already
refuses any kind to a prospect with an outbound message, a `SENT` or `COLD` stage, touches,
a reply or `DEAD`, so the refusal comes for free once the entry exists. It changes the batch
file (every friend request gets a `notes.json` entry), so it waits for M or Zalo to say so.

## 11. The quota arithmetic has no executable form (opened 2026-10-05, CLOSED FOR LINKEDIN 2026-10-06)

**Closed for LinkedIn on 2026-10-06.** `note-lint.py` now computes the LinkedIn number in
force (the ramp table's step, the stop rules, the LinkedIn hold lines, the 20 and 100 ceiling,
the day's and the 7 days' `CONNECT` rows) and refuses a batch that holds more connect entries
than it allows; the pass line prints the numbers. Facebook friend requests and messages are
still computed from the prose, as below.

**What it is.** The session header's numbers (friend requests, connection requests,
messages) are computed by the agent from the prose steps in `config.md`. Since 2026-10-05
those steps carry two things a reader can get wrong: a hold scoped to one action
(`messages stopped` binds messages and not friend requests) and a friend request number
that changes on a date. Same shape as #2: every proof of the arithmetic is a model of the
prose, not an execution of it.

**What contains it today.** The working folder's `config.md` carries the computation worked
out for the day of the restart, the session header has to show its arithmetic, M reads the
header against that before delivering a batch, and the caps in the channel table bound any
misreading. The lint refuses a Facebook or LinkedIn message with no accepted request
whatever the header says. It does not count requests against the day's number.

**What would close it.** A small `quota.py` that reads the fields and hold lines of
`config.md` plus `sent-log.csv` and prints each channel's numbers, with its own tests, and
a lint flag that fails a batch holding more friend or connect entries than it prints. For
LinkedIn this is `li_number()` in the lint since 2026-10-06; Facebook is what is left.

## 12. An active row ages out and is not re dated (opened 2026-10-06)

**What it is.** A LinkedIn active rail row carries the date of the person's newest post on the
day of the hunt. Thirty days later the lint refuses it, even if the person posted again since,
because nothing re reads that person. On 2026-10-06 the first hunt wrote 88 rows; 80 are still
inside the window on 2026-10-13 and 65 on 2026-10-20.

**What contains it today.** The send pass writes a newer post it sees on the Activity card into
the pipeline notes (the pipeline marker wins), the batch takes the newest rows first, and the
hunt refills the list when its supply check says so, at about 0.10 USD a row.

**What would close it.** A `--refresh` mode in `li-active-hunt.py` that runs the profile posts
actor on unsent rows aged 21 days or more and writes each newer post into the pipeline notes
at `FOUND`, never editing prospects.csv.

## 13. The backup tier has no hunt (opened 2026-10-06)

**What it is.** Zalo approved marketing and AI agencies that serve home service companies as
the backup LinkedIn ICP (`li_icp: backup`), used only when fewer than 10 active primary rows
are left. The lint enforces that trigger, but no script finds agency rows, so the tier is
empty.

**What contains it today.** Nothing is lost: with no backup rows the day sends fewer, which is
the rule anyway, and the primary hunt is cheap enough to refill first.

**What would close it.** An `--icp backup` mode in `li-active-hunt.py`: agency titles,
marketing and advertising industries, a home service niche shown in the agency's own
description, `category` agency, `li_icp: backup`. And the agency one message, which needs its
own copy approved by Zalo before the first accepted agency is owed one.

## 14. The pending stop reads a file estimate unless a session passes the live count (opened 2026-10-06)

**What it is.** The stop rule "more than 300 pending invitations" needs the number on the Sent
invitations page. The lint and `li-ramp-gate.py` estimate it from the files (every `CONNECT`
row of the last 180 days with no accept, reply or withdrawal recorded, plus 2 outside the
rail). An accept that Step 2b has not recorded yet keeps a row in the estimate, so it errs
high, which is the safe side.

**What would close it.** Step 2b writing the live Sent count to the report every session and
`li-ramp-gate.py --pending-live N` reading it from there.

## 15. Facebook has no ICP after the change (opened 2026-10-16)

**What it is.** Zalo stopped all outreach drafts for an ICP change, then named the new ICP for
LinkedIn only ("for the ICP on LinkedIn, I want to target offer owners"). Facebook still runs on
the home service ICP in every file of this skill, with 8 friend requests pending since 2026-10-05
and 2026-10-06.

**What contains it today.** The schedules are removed, so nothing runs. The switch procedure
(RUNBOOK.md) asks Zalo and holds Facebook with a bare hold line until he names one.

**What would close it.** Zalo's word: a Facebook ICP (offer owners there too, or the home service
rail kept), and its copy if it changes.

## 16. The hunt's want is checked between queries, not inside one (opened 2026-10-16)

**What it is.** `--want 50` stops before the next query, so one query can pass it by up to that
query's rows. The offer owner pilot asked for 50 and wrote 74 before the filters were tightened.

**What contains it today.** Extra rows are not sent anywhere: they are prospects in a file, and
the pilot split the best 50 from a reserve. Spend stays under `--cap-usd`.

**What would close it.** Trim the rows of the last query to the want before the append, and mark
the trimmed people as not yet handled in `li-hunt-seen.json` so a later run can write them.

## 17. The offer owner opener evidence is a pointer, not the quote (opened 2026-10-16)

**What it is.** `li_post_head` holds the first 140 characters of the post, flattened. A draft
that quotes it without opening the post can misread what the post says.

**What contains it today.** The playbook (Step 2O, "After the hunt") says the send pass opens the
`li_active` link and quotes the post itself; the batch approval reads every opener.

**What would close it.** The hunt saving the post's full text beside its stage data (it is
already in `evidence/<day>-offer/li-hunt/*-posts-*.json`) and the drafting step reading it from
there instead of a page load.

## 18. About 1 in 10 offer owner rows is borderline on a read (opened 2026-10-16)

**What it is.** The filters are phrases and industries. In the pilot of 50, about 5 looked
borderline: an employee title written as "Sr. Consultant" (fixed in the title rule after the
pilot), an environmental consultant, a dietitian, an insurance cost consultant, an AI trainer
whose post said so but whose summary did not.

**What contains it today.** Step 5 disqualifies late, as for every row, and Zalo reads every
batch while approval mode is on.

**What would close it.** A per row disqualify list the send pass appends to, read by the hunt as
a seen verdict, and a post text check for the AI and automation phrases.

## 19. The send window is a rule, not a gate (opened 2026-10-16)

**What it is.** Zalo's pace runs Monday to Friday, 08:00 to 12:00 ET, stretching to 14:00 ET. The
lint enforces the weekdays and the number, not the hour: the 06:00 drafting lints for the same
day, so an hour check in the lint would refuse every draft.

**What contains it today.** The send fire (RUNBOOK.md) and SKILL.md tell the send pass to start
no earlier than 08:00 ET and to stop by 14:00 ET; `sent-log.csv` timestamps show any breach.

**What would close it.** A `--send-gate` flag on the lint that the send pass alone uses, which
also refuses outside 08:00 to 14:00 ET.

## 20. Codex usage at 40 a day is unmeasured (opened 2026-10-16)

**What it is.** The sender is Astra in codex-bare. Codex is walled by its usage limit until
2026-10-22 03:39 ET, reached at the old load (5 requests a day plus research and drafting). 40 requests with a profile look each,
plus up to 10 withdrawals, is several times the Computer Use steps a day.

**What contains it today.** Nothing yet: the first week from 2026-10-22 measures it. A wall shows
as peer-ask exit 5 (a usage limit picker) in the 06:00 task, which tells Zalo and stops.

**What would close it.** Count the Codex usage of the first three send passes and set the number
the plan sustains, or a second sender lane Zalo approves.

## 21. The hunt keeps up only to about 130 rows a week inside the 20 USD cap (opened 2026-10-16)

**What it is.** 40 a day needs 200 new rows a week. The pilot measured about 0.029 to 0.038 USD a
usable row clean (0.048 at its real spend), so 200 a week is about 25 to 33 USD a month. The
03:45 block runs one 4 page slice each weekday (`--next-slice`, `--cap-usd 2.5`, `--month-cap-usd
20`): about 26 rows a day, about 130 a week, about 3 days of 40.

**What contains it today.** The supply check, the 30 day window and the lint: a short list sends
fewer, never an unqualified row. The yield of slices after the pilot's five is not measured.

**What would close it.** Zalo raising the month cap to about 35 USD, or a cheaper source.

## 22. An accept is seen only when a session looks (opened 2026-10-16)

**What it is.** `connection_request: accepted YYYY-MM-DD` is written by a session's Step 1 and
Step 2b, so the date is the day Astra saw it, and a weekend accept waits for Monday.

**What contains it today.** The accept report lists by that date; Ty says the speed of the DM
after the accept is a small lever.

**What would close it.** Reading the accept time from the invitation manager or the thread.

