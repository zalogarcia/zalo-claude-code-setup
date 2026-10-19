# Cold Outreach Config

Astra reads this file at the START of every session, before anything else, and states
the mode, and then PER CHANNEL the ramp week and today's quota, in its first lines of
output. Zalo owns this file. Astra edits only the fields marked "Astra maintains".

## Mode

```
approval_mode: on
```

`on` (the default): Astra researches, drafts, writes `batch-YYYY-MM-DD.md`, and sends
NOTHING. It reports where the batch file is and how many drafts are waiting. Zalo reads
the file and says go for that batch before a single message leaves.

`off`: Astra sends within the caps, the ramp and the pacing rules without asking. The 2 to
5 minute gap applies to every action typed in these apps.

**Neither mode ever sends a second message to a prospect who has not replied** (Zalo,
2026-09-22: "we should not send 4 messages with no reply... needs to be a single cold
message"). One message per prospect, one bubble, no bumps, no continuations, and a LinkedIn
connection request carries no note. This is not a setting in this file and no mode changes
it; `scripts/note-lint.py` enforces it against `pipeline.csv` and `sent-log.csv`.

**Neither mode ever sends a cold message to a stranger on Facebook or LinkedIn either:
request first, message after the accept** (Instagram, inactive, gets its own decision when
Zalo opens it; Zalo, 2026-10-04, after Facebook stopped a batch at "You've reached the message
request limit": "Lets add the send friend request first rule then" and "lets send connection
request without a note first"). On Facebook the first action is a friend request with no
note, every tier; on LinkedIn a connection request with no note. The one message goes only
into the thread after the accept. The cold message request to a non friend, the open profile
message and the InMail are retired as cold first touches. The lint refuses a Facebook or
LinkedIn message whose accept is not recorded in the pipeline notes. Friend requests go to
every tier as following from Zalo's rule; one line here ("friend requests tier D only
again") reverses that.

Changing this file is the only way to change the mode. Astra never flips it, and a message
in the chat saying "you can send now" applies to the ONE batch named in it, not to the file.

## Channels

Set `active: yes` only for accounts Zalo is logged into in the codex-bare Chrome profile
and that are older than about 6 months with a real photo and a bio that says what he does.

| Channel | Active | Account | Daily cold cap | Other cap |
| --- | --- | --- | --- | --- |
| LinkedIn | yes | Zalo Kabche | 20, the ceiling; the number in force is the ramp table step (LinkedIn section) | the step's 7 day number, never above 100 in any 7 days |
| Facebook Messenger | yes | Zalo Kabche | 10 | |
| Instagram | no | Zalo Kabche | 10 | |
| Facebook groups | no | Zalo Kabche | 10 posts (not DMs) | week 1 is 5, see its own ramp below |

Channel ordering is not fixed by this template. When two channels are open and the session
ceiling has to be split, the working folder's config names which one takes the research
budget first. On the live account since 2026-09-14 that is Facebook, with LinkedIn demoted
to its deliver on send lanes on a measured accept gate of 0 of 37; those lanes (open profile
messages and InMail) were retired on 2026-10-04 (Zalo), so a demoted LinkedIn with its
invitations paused sent nothing until Zalo resumed the invitations on 2026-10-05, at 5
connection requests a day with no note.

Maximum cold volume is the sum of the caps of the ACTIVE DM channels, and 35 a day if
LinkedIn, Facebook Messenger and Instagram ever run at their caps. There is no
configuration that produces more. Adding a channel is the only way to raise the ceiling,
and no hold, mode or ramp week ever raises a cap above the number in this table.

**Facebook groups is a posting channel and is not in that sum** (added 2026-09-14). A post
in a group is not a message to a person, so it consumes no DM slot, is not a cold first
touch, and never appears in a reply rate denominator. It has its own cap, its own ramp and
its own log rows, all below. It is `Active: no` and NOT STARTED.

A channel whose Active column says no gets no ramp and no sends. Opening it is Zalo
setting Active to yes and giving it a start date in the ramp section, which buys it a
week 1 of its own and takes nothing from the channels already running.

**Active yes plus a start date in the FUTURE is a correctly configured channel, not a
contradiction** (added 2026-09-12). That is how a channel is opened ahead of time: the
Active flag says Zalo wants it, the start date says when it begins, and the quota
arithmetic below returns zero for it until that date arrives. Nothing on that channel needs
a prose line or an `active: no` to hold it back, and nobody has to remember to read one.

## What the evidence says about channels, before you propose one (added 2026-09-14)

Read this before opening a channel or proposing one. The full block with the numbers and
the sources is under "What the evidence says does not work" in `SKILL.md`. The short
version, all of it measured:

- **Cold email: 1,097 sends, 11 replies, 1 positive, 0 paid, 0 attributable signups.** Also
  450 a day to nothing. There is no cold email rail in this skill and this is why.
- **Instagram cold DMs to trades: hundreds of DMs, 1 to 2% reply, 0 closes over 4 to 5
  weeks.** Instagram stays in the channel table at `Active: no`; turning it on is Zalo's
  call and this block does not make it for him. What the block says is that the research
  budget goes to Facebook first, and that anyone proposing Instagram should see that number
  before they argue for it.
- **Cold SMS is not available at all.** Prior express consent plus A2P 10DLC registration;
  it is a policy violation on every US A2P route, not a volume question.
- **Mass automated DMs of any kind.** Detected, and the accounts are not replaceable.

Reopening one of these needs NEW evidence, a number, not a new idea.

## Channel holds (Astra maintains)

Written when a warning event escalates past the same day stop, and read before computing
any quota. Format: `channel | cap N or stopped | until YYYY-MM-DD | reason`. A captcha or a
"slow down" halves that channel's cap for 7 days. A formal restriction or temporary block
stops that channel for 7 days. Astra removes a hold once its date has passed and reports it
as lifted. Zalo is the only one who lifts a hold early.

**A hold line can be scoped to one action (written down 2026-10-05).** When the second field
names an action (`invitations cap 10`, `messages stopped`), the line binds that action only.
A bare `stopped` or `cap N` binds every action on the channel, friend requests and
connection requests included. Astra always writes a new hold in the bare form. Only Zalo
narrows one.

**A hold whose `until` is a CONDITION rather than a date is never auto lifted** (added
2026-09-12). It comes off when the condition is met and somebody says so, and until then it
binds every quota computation. The ramp holds written in the ramp section below always get a
matching line here, because this block is what the arithmetic reads.

```
(none)
```

Today's quota per channel is the cap in the table above, reduced by any active hold, then
capped again by that channel's own ramp ceiling below.

## Ramp, one per channel (restructured 2026-09-12)

Every ACTIVE channel carries its own start date, its own week and its own ceiling. Opening
a channel never costs an open one a send, and a channel that gets held or reset never drags
the others back with it. Before 2026-09-12 there was one shared ramp for all three, which
made opening a second channel either impossible or a silent halving of the first.

Astra maintains the derived `ramp_week` and `daily_cold_ceiling` lines. A channel's week 1
is the 7 days from its own start date.

### LinkedIn

```
linkedin_ramp_start_date: YYYY-MM-DD
linkedin_ramp_week: 1
linkedin_daily_cold_ceiling: the ramp table below
linkedin_ramp_step_0: from YYYY-MM-DD | 5 a day | 35 in 7 days | gate none
linkedin_ramp_step_1: from YYYY-MM-DD | 10 a day | 50 in 7 days | gate none
linkedin_ramp_step_2: from YYYY-MM-DD | 15 a day | 75 in 7 days | gate 4 or more of the first 20 active invites accepted at 14 days (20 percent)
linkedin_ramp_step_3: from YYYY-MM-DD | 20 a day | 100 in 7 days | gate 6 or more of the latest 20 active invites aged 14 days accepted (30 percent), after step 2
linkedin_ramp_step_2_decision: pending
linkedin_ramp_step_3_decision: pending
linkedin_ramp_stop: none
```

**The LinkedIn ramp table (Zalo's plan of 2026-10-06; SKILL.md, the LinkedIn section).** Zalo
writes the dates. Until step 0 has a real date, `scripts/note-lint.py` refuses every LinkedIn
connection request, because it cannot compute a number. A gated step counts only once
`scripts/li-ramp-gate.py --apply` has written `applied YYYY-MM-DD` on its decision line, and
every stop (a LinkedIn warning, acceptance under 10 percent, more than 300 pending) drops the
number to step 0 until Zalo writes `linkedin_ramp_restart: YYYY-MM-DD`. A request goes only to
a person active on LinkedIn in the last 30 days (`li_active` in the notes).

Since 2026-10-04 the only LinkedIn first action is a connection request with no note
(Zalo), so this ceiling is the whole LinkedIn first action number. There is no open profile
lane, no InMail lane and no InMail credit field: InMail credits for cold use are 0.

**The LinkedIn ICP switch (Zalo, 2026-10-16: "I mean who sell offers").** The offer owner ICP
(SKILL.md, the offer owner section) is prepared and off. It switches on with ONE line, written
at the start of a line in this file, only after Zalo approves a message variant and says go:

    linkedin_icp: offer | from YYYY-MM-DD | Zalo's approval, quoted, with the date

    linkedin_offer_pace: from YYYY-MM-DD | 40 a day | 200 in 7 days | weekdays only | Zalo's words, quoted, with the date

M writes both, never Astra. With no switch line, or a date after the day linted, the LinkedIn
ICP is the home service one and `scripts/note-lint.py` refuses every entry to an `li_icp: offer`
row. From the date the rail is CONNECTIONS ONLY (Zalo, 2026-10-16: "For the outreach you only
need to do the connections, I will chat with them."): the lint refuses a LinkedIn message to any
row, any entry to an offer row other than a note-less connection request or the withdrawal of a
stale one, a LinkedIn connection request to any row that is not an offer row, and an offer row
without `li_photo: yes` and `li_headline_ok: yes`. The pace line, in force only while the switch
is on and from its own date, replaces the ramp table and the 20 a day ceiling: N a day and N in
any 7 days (held at 40 and 200 whatever it says), Monday to Friday only, 0 under an automatic
stop (a LinkedIn warning or a `linkedin_ramp_stop:` line after it starts, more than 400 pending,
under 10 of the latest 100 requests aged 7 days accepted). The pending number is the files'
estimate, or the latest `linkedin_pending_live: YYYY-MM-DD N` line from the last 3 days, which a
session writes each time it reads the live Sent invitations count (never a stop line; the count
in plain digits, no time, an optional `| note` after it; another shape fails the lint). A later
`linkedin_icp: primary | from YYYY-MM-DD` line switches back.

### Facebook Messenger

```
facebook_ramp_start_date: YYYY-MM-DD
facebook_ramp_week: 1
facebook_daily_cold_ceiling: 10
facebook_friend_requests_per_day: 10
facebook_friend_request_ramp: week 1 = 10, week 2 = 20, never above 20 without Zalo's word
```

Write a real date here to open the channel. Until that date arrives Facebook's quota is
zero and the session header says which date it is waiting for.

Facebook's cap is 10, so its week 1 ceiling is already the cap: week 2 and week 3 raise
nothing on this channel. Every prospect gets ONE message, the J arm included (one bubble
since 2026-09-22), so 10 cold first touches is 10 typed messages, each taking the 2 to 5
minute pacing gap.

**The friend request is the Facebook first action (Zalo, 2026-10-04).** Every Facebook
prospect who is not already Zalo's friend gets a friend request with no note, every tier,
logged as a `FRIEND` row; it is not a cold first touch and is counted against
`facebook_friend_requests_per_day`, not the cap above. The one message goes into the
accepted thread and only then is it a `SENT` row and a cold first touch against the cap. A
request pending 14 days is `NO_CHANNEL` on Facebook unless another channel is open. Stop on
a friend request block exactly like a message warning.

### Instagram

Inactive by default. No ramp until Zalo activates it in the channel table and writes
`instagram_ramp_start_date` here.

### Facebook groups (NOT STARTED, added 2026-09-14)

```
facebook_groups_ramp_start_date: NOT STARTED
facebook_groups_ramp_week: 1
facebook_groups_daily_cold_ceiling: 5
```

The ceiling field carries the same `_daily_cold_ceiling` name as every other channel on
purpose, even though a post is not a cold first touch: step 3 of the quota arithmetic reads
that exact name, and a field called anything else is an ABSENT field, which the rule two
sections down turns into week 1 at 10. Naming it `facebook_groups_daily_ceiling` would have
opened this channel at double its week 1 number through the one path `config.md` says never
happens, "a ramp field never fails open to the cap" (found by the 2026-09-14 QA pass).

`NOT STARTED` is not a parseable date, so step 0 of the quota arithmetic returns zero for
this channel and the session header says so. That is deliberate and it is the same
mechanism that holds any unopened channel: nothing needs to remember a prose rule.

**Its own ladder, which is not the DM ladder.** Week 1 is 5 posts a day, week 2 onward is
10, and 10 is the cap. Posts are made BY A PERSON, never automated and never scheduled
through a tool: the sweep's own gotcha column names automation detection and admin removals
as what kills this channel first.

**Two gates before post one, both of them Zalo's.**

1. **His explicit go.** The channel does not open because a session decided the evidence is
   good. He sets `Active: yes` in the channel table and writes a real date above.
2. **The demo interrupt gate.** Zalo calls the demo number himself and interrupts it three
   times mid sentence. If it ploughs on past a second, the play waits and the number does
   not go in a post. This is not optional politeness: "call it and cut across the bot mid
   sentence, see if it stops or ploughs on" is the buyers' own stated test in the research,
   and the whole channel is built on strangers running exactly that test unsupervised.

**The evidence grade, stated honestly because the volume numbers are the weak part.** The
MECHANIC is corroborated: four creators put the demo number in the post, two vendors put it
on their landing page, and the buyers' own checklist is "let me call it". The VOLUME numbers
are one creator's CLAIM (77 calls, 35 booked and about 15 closes from one post; 10 posts a
day yielding 5 to 10 booked calls a day), his video ends in a done for you program pitch,
and a second creator is already repeating his copy word for word, which is the saturation
signal rather than corroboration. **Those numbers are not targets and are not in this file
as targets.** The read that matters for the first 20 posts is calls to the demo number per
post. The cadence of 5 a day ramping to 10 is a cost we choose, not an outcome we expect.

**Its rows in `sent-log.csv`.** `stage` `GROUP_POST`, `channel` `fbg`, `profile_url` the
group's URL, `prospect_id` empty (a post has no prospect), `variant` the `<metro>-fg-G1` id,
`message_sha1`, `message_head` and `message_text` the post as it was typed. A `GROUP_POST`
row is never a delivered message, never a cold first touch, and is a denominator only for
its own read: calls to the demo number per post. It counts for pacing like anything else
typed in the app. Health checks 1b, 2 and 5 never see it.

### The ladder every channel climbs, separately

| Ramp week | Cold first touches per day | Condition to advance |
| --- | --- | --- |
| 1 | 10 | none |
| 2 | 20, and never above that channel's own cap | zero warnings, captchas or restrictions ON THAT CHANNEL in its week 1 AND that channel has a measured delivery number |
| 3 and after | that channel's cap (Facebook 10, Instagram 10; LinkedIn climbs its own dated ramp table since 2026-10-06) | zero warnings on that channel in its week 2 AND replies read and reported daily |

**This ladder is the DM ladder.** Facebook groups climbs its own, 5 then 10, in its own
section above, because a post has no delivery rate to gate on and its risk is admin removal
rather than account restriction.

**Zero warnings is a safety condition, not a funnel condition, and it is not enough on its
own.** A channel does not advance while it has no measured delivery rate. The measured
number, per channel:

- **LinkedIn:** at least 20 CONNECT rows have reached 14 days old, so there is an
  acceptance rate to read (the note-less requests from 2026-09-22 on are their own cohort).
- **Facebook and Instagram:** at least 20 delivered owner DMs have reached day 7, so there
  is a reply rate to read.

Doubling volume into an unmeasured gate spends the scarce tiers fastest and learns nothing
(2026-09-12: 43 of 144 tier C rows nationwide were consumed in five days with zero
delivered messages).

### Today's quota arithmetic, stated in the session header

Per channel, in this order:

0. Read that channel's `<channel>_ramp_start_date`. If it is missing, still the literal
   `YYYY-MM-DD`, unparseable, or a date LATER THAN TODAY, that channel's number is zero and
   the rest of the arithmetic is not run for it. Print it as
   `not yet started, waiting for YYYY-MM-DD, quota 0` in the session header.
1. Start at that channel's daily cold cap from the channel table.
2. Reduce it by an active hold on that channel that covers this action (a line scoped to
   one action binds that action only; a bare one binds every action on the channel).
3. Cap it again by that channel's `daily_cold_ceiling`.
4. On LinkedIn only, also read the 7 day invitation cap: the ramp step's 7 day number (80
   until 2026-10-06) minus the CONNECT rows in `sent-log.csv` from the 7 days ending today. If what is left is smaller than the number from
   step 3, that remainder is today's LinkedIn number. Since 2026-10-04 it is all
   invitations: no open profile or InMail lane fills the rest of the cap (Zalo).
5. Subtract what already went out on that channel today.
6. On Facebook only, the friend request number, the Facebook first action since 2026-10-04:
   zero before `facebook_ramp_start_date`, zero while a Facebook hold that covers friend
   requests says stopped (a bare `stopped` does; a line scoped `messages stopped` does
   not), halved by a cap hold that covers them, otherwise
   `facebook_friend_requests_per_day`, minus
   the `FRIEND` rows in `sent-log.csv` sent today. Print it on the Facebook line beside the
   number of messages into accepted threads. It is not part of the cold cap and does not
   reduce it.

**A connection request is a cold first touch and consumes a daily slot**, as well as being
the denominator for the 7 day number (80 per week until 2026-10-06). It carries NO note (option A, 2026-09-22); the
one message goes after the accept and does not take a second slot. It is counted against both budgets and both bind.
The daily number is not a DM only number: the skill used to say an invitation counted
"against the 80 per week limit, not the 15 DMs per day", which would have allowed a whole
weekly remainder to go out in one afternoon.

**A missing, placeholder or unreadable ramp field is week 1, not the cap.** If a channel's
`ramp_week` or `daily_cold_ceiling` is absent or unparseable, treat that channel as week 1
at 10, **or at that channel's own week 1 number when that is lower**, and say so in the
session header. The carve out is not decoration: Facebook groups' week 1 is 5 and its cap is
also 10, so a flat "week 1 at 10" would open it at double its week 1 through exactly the
path the guarantee below denies (2026-09-14 QA pass, second round). If its `<channel>_ramp_start_date` is missing or
still the literal `YYYY-MM-DD`, that channel has no ramp and sends nothing until Zalo writes
a date. A ramp field never fails open above that channel's own week 1 number.

**A start date in the FUTURE is the same state: no ramp and no sends until that date**
(added 2026-09-12). The week and ceiling fields are filled in ahead of the date on purpose,
so reading them without reading the date yields a quota for a channel that has not opened:
the day before a start date, a channel block carrying `<channel>_ramp_start_date: <tomorrow>`,
`<channel>_ramp_week: 1` and `<channel>_daily_cold_ceiling: 10` must compute "<channel>: not
yet started, waiting for YYYY-MM-DD, quota 0", never "<channel>: 10 left". Week 1 is the 7
days FROM the start date, so it cannot have begun before it.

The result can never be above the channel's cap in the table, whatever the ramp says. The
day's total is the sum of the per channel quotas, and nothing computes a total first and
then divides it.

A **cold first touch** is one prospect and ONE message. Since 2026-09-22 there is no multi
part first touch: the joke arm is one bubble like everything else.

### Warning events reset the channel they happened on

Astra sets THAT channel's `ramp_week` to 1 and its `daily_cold_ceiling` to 10, **or to that
channel's own week 1 number when that is lower** (Facebook groups' week 1 is 5; a flat reset
to 10 would double its posting volume as the response to a warning), writes the
event into `learnings.md`, and reports it. The other channels keep their ramps, because a
captcha on one platform is evidence about one account's standing on that platform, and the
channel holds block above is already per channel.

**The exception:** two warning events on two different channels inside 7 days resets EVERY
channel to week 1 and 10 a day, or to its own lower week 1 number where it has one. That pattern is about how we are sending, not about one
platform, and it is the one case where a channel that has done nothing wrong still pays.

Zalo is the only one who can advance a week early.

## Warning events (Astra maintains, append only)

One line per captcha, "slow down", "you are sending too fast", restriction notice or
unusual login prompt. Format: `YYYY-MM-DD HH:MM ET | channel | what the screen said`.

```
(none yet)
```

## Metros in play

```
metros: countrywide (tranche 1: Phoenix, Dallas-Fort Worth, Houston, Tampa, Orlando, Miami, Atlanta, Las Vegas, San Antonio, Austin, Charlotte, Jacksonville, plus the nationwide LinkedIn rail)
```

Geography is countrywide by Zalo's decision on 2026-09-08. The metros actually in play are
whatever `prospects.csv` contains; update this line when a new tranche is added. Miami is
the home metro and unlocks the "I'm local" line.

## What is deliberately not in this file

No calendar link and no VSL link. Astra never sends a booking ask, a demo link or a VSL,
so it has no use for either. Everything after a prospect replies is Zalo's rail; see the
"Zalo does" section of `SKILL.md`.
