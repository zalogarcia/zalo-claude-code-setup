# Session Report [YYYY-MM-DD]

Astra writes this to `reports/YYYY-MM-DD.md` AND prints it as the final message of the
session, because M relays the final message to Zalo on Telegram. Keep it short enough to
read on a phone. Facts only, no dashes, no filler.

Order matters. Replies come first, because they are the only part that needs Zalo today.

---

## Replies for Zalo

The threads that came back. Zalo takes each of these from here: the demo, the link, the
VSL, the call. Astra has already marked them REPLIED in the pipeline and has sent nothing
in response.

### [Owner Name], [Company], tier [A]

**Channel:** LinkedIn · **Open:** https://www.linkedin.com/in/...
**We sent** [YYYY-MM-DD], variant [A-li-P1]:

```
[the message that was sent, verbatim]
```

**He replied** [YYYY-MM-DD HH:MM ET]:

```
[his reply, verbatim, nothing trimmed or cleaned up]
```

**Pipeline:** stage REPLIED, notes updated.

(Repeat per reply. If there were none: "No replies since the last session." and say how
many threads are sitting unanswered and for how long.)

---

## What ran today

- First actions sent, per channel against that channel's own number (since 2026-10-04, Zalo, a request comes first and a message only goes into an accepted thread): LinkedIn invitations with no note [n] of [n], Facebook friend requests with no note [n] of [n], Instagram [inactive or n of n]
- Messages into accepted threads: LinkedIn [n] of [n] owed, Facebook [n] of [n] owed, against the Facebook message ceiling of [n]. Cold first touches total [n], which is the sum of the LinkedIn invitations, the Facebook messages and any Instagram messages (a LinkedIn message after an accept takes no second slot)
- One message per prospect: [n] prospects messaged today, [n] typed messages (the two numbers are equal, or something went wrong and is reported under "Anything that stopped")
- Test arms: [n] `D-fb-J1` of 20, [n] `D-fb-J2` of 20 (one message rows only; the three bubble rows of 09-13 to 09-22 are their own cohort), and the control counts beside them
- Went `COLD` today: [n] (one message, no reply by day 7). Nothing was sent to them
- Facebook group posts: [n of its own number, or "channel NOT STARTED"] · calls to the demo number since the last session: [n] · removed by an admin: [n]. Posts are not cold first touches and are not in the totals above
- New rows worked: [n] found, [n] owner resolved, [n] NO_CHANNEL, [n] pulled on stale evidence
- Replies read: [n] · marked DEAD: [n]
- Mode: [approval on, nothing sent, [n] drafts waiting] or [approval off, sent within caps]

## Efficiency (from the research ledger)

- Research minutes: [n] · total with artifact QA: [n]
- Prospects reviewed: [n] · drafts: [n] · held: [n] · dead: [n]
- Page loads: [n] ([n] websites, [n] searches, [n] profiles); max per prospect: [n] of its budget (4, or 5 on a Facebook J row)
- Screenshots during research: [n] (0 is the target)
- Slowest prospect: [name, seconds, why]
- Biggest time sink: [one line]
- Stopped because: [every channel at its own number] or [45 minutes] or [seed exhausted]

## The funnel

Against the strategy shape: 100 messages, about 10 replies, about 3 real conversations,
1 booked call. Rates below 20 sends are noise; report the count and say so.

| Step | Count | Rate | Verdict |
| --- | --- | --- | --- |
| Sent (all time) | 0 | | |
| Replied | 0 | 0% | |
| Conversation (Zalo's rail) | 0 | 0% | |
| Booked call (Zalo's rail) | 0 | 0% | |

**First step below par:** [the first one only, and nothing after it, because every step
below a break is starved of traffic and its percentage is noise]

## One thing to change tomorrow

[Exactly one, drawn from that first weak step. Not a list.]

## On deck tomorrow

- [n] LinkedIn invitations with no note at its ceiling of [n] and [n] Facebook friend requests with no note at their number of [n] (the only first actions since 2026-10-04, Zalo; no open profile message, no InMail, no cold message request), tier [A] first, [metro]
- [n] owed their one message: accepted note-less connections [names], accepted friend requests [names] (each accept recorded in the pipeline notes as `connection_request: accepted` or `friend_request: accepted`, which the lint reads)
- [anything Zalo needs to do: a mystery call, a batch approval, an exhausted seed list]

## Anything that stopped

[Warning events, tripped health checks, channels stopped for the day, a well that ran dry.
If nothing stopped, say "nothing stopped" and move on.]
