# Hunting Playbook, Black Umbrella Cold DM

The browser procedure Astra runs per prospect in the codex-bare Chrome session. The raw
list already exists in `prospects.csv`, so this playbook is not about finding businesses.
It is about three things the seed file cannot do: confirming the evidence is still live,
resolving the owner and the DM handle, and grabbing one extra true detail.

## Speed defaults, measured, not optional

<!-- SOCIAL PACING GATE (Zalo, 2026-09-26): begin. Same rule as SKILL.md "Sending rules". -->
**Rule 0, above every default below: the social pacing gate.** Before opening ANY page on
facebook.com, messenger.com, instagram.com, linkedin.com, x.com, twitter.com, tiktok.com or
threads (profile, business page, search, About tab, Messenger, Ad Library, a reload, a click
that changes the address bar), run
`python3 ~/.claude/scripts/social-gate.py acquire --actor astra --url "<the url about to open>"`.
Exit 0: open that one page. Exit 3: run the same command again (it waits up to about 100
seconds a call; a long gap takes several calls). Exit 4, 5 or 2: stop opening pages on that platform for the rest of the session and
write `social pacing gate refused: <its line>` in the report. Gate waits do NOT count against
a row's 5 minute budget; the load count does. Business websites and Google searches need no
gate call. Why: on 2026-09-26 a worker loaded about 631 Facebook profiles from this Mac in one
afternoon, and Zalo: "we cannot have hundreds of stuff, you know, pages and traffic from
social media, as we might get banned easily because it's not human-like." What it costs: the
gate averages about 22 loads an hour per platform (at least 45 s apart, at most 40 an hour
and 150 a day), so a research session reads fewer Facebook rows than the 09-22 to 09-24
sessions did (42 to 51 Facebook loads in their busiest hour, measured from Chrome History).
Report the real row count; do not speed up anything else to make up for it.
<!-- SOCIAL PACING GATE: end -->

These are the defaults from the two sessions on 2026-09-08. Session 1 ran the long
procedure: 46 minutes for 4 drafts, native screenshots failing and shell captures
replacing them, ten searches for one owner name. Session 2 ran the rules below: 6 drafts
from 12 prospects in 10.95 minutes of research (15.89 with the artifact QA), 28 page
loads, 0 screenshots, every prospect under 4 minutes. Run session 2's way unless the
session instruction says otherwise.

1. **Hard budget per prospect: 4 page loads and 5 minutes.** A Google search is a load.
   The loads are assigned: the homepage, the evidence load for the opener (default 5),
   the owner search, and one reserve for opening the reviews (on a tier C row the reserve
   is the Ad Library load that re confirms the ad, Step 1). The fifth load or the sixth
   minute means the row is held with the reason written down and the next row starts. No
   exception for a row that "almost" resolved. (Was 3 loads and 4 minutes on 09-08; Zalo
   returned that batch for generic openers, so one load moved to the specific.)
2. **Hard budget per session: stop at the ceiling or at 45 minutes of research, whichever
   comes first.** Report the real number. Ten researched rows in 30 minutes beats fifteen
   in 70. Since 2026-09-12 the ceiling is PER CHANNEL, so the 45 minutes is split across
   the channels that are open rather than spent on whichever one is opened first. A
   research session with LinkedIn at 10 and Facebook at 10 does not get 90 minutes; it
   gets 45 and delivers fewer rows on both, which is the honest outcome and goes in the
   report as a number.
   **Two sessions a day, each with its own 45 (added 2026-09-12 evening).** A day may run
   a research and resolution session (owner names, Step 2F, the drafts, the lint) and then
   a send session, and each session has its own 45 minute research budget; the send
   session types and paces only, and every row it sends was drafted and linted in the
   research session. (The open profile check that also ran in research was retired with
   its lane on 2026-10-04, Zalo.) The measured reason: at 20 sends a day the throughput on the
   09-10 to 09-12 ledgers (95 rows touched, 29 drafts, 5,013 seconds) needs 58 minutes of
   research plus 83 minutes of paced sending at the measured mean gap of 218 seconds, 2.3
   browser hours, and one session has stalled at entry 6 before (learnings, 2026-09-11).
   One session never exceeds its own 45.
   **Plus one research block before dawn (added 2026-09-26, Zalo: "we need more on
   facebook at least 20 per day").** A bridge schedule fires the RUNBOOK's "Research block
   only" message at 03:45 ET in its own fresh Codex thread. It researches from the fire
   until 05:20 ET, about 85 minutes, and stops at 05:20 whatever state it is in, because the
   06:00 session needs codex-bare and Chrome back. It is research and resolution ONLY: no inbox, no health
   check beyond reading `config.md` for a Facebook hold that covers friend requests (such
   a hold means it researches nothing; a hold scoped to messages, like the one Zalo
   narrowed on 2026-10-05, does not stop it, because the block feeds friend requests), no
   drafts, no `notes.json`, no batch, nothing sent. Every owner it verifies is
   written to `pipeline.csv` at `FOUND` the moment it is verified (Step 6), with the profile
   URL and `verified YYYY-MM-DD HH:MM ET` in `notes`, and it writes
   `evidence/YYYY-MM-DD/research-block/research-ledger.json` as it goes and
   `reports/YYYY-MM-DD-research.md` at the end (rows, loads, minutes, verified, held by
   reason). It stops early once the `FOUND` Facebook rows ready for today's first action
   (verified, no request sent yet, not a held identity) reach the Facebook number in
   `config.md`; since 2026-10-04 that first action is the friend request (Zalo), so the
   number is `facebook_friend_requests_per_day`. The 06:00 session drafts those rows through Step 2b of
   the daily loop without a second research load (a profile verified at 04:30 was seen live
   today, which is what Step 1 asks for, and the send pass re opens every profile before it
   types anyway), and spends its own 45 only on the rows still missing. So a day has two
   research budgets, about 85 minutes before dawn and 45 at 06:00, and one send session;
   never more.
   **The block also runs the LinkedIn active hunt, Step 2L (added 2026-10-06, Zalo's
   LinkedIn plan),** first and before any browser work, when its supply check exits 0. A
   Facebook hold does not stop that part: the hunt loads no page on Zalo's accounts. A
   Facebook hold that covers friend requests still stops the Facebook research.
   The measured reason, with its method. Pace: the Facebook first sessions read 30 rows in
   44:27 (09-22 session 2) and 44 rows in 44:38 (09-23). Yield on rows that carried a name
   (a 2F.0 candidate or a seed `owner_name`): 16 of 83, 19 percent, counting the new rows
   of 09-22 session 2, 09-23, 09-24 and 09-26 as verified when they drafted or were held
   only for the seed `size_flag` (Step 5 no longer holds on it); 14 of 89, 16 percent,
   counting draft outcomes only across all five ledgers of 09-22 to 09-26, 09-22 session 1
   included. So one 45 minute budget yields 5 to 8 verified owners, and the day's 130
   research minutes read about 87 to 127 rows and yield about 14 to 25. Twenty is reachable
   in the faster half of that range, not guaranteed, and the report says where the day
   landed and why.
   **A Facebook J row gets 5 loads and 6 minutes**, not 4 and 5, because the owner's
   personal profile has to be resolved from nothing (Step 2F) and the opener needs no
   evidence load at all. Expect 5 to 8 verified owners per 45 research minutes on named
   rows and about 3 on rows with no name (2 of 25 verified, 8 percent). The Facebook
   number of 20 is filled by both budgets together; when it is not, that is fine: send
   fewer, never pad, never fall back to the business page.
3. **Re confirm the seed evidence live, every row, every time.** `prospects.csv` carries
   the hiring post (role and posted date) and the ad (offer, active count, start date),
   pulled the day the tranche was built. It tells you what to look for; it is not the
   confirmation, however young the tranche is (Zalo, 2026-09-23: each prospect gets one
   message, so a stale fact wastes it). Quote it verbatim only after Step 1 has seen it
   live today. FOUND redrafts, an accepted connection's one message included, are re
   confirmed the same way.
4. **Never open Indeed.** It shows the bot a verification wall and burns minutes. Employer
   careers portals (prevueaps and the like) are fine, and they are where a tier A re
   confirmation happens.
5. **Two loads carry the research (three on tier C, where the Ad Library load is the re
   confirmation), all read through the accessibility tree.** The
   homepage answers Step 0 (size, franchise, AI chat, commercial only, residential, owner
   if named). The evidence load finds the specific the opener needs, per the specificity
   law in `templates/messages.md`: tier A, the employer's own job posting for the duties
   line and the shift; tier C, the Google Business Profile panel (search "[Company]
   [metro]") for the hours and a review snippet, plus one Ad Library load that confirms
   the ad in the seed's `meta_ads_offer` is still active (Step 1); tier D, the same Google
   panel for a review quote about the phone or the hours gap. A services list from the
   homepage is side note material for Zalo, never the opener. In the reviews, look for the words that
   mark the right review (after hours, Saturday, Sunday, pm, called back, voicemail, no
   answer, never heard back, same day): a person handling a call outside office hours,
   or a reachability complaint. A speed compliment with no day or time in it is not the
   opener; keep looking within the budget, then hold.
6. **One owner search, quoted.** `"Exact Company Name" owner linkedin`, plus the metro when
   the name is generic. Session 2's biggest time sink was owner ambiguity: unquoted names
   matched same name companies in other states. If the first search does not resolve to
   a profile whose headline names the company, hold the row. Never a second or third
   search.
   **On a Facebook row the one owner search is the Facebook people search, not Google for
   LinkedIn (2026-09-26).** While `linkedin_daily_cold_ceiling` in `config.md` is 0, a
   LinkedIn profile has no lane (no invitation, and since 2026-10-04 no open profile or
   InMail lane either, Zalo), so a load spent opening one buys nothing, and `config.md`
   already says Facebook takes the research budget first. So every row resolves on
   Facebook first: the name comes from Step 2F.0, the seed `owner_name` or the homepage and
   About load, the ONE owner search is `First Last City` in Facebook people search (Step
   2F.3), and the next load is the profile (2F.4). No `"Company" owner linkedin` Google
   search and no LinkedIn profile load on such a row. LinkedIn gets a row only after
   Facebook has refused it (2F.5), as that row's last load, or after the Facebook number is
   filled. When the ceiling is above 0 (the live folder since 2026-10-05) and `config.md`
   still gives Facebook the research budget first, the Facebook number is filled first and
   the LinkedIn number after it, from rows whose seed row already carries
   `owner_linkedin_url`, in the tier the ramp hold allows: one profile load each, and each
   becomes a connect entry with no note. Measured on 2026-09-26: nine of the twelve new rows ran `"Company" owner
   linkedin`, five spent 20 loads and 566 seconds opening LinkedIn profiles that were all
   closed, one row ever reached Facebook, and none drafted. On 09-23 and 09-24 the Facebook
   first shape verified 14 owners at 2 to 4 loads each.
7. **Read pages as text, not pixels.** `get_app_state` (the accessibility tree) is the
   default read for every page. Screenshots are for two moments only: the filled
   invitation or message field right before Send, and the sent confirmation. Both are
   saved under `evidence/YYYY-MM-DD/`. Never retry a failed screenshot during research.
8. **Disqualify before you resolve.** Size, franchise and AI chat are visible on the
   homepage in seconds. Owner resolution costs a search. Do the cheap kill first.
9. **Never revisit a held or disqualified row in the same tranche.** They are in
   `pipeline.csv` as DEAD or in the ledger as held. Take the next unseen row. The one
   exception is the recovery list in Step 2b of the daily loop in `SKILL.md` (verified
   owners a session lost, and rows held only for the seed's `size_flag`), which is
   rechecked, not researched again.
10. **Write the ledger as you go.** `evidence/YYYY-MM-DD/session-N/research-ledger.json`
    with one entry per prospect touched: id, seconds, page loads, outcome (draft, held
    with reason, dead with reason). The report's efficiency block is computed from it.
11. **The paste test before the note is written.** If the opener clause could go to
    another company with only the name swapped, the row is not ready: spend the reserve
    load on the reviews, or hold it with "no specific found". Never ship generic to save
    a minute.

Everything here is free and public: the company website, Google, LinkedIn, Facebook,
Instagram, the Meta Ad Library and employer careers portals (the live re confirmation).
No paid data tools, no scrapers, no email finders.

A row is READY TO WRITE only when all four are true:

1. The sniper evidence is confirmed still live today (tier A and C), or the tier B fact is
   in the row from Zalo's mystery call, or the tier D side note is confirmed on screen.
2. An owner name is known. A row with no name anywhere is a HOLD (Step 2f and Step 2E,
   2026-09-13); it has no door on either live channel.
3. A DM channel is open on LinkedIn, Facebook or Instagram, with the exact profile URL
   recorded.
4. The prospect id does not already exist in `pipeline.csv` at a stage other than `FOUND`.
   COLD, DEAD, NO_CHANNEL and everything from SENT onward are all exclusions. A row at
   `FOUND` is one Astra already researched that never went out, and it comes back into a
   batch through Step 2b of the daily loop in `SKILL.md`, not by being found again here.

## Step 0, the homepage load

One load, read through the accessibility tree. From it, in this order:

1. **Kill or keep.** A franchise or brand name, a holding company footer ("An Ace
   Hardware Company"), "10,000+ reviews", a CSR department on a careers link,
   "commercial", "multi-family", "property management", "Request a Bid", new
   construction, or a chat widget labelled AI. Any of these means the row is dead or held
   with the reason written down (Step 5 has the full list) and the next row starts. Cost
   so far: one load, under 30 seconds.
2. **Residential confirmed.** Service call language: repair, emergency, same day,
   residential, home.
3. **Side note material.** Whatever the homepage states that Step 4 would accept: on call
   24/7, one number for three trades, service areas, no chat widget in the tree. Record
   it verbatim, and know that none of it is the opener on its own: the opener comes from
   the evidence load (speed default 5) and has to pass the paste test.
4. **The owner, if named.** "Meet the owner", "family owned by", a founder line. Free.

Session 2 held 6 of 12 rows at this step in 22 to 51 seconds each. That is the step
working, not the step failing.

## Step 1, the evidence

A message that opens with a job post that came down last week reads as a bot, so the
evidence has to be current. The seed says what to look for; the browser, today, says it is
still true.

**Re confirm live on every row, whatever the tranche's age.** Zalo decided this on
2026-09-23: each prospect gets one message, so a stale fact wastes it. There is no age
below which the seed counts as the confirmation. Record "re confirmed live YYYY-MM-DD" and
what was seen in the batch entry. Rows at FOUND being redrafted, including the one message
owed to an accepted connection or friend request, are re confirmed the same way. There are
no bumps to re confirm for (retired 2026-09-22).
The evidence load below happens on every row, because the opener needs what the seed row
does not carry, and for tier A it is also the re confirmation.

**Tier A, the hiring signal.** Do not open Indeed (verification wall). Search
`"[business_name]" careers` once and open the employer's own portal if one appears. This
is the tier A evidence load even on a fresh tranche, because the opener needs the duties
line and the shift from the posting ("answer incoming calls, texts and emails", "Monday
to Friday, 9 to 5"), not the role title. The same load confirms the post is still up and
still the role in `indeed_role`. No portal in one search means the post cannot be
confirmed live, so it is not quoted: demote the row to tier D and open on a side note.

**Tier C, the ads signal.** One Ad Library load on every tier C row: go to
`facebook.com/ads/library`, set the country, search the business name (or the page). The
ad in `meta_ads_offer` has to still be ACTIVE. If the
count in `meta_ads_active_count` has dropped to zero, the row is no longer tier C: demote
to tier D. If a DIFFERENT ad is running now, use the one that is actually live and record
the new offer verbatim.

**Tier B.** Nothing to confirm in the browser. The fact came from Zalo's after hours call
and lives in the pipeline `side_note`. If it is not there, the row is not tier B, and
Astra never phones a prospect to create it.

**Tier D.** There is no sniper signal, so the side note IS the evidence and it gets
confirmed the same way: open the thing and read it.

**If the evidence is dead:** do not write the message from it. Either demote the tier and
open with a side note, or set the batch status to `PULLED, evidence stale`, leave the
pipeline row at FOUND, and take the next row. Never write around a fact that is no longer
true.

## Step 2, resolve the owner

`prospects.csv` fills the owner columns for `source_rail = linkedin` rows and leaves them
empty for `source_rail = maps` rows. For maps rows the budget is one search:

`"[business_name]" owner linkedin`, quoted, plus the metro when the name is generic ("All
Airs", "Comfort", "Anytime" all matched other states unquoted in session 2). Accept the
hit only when the profile headline or experience names this company in this metro.
Anything else is a hold: write "owner unresolved in one search" and take the next row.
Never guess a name, never take a name from a review written BY a customer, never use a
first name that appears only in a Google review as if it were the owner's.

The homepage already loaded in Step 0 often names the owner outright ("Meet our
founder"); that costs nothing and beats the search. The ladder below is the full set of
places an owner name can live. It is for a session instruction that lifts the one search
budget, or for a FOUND row being redrafted where the research is already paid for. Record
where the name came from, because a name from a signed review reply is stronger than a
name from a directory.

**2a. The website's About, Team, Our Story or Meet the Owner page.** Fastest and most
reliable. Owners of shops this size put their own face on the About page. Take the name,
the title, and anything usable as a side note while you are there.

**2b. Signed owner replies on Google reviews.** Open the Google Maps listing, read the
owner responses. Owners at this size sign them: "Thanks Karen, we appreciate it. Mike,
owner". This also tells you he personally reads the reviews, which is worth knowing.

**2c. LinkedIn company page, then People.** Search LinkedIn for the business name, open
the company page, click People, and look for Owner, Founder, President, General Manager,
Co-Owner. Cross check the metro: franchisees and same name businesses in other states are
a common trap. If the company page does not exist, search LinkedIn for
`[owner first name] [business name]` once the name is known from 2a or 2b.

**2d. Facebook page, then the owner's personal profile.** Open the business page, check
the About section for a listed owner, and look at who posts and who replies to comments.
Then search Facebook for that person by name plus the metro to find the PERSONAL profile.
The personal profile is the better channel; see Step 3.

**2e. Instagram bio and pinned posts.** Small trades often name the owner in the bio or
run the account personally.

**2f. No name anywhere: HOLD (2026-09-13).** This used to say the row was workable but
weaker, opening with "whoever handles the phones at [Company]". It is not workable on
either live channel: Facebook needs a verified personal profile (2F.5) and LinkedIn needs
the owner's own profile (Step 3.1), so a nameless row has no door. Hold it and write the
reason, per Step 2E. Never guess a name, never use a name from a review written BY a
customer, and never use a first name that appears only in a Google review as if it were the
owner's.

## Step 2E, route a NAMED row by whether it has a fact (2026-09-13)

A name and a timed reachability fact are two different scarcities, and after 2026-09-13
they are stocked very differently. Measured that day: the offline resolver read every row
it could reach and the named pool went 110 to **320**, while the evidence miner covered
186 of 186 named rows and found a qualifying fact on **14, 7.5 percent**. Google's review
surfaces are closed to a logged out client (six endpoints tested and recorded in
`~/dev/bu-cold-outreach/tools/evidence-miner/README.md`), so the miner could only read the
reviews a business republishes on its own site, and conditional on that text existing at
all the yield was 9.0 percent. **More offline pages will not fix it.**

So a named row without a fact is NOT a hold. Route it:

- **Name AND a qualifying fact** goes to the control, whose message carries the specific:
  the four beats in one message. Since 2026-10-04 (Zalo) the first action is a friend
  request with no note on Facebook or a connection request with no note on LinkedIn (tier
  D only while the invitation hold is on), and the control message goes into the thread
  after the accept. The open profile message and InMail lanes were retired that day, and
  the `N1` note on 2026-09-22 with every connection note.
- **Name, NO fact, TIER D ONLY** goes to the **J arm on Facebook**, and only there. The
  joke opener carries no fact about the business by design, which is exactly why the budget
  line above gives a J arm row no evidence load. It still needs 2F.4, the owner's personal
  profile, which is browser work. **The tier is not optional:** the J arm is Facebook only
  and tier D only, 20 sends (`templates/messages.md` "Test arm J", and `SKILL.md` on the
  measured arm), and a tier A or C row carries its own fact, so it takes the control. Like
  every Facebook row since 2026-10-04 the J row's first action is the friend request, and
  the joke goes into the accepted thread. A tier A or C row must never be drafted as `A-fb-J1` or `C-fb-J1`; the lint does
  not catch it because it checks channel and family, not tier, so this rule is the only
  guard.
- **A tier A or C row is not factless just because the evidence miner found nothing.**
  Their fact is their own seed evidence, which is a different artifact: tier A's hiring post
  for the phones, tier B's mystery call result, tier C's live ad. The miner only looks for a
  timed reachability quote in reviews, which those tiers do not need. Confirm the seed
  evidence is still live per Step 1 and route the row to the control: the friend request or
  the note-less connection request first, the control message after the accept (Zalo,
  2026-10-04; open profile and InMail are retired). If the seed evidence is DEAD, Step 1 demotes the row to tier D
  first, and only then does the bullet above apply.
- **No name** is a hold, and after 2026-09-13 it is a hold nothing offline can lift.

The consequence for a session's budget: the loads that used to hunt names are free now, and
the fact is the thing worth spending them on. A Google reviews read in the logged in browser
is the one source that can produce a fact the offline rail cannot, so a row that has a name
and is destined for a LinkedIn lane earns that reserve load. A row destined for the J arm
does not.

## Step 2F, resolve the owner's PERSONAL Facebook profile (the Facebook rail, 2026-09-12)

The seed file carries 1,481 business Facebook URLs and ZERO owner personal Facebook URLs
across 2,264 rows. A business page is not a channel (Zalo, 2026-09-09), so every Facebook
row is an owner resolution before it is anything else. This step is the whole cost of the
Facebook rail, and budgeting for it is what stops the rail from quietly becoming a business
page rail.

**Budget: 5 page loads and 6 minutes for the row, of which this step gets 3 loads and about
4 minutes, or ONE load and about 1 minute when 2F.0 hands you a candidate.** A J arm row needs no evidence load, because the joke opener carries no fact
about the business, so the budget that would have bought the specific buys the owner here
instead. Over the budget means hold the row and write the reason; never guess a profile.

The ladder, cheapest first, stopping at the first hit:

**2F.0. The pre resolved candidate files, read them BEFORE you load anything.** There are
two: `research/owner-candidates-<date>.csv` for the name (below) and
`research/evidence-candidates-<date>.csv` for the fact (14 qualifying quotes as of
2026-09-13, each with `evidence_quote`, `evidence_url`, `evidence_shape` and
`evidence_confidence`). A row appearing in BOTH is draft ready and should be worked first;
Step 2E says where a row with only one of them goes. Two handling rules for the evidence
file: only 4 of the 14 quotes carry a date the page actually shows, so a note built on an
undated one says "a review on your site" and never invents "Kimberly's review from June";
and a quote flagged `dash_in_quote` contains an em dash, so it is rewritten rather than
pasted verbatim or the note lint rejects it.

The owner files in detail: read EVERY `research/owner-candidates-*.csv`, not only the newest
or the first (as of 2026-09-26 there are three: `2026-09-13`, 1,397 rows; `2026-09-26`,
802 rows the first one never read; and `2026-09-26-reread`, 1,068 of the 09-13 rows that had
no name, read again after a link fix, so for those rows it replaces the 09-13 line;
`fb-owner-candidates` is not one of them, see below).
Where a `prospect_id` has a line in more than one, the line from the newest date wins.
Each file, keyed by `prospect_id`,
holds names mined offline from company websites, each with `owner_evidence_url` and a
verbatim `owner_evidence_quote`, plus `owner_confidence` high or medium. A row with a
candidate costs you a VERIFICATION, not a hunt: open the evidence URL, confirm the sentence
still says it, and go straight to 2F.4 with the name. A row carrying a `no_owner_reason`
instead was already searched and came back empty, so do NOT re spend the budget on it;
skip to the next row and note the reason. Two rules, because a candidate is evidence and
not truth: where a candidate CONTRADICTS the seed `owner_name`, the website wins only if
its quote is about the business itself and dated no older than the seed, otherwise hold
the row and write both names; and a `medium` candidate is a first name only, so it needs
2F.3 to become a person. Measured on the 2026-09-13 seed: rows that already carried a name
drafted at 29.4 percent against 4.3 percent for rows without one, on identical page loads,
which is why this step is first.

**The worklist order for the Facebook number follows from that (2026-09-26).** Build it
in this order and take the rows top down: (1) the recovery list in Step 2b of the daily loop
in `SKILL.md`; (2) rows with a name, meaning a 2F.0 candidate or a seed `owner_name`, Miami
first per `config.md`, then higher `review_count`, whatever their tier (a named tier A or C
row takes its tier's evidence load per Step 1, and demotes to D if the evidence is dead);
(3) rows the resolver never read, meaning no line in any owner candidates file; (4) only
when no row of the first three kinds is left in any metro, rows whose line carries a
`no_owner_reason`, and for those the name hunt starts at the business Facebook page (2F.2),
because the website is already known to name nobody. Measured, 09-22 to 09-26, new rows
only: named rows verified an owner on 16 to 19 percent (16 of 83, or 14 of 89 by a stricter
count; speed default 2 gives both methods), `no_owner_reason` rows on 2 of 25 (8 percent).
On 2026-09-26 eleven of the twelve new rows were `no_owner_reason` rows (a tier C pass) and
none drafted. A line in yesterday's report saying where "the next research starts" does not
override this order. `research/fb-owner-candidates-2026-09-18.csv` is not a new source: its
750 lines are candidate profile URLs for 77 prospects, and the 19 of them no session has
touched are already named rows in (2). For those 19, open its candidate URLs (skip any
marked `INTRO_NO_MATCH`) before the people search; each still needs 2F.4.

**2F.1. The name you already have.** `prospects.csv` fills `owner_name` for many linkedin
rail rows, and Step 0's homepage load often names him outright. A name in hand turns this
step into one search.

**2F.2. The business page, About and the posts.** Open the page once. The About section
sometimes lists the owner. More reliably, read who writes the posts and who answers the
comments in the owner's own voice, signed with a first name. Take the name, not the page.

**2F.3. Facebook people search, name plus metro.** Search the person by name and city. The
photo, the work field and the friends of the business are what disambiguate a common name.
A profile with no connection to the trade or the metro is not him.

**2F.4. Verify the personal profile before it is a channel.** The intro, the work field,
the cover photo or a recent post has to name THIS business in THIS metro. That check is
from Step 3.2 and it does not get relaxed for a test arm. Record the exact profile URL in
the batch entry.
**Research reads the profile and does not open the chat (2026-09-26).** Record whether
the profile shows a Message button; do not click it. Since 2026-10-04 also record the
friend button exactly as shown, because the friend request is the Facebook first action
(Zalo): Add Friend (the row takes a friend request), Friends (write `friend_request:
already_friends`, and the one message is drafted with no request), or Cancel Request (a
request is already pending; Step 2b of the daily loop owns it). Do not click it in research. The Messenger chat is the heaviest
page action in the session and the one that stalls: 23 of the 33 rows in the 09-22 to 09-26
ledgers that opened a chat or composer carry a "Loading messages" or "recheck before send"
caveat anyway, and on 2026-09-26 browser control failed on Facebook four times. The chat is
opened once, by the send pass, which has to open it to type anyway (SKILL.md Step 3, "The
send pass types and paces"); a restriction found there makes that entry `PULLED`. Measured
cost of the move: of the 20 owners whose personal profile research verified from 09-22
session 2 to 09-24 (18 drafted or held only for the size flag, plus these two), two had a
chat that refused messages and were held (`9ff13f56cd`, "You can't message this account";
`f5d1393ec3`, "can't access this chat yet"). So expect about one entry in ten to be pulled
at send time instead of held at research.

**2F.5. No verified personal profile.** The Facebook channel for that row is closed. Try
LinkedIn, then Instagram if `config.md` has it active (it is inactive as of 2026-09-12, so
today the ladder is LinkedIn then nothing), then `NO_CHANNEL`. Never message the business page as a
substitute, never send to a shared inbox, and never put a page URL in a batch entry: that
is a bug, not a fallback, and the 2026-09-09 business page message is the reason the rule
exists (an auto responder answered, the owners never saw it).

While the personal profile is open, take whatever true detail is free for the `side_note`
field. The J arm's messages do not use it, but the moment he replies, Zalo does.

## Step 2L, the LinkedIn active rail: the Apify hunt (Zalo, 2026-10-06)

Where every LinkedIn connection request comes from since 2026-10-06. HVAC and plumbing owner
operators rarely log in (0 of 41 September invites accepted; 2 of 37 checked owners active in
30 days), so the hunt finds people in the primary LinkedIn ICP who posted on LinkedIn in the
last 30 days, on Apify's servers, at no LinkedIn page load on Zalo's account. Zalo approved
Apify for it at a few dollars per 1,000 results, and not Sales Navigator ("Ok go w
recommendations").

**RETIRED 2026-10-16 for new LinkedIn prospects from the day the `linkedin_icp: offer` line is
in `config.md`** (Zalo: "I mean who sell offers"; SKILL.md, the offer owner section). From that
day the 03:45 block runs Step 2O instead. This step stays as written for the history and for a
switch back.

**The ICP it hunts.** General managers, operations managers (field, service or customer
operations included), call center, CSR, customer experience and dispatch managers, marketing
managers and directors, and owners, presidents and CEOs (a plain "Vice President" at a
company this size, but no VP of sales, construction or business development), at residential
home service companies (HVAC, plumbing, electrical, roofing) with 20 to 200 staff (LinkedIn's
11 to 50 and 51 to 200 bands), anywhere in the US.

**When.** In the 03:45 research block, when the supply check says the list is short:

    python3 ~/.claude/skills/bu-cold-outreach/scripts/li-active-hunt.py --supply

It counts what the lint would let through tomorrow: unsent active primary rows (`li_icp:
primary`, an `li_active` within 30 days of tomorrow, no `CONNECT` row, no message, pipeline
row absent or `FOUND`, no headline mismatch) against the 7 day number of the ramp step in
force (35, 50, 75 or 100). Exit 0 means hunt now; exit 1 means the list is long enough.

**How.** One query slice per call, each under 8 minutes, until the want is reached:

    python3 ~/.claude/skills/bu-cold-outreach/scripts/li-active-hunt.py --actor-name astra \
        --cap-usd 5 --month-cap-usd 20 --want 40 --query "residential HVAC" --pages 8

Queries, in this order, each once per start page: "residential HVAC", "heating and air",
"plumbing", "heating and cooling", "home services", "residential plumbing", "residential
electrical", "residential roofing", "HVAC". A slice already in the hunt's ledger is skipped;
the next slice of a query is `--start-page 9`. Exit 0 done; exit 75 the time budget ran out
with a run still going (run the same command again, it collects that run and pays nothing
twice); exit 3 the spend cap, the month cap, the Apify account's monthly limit or the pacing
gate stopped it (stop the hunt and put its STOPPED line in the report). The caps of 5 a day
and 20 a month are M's numbers inside Zalo's approval; only Zalo raises them.

**What the four stages do and cost** (prices read from the actor before every run, the worst
case set as Apify's own `maxTotalChargeUsd` on the run, the real cost read after it settles):

1. **search**, `harvestapi/linkedin-profile-search`: the query, current title in the ICP
   titles, current company headcount 11 to 50 or 51 to 200, United States, the trade
   contractor industries, and LinkedIn's own "posted on LinkedIn in the last 30 days" filter.
   About 0.10 USD a page of 25 profiles.
2. **posts**, `harvestapi/linkedin-profile-posts` on the people who pass the title, trade,
   franchise, business already known and checked inactive in 14 days filters: the newest own
   post in the last month (a repost with no words of their own does not count), with its date
   and link. About 0.002 USD a post and 0.001 for no result.
3. **company**, `harvestapi/linkedin-company` on their companies (by name when the position
   links no company page, kept only when the names match): website, headcount band,
   headquarters, description, specialities. About 0.004 USD a company.
4. **write**: kept only with a website, headcount 11 to 200, US headquarters, no franchise or
   roll up brand (the seed builder's list), no recruiter, supplier, manufacturer or agency in
   the name or industry, a home service trade, and residential work shown in the company's
   own description, specialities or tagline. One row per business.

**The dedupe.** `prospect_id` is the sha1 of the domain, the seed builder's own rule, and a row
is written only when its id, its domain and the person's profile are in none of
`prospects.csv`, `pipeline.csv` and `sent-log.csv` (the business name is checked before the
posts are paid for).

**The row.** The 38 column contract, `source_rail` linkedin, `metro` `LinkedIn active rail
(US)`, tier D (hiring and ad signals are not checked by the hunt), `owner_name` and
`owner_title` the person, `owner_linkedin_url` their profile, and in `notes`:
`li_active: YYYY-MM-DD <post link>; li_icp: primary; li_source: ...; headcount: 51-200;
company_li: ...`. prospects.csv is backed up once a day before the first append, and the
append is checked (38 columns on every row, the row count up by exactly the rows written) and
undone from the backup when the check fails.

**Measured on 2026-10-06** (the first hunt, 9 query slices, 1,111 profiles searched): 88 rows
written for 8.56 USD in all, about 0.10 USD a row. Most profiles fall at the title and trade
filter; most companies that fall later are commercial or industrial contractors (no
residential work shown) or outside 11 to 200.

**The ledger.** Every run, its worst case, its settled cost and its events in
`evidence/<day>/li-hunt/ledger.json`, the raw stage data beside it, and who was checked in
`evidence/li-hunt-seen.json` (a person checked inactive is not paid for again for 14 days).

**After the hunt.** These rows are drafted as `"kind": "connect"` entries like any LinkedIn
row: the homepage load of Step 0 (with the size rule of Step 5 for these rows), no LinkedIn
profile load in research, and the send pass reads the headline and the Activity card on its
one load. Newest post first: a row whose `li_active` is more than 30 days old is refused by the
lint, and the hunt does not re date old rows yet (`OPEN-GAPS.md` #12).

**The backup tier** (`li_icp: backup`, marketing and AI agencies that serve home service
companies) has no hunt yet (`OPEN-GAPS.md` #13). Until it does there are no backup rows, and
when the primary list runs out the day sends fewer.

**Never** open LinkedIn in the browser for the hunt, never use Sales Navigator for it, never
raise the caps without Zalo's word, and never edit an existing row of prospects.csv.

## Step 2O, the offer owner hunt (Zalo, 2026-10-16; ON from 2026-10-22, connections only)

The LinkedIn ICP Zalo chose on 2026-10-16: "So for the ICP on LinkedIn, I want to target offer
owners", then "I mean who sell offers". People who sell their own program or service through
sales calls or DMs: coaches, consultants with their own practice, course and program creators,
mastermind and cohort owners. Who is in and who is out, and the offer pitched, are in SKILL.md,
"The offer owner ICP on LinkedIn, CONNECTIONS ONLY, 40 a day". This step is how the rows are
found. The switch line is in `config.md` from 2026-10-22, and from that day the 03:45 block runs
it every weekday (`schedules/120-research-offer-owners.txt`, the script run directly, no
codex-bare):

    python3 ~/.claude/skills/bu-cold-outreach/scripts/li-active-hunt.py --supply --icp offer
    python3 ~/.claude/skills/bu-cold-outreach/scripts/li-active-hunt.py --icp offer --next-slice \
        --pages 4 --actor-name astra --cap-usd 2.5 --month-cap-usd 20 --out prospects-offer-owners.csv

`--next-slice` picks the ONE next query and start page that no offer ledger has paid for
(queries in the order below, all at page 1, then all at page 5, and so on), so no search page is
bought twice; the 2.5 USD day cap is set so a slice is never cut by it (a cut slice is not
`done`, so the next day would pay its search again). One slice a weekday is about 0.75 USD and about 26 usable rows on the pilot's
numbers: about 130 rows a week, about 16.5 USD a month, inside the 20 USD month cap. 40 requests
a day needs about 200 a week; that is about 25 to 33 USD a month (OPEN-GAPS #21), and only Zalo
raises the cap.

**Ty's checks** (Zalo, 2026-10-16 about 6:15 PM ET: coaches and consultants ACTIVE per Ty's
guide, "the photo, the headline and the last post or comment"). The posts stage keeps the
author's headline and profile photo. A profile with no real photo (`photo_check`: a LinkedIn
profile photo URL, framed or not) or an empty or generic headline (`headline_check`: bare role
words, LinkedIn's default "Title at Company", only their name or their company's name) is
dropped, and the person is not paid for again for 14 days. Every row kept carries `li_photo:
yes; li_headline_ok: yes`, and `li_headline:` is the real headline. Rows hunted before the
checks get the marks from the posts evidence on disk with `--ty-backfill` (no actor run).

**How.** The same script, the same four stages, the same gate, caps and ledger as Step 2L, with
`--icp offer`:

    python3 ~/.claude/skills/bu-cold-outreach/scripts/li-active-hunt.py --icp offer \
        --actor-name astra --cap-usd 5 --month-cap-usd 20 --want 40 --pages 4 \
        --out prospects-offer-owners.csv --query "coaching program"

Queries, in this order, each once per start page: "coaching program", "business coach",
"online course", "high ticket", "mastermind", "consultant", "sales coach", "accelerator". The
supply check (`--supply`) counts offer rows once the switch is on. `--want` is checked between
queries, so a run can pass it by up to one query's rows (OPEN-GAPS #16).

**What the four stages do differently.**

1. **search**: titles Founder, Co-Founder, Owner, CEO, Coach, Business Coach, Consultant, Course
   Creator, Creator, Mentor; company headcount bands B and C (1 to 50); person industries
   Professional Training and Coaching (105), E-Learning Providers (132), Business Consulting and
   Services (11), Strategic Management Services (102), Wellness and Fitness Services (124); US;
   LinkedIn's own "posted in the last 30 days" filter. Marketing and advertising industries are
   left out on purpose: agencies were the reading Zalo did not choose.
2. **candidates**, before any post is paid for: an owner, founder, coach or consultant title
   (never an employee title: senior consultant, associate, manager, a coach at someone else's
   company); no agency, recruiter, software, regulated, clinical or trade business in the company
   name or title; no competing or regulated service in the person's summary, matched as PHRASES
   ("AI automation", "appointment setting", "high ticket closer", "licensed therapist",
   "realtor"), never as bare words, because the first slice threw out 18 real coaches who only
   mentioned AI, psychology or a past job as a recruiter; and an offer word in the summary, the
   title or the company name.
3. **posts** and **company**: as Step 2L.
4. **write**: a website of its own (a link page, a booking page or a course platform's bare
   domain is not one), 50 staff or fewer, a US headquarters, no excluded industry (marketing and
   advertising services, staffing, software, financial, real estate, insurance, mental health,
   individual and family services, PR, retail, schools), and an offer shown. One row per
   business, deduplicated against prospects.csv, pipeline.csv, sent-log.csv and every offer file.

**The row.** The 38 column contract, `source_rail` linkedin, `metro` `LinkedIn offer owner rail
(US)`, tier O, `category` coaching, consulting, course, program or training, and in `notes`:
`li_active: YYYY-MM-DD <post link>; li_icp: offer; offer_signal: ...; offer_strength: strong or
plain; li_source: ...; headcount: ...; company_li: ...; cta_url: ...; li_headline: ...;
li_post_head: ...` (the headline and the post head flattened to one line, no `;`, no `|`, no
dashes). `offer_strength: strong` means a funnel in the person's OWN headline, About opening or
title (a program, a cohort, a call to book, an application) or a booking link as the company
page's call to action. Draft strong rows first.

**The file.** Offer rows go ONLY to a `prospects-offer-owners*.csv` file in the working folder
(`--out`; the script refuses `prospects.csv` and any path outside the folder), created with the
bare header on first write, backed up once a day as `<file>.bak-YYYYMMDD` (not `.csv`, so the
lint never reads a backup as rows). The lint and the hunt read every such file beside
`prospects.csv`.

**Measured on 2026-10-16** (the pilot, 5 query slices of 4 pages: coaching program, business
coach, online course, high ticket, mastermind): 363 profiles searched, 130 rows written, 22 of
them strong. One clean pass of the 5 slices cost about 4.80 USD (about 0.04 USD a row); the
ledger reads 6.09 USD settled because the filters were tuned three times and some posts and company
stages were paid again. Most profiles fall at the summary phrase
filter and at "no website of its own"; most companies that fall later are agencies or regulated.
The pilot file holds the best 50 (strong first, then 10 staff or fewer, then coaching, course
and program before consulting, then the newest post); the other 80 are in
`prospects-offer-owners-reserve.csv`. About 1 in 10 still looks borderline on a read (an
employee title the filter missed, an environmental consultant, a dietitian, an AI trainer):
Step 5 disqualifies late, as for every row.

**After the hunt.** Drafted as a note-less `"kind": "connect"` entry (variant `O-li-P1`), no
LinkedIn profile load in research. The send pass reads the photo, the headline and the Activity
card on its one load per request and skips and marks a row that fails (SKILL.md, the offer owner
section, item 10). CONNECTIONS ONLY: no message is ever drafted for an offer row; Zalo DMs every
accept by hand, and the accept report gives him the opener fact (the post, the booking link or
the offer) from these notes.

**Never** open LinkedIn in the browser for the hunt, never use Sales Navigator, never write an
offer row into prospects.csv, never raise the caps without Zalo's word.

## Step 3, pick the channel

Only channels marked active in `config.md` count, and only accounts Zalo is actually
logged into in this Chrome profile. Record the exact profile URL so the right thread opens
without searching.

**Priority order:**

1. **LinkedIn, the owner's own profile.** Best channel for owner operators at this size.
   **One lane since 2026-10-04: the connection request with NO note** (Zalo: "lets send
   connection request without a note first"; no note since option A, 2026-09-22). The open
   profile message (`<tier>-li-O1`) and the InMail (`<tier>-li-I1`) lanes that ran from
   2026-09-12 to 2026-10-03 are retired as cold first touches: no open profile click, no
   `open_profile` note, no InMail (credits for cold use are 0), and the lint refuses both
   ids. Their six `O1` rows in `sent-log.csv` stay as history, each that prospect's one
   message. Every LinkedIn row gets the connection request, any tier, and only when its notes
   show the person active on LinkedIn in the last 30 days (`li_active`, Zalo, 2026-10-06; the
   tier D only rule of the ramp hold is retired). Open More, then Connect, then **Send without a note**; never Add a note. In
   `notes.json` it is an entry with `"kind": "connect"` and an empty text, and the lint
   fails any text. The one message goes out only after the connection is accepted (Step 2b
   of the daily loop picks that up), drafted per `templates/messages.md`. A connection request
   counts against BOTH budgets, the 7 day number of the ramp step (80 a week until
   2026-10-06) AND that day's LinkedIn cold first touch number (corrected 2026-09-12; this line used to say "not the 15 DMs per day",
   which left invitations with no daily brake at all). **Log it as a row in
   `sent-log.csv` with `stage` set to `CONNECT`**, because those rows are the only
   denominator the 7 day number has: count the last 7 days of them before sending
   another. Leave the pipeline row at `FOUND` with `connection_request: pending
   YYYY-MM-DD` in the notes, so Step 2b of the daily loop picks it up, checks for an
   acceptance and writes `connection_request: accepted YYYY-MM-DD`, the marker the lint
   needs before the one message. The pipeline row becomes `SENT` only when a MESSAGE goes out.
2. **The owner's personal Facebook profile, and ONLY that (Zalo, 2026-09-09).** A business
   page is not a channel: its inbox goes to whoever manages the page, lands in a filtered
   folder, and answers with an auto-responder (one prospect's page, 2026-09-09: "Thanks for messaging
   us, we'll get back to you soon", the owners never saw it). If the personal profile
   cannot be verified (the intro, work field, cover or posts name the business), the
   Facebook channel for that row is closed: try LinkedIn or Instagram, else `NO_CHANNEL`.
   Never message the page as a fallback. **A verified personal profile gets a friend request
   with no note first, every tier (Zalo, 2026-10-04: "Lets add the send friend request
   first rule then").** It is a `FRIEND` row against its own daily number in `config.md`,
   and the one message goes into the accepted thread later (Step 2b writes
   `friend_request: accepted YYYY-MM-DD`, which the lint needs). The cold DM to a non
   friend, the other Facebook lane until that day, is retired: three of them hit the
   message request limit on 2026-10-04. An owner whose profile already shows Friends skips
   the request (`friend_request: already_friends`). Never a request after a message: a
   prospect who got a message has had their one message. Miami rows go first
   on Facebook, for the delivery reason in `config.md`.
3. **Instagram DM.** Use when the account is active, meaning it posted within the last
   month or so. DMs from non followers land in Requests, which many owners rarely check,
   so this is a real channel and a slow one.

**No open path on any of the three:** set the pipeline stage to `NO_CHANNEL`, write the
reason in notes, and move to the next row. Do not chase an email address, do not use a
website contact form, do not message a shared info@ inbox, and do not send to a general
company page as a substitute for the owner.

## Step 4, grab one extra side note

Every message carries one true specific. The tier evidence is one; this is the second, and
it goes in the batch entry as the side note Zalo has in hand the moment a reply lands (it
used to be bump material; there are no bumps since 2026-09-22). Under the speed
defaults it is captured from the homepage load in Step 0; the list below is what to look
for there. Reviews and hours cost extra loads and are only for a row with a load to
spare. Take whichever is available and record it verbatim:

- **A review quote about the phone.** Search the Google reviews for "call", "phone",
  "answer", "voicemail", "never got back", "no one picked up". A quote like "great work
  but impossible to reach" is the strongest side note in this whole list, because it is the
  problem in the customer's own words.
- **The hours gap.** The Google Business Profile says closes at 5pm weekdays, closed
  weekends. Every evening call goes somewhere.
- **No chat widget on the site.** The `chat_widget` column already says so; confirm it by
  looking at the bottom right corner of the homepage.
- **Multiple service areas on one number.** The footer lists three cities.
- **Something he clearly made himself.** A YouTube channel, a podcast appearance, a truck
  wrap he posted about, a build he is proud of. Use it only if you actually read or
  watched enough of it to say one specific true sentence about it.

Never invent one and never stretch one. "I saw you have great reviews" is not a side note,
it is filler, and it reads as filler.

## Step 5, disqualify late

Some things only become visible in the browser. Most of them show on the homepage and are
caught in Step 0; the rest surface on the owner's profile. Kill the row rather than
writing around them, and record the reason in `drop_reason` style wording in the pipeline
notes:

- A franchise or brand that the seed file's `franchise_flag` missed (One Hour, Mr. Rooter,
  ARS, Service Experts, and their local trading names).
- An AI chat widget already on the site.
- New construction or commercial mechanical only. The offer is residential service call
  economics.
- The business is clearly bigger than the band: a careers page with a CSR department, a
  published 24/7 answering guarantee with named staff, a private equity or holding company
  footer.
- The listing resolves to an aggregator (Angi, Thumbtack, Yelp profile) rather than the
  business.
- The owner's public profile shows he is well past the copy avatar and the account is
  clearly dormant. This is a soft signal, not a hard rule; it only matters alongside a
  thin listing and no tech signals.

**On a LinkedIn active rail row (`li_icp: primary`, 2026-10-06) the size rule is the other
way round.** That ICP is 20 to 200 staff, so a careers page with a CSR department, a call
center or a dispatcher team is the fit, not a kill; kill only below about 20 staff or above
about 200, or on a franchise, commercial only or an existing AI chat.

**The seed's `size_flag` is not a hold (2026-09-26).** `size_flag = large` means the
business has 801 to 1,500 Google reviews, and the seed filter KEPT those rows on purpose
(`SEED-REPORT.md`, point 7: review count is a revenue proxy); `small` means 60 to 99. The
size kill is the positive evidence in the list above, seen on the homepage or the profile.
A flag alone never holds a row whose owner and channel are verified. On 2026-09-23 three
fully verified Facebook owners (empty open composers, profiles naming the business) were
pulled from the batch for `size_flag=large` alone; that is the mistake this line exists to
stop, and the `learnings.md` line of that day telling the next session to inspect seed size
warnings first is superseded by it.

## Step 6, write the row

Add or update the row in `pipeline.csv` with the channel, the profile URL, the owner name,
the tier, the variant, the side note, stage `FOUND`, and today's date in `last_touch` only
once the message has actually gone out. Then write the batch entry per
`templates/batch.md`.

**Write the `FOUND` row the moment the owner and channel are verified, not at the end of
the session (2026-09-26).** A session that dies after research (Chrome stops answering, a
Codex usage limit, a context compaction) otherwise takes every verified owner with it. On
2026-09-24 a session verified seven Facebook owners between 06:11 and 06:33 ET, recorded
them only in its evidence folder, stopped with no batch and no report, and none of the seven
reached `pipeline.csv`. Where one agent owns `pipeline.csv` and another researches, the
owner writes each row as the researcher hands it over, one at a time.

## When the well runs dry

If today's tier cannot fill the quota from `prospects.csv`, do not pad the batch. Work
down in this order and say in the report which step was reached:

1. Next tier down in the same metro (A, then B, then C, then D).
2. Next metro in `config.md`.
3. Stop short and report the real number. A smaller batch of researched prospects beats a
   full batch of unresearched ones, and the strategy's whole edge is that the message
   cannot be pasted into another company's DM.

Never generate prospects. `prospects.csv` is produced elsewhere and this skill never
edits a row of it; the one exception is Step 2L, which appends new LinkedIn active rows
through its script (Zalo, 2026-10-06). If it is exhausted, that is a finding for the report, not a problem for Astra
to solve by widening the filters.
