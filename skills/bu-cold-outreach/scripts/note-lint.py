#!/usr/bin/env python3
"""Deterministic gate for cold DM notes (Zalo, 2026-09-09: "make sure we always get
messages that sound like texting a friend"), and since 2026-09-22 the gate that holds every
prospect to ONE message until that prospect replies (Zalo, 2026-09-22, about 17:05 ET: "we
should not send 4 messages with no reply... needs to be a single cold message").

Input: a JSON file, a list of objects, one per ENTRY of the batch, one entry per prospect:

  {"entry": 3, "prospect_id": "95d69e6e66", "channel": "linkedin"|"facebook"|"instagram"|
   "facebook_groups", "variant": "C-li-P1", "kind": "message"|"connect"|"friend",
   "text": "..."}

`kind` defaults to "message", the one message that prospect will ever get from Astra unless
they reply. "connect" is a LinkedIn connection request, and it carries NO note (Zalo chose
option A, 2026-09-22, about 17:10 ET): its `text` must be empty, and the one message goes
after the accept. "friend" is a Facebook friend request (added 2026-10-05, when Zalo
restarted the rail with requests only): Facebook only, an EMPTY text, the variant the
accepted thread will carry. Any other kind (a bump, a takeaway, a continuation) fails, and so
does a `part`, `sent_parts` or `joke_setup` field, because those were the machinery of the
multi part first touch and the bumps, retired 2026-09-22.

A batch of requests only (friend and connect entries, no message text at all) is a normal
batch: every entry is still checked against pipeline.csv and sent-log.csv, and an EMPTY
notes.json fails, because a batch with nothing in it has cleared nothing.

Usage:
  note-lint.py <notes.json>                  the SEND GATE. Finds pipeline.csv and
                                             sent-log.csv by walking up from notes.json (the
                                             working folder holds
                                             evidence/YYYY-MM-DD/session-N/notes.json)
  note-lint.py <notes.json> --folder <dir>   the same, with the working folder named
  note-lint.py <notes.json> --no-history     copy checks only. Prints COPY PASS and exits 2,
                                             never ALL PASS and never 0, because a batch
                                             nobody checked against the log is not cleared
                                             to send
  note-lint.py <notes.json> --date YYYY-MM-DD  lint as of that day instead of today (US
                                             Eastern). For tests and for reading an old
                                             batch as history: a pass dated any day but
                                             today prints DATED PASS and exits 2, never 0

Output: one line per note, PASS or FAIL with every reason, then the batch level checks.
Exit 0 only when every note passed AND the one message rule was checked against the working
folder AND the run is dated today. Exit 1 if anything failed. Exit 2 when the copy passed
with --no-history, --fixture or --date. Facts are not checked here; the humanizer pass and
the approval do that.

The connect first rule (Zalo, 2026-10-04, after Facebook stopped the 10-04 batch at "You've
reached the message request limit": "Lets add the send friend request first rule then" and
"lets send connection request without a note first"). From 2026-10-04 a cold message never
goes to a stranger:

  a. Facebook: a message (any family) needs the prospect's FRIEND row in sent-log.csv AND
     `friend_request: accepted YYYY-MM-DD` in the pipeline notes. The one exception is
     `friend_request: already_friends` in the pipeline notes, which needs no FRIEND row.
  b. LinkedIn: the open profile message (O1) and the InMail (I1) lanes are retired as cold
     first touches, refused per note like N1; and a message needs the prospect's note-less
     CONNECT row in sent-log.csv AND `connection_request: accepted YYYY-MM-DD` in the
     pipeline notes. A `connect` entry (no note) is the first action and needs neither.

  Only the LAST `friend_request:` or `connection_request:` verdict in the notes counts, the
  colon is required, and `accepted` needs a real date on or after the request's first row
  and not after the day the batch is linted.

Rows logged before 2026-10-04 are history and stay valid: an old O1 or I1 SENT row is still
that prospect's one message, and a batch linted with --date before 2026-10-04 is judged by
the rules of its day.

The one message rule, three refusals (templates/messages.md, SKILL.md "One message"):

  1. A multi part first touch: two notes on one entry, or one prospect in two entries, or
     a `part` field. A first touch is one message, one bubble.
  2. A bump, a takeaway or a continuation, whatever it is called: any kind other than
     message or connect, any `stage` other than SENT or CONNECT, and the follow up phrases
     in BANNED ("last one from me", "following up", ...).
  3. A second message to a prospect who has not replied, on ANY channel: the prospect
     already has an outbound message in sent-log.csv (SENT, SENT_CONT, BUMP1, BUMP2, or a
     CONNECT that carried a note), or its pipeline row is SENT or COLD or has touches. A
     replied prospect is Zalo's thread and a DEAD one is never contacted, so both refuse
     too. A FRIEND row and a CONNECT with no note are not messages and refuse no message.
     What each does refuse is a SECOND request of its own kind (2026-10-05): a friend entry
     to a prospect who already has a FRIEND row, a connect entry to one who already has a
     note-less CONNECT row. A row with a pending request stays FOUND in the pipeline, so
     without this a later session could draft the same request again.

Variant families. The family is read off the end of the variant id, and the laws that
belong to one family are not applied to another:

  P1, P2  the control. The four beat message one: the specific, the bridge, the fixed
          "what we do" line, the dare. On LinkedIn it is the one message after the accept,
          and on Facebook the one message into the accepted friend thread.
  O1, I1  the LinkedIn open profile message and InMail: the control shape, LinkedIn only.
          RETIRED as cold first touches 2026-10-04 (Zalo); a pre 2026-10-04 row is history.
  J1, J2  the Facebook trade joke opener, ONE message since 2026-09-22: an approved joke,
          setup then punchline, then the fixed J1 or J2 ask, on one line. No digits, no
          pitch, no dare.
  G1      the Facebook group post. Nobody addressed by name, no per prospect demo claim,
          the dare and the demo number required. Channel NOT STARTED. Not a message to a
          person, so the one message history check does not apply to it.
  N1      RETIRED 2026-09-22. It was the LinkedIn connection note with no pitch, and a
          connection request no longer carries a note.

Three families are channel locked: a J message only lints on facebook, an O1 or I1 only on
linkedin, and a G1 post only on facebook_groups (which takes nothing else).

The offer law runs across ALL of them (added 2026-09-14): the tech as a product category is
banned everywhere, and every family that carries an offer has to name the outcome.

The offer owner ICP (Zalo, 2026-10-16: "for the ICP on LinkedIn, I want to target offer
owners", then "I mean who sell offers"), PREPARED and NOT SWITCHED ON. Its rows carry
`li_icp: offer` and tier O and live in prospects-offer-owners*.csv beside prospects.csv (the lint
reads both). Until config.md carries `linkedin_icp: offer | from YYYY-MM-DD` dated on or before
the day linted, every entry of any kind to an offer row fails. From that day, a LinkedIn connect
entry to any row that is NOT an offer row fails too: the home service ICP is retired for new
LinkedIn prospects (a message into an already accepted home service thread still lints; finishing
those is Zalo's call). A tier O note (`O-li-P1`, `O-li-P2`) sells the booked SALES call: its offer
names the call booked or the calendar, and home service words ("the job", trucks, techs) fail.

Tests: python3 ~/.claude/skills/bu-cold-outreach/scripts/note-lint.test.py
"""
import argparse, csv, datetime, json, os, re, sys

CONTRACTION = re.compile(r"(?i)\b\w+'s\s+(picking|running|live|on|not|going|been|still|already|just|coming|landing|doing|sitting|open|closed|out|in|at|the|a|an)\b|\b(that's|it's|you're|they're|we're|i'm|i've|you've|we've|there's|here's|what's|who's|somebody's|someone's|nobody's|ad's|isn't|aren't|wasn't|weren't|don't|doesn't|didn't|can't|won't|wouldn't|couldn't|shouldn't|i'll|you'll|we'll|he's|she's|let's|you'd|i'd|we'd)\b")
# The offer law, added 2026-09-14 from research/ai-agents-sales-2026-09-12.md. The thing
# being SOLD is the outcome, an answered call and a booked job, never the technology as a
# product category. All four voices in that sweep agree (buyers, sellers, vendors, creators)
# and the vendors renamed themselves to match: Rosie leads with "Never miss another call",
# My AI Front Desk became Frontdesk, Jobber calls it Receptionist. The seller quote is the
# whole rule: "the second you lead with AI, half of them go straight to so I could just do
# that myself in ChatGPT for free", and a cold caller reports "AI receptionist" in the opener
# "drops you into the same bucket as every other reseller who called them last week".
#
# The law is the FRAME, not the vocabulary. P1_LINE names the mechanism once and then
# describes the outcome, which is the shape that works, and it is Zalo's own approved copy
# from 2026-09-08. So what is banned is the tech as a PRODUCT CATEGORY ("we build AI agents
# for home service", "our AI solution"), never the word that appears inside his fixed line.
TECH_AS_CATEGORY = [
    "ai receptionist", "ai agent", "ai assistant", "ai employee", "ai chatbot", "ai bot",
    "ai automation", "ai technology", "ai tool", "ai software", "ai platform", "ai system",
    "ai service", "voice ai", "ai voice", "ai-powered", "ai powered", "ai solution",
    "artificial intelligence", "i help businesses", "we help businesses",
    "i help companies", "we help companies", "i build ai", "we build ai", "we do ai",
    "our ai", "automation agency", "ai agency", "ai agencies", "ai receptionists",
]
BANNED_PLAIN = [
    "that is a person", "that is you", "that is your", "that is someone", "that is somebody",
    "caught my eye", "i noticed", "i came across", "hope you", "i hope", "reach out to you",
    "leverage", "streamline", "seamless", "solution", "cutting-edge", "game changer",
    "game-changer", "month-old", "i wanted to", "quick question", "just checking",
    "touching base", "circle back", "excited to", "passionate", "delighted", "kindly",
    "i would love", "i'd love to", "let me know if", "feel free", "don't hesitate",
    "website: answers",
    # The follow up phrases (2026-09-22). A prospect gets ONE message until he replies, so a
    # line that only makes sense as a second message is refused in any note on any channel,
    # whatever the batch calls it. "Last one from me" was the takeaway bump, word for word.
    "last one from me", "just following up", "following up on my", "bumping this",
    "my last message", "in case you missed", "circling back",
]
BANNED = BANNED_PLAIN + TECH_AS_CATEGORY
TECH_SET = set(TECH_AS_CATEGORY)
# The tech phrases are matched on WORD BOUNDARIES, not as bare substrings, and in an HVAC
# skill that is not a nicety: "our ai" is inside "your air", "we do ai" is inside "we do air
# conditioning", and `prospects.csv` carries 3,016 businesses with "Air" in the name. The
# 2026-09-14 QA pass caught a plain substring version failing a note that quoted the
# prospect's own air conditioning. The plain list above keeps substring matching, unchanged.
# The trailing `s?` is what makes the plural forms fire: "we build AI agents" is the shape a
# drafter actually writes, and a bare \b after "agent" refuses to match it.
TECH_RE = {p: re.compile(r"\b" + re.escape(p) + r"s?\b") for p in TECH_AS_CATEGORY}
DARE = "want to try and break it?"
P1_LINE = "trained a demo ai setter on your website"
P2_LINE = "built a quick demo off your website"
# LinkedIn was 300 while the message rode inside the connection request as its note. Since
# 2026-09-22 a connection request carries no note (option A), so every LinkedIn text this
# lint sees is a delivered message (the one message after the accept, an open profile
# message or an InMail) and takes the 420 DM limit the O1 and I1 lanes already had.
LIMITS = {"linkedin": 420, "facebook": 420, "instagram": 420, "facebook_groups": 600}
# `sent-log.csv` writes the short channel codes and the batch files have used both, so a note
# arriving as "fb" used to fall through to the 300 character LinkedIn default in silence. The
# aliases make the two vocabularies one, and an unrecognised channel now fails instead of
# quietly taking a limit that belongs to another channel (2026-09-14 QA pass).
CHANNEL_ALIASES = {"li": "linkedin", "fb": "facebook", "ig": "instagram",
                   "fbg": "facebook_groups", "facebook messenger": "facebook",
                   "facebook_messenger": "facebook"}
# The channels a note may declare. An invented channel name ("linkedin_dm" was one) fails
# rather than buying itself a limit.
CHANNELS = {"linkedin", "facebook", "instagram", "facebook_groups"}
# The two LinkedIn lanes that deliver on send (open profile message O1, InMail I1, added
# 2026-09-12) carry the control shape and exist on LinkedIn only.
LANE_CHANNEL = {"O1": ("linkedin", "an open profile message"), "I1": ("linkedin", "an InMail")}
LINK = re.compile(r"(?i)https?://|\bwww\.")
# Figure dash, en dash, em dash, horizontal bar, written as escapes so this file is
# itself free of the characters it bans.
DASH = re.compile("[\u2012\u2013\u2014\u2015]")

# The bridge may hand the owner the SHAPE of his own arithmetic, but only inside what the
# review or the posted hours already show (messages.md, the arithmetic bridge). What it may
# never do is assert a number about HIS results: the sweep's close is the owner's own math
# done in his head, not ours done for him, and this skill's oldest law is that Astra's
# messages carry no numbers about results at all. The lint cannot read the fact behind a
# bridge, so it catches an invented rate and an ROI claim outright, and a money amount or a
# percentage only when it shares a SENTENCE with a result. It is a gate, not a proof: a
# claim split across two sentences gets through. See OPEN-GAPS.md #4 for why that residue
# is deliberate (closing it reintroduces the false positive on his own quoted promo price).
# A number in a note is not automatically a claim about his results. Quoting his OWN
# advertised price is approved opener type 3 ("Your $79 tune up ad is running right now, and
# Google says you close at 5") and two notes that already went out on 2026-09-10 quote an
# "$83-off drain cleaning offer" and a "$50 referral offer". A flat ban on "$" failed both,
# which is the exact false positive class this lint exists to avoid (found by the 2026-09-14
# QA pass). So money and percentages are only a claim when they sit in the same SENTENCE as
# a result: his calls, his jobs, his revenue, what he is missing or losing.
NUMWORD = (r"(?:\d+|a\s+few|dozens?|hundreds?|thousands?|two|three|four|five|six|seven|eight|"
           r"nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)")
MONEY = re.compile(r"(?i)\$\s*\d|\b\d+(?:\.\d+)?\s*k\b|\b" + NUMWORD + r"\s*(?:dollars|bucks|grand)\b")
PERCENT = re.compile(r"(?i)\b\d+(?:\.\d+)?\s*%|\b(?:\d+(?:\.\d+)?|" + NUMWORD[4:-1] + r")\s*percent\b")
RESULT_NOUN = re.compile(r"(?i)\b(?:calls?|callers?|jobs?|leads?|customers?|clients?|installs?|"
                         r"bookings?|appointments?|estimates?|sales|deals?|revenue|business|work|"
                         r"voicemail|missing|missed|lost|losing|worth|ticket|table|door)\b")
SENTENCE_CLAIMS = [
    (MONEY, "a money amount next to a result: message one carries no numbers about results"),
    (PERCENT, "a percentage next to a result: message one carries no numbers about results"),
]
RESULT_CLAIMS = [
    # Spelled out numbers, "hundreds OF calls" and one adjective between the count and the
    # noun all had to be added: the house register spells numbers out ("fifteen hours a day",
    # "two calls"), so the digits only version banned the shape nobody writes and passed the
    # shape the drafter actually reaches for.
    (re.compile(r"(?i)\b" + NUMWORD + r"\s+(?:of\s+)?(?:\w+\s+)?(?:calls?|jobs?|leads?|customers?)\b"
                r"[^.?!]{0,30}\b(?:an?|per|every)\s+(?:day|week|month|year)\b"),
     "a rate we made up for him: the missed call math is HIS to do, on the call"),
    (re.compile(r"(?i)\bpays? for (?:itself|the year|the month|it)\b"),
     "an ROI claim: that is the close on the call, not message one"),
]


def result_claims(text):
    """Every shape that asserts a number about HIS results, whatever fact it hangs on."""
    reasons = []
    for sent in sentences(text):
        if not RESULT_NOUN.search(sent):
            continue
        for pattern, why in SENTENCE_CLAIMS:
            if pattern.search(sent): reasons.append(why)
    for pattern, why in RESULT_CLAIMS:
        if pattern.search(text): reasons.append(why)
    return reasons

# The positive half of the offer law. A pitch note has to say what he GETS, in outcome
# words, not just that a demo exists: the fixed line alone is a mechanism sentence, and its
# tail is drafted per row, so the outcome can drift out of it while P1_LINE still matches.
# "catches" is deliberately NOT in this list. It is the bridge word ("that's the call this
# catches"), so counting it as the offer let a note that never says what the thing DOES pass
# on the strength of its own bridge clause.
OUTCOME_ANSWER = ["answers", "answer ", "answered", "picks up", "pick up", "picking up",
                  "takes those calls", "takes the calls", "takes your calls", "gets the phone"]
OUTCOME_BOOK_RE = re.compile(
    r"(?i)\bbooks?\s+(?:the\s+job|the\s+appointment|jobs|it|them|you|him|her)\b"
    r"|\bgets?\s+(?:the\s+job|it)\s+(?:on|into|in|booked)\b|\bon\s+(?:your|the)\s+calendar\b"
    r"|\bschedul\w+\s+(?:the\s+)?(?:job|appointment|work)\b|\bbooks?\s+the\s+work\b"
    # The offer owner ICP (2026-10-16): what is booked is the sales call. Third person only
    # ("it books the call"): "want to book a call?" is a meeting ask, never the outcome (QA).
    r"|\bbooks\s+(?:the\s+|a\s+|your\s+)?(?:sales\s+|strategy\s+|discovery\s+|intro\s+)?calls?\b")
# A tier O note (the offer owner ICP, 2026-10-16) has to name the booked SALES call in its offer,
# and carries none of the home service words its fixed line used to sit beside.
OFFER_TIER = "O"
OFFER_BOOK_RE = re.compile(
    r"(?i)\bbooks\s+(?:the\s+|a\s+|your\s+)?(?:sales\s+|strategy\s+|discovery\s+|intro\s+)?calls?\b"
    r"|\bbooks\s+(?:them|it)\s+(?:on|into)\s+(?:your|the)\s+calendar\b"
    r"|\bon\s+(?:your|the)\s+calendar\b")
# Read on the OFFER half only: "tech founders" or "the jobs you quit" in an opener is a coach's
# world, not a home service word (QA, 2026-10-16).
TRADE_WORDS_RE = re.compile(r"(?i)\b(?:the job|service calls?|technicians?|trucks?|dispatch\w*|"
                            r"after you close)\b")
# The meeting ask, which the four beats have always banned and no check caught: the one message
# ends on the dare, never on a call to book (QA, 2026-10-16).
MEETING_ASK_RE = re.compile(
    r"(?i)\b(?:want to|wanna|let's|let us|can we|could we|shall we|up for|open to|free to|"
    r"happy to|would you like to)\s+(?:book|hop on|jump on|grab|have|set up|schedule|get on)\s+"
    r"(?:a\s+|an\s+)?(?:quick\s+|short\s+|brief\s+)?(?:\d{1,3}[\s-]*(?:min|mins|minute|minutes)\s+)?"
    r"(?:call|chat|meeting|zoom|demo call)\b"
    # "Open to a quick call?", "Up for a chat?", "Free for a call Thursday?": no verb (QA pass 3).
    r"|\b(?:up for|open to|free for|free to)\s+(?:a\s+|an\s+)?(?:quick\s+|short\s+|brief\s+)?"
    r"(?:\d{1,3}[\s-]*(?:min|mins|minute|minutes)\s+)?(?:call|chat|meeting|zoom)\b"
    r"|\bbook a (?:quick\s+)?(?:call|meeting|time)\s+(?:with me|here|below)\b")

# The J arm is fixed copy end to end, approved by Zalo in templates/gold-notes.md.
# Adding a joke is a deliberate act: it lands here and in gold-notes.md, together.
APPROVED_JOKES = [
    ("Why don't ducts keep secrets?", "Everything leaks eventually."),
    ("My AC and I are fighting again.", "Now it's giving me the cold shoulder."),
    ("Serious question for you. Why did the thermostat get promoted over the whole crew?",
     "Only one with a degree."),
    ("Why did the plumber fold in poker?", "He kept getting flushed."),
    ("My kid asked me what a plumber's favorite shoe is.",
     "Clogs. He's seven and I'm still mad about it."),
    ("What do you call a plumber who works every Saturday?", "Drained."),
]
# The asks are unchanged from 2026-09-12 so the J1 against J2 numbers stay comparable. What
# changed on 2026-09-22 is that the joke and the ask are ONE message: until then the setup,
# the punchline and the ask were three bubbles, and Zalo's screenshot of one prospect's
# thread (three bubbles on 09-14 and a "Last one from me" bump on 09-22, zero replies) is
# the reason the rule exists.
J_ASKS = {
    "J1": re.compile(r"^Alright .{1,40}, real question and then I'll leave the jokes alone\. "
                     r"Would you be open to talking about the calls that come in after you close\?$"),
    "J2": re.compile(r"^Okay .{1,40}, that's my one joke of the day\. Mind if I ask you "
                     r"something about the calls that come in after you close\?$"),
}
# No joke goes to more than this many rows in one day (templates/messages.md). Six approved
# jokes against a Facebook ceiling of 10 makes this a cap, not a ban, and before it was a
# number in the lint it was prose only: 10 rows running two jokes five times each passed.
J_ROW_CAP = 4
FAMILIES = {"P1": "pitch", "P2": "pitch", "N1": "retired", "J1": "joke", "J2": "joke",
            "O1": "pitch", "I1": "pitch", "G1": "group"}
RETIRED = {
    "N1": "N1 was retired 2026-09-22: it was the LinkedIn connection note with no pitch, and a "
          "connection request carries NO note now (Zalo, option A). The one LinkedIn message "
          "goes after the accept and it is the control, P1 or P2",
}
# G1, the Facebook group post (added 2026-09-14, channel NOT STARTED, see config.md). It is
# a post in a local business or trade group, not a DM: nobody is addressed by name, there is
# no "your website" to have trained a demo on, and what carries it is the outcome opener plus
# the dare plus the demo number. It lints so that the offer law is mechanical on this channel
# from its first draft rather than prose only, and nothing on it ships until Zalo opens the
# channel and the demo agent passes the interrupt gate in SKILL.md.
DEMO_NUMBER = re.compile(r"\b(?:\+?1[ .\-]?)?\(?\d{3}\)?[ .\-]?\d{3}[ .\-]?\d{4}\b")
# The J arm is a Facebook personal profile opener and G1 is a group post. A family on the
# wrong channel is not a variant of the arm, it is a different experiment nobody approved.
ARM_CHANNEL = {"joke": ("facebook", "J", "a"), "group": ("facebook_groups", "G1", "a")}

# ------------------------------------------------ the one message rule (Zalo, 2026-09-22)
ONE_MESSAGE = "one message per prospect until they reply (Zalo, 2026-09-22)"
# What a notes.json entry may be. "message" is the one message; "connect" is a LinkedIn
# connection request, which carries NO note; "friend" is a Facebook friend request, which
# carries nothing at all (added 2026-10-05, OPEN-GAPS #10: until then a friend request had no
# entry, so the history check never saw the action Facebook now runs on). There is no fourth
# kind: a bump, a takeaway and a continuation are all a second message to a prospect who has
# not replied.
KINDS = {"message", "connect", "friend", "withdraw"}
# The two kinds with nothing typed, the first action on their channel since 2026-10-04.
REQUEST_KINDS = {"connect": "CONNECT", "friend": "FRIEND"}
# The fields of the retired machinery. A `part` was one bubble of a multi part first touch;
# `sent_parts` and `joke_setup` let a later batch finish one. All three mean more than one
# message, so all three fail on sight rather than being ignored.
RETIRED_FIELDS = ("part", "sent_parts", "joke_setup")
# If a note says which `sent-log.csv` stage it will be logged as, only these are one
# message or one request. SENT_CONT, BUMP1 and BUMP2 are the retired second, third and fourth
# messages. FRIEND belongs to a friend entry and to nothing else.
NOTE_STAGES = {"SENT", "CONNECT", "FRIEND", "WITHDRAW"}
# sent-log.csv stages that are a message typed at a person. A CONNECT row is one only when it
# carried a note (every one before 2026-09-22 did), and a FRIEND row never is.
MESSAGE_STAGES = {"SENT", "SENT_CONT", "BUMP1", "BUMP2"}
# Pipeline stages. SENT and COLD mean the one message went out and nothing came back.
# Everything from REPLIED on is Zalo's thread, and Astra types nothing into it.
HAD_ITS_MESSAGE = {"SENT", "COLD"}
# The sha1 of the empty string. A note-less CONNECT row logged with the hash of nothing is
# still a request with no note, so this value reads as empty (2026-09-22 QA observation).
EMPTY_SHA1 = "da39a3ee5e6b4b0d3255bfef95601890afd80709"
# This skill's own directory. Its templates/ and scripts/fixtures/ hold a pipeline.csv too, so
# a history check pointed at either would "pass" against an empty or a made up log.
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ZALO_STAGES = {"REPLIED", "DEMO_SENT", "TESTED", "VSL_SENT", "CALL", "NO_SHOW",
               "CALL_HELD", "CLOSED"}

# ---------------------------------------- the connect first rule (Zalo, 2026-10-04)
# Facebook stopped the 2026-10-04 batch after 3 cold message requests ("You've reached the
# message request limit"), and Zalo answered: "Lets add the send friend request first rule
# then" and "Lets do the same with linkedin, lets send connection request without a note
# first". So from this day the first action on Facebook is a friend request with no note and
# on LinkedIn a connection request with no note; the one message goes only into the thread
# after the accept. Rows before this day are history and are judged by the rules of theirs.
CONNECT_FIRST_FROM = "2026-10-04"
CONNECT_FIRST = "request first, message after the accept (Zalo, 2026-10-04)"
# The two LinkedIn lanes that delivered a cold message with no connection. Refused per note,
# the way N1 is, but only from CONNECT_FIRST_FROM: an O1 or I1 row sent before it stays a
# valid record and is still read as that prospect's one message.
RETIRED_LANES = {
    "O1": "the open profile message lane (O1) was retired as a cold first touch 2026-10-04 "
          "(Zalo: \"send connection request without a note first\"). Send a connection request "
          "with no note (a connect entry) and the one message after the accept, as P1 or P2",
    "I1": "the InMail lane (I1) was retired as a cold first touch 2026-10-04 (Zalo: \"send "
          "connection request without a note first\"). Send a connection request with no note "
          "(a connect entry) and the one message after the accept, as P1 or P2",
}
# The pipeline notes markers the accept checks read. The skill writes
# `friend_request: accepted YYYY-MM-DD` and `connection_request: accepted YYYY-MM-DD` when a
# session sees the accept (Step 2b), `friend_request: already_friends` for an owner who was
# Zalo's Facebook friend before any request, and `pending` or other verdicts in between.
# Only the LAST verdict under each label counts, the colon is required, the word right after
# it is the verdict, and `accepted` needs a real date. The 2026-10-04 QA pass is why: the
# first cut matched the label anywhere in the notes, so an instruction that QUOTED the marker
# ("write friend_request: accepted YYYY-MM-DD the day a session sees it"), an earlier accept
# followed by a later "friend_request: pending", and "friend_request accepted: no" all passed.
VERDICT_RE = {label: re.compile(r"(?i)\b" + label + r"\s*:\s*([a-z_]+)(?:\s+(\d{4}-\d{2}-\d{2}))?")
              for label in ("friend_request", "connection_request")}
# sent-log.csv stages that are a request with nothing typed: the first action under the rule.
REQUEST_STAGES = {"FRIEND", "CONNECT"}
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def last_verdict(notes_txt, label):
    """(verdict, date) of the LAST `<label>: <verdict> [YYYY-MM-DD]` in the pipeline notes,
    verdict lower case, date None when absent or not a real day; (None, None) when the
    label never appears."""
    found = list(VERDICT_RE[label].finditer(notes_txt or ""))
    if not found:
        return None, None
    m = found[-1]
    date = m.group(2)
    try:
        datetime.date.fromisoformat(date or "")
    except ValueError:
        date = None
    return m.group(1).lower(), date


def today_et():
    """Today in US Eastern, the timezone every row of sent-log.csv is written in."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    except Exception:
        return datetime.date.today().isoformat()


def note_kind(note):
    return str(note.get("kind") or "message").strip().lower()


def pid_of(value):
    """Prospect ids are compared trimmed and lower case on both sides, so a drafter's "95D69E6E66"
    is the log's "95d69e6e66" and cannot slip a second message past the history check."""
    return str(value or "").strip().lower()


def note_channel(note):
    """One normalisation, used by check() AND by the diversity buckets. They disagreed."""
    raw = (note.get("channel") or "linkedin").lower()
    return CHANNEL_ALIASES.get(raw, raw)


def family(variant):
    return FAMILIES.get((variant or "")[-2:].upper(), None)


def sentences(text):
    parts = re.split(r"(?<=[.?!])[\"')]*\s+", text.strip())
    return [p for p in parts if p]


def shape(text):
    first = sentences(text)[0] if sentences(text) else ""
    first = re.sub(r"^(hi|hey|hello)\s+[^,]+,\s*", "", first, flags=re.I)
    first = re.sub(r'"[^"]*"', "QUOTE", first)
    first = re.sub(r"\b[A-Z][a-z]+'s\b", "NAME's", first)
    toks = re.findall(r"[A-Za-z']+", first.lower())
    return " ".join(toks[:3])


def common(text, ch, low):
    """The checks every family gets, whatever it is."""
    reasons = []
    key = ch
    if DASH.search(text): reasons.append("em or en dash")
    if len(text) > LIMITS.get(key, 300): reasons.append(f"{len(text)} chars over the {key} limit {LIMITS.get(key, 300)}")
    for b in BANNED:
        if b in TECH_SET:
            if TECH_RE[b].search(low):
                reasons.append(f"the tech as a product category: {b!r}. Sell the outcome, "
                               "the call answered and the job booked")
        elif b in low:
            reasons.append(f"banned phrase: {b!r}")
    reasons += result_claims(text)
    if MEETING_ASK_RE.search(text):
        reasons.append("a meeting ask: the one message ends on the dare, never on a call to book")
    if "!" in text: reasons.append("exclamation mark")
    if LINK.search(text): reasons.append("a link: message one never carries one")
    if "[" in text or "]" in text: reasons.append("an unfilled token")
    return reasons


def check_pitch(text, low, var):
    """The control. Unchanged from 2026-09-09."""
    reasons = []
    if not CONTRACTION.search(text): reasons.append("no contraction: reads as machine written")
    if DARE not in low: reasons.append("the dare is missing")
    if var.endswith("P1") and P1_LINE not in low: reasons.append("P1 row without the P1 line")
    if var.endswith("P2") and P2_LINE not in low: reasons.append("P2 row without the P2 line")
    if low.count("24/7") > 1: reasons.append("24/7 more than once")
    if low.count("review") > 1: reasons.append("'review' more than once")
    sents = sentences(text)
    if not 3 <= len(sents) <= 7: reasons.append(f"{len(sents)} sentences, want 3 to 7")
    pitch_idx = next((i for i, s in enumerate(sents) if P1_LINE in s.lower() or P2_LINE in s.lower()), None)
    if pitch_idx is None: reasons.append("no pitch sentence")
    elif pitch_idx < 2: reasons.append("no bridge: the pitch follows the fact with nothing in between")
    reasons += outcome_missing(" ".join(sents[pitch_idx:]) if pitch_idx is not None else text)
    if re.search(r"\b\d+-month-old\b", low): reasons.append("N-month-old time reference")
    if tier_of(var) == OFFER_TIER:
        offer = " ".join(sents[pitch_idx:]) if pitch_idx is not None else text
        if not OFFER_BOOK_RE.search(offer):
            reasons.append("a tier O (offer owner) note sells the booked sales call: say it books "
                           "the call or puts it on the calendar")
        trade = TRADE_WORDS_RE.search(offer)
        if trade:
            reasons.append(f"home service words in a tier O (offer owner) note: {trade.group(0)!r}")
    return reasons


def tier_of(variant):
    """The tier letter at the head of a variant id ("O-li-P1" is O), or "" with no dash."""
    v = (variant or "").strip()
    return v.split("-", 1)[0].upper() if "-" in v else ""


def outcome_missing(text):
    """The offer law's positive half: the note names what he gets, answered and booked.

    P1_LINE and P2_LINE are the fixed heads of their sentences and the TAIL is drafted per
    row ("that takes those calls 24/7 and books the job", "it picks up when nobody can, day
    or night, and books the job"), so a row can carry the approved head and still drift into
    describing a product. Both halves are in every note Zalo has approved.

    Read the OFFER, not the whole note. A bag of words over the whole text was satisfied by
    the fact clause: a note whose opener quoted a review saying "nobody answers the phone and
    she books the job elsewhere" passed with a pitch that was pure product speak
    (2026-09-14 QA pass). The caller passes the offer half; a family with no pitch sentence
    to anchor on passes the whole text, which is the old behaviour.
    """
    low = text.lower()
    reasons = []
    if not any(a in low for a in OUTCOME_ANSWER):
        reasons.append("no answered call in the offer: say it answers, picks up or takes the calls")
    if not OUTCOME_BOOK_RE.search(text):
        reasons.append("no booked job in the offer: the outcome sold is the job on the calendar")
    return reasons


# Words that address the ROOM. The first cut of the rule keyed on capitalisation under
# (?i), which made it "greeting plus one word plus comma": it rejected "Hey everyone," and
# "Hi all," and passed "Hi Mike." and "Mike, your phone" (2026-09-14 QA pass).
ROOM_WORDS = {
    # the room
    "everyone", "everybody", "folks", "all", "guys", "team", "owners", "y'all", "yall",
    "anyone", "anybody", "contractors", "plumbers", "techs", "neighbors", "neighbours",
    "there", "friends", "crew",
    # sentence adverbs and openers that address nobody
    "alright", "allright", "okay", "ok", "look", "listen", "so", "honestly", "right",
    "well", "anyway", "quick", "real", "serious", "genuine", "update", "psa", "morning",
    "afternoon", "evening", "first", "second", "also", "meanwhile", "anyways",
    # the metros in play, per config.md "Metros in play"
    "phoenix", "dallas", "worth", "houston", "tampa", "orlando", "miami", "atlanta",
    "vegas", "antonio", "austin", "charlotte", "jacksonville",
}
GREETED = re.compile(r"^\s*(?:Hi|Hey|Hello|Yo|Morning|Afternoon|Evening)\s+([A-Za-z']+)"
                     r"(?:\s+and\s+([A-Za-z']+))?\s*[,.!]")
BARE_NAME = re.compile(r"^\s*([A-Z][a-z]+)(?:\s+and\s+([A-Z][a-z]+))?\s*,")


def addressed_by_name(text):
    """True when a post opens by addressing a PERSON rather than the room."""
    m = GREETED.match(text) or BARE_NAME.match(text)
    if not m:
        return False
    return any(w and w[:1].isupper() and w.lower() not in ROOM_WORDS for w in m.groups())


def check_group(text, low):
    """G1: the Facebook group post. Outcome opener, one line on what it does, the dare, the
    demo number, and nothing else. No link on the first post (common already blocks one).

    Two laws are specific to this channel. It carries no per prospect demo claim, because a
    post has no "your website" to have been trained on and saying so in a room of strangers
    is the one lie this rail cannot afford. And it carries the demo NUMBER, because without
    a number the owner can call and try to break, the post is an ad; the number is the whole
    mechanic the sweep found four creators, five vendor home pages and the buyers' own
    "let me call it" checklist agreeing on.
    """
    reasons = []
    if not CONTRACTION.search(text): reasons.append("no contraction: reads as machine written")
    if DARE not in low: reasons.append("the dare is missing")
    if P1_LINE in low or P2_LINE in low:
        reasons.append("a per prospect demo claim in a group post: there is no 'your website' in a group")
    if addressed_by_name(text):
        reasons.append("a group post is not addressed to one person by name")
    if not DEMO_NUMBER.search(text):
        reasons.append("no demo number: the post is the dare plus a number he can call")
    sents = sentences(text)
    reasons += outcome_missing(" ".join(sents[1:]) if len(sents) > 1 else text)
    if not 2 <= len(sents) <= 6: reasons.append(f"{len(sents)} sentences, want 2 to 6")
    return reasons


def joke_of(text):
    """The approved joke a J message opens on, or None. Setup, one space, punchline, one
    space, then the ask: one line, because Messenger sends on Enter and a line break would
    leave as a second bubble."""
    for setup, punch in APPROVED_JOKES:
        m = re.match(re.escape(setup) + r" +" + re.escape(punch) + r"(?: +(.*))?$", text.strip())
        if m:
            return setup, m.group(1) or ""
    return None


def check_joke(text, low, var):
    """J1 and J2: ONE message since 2026-09-22. An approved joke, then the fixed ask, on one
    line. No fact and no offer by design; the paste test is waived for this arm only."""
    reasons = []
    if "\n" in text:
        reasons.append("a line break in a joke message: Messenger sends on Enter, so it would "
                       "leave as two bubbles. One line, one message")
    if re.search(r"\d", text): reasons.append("a digit: the joke arm carries no numbers at all")
    if DARE in low: reasons.append("the dare is in a joke note")
    if P1_LINE in low or P2_LINE in low: reasons.append("a pitch line in a joke note")
    if "24/7" in low: reasons.append("24/7 in a joke note")
    if re.match(r"(?i)^\s*(hi|hey|hello|yo)\b", text):
        reasons.append("a greeting before the joke: the message opens on the joke and the name "
                       "arrives in the ask")
    if not CONTRACTION.search(text): reasons.append("no contraction: reads as machine written")
    arm = (var or "")[-2:].upper()
    found = joke_of(text)
    if found is None:
        reasons.append("not an approved joke from gold-notes.md, setup then punchline, at the "
                       "start of the message")
    else:
        pattern = J_ASKS.get(arm)
        if pattern is None or not pattern.match(found[1].strip()):
            reasons.append(f"the joke is not followed by the fixed {arm} ask, in the same message")
    return reasons


def check_connect(note, ch):
    """A LinkedIn connection request: NO note (Zalo, option A, 2026-09-22). The one message
    goes after the accept, so the request itself carries nothing to lint but its emptiness."""
    reasons = []
    text = note.get("text") or ""
    if text.strip():
        reasons.append(f"a connection note ({len(text.strip())} chars): a LinkedIn connection "
                       "request goes out with NO note (Zalo, option A, 2026-09-22). The one "
                       "message goes after the accept, as its own entry")
    if ch != "linkedin":
        reasons.append(f"a connect entry on {ch}: connection requests are LinkedIn only (a "
                       "Facebook friend request is a friend entry)")
    if family(note.get("variant", "")) != "pitch" or (note.get("variant") or "")[-2:].upper() not in ("P1", "P2"):
        reasons.append("a connect entry names the variant its accepted thread will carry, "
                       f"<tier>-li-P1 or <tier>-li-P2, got {note.get('variant')!r}")
    return reasons


def check_friend(note, ch):
    """A Facebook friend request: nothing is typed (Zalo, 2026-10-04, "Lets add the send
    friend request first rule then"). The one message goes into the thread after the accept,
    so the request carries nothing to lint but its emptiness, its channel and the variant the
    accepted thread will carry."""
    reasons = []
    text = note.get("text") or ""
    if text.strip():
        reasons.append(f"a note on a friend request ({len(text.strip())} chars): a Facebook "
                       "friend request carries NOTHING (Zalo, 2026-10-04). The one message "
                       "goes into the thread after the accept, as its own entry")
    if ch != "facebook":
        reasons.append(f"a friend entry on {ch}: friend requests are Facebook only (a "
                       "LinkedIn connection request is a connect entry)")
    if (note.get("variant") or "")[-2:].upper() not in ("P1", "P2", "J1", "J2"):
        reasons.append("a friend entry names the variant its accepted thread will carry, "
                       "D-fb-J1 or D-fb-J2 on a tier D row in the J arm, else <tier>-fb-P1 or "
                       f"<tier>-fb-P2, got {note.get('variant')!r}")
    return reasons


def check_withdraw(note, ch):
    """A withdrawal of one of the September note invites (Zalo, 2026-10-06): LinkedIn only and
    nothing typed. Who may be withdrawn, from when and how many a day is the history half."""
    reasons = []
    if (note.get("text") or "").strip():
        reasons.append("a text on a withdraw entry: a withdrawal types nothing")
    if ch != "linkedin":
        reasons.append(f"a withdraw entry on {ch}: withdrawals are LinkedIn invitations only")
    return reasons


def one_message_fields(note):
    """The per note half of the one message rule: nothing that is not the one message."""
    reasons = []
    kind = note_kind(note)
    if kind not in KINDS:
        reasons.append(f"kind {kind!r}: {ONE_MESSAGE}. Bumps, takeaways and continuations are "
                       "retired; the only kinds are 'message', 'connect' and 'friend'")
    stage = note.get("stage")
    if stage is not None and str(stage).strip().upper() not in NOTE_STAGES:
        reasons.append(f"stage {stage!r}: {ONE_MESSAGE}. SENT_CONT, BUMP1 and BUMP2 are retired")
    elif stage is not None and (str(stage).strip().upper() == "FRIEND") != (kind == "friend"):
        reasons.append(f"stage {stage!r} on a {kind} entry: FRIEND is the sent-log.csv stage of "
                       "a friend request and of nothing else")
    elif stage is not None and (str(stage).strip().upper() == "WITHDRAW") != (kind == "withdraw"):
        reasons.append(f"stage {stage!r} on a {kind} entry: WITHDRAW is the sent-log.csv stage of "
                       "a withdrawn LinkedIn invitation and of nothing else")
    for f in RETIRED_FIELDS:
        if note.get(f) is not None:
            reasons.append(f"a {f!r} field: the first touch is one message, one bubble. The joke "
                           "arm's parts and its continuation marker were retired 2026-09-22")
    return reasons


def check(note, day=None):
    """Every reason one note fails. `day` is the YYYY-MM-DD the batch is linted as of,
    today in US Eastern when omitted; it decides whether the 2026-10-04 lane retirement
    applies."""
    day = day or today_et()
    text = note.get("text") or ""; raw_ch = (note.get("channel") or "linkedin").lower()
    ch = note_channel(note); var = note.get("variant", "")
    low = text.lower()
    fam = family(var)
    lane = (var or "")[-2:].upper()
    reasons = one_message_fields(note)
    if ch not in CHANNELS:
        reasons.append(f"unrecognised channel {raw_ch!r}: expected one of {sorted(CHANNELS)}")
    if note_kind(note) == "connect":
        return reasons + check_connect(note, ch)
    if note_kind(note) == "friend":
        return reasons + check_friend(note, ch)
    if note_kind(note) == "withdraw":
        return reasons + check_withdraw(note, ch)
    reasons += common(text, ch, low)
    if fam is None:
        reasons.append(f"unrecognised variant family in {var!r}: expected P1, P2, J1, J2, O1, I1 or G1")
        fam = "pitch"
    if fam == "retired":
        return reasons + [RETIRED.get(lane, f"{lane} is retired")]
    lane_ch, lane_label = LANE_CHANNEL.get(lane, (None, None))
    if lane_ch and ch != lane_ch:
        reasons.append(f"{lane_label} on {ch}: the {lane} lane is {lane_ch} only")
    if lane in RETIRED_LANES and day >= CONNECT_FIRST_FROM:
        reasons.append(RETIRED_LANES[lane])
    want_ch, label, art = ARM_CHANNEL.get(fam, (None, None, None))
    if want_ch and ch != want_ch:
        reasons.append(f"{art} {label} note on {ch}: the {label} arm is {want_ch} only")
    # The lock runs both ways on facebook_groups. It is a posting channel, not an inbox:
    # a DM shape there would be a per prospect message typed into a room of strangers.
    if ch == "facebook_groups" and fam != "group":
        reasons.append(f"a {fam} note on facebook_groups: that channel takes G1 posts only")
    if fam == "pitch":
        reasons += check_pitch(text, low, var)
    elif fam == "joke":
        reasons += check_joke(text, low, var)
    elif fam == "group":
        reasons += check_group(text, low)
    return reasons


def joke_row_cap(notes):
    """No approved joke goes to more than J_ROW_CAP rows in one batch."""
    count = {}
    for n in notes:
        if family(n.get("variant", "")) == "joke" and note_kind(n) == "message":
            found = joke_of(n.get("text") or "")
            if found:
                count[found[0]] = count.get(found[0], 0) + 1
    return [f"FAIL batch: the joke {j!r} goes to {c} rows today, cap is {J_ROW_CAP} (templates/messages.md)"
            for j, c in sorted(count.items()) if c > J_ROW_CAP]


def one_message_batch(notes):
    """Refusal 1, batch side: one entry is one message, and one prospect is one entry."""
    out = []
    by_entry, by_pid = {}, {}
    for n in notes:
        if n.get("entry") is not None:
            by_entry.setdefault(str(n.get("entry")), []).append(n)
        pid = pid_of(n.get("prospect_id"))
        # Two notes on one entry are already refused above; two notes with no entry number
        # at all are two messages, so they are counted here rather than folded together.
        if pid and (n.get("entry") is None or n.get("entry") not in by_pid.get(pid, [])):
            by_pid.setdefault(pid, []).append(n.get("entry"))
    for e, ns in sorted(by_entry.items()):
        if len(ns) > 1:
            out.append(f"FAIL batch: entry {e} carries {len(ns)} notes. A first touch is ONE "
                       f"message, one bubble, never parts or a continuation: {ONE_MESSAGE}")
    for pid, es in sorted(by_pid.items()):
        if len(es) > 1:
            out.append(f"FAIL batch: prospect {pid} is in {len(es)} entries {es}. {ONE_MESSAGE}: "
                       "one entry, one channel, one message")
    return out


# --------------------------------------------------------------- the history check
def read_csv(path):
    """Rows as dicts keyed by the header, each header cell stripped (the files have been
    written with and without a space after each comma)."""
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return [], []
    head = [h.strip().lstrip("\ufeff").strip() for h in rows[0]]
    return head, [dict(zip(head, r)) for r in rows[1:]]


def find_folder(notes_path):
    """The working folder: the nearest directory at or above notes.json holding pipeline.csv."""
    d = os.path.dirname(os.path.abspath(notes_path))
    while True:
        if os.path.isfile(os.path.join(d, "pipeline.csv")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def load_history(folder):
    """(pipeline row by prospect id, outbound message rows by prospect id, every prospect id
    the folder knows, and by prospect id the request stages with nothing typed, FRIEND or
    CONNECT, each mapped to the day of its first row). Raises ValueError with a sentence that
    names the file when it cannot be read or lacks a column."""
    out = []
    for name, need in (("pipeline.csv", ("prospect_id", "stage")),
                       ("sent-log.csv", ("prospect_id", "stage")),
                       ("prospects.csv", ("prospect_id",))):
        path = os.path.join(folder, name)
        try:
            head, rows = read_csv(path)
        except OSError as e:
            raise ValueError(f"cannot read {path} ({e.strerror or e}). On iCloud run "
                             "`brctl download` on it, wait a few seconds, and lint again")
        missing = [c for c in need if c not in head]
        if missing:
            raise ValueError(f"{path} has no {', '.join(missing)} column")
        out.append(rows)
    pipe = {}
    for r in out[0]:
        pid = pid_of(r.get("prospect_id"))
        if pid:
            pipe[pid] = r
    sent, requests = {}, {}
    for r in out[1]:
        pid = pid_of(r.get("prospect_id"))
        if not pid:
            continue
        stage = (r.get("stage") or "").strip().upper()
        typed = any((r.get(k) or "").strip() not in ("", EMPTY_SHA1)
                    for k in ("message_text", "message_sha1", "message_head"))
        if stage in MESSAGE_STAGES or typed:
            sent.setdefault(pid, []).append(r)
        elif stage in REQUEST_STAGES:
            # The day of the FIRST request on that stage, so an accept can be checked
            # against it. An unreadable timestamp keeps the request with no day.
            when = (r.get("timestamp_et") or "").strip()[:10]
            when = when if DAY_RE.match(when) else ""
            seen = requests.setdefault(pid, {})
            if stage not in seen or (when and (not seen[stage] or when < seen[stage])):
                seen[stage] = when
    known = set(pipe) | {pid_of(r.get("prospect_id")) for r in out[2]} - {""}
    # The offer owner rows (2026-10-16) live in their own files beside prospects.csv.
    for name in offer_files(folder):
        try:
            known |= {pid_of(r.get("prospect_id")) for r in read_csv(os.path.join(folder, name))[1]} - {""}
        except OSError as e:
            raise ValueError(f"cannot read {os.path.join(folder, name)} ({e.strerror or e}). On "
                             "iCloud run `brctl download` on it, wait a few seconds, and lint again")
    return pipe, sent, known, requests


def accept_failure(e, pid, label, what, notes_txt, sent_day, day):
    """Why the accept recorded under `label` does not clear a message, or None. The LAST
    verdict has to be `accepted` with a real date that is not before the request went out
    and not after the day the batch is linted."""
    verdict, when = last_verdict(notes_txt, label)
    head = f"FAIL entry {e}: prospect {pid}'s {what} is not accepted: "
    tail = (f". {CONNECT_FIRST}: the one message goes only into the accepted thread. Write "
            f"{label}: accepted and the real date in the pipeline notes the day a session sees "
            "the accept")
    if verdict != "accepted":
        seen = f"the last {label} verdict in the pipeline notes is {verdict!r}" if verdict else \
               f"the pipeline notes carry no {label}: verdict"
        return head + seen + tail
    if not when:
        return head + f"the last {label}: accepted in the pipeline notes has no real date" + tail
    if sent_day and when < sent_day:
        return head + (f"the accept is dated {when}, before the request went out on "
                       f"{sent_day}") + tail
    if when > day:
        return head + f"the accept is dated {when}, after the day this batch is linted ({day})" + tail
    return None


def request_first_failure(e, pid, ch, row, asked, day):
    """The connect first rule (Zalo, 2026-10-04), for a MESSAGE to a prospect who has had
    nothing yet: on Facebook it goes only into an accepted friend thread, on LinkedIn only
    after an accepted note-less connection request. `asked` maps the request stages in
    sent-log.csv to the day of the first one. None when the message may go."""
    notes_txt = row.get("notes") or ""
    if ch == "facebook":
        if last_verdict(notes_txt, "friend_request")[0] == "already_friends":
            return None
        if "FRIEND" not in asked:
            return (f"FAIL entry {e}: prospect {pid} has no FRIEND row in sent-log.csv. "
                    f"{CONNECT_FIRST}: on Facebook the first action is a friend request with "
                    "no note, and a cold message request to a non friend is retired. Send the "
                    "friend request first, or write friend_request: already_friends in the "
                    "pipeline notes if he is already Zalo's friend")
        return accept_failure(e, pid, "friend_request", "friend request", notes_txt,
                              asked["FRIEND"], day)
    if ch == "linkedin":
        if "CONNECT" not in asked:
            return (f"FAIL entry {e}: prospect {pid} has no note-less CONNECT row in "
                    f"sent-log.csv. {CONNECT_FIRST}: on LinkedIn the first action is a "
                    "connection request with no note (a connect entry), and the open profile "
                    "message and InMail lanes are retired")
        return accept_failure(e, pid, "connection_request", "connection request", notes_txt,
                              asked["CONNECT"], day)
    return None


def second_request_failure(e, pid, kind, row, asked):
    """A friend or connect entry to a prospect who has had no message: refused when the same
    kind of request already went out, or, for a friend entry, when the notes say he already
    is Zalo's friend. A pending request leaves its row at FOUND, so a later session can meet
    it again as an ordinary FOUND row; the request is never sent twice. None when it may go.
    A request on the OTHER channel is not refused: a request pending 14 days hands the row
    to the other channel's own first action (SKILL.md Step 2b)."""
    if kind == "friend" and last_verdict(row.get("notes") or "", "friend_request")[0] == "already_friends":
        return (f"FAIL entry {e}: prospect {pid} is already Zalo's friend (friend_request: "
                "already_friends in the pipeline notes), so there is no request to send. Draft "
                "the one message instead")
    stage = REQUEST_KINDS[kind]
    if stage in asked:
        label = "FRIEND" if kind == "friend" else "note-less CONNECT"
        what = "a friend request" if kind == "friend" else "a connection request"
        return (f"FAIL entry {e}: prospect {pid} already has a {label} row in sent-log.csv "
                f"({asked[stage] or 'undated'}): {what} already went out. Never a second "
                "request; Step 2b reads the accept on the first one")
    return None


def history_failures(notes, pipe, sent, known, requests=None, day=None):
    """Refusal 3: a second message to a prospect who has not replied, on any channel. Also a
    replied prospect (Zalo's thread) and a DEAD one (never again). A G1 group post has no
    prospect and is skipped. From 2026-10-04 also the connect first rule: a message to a
    prospect who has had nothing yet needs the accepted request on its channel. A friend or
    connect entry is held to every refusal a message is, plus one of its own: never a second
    request of the same kind."""
    requests = requests or {}
    day = day or today_et()
    out = []
    for n in notes:
        if family(n.get("variant", "")) == "group":
            continue
        e = n.get("entry"); kind = note_kind(n)
        pid = pid_of(n.get("prospect_id"))
        if not pid:
            out.append(f"FAIL entry {e}: no prospect_id, so the one message rule cannot be "
                       "checked against pipeline.csv and sent-log.csv")
            continue
        if pid not in known:
            # An id the folder does not know would read as a fresh prospect, so a one character
            # slip in a real id ("73b043f12" for "73b043f12d") used to pass as a first touch
            # (2026-09-22 QA pass). Every real prospect is in prospects.csv or pipeline.csv.
            out.append(f"FAIL entry {e}: prospect_id {n.get('prospect_id')!r} is in neither "
                       "pipeline.csv nor prospects.csv, so the one message rule cannot be "
                       "checked. Copy the id exactly from pipeline.csv")
            continue
        if kind == "withdraw":
            continue  # linkedin_failures(): a withdrawal follows a note, it is not one
        row = pipe.get(pid) or {}
        stage = (row.get("stage") or "").strip().upper()
        try:
            touches = int((row.get("touches") or "0").strip() or 0)
        except ValueError:
            touches = 0
        prior = sent.get(pid, [])
        what = {"connect": "a connection request", "friend": "a friend request"}.get(kind, "a message")
        if stage == "DEAD":
            out.append(f"FAIL entry {e}: prospect {pid} is DEAD. Never contacted again, on any channel")
        elif stage in ZALO_STAGES:
            out.append(f"FAIL entry {e}: prospect {pid} is at {stage}: the prospect replied, so the "
                       f"thread is Zalo's and Astra types nothing into it, {what} included")
        elif prior:
            first = prior[0]
            more = f", plus {len(prior) - 1} more" if len(prior) > 1 else ""
            label = (first.get("stage") or "").strip()
            if label.upper() == "CONNECT":
                label = "a connection request that carried a note,"
            out.append(f"FAIL entry {e}: prospect {pid} already got its one message "
                       f"({label} {(first.get('timestamp_et') or '').strip()} "
                       f"on {(first.get('channel') or '').strip()}{more}) and has not replied. "
                       f"{ONE_MESSAGE}: nothing more, on any channel, {what} included")
        elif stage in HAD_ITS_MESSAGE or touches > 0:
            out.append(f"FAIL entry {e}: prospect {pid} is at {stage or 'FOUND'}, touches {touches}, "
                       f"in pipeline.csv, so it already had its one message. {ONE_MESSAGE}")
        elif kind == "message" and day >= CONNECT_FIRST_FROM:
            why = request_first_failure(e, pid, note_channel(n), row, requests.get(pid, {}), day)
            if why:
                out.append(why)
        elif kind in REQUEST_KINDS:
            why = second_request_failure(e, pid, kind, row, requests.get(pid, {}))
            if why:
                out.append(why)
    return out


def diversity_failures(openers, label=None):
    """How many notes may open the same way: half the population, floor 2."""
    shapes = {}
    for n in openers: shapes.setdefault(shape(n["text"]), []).append(n.get("entry"))
    cap = max(2, -(-len(openers) // 2))
    where = f" on {label}" if label else ""
    out = [f"FAIL batch: {len(ents)} notes open the same way ({s!r}){where}: entries {ents}; cap is {cap}"
           for s, ents in shapes.items() if len(ents) > cap]
    return out, shapes


# ---------------------- the LinkedIn ramp, the active only rule, withdrawals (Zalo, 2026-10-06)
# Zalo on Telegram, 2026-10-06 about 07:45 ET: "Find out how many requests we can send on
# linkedin? We need to ramp up. Also we need a better icp on linkedin that is actually going
# actively on linkedin, hvac and plumbers dont usually login as often", and about 08:05 on the
# plan that came back: "Ok go w recommendations". From that day the lint holds four rules:
#   a. The number. LinkedIn connection requests per day and per 7 days are the step of the
#      dated ramp table in config.md (`linkedin_ramp_step_N:` lines) that is in force on the day
#      linted: 5 a day through 2026-10-12, 10 from 2026-10-13, and 15, then 20, only once a
#      `linkedin_ramp_step_N_decision: applied YYYY-MM-DD` line records their acceptance gate.
#      Any stop (a LinkedIn warning event, a `linkedin_ramp_stop:` line, more than 300 pending
#      invitations) drops it to step 0; a LinkedIn hold line lowers it or stops it; it is never
#      above 20 a day or 100 in 7 days. Requests already in sent-log.csv today and in the last
#      7 days count first.
#   b. Active only. A connection request goes only to a person with their own post or comment
#      on LinkedIn in the last 30 days: the last `li_active: YYYY-MM-DD <post link>` in the
#      pipeline notes, else in the prospects.csv notes, dated 0 to 30 days before the day.
#   c. The backup tier. A `li_icp: backup` prospect (marketing and AI agencies that serve home
#      service companies) only while fewer than 10 active primary prospects are left unsent.
#   d. Withdrawals. A `withdraw` entry only from 2026-10-14, at most 10 a day, only to a
#      prospect whose CONNECT row carried a note before 2026-09-22 (the September cohort, 0 of
#      41 accepted), never twice and never after an accept.
LI_RULES_FROM = "2026-10-06"
LI_RULES = "Zalo's LinkedIn plan of 2026-10-06 (\"Ok go w recommendations\")"
LI_CEILING = (20, 100)            # this free account's ceiling, a day and in any 7 days
ACTIVE_DAYS = 30
BACKUP_MIN_PRIMARY = 10
WITHDRAW_FROM = "2026-10-14"
WITHDRAW_PER_DAY = 10
NOTE_COHORT_BEFORE = "2026-09-22"
PENDING_STOP = 300
PENDING_OTHER = 2                 # the two requests outside this rail (Sent manager, 2026-09-15)
PENDING_LIFE_DAYS = 180           # an invitation expires after about six months
ACTIVE_ONLY = ("a LinkedIn connection request goes only to a person with their own post or "
               f"comment on LinkedIn in the last {ACTIVE_DAYS} days ({LI_RULES})")
STEP_RE = re.compile(r"(?im)^linkedin_ramp_step_(\d)\s*:\s*from\s+(\d{4}-\d{2}-\d{2})\s*\|\s*"
                     r"(\d+)\s+a day\s*\|\s*(\d+)\s+in 7 days\s*\|\s*gate\s*:?\s*(.*?)\s*$")
DECISION_RE = re.compile(r"(?im)^linkedin_ramp_step_(\d)_decision\s*:\s*(pending|applied|refused)"
                         r"\b\s*(\d{4}-\d{2}-\d{2})?")
STOP_RE = re.compile(r"(?im)^linkedin_ramp_stop\s*:\s*(none|\d{4}-\d{2}-\d{2})\b(.*)$")
RESTART_RE = re.compile(r"(?im)^linkedin_ramp_restart\s*:\s*(\d{4}-\d{2}-\d{2})")
HOLD_RE = re.compile(r"(?im)^linkedin\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*(?:\||$)")
WARN_RE = re.compile(r"(?im)^(\d{4}-\d{2}-\d{2})\s+\d{1,2}:\d{2}\s*ET\s*\|\s*linkedin\s*\|\s*(.*)$")
ACTIVE_RE = re.compile(r"(?i)\bli_active\s*:\s*([^\s;|]+)(?:\s+([^\s;|]+))?")
ICP_RE = re.compile(r"(?i)\bli_icp\s*:\s*(primary|backup|offer)\b")
# The ICP switch (2026-10-16): `linkedin_icp: offer | from YYYY-MM-DD` in config.md. The latest
# line dated on or before the day linted is in force; no line means the primary ICP.
ICP_SWITCH_RE = re.compile(r"(?im)^linkedin_icp\s*:\s*(offer|primary)\s*\|\s*from\s+"
                           r"(\d{4}-\d{2}-\d{2})\b")
OFFER_FILE_RE = re.compile(r"^prospects-offer-owners[A-Za-z0-9._-]*\.csv$")
OFFER_ICP = ("the offer owner ICP (Zalo, 2026-10-16: \"I mean who sell offers\")")
# Connections only (Zalo, 2026-10-16 about 6:00 PM ET, after seeing the three drafted first
# messages): from the switch, Astra sends LinkedIn connection requests with no note and nothing
# else. No LinkedIn message of any kind goes out from this rail, to any row: Zalo DMs the
# people who accept, by hand, and the daily accept report (scripts/accept-report.py) lists them.
CONNECTIONS_ONLY = ("connections only on LinkedIn (Zalo, 2026-10-16: \"For the outreach you only "
                    "need to do the connections, I will chat with them.\")")
# The offer owner pace (Zalo, 2026-10-16 about 6:10 PM ET: "We need to do 40 requests per day").
# `linkedin_offer_pace: from YYYY-MM-DD | N a day | N in 7 days` in config.md. From its date, and
# only while the offer owner ICP is switched on, it replaces the ramp table and this account's
# 20 a day ceiling. OFFER_CEILING holds it at 40 a day and 200 in any 7 days (Ty Frankel's
# numbers; 200 a week is LinkedIn's invitation limit by his account), and it runs Monday to
# Friday only. Its stops are automatic and make the number 0: a LinkedIn warning event or a
# `linkedin_ramp_stop:` line dated on or after the pace (or after Zalo's latest restart line),
# more than OFFER_PENDING_STOP pending invitations, or fewer than OFFER_ACCEPT_MIN accepted of the
# latest OFFER_ACCEPT_COHORT requests aged OFFER_ACCEPT_AGE days or more.
PACE_RE = re.compile(r"(?im)^linkedin_offer_pace\s*:\s*from\s+(\d{4}-\d{2}-\d{2})\s*\|\s*(\d+)\s+a\s+"
                     r"day\s*\|\s*(\d+)\s+in\s+7\s+days\b")
OFFER_CEILING = (40, 200)
# The live Sent invitations count (QA, 2026-10-16): a session that reads it writes
# `linkedin_pending_live: YYYY-MM-DD N` in config.md. The latest such line dated 0 to
# PENDING_LIVE_DAYS days before the day replaces the file estimate for the pending stop. It is not
# a stop line: the stop it raises clears by itself, and withdrawals go on under it.
PENDING_LIVE_RE = re.compile(r"(?im)^linkedin_pending_live\s*:(.*)$")
PENDING_LIVE_VALUE_RE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\s+(\d+)\s*(?:\|.*)?$")
PENDING_LIVE_DAYS = 3
OFFER_PENDING_STOP = 400
OFFER_ACCEPT_COHORT, OFFER_ACCEPT_MIN, OFFER_ACCEPT_AGE = 100, 10, 7
OFFER_PACE = "Zalo's offer owner pace of 2026-10-16 (\"We need to do 40 requests per day\")"
# Stale withdrawals (M's steer on the pace, 2026-10-16): old pending invitations count against
# LinkedIn's limits, so from the switch a note-less request this many days old, never accepted
# and never answered, may be withdrawn too, inside the same WITHDRAW_PER_DAY.
STALE_DAYS = 21
STALE_WITHDRAW = ("from the switch a note-less request is withdrawn (M's steer on Zalo's 40 a day, "
                  "2026-10-16: old pending invitations count against LinkedIn's limits)")
# Ty's profile checks (Zalo, 2026-10-16 about 6:15 PM ET: coaches and consultants, ACTIVE per
# Ty's guide, which checks "the photo, the headline and the last post or comment"). The hunt
# writes both marks on every offer row; the send pass may write a later one in the pipeline notes.
TY_RE = {label: re.compile(r"(?i)\b" + label + r"\s*:\s*([a-z_]+)") for label in ("li_photo", "li_headline_ok")}
TY_CHECKS = ("Ty's profile check (Zalo, 2026-10-16: offer owners ACTIVE per Ty's guide): a "
             "connection request goes only to a profile with a real profile photo and a real "
             "headline")
EVIDENCE_LINK_RE = re.compile(r"(?i)^https?://(www\.)?linkedin\.com/\S+")


def day_minus(day, n):
    return (datetime.date.fromisoformat(day) - datetime.timedelta(days=n)).isoformat()


def load_li_config(folder):
    """The LinkedIn half of config.md: the ramp table, the gate decisions, the stop and restart
    lines, the LinkedIn hold lines and the LinkedIn warning events. Raises ValueError with a
    sentence naming the file when there is no readable step 0, so a batch fails closed."""
    path = os.path.join(folder, "config.md")
    try:
        txt = open(path, encoding="utf-8-sig").read()
    except OSError as e:
        raise ValueError(f"cannot read {path} ({e.strerror or e}), so the LinkedIn number in "
                         "force cannot be computed. On iCloud run `brctl download` on it")
    steps = {}
    for m in STEP_RE.finditer(txt):
        try:
            datetime.date.fromisoformat(m.group(2))
        except ValueError:
            raise ValueError(f"{path}: linkedin_ramp_step_{m.group(1)} has no real date")
        steps[int(m.group(1))] = {"from": m.group(2), "day": int(m.group(3)),
                                  "week": int(m.group(4)), "gate": m.group(5)}
    if 0 not in steps:
        raise ValueError(f"{path} has no readable `linkedin_ramp_step_0: from YYYY-MM-DD | N a "
                         "day | N in 7 days | gate none` line, so the LinkedIn number in force "
                         "cannot be computed")
    decisions = {}
    for m in DECISION_RE.finditer(txt):
        decisions[int(m.group(1))] = (m.group(2).lower(), m.group(3))
    stops = [(m.group(1).lower(), m.group(2).strip()) for m in STOP_RE.finditer(txt)]
    restart = max([m.group(1) for m in RESTART_RE.finditer(txt)], default="")
    holds = [(m.group(1), m.group(2)) for m in HOLD_RE.finditer(txt)]
    warnings = [(m.group(1), m.group(2).strip()) for m in WARN_RE.finditer(txt)]
    live = []
    for m in PENDING_LIVE_RE.finditer(txt):
        # Exactly `YYYY-MM-DD N`, then an optional `| note`. Anything else (a time, a thousands
        # comma, words) fails closed: a misread count could open the pending stop (QA, 2026-10-16).
        v = PENDING_LIVE_VALUE_RE.match(m.group(1))
        try:
            datetime.date.fromisoformat(v.group(1) if v else "")
        except ValueError:
            raise ValueError(f"{path}: the line `linkedin_pending_live:{m.group(1)}` is not "
                             "`linkedin_pending_live: YYYY-MM-DD N` (a real date, then the count as "
                             "plain digits, then an optional `| note`)")
        live.append((v.group(1), int(v.group(2))))
    pace = []
    for m in PACE_RE.finditer(txt):
        try:
            datetime.date.fromisoformat(m.group(1))
        except ValueError:
            raise ValueError(f"{path}: linkedin_offer_pace has no real date")
        pace.append((m.group(1), int(m.group(2)), int(m.group(3))))
    return {"path": path, "steps": steps, "decisions": decisions, "stops": stops,
            "restart": restart, "holds": holds, "warnings": warnings, "pace": pace,
            "pending_live": live, "text": txt}


def load_li_rows(folder):
    """prospects.csv rows by prospect id, and every sent-log.csv row, for the LinkedIn rules."""
    _, prospects = read_csv(os.path.join(folder, "prospects.csv"))
    for name in offer_files(folder):
        prospects = prospects + read_csv(os.path.join(folder, name))[1]
    by_pid = {}
    for r in prospects:
        pid = pid_of(r.get("prospect_id"))
        if pid:
            by_pid[pid] = r
    _, log = read_csv(os.path.join(folder, "sent-log.csv"))
    return by_pid, log


def li_log(log, day):
    """Counts read off sent-log.csv: LinkedIn CONNECT rows today and in the 7 days ending on
    `day`, WITHDRAW rows today, and the prospects with a WITHDRAW row."""
    week_start = day_minus(day, 6)
    out = {"today": 0, "week": 0, "withdrawn_today": 0, "withdrawn": set()}
    for r in log:
        ch = CHANNEL_ALIASES.get((r.get("channel") or "").strip().lower(),
                                 (r.get("channel") or "").strip().lower())
        stage = (r.get("stage") or "").strip().upper()
        when = (r.get("timestamp_et") or "").strip()[:10]
        if ch != "linkedin":
            continue
        if stage == "CONNECT":
            out["today"] += when == day
            out["week"] += week_start <= when <= day
        elif stage == "WITHDRAW":
            out["withdrawn_today"] += when == day
            out["withdrawn"].add(pid_of(r.get("prospect_id")))
    return out


def last_active(notes_txt):
    found = list(ACTIVE_RE.finditer(notes_txt or ""))
    return (found[-1].group(1), found[-1].group(2) or "") if found else None


def active_failure(e, pid, prow, row, day):
    """Rule b: why this prospect is not active on LinkedIn on `day`, or None."""
    mark, where = last_active((row or {}).get("notes")), "the pipeline notes"
    if mark is None:
        mark, where = last_active((prow or {}).get("notes")), "the prospects.csv notes"
    head = f"FAIL entry {e}: prospect {pid} "
    if mark is None:
        return head + (f"has no li_active: YYYY-MM-DD <post link> in prospects.csv or the "
                       f"pipeline notes. {ACTIVE_ONLY}. With no active prospect left, send "
                       "fewer, never an inactive one")
    val, link = mark
    if val.lower() == "stale":
        return head + (f"is marked li_active: stale in {where} (the send pass saw no own post "
                       f"or comment in {ACTIVE_DAYS} days). {ACTIVE_ONLY}")
    try:
        when = datetime.date.fromisoformat(val)
    except ValueError:
        return head + f"has li_active: {val!r} in {where}, not a real date. {ACTIVE_ONLY}"
    if not EVIDENCE_LINK_RE.match(link):
        return head + (f"has li_active: {val} in {where} with no LinkedIn post link as its "
                       f"evidence. {ACTIVE_ONLY}")
    age = (datetime.date.fromisoformat(day) - when).days
    if age < 0:
        return head + f"has li_active: {val} in {where}, after the day linted ({day})"
    if age > ACTIVE_DAYS:
        return head + (f"was last active on LinkedIn on {val} ({where}), {age} days before "
                       f"{day}. {ACTIVE_ONLY}. Re check the profile or take another row")
    return None


def icp_of(prow, row):
    for txt in ((row or {}).get("notes"), (prow or {}).get("notes")):
        found = list(ICP_RE.finditer(txt or ""))
        if found:
            return found[-1].group(1).lower()
    return ""


def primary_supply(prospects, pipe, sent, requests, day):
    """Rule c's denominator: active primary prospects nobody has sent anything yet."""
    return icp_supply(prospects, pipe, sent, requests, day, "primary")


def icp_supply(prospects, pipe, sent, requests, day, icp="primary"):
    """Active prospects of one ICP nobody has sent anything yet (the hunt's supply check)."""
    n = 0
    for pid, prow in prospects.items():
        row = pipe.get(pid) or {}
        if icp_of(prow, row) != icp:
            continue
        if (prow.get("qualified") or "true").strip().lower() not in ("true", "yes", "1"):
            continue
        if active_failure(None, pid, prow, row, day) or sent.get(pid):
            continue
        if icp == "offer" and ty_failure(None, pid, prow, row):
            continue
        if "CONNECT" in requests.get(pid, {}):
            continue
        if (row.get("stage") or "FOUND").strip().upper() != "FOUND":
            continue
        if "linkedin_headline: mismatch" in (row.get("notes") or "").lower():
            continue
        n += 1
    return n


def pending_estimate(pipe, log, day):
    """Rule a's third stop: invitations still pending, read off the files. Every prospect's
    LinkedIn CONNECT row of the last 180 days whose pipeline row records no accept, no reply and
    no withdrawal, plus the two requests outside this rail. The live Sent manager count, when a
    session reads one, is the better number (SKILL.md, the LinkedIn ramp section)."""
    first, withdrawn = {}, set()
    for r in log:
        raw = (r.get("channel") or "").strip().lower()
        ch = CHANNEL_ALIASES.get(raw, raw)
        stage = (r.get("stage") or "").strip().upper()
        pid = pid_of(r.get("prospect_id"))
        when = (r.get("timestamp_et") or "").strip()[:10]
        if ch != "linkedin" or not pid:
            continue
        if stage == "WITHDRAW":
            withdrawn.add(pid)
        elif stage == "CONNECT" and DAY_RE.match(when):
            first[pid] = min(first.get(pid, when), when)
    n = 0
    for pid, when in first.items():
        if pid in withdrawn or when < day_minus(day, PENDING_LIFE_DAYS):
            continue
        row = pipe.get(pid) or {}
        verdict = last_verdict(row.get("notes") or "", "connection_request")[0]
        if verdict in ("accepted", "withdrawn"):
            continue
        if (row.get("stage") or "").strip().upper() in ZALO_STAGES:
            continue
        n += 1
    return n + PENDING_OTHER


def offer_pace(cfg, day):
    """(from, a day, in 7 days) of the offer owner pace in force on `day`, or None. It is in force
    only while the offer owner ICP is switched on, and from its own date."""
    if active_icp(cfg, day) != "offer":
        return None
    on = [p for p in cfg.get("pace") or [] if p[0] <= day]
    return max(on) if on else None


def accept_floor(log, pipe, since, day):
    """The pace's acceptance stop. The latest OFFER_ACCEPT_COHORT note-less LinkedIn requests sent
    on or after `since` and at least OFFER_ACCEPT_AGE days before `day`: a reason when fewer than
    OFFER_ACCEPT_MIN of them were accepted (or answered), else None. None too while there are
    fewer than OFFER_ACCEPT_COHORT of them: there is no rate to read yet."""
    last_day = day_minus(day, OFFER_ACCEPT_AGE)
    rows = []
    for r in log or []:
        raw = (r.get("channel") or "").strip().lower()
        ch = CHANNEL_ALIASES.get(raw, raw)
        stamp = (r.get("timestamp_et") or "").strip()
        typed = any((r.get(k) or "").strip() not in ("", EMPTY_SHA1)
                    for k in ("message_text", "message_sha1", "message_head"))
        if ch == "linkedin" and (r.get("stage") or "").strip().upper() == "CONNECT" and not typed \
                and DAY_RE.match(stamp[:10]) and since <= stamp[:10] <= last_day:
            rows.append((stamp, pid_of(r.get("prospect_id"))))
    latest = sorted(rows)[-OFFER_ACCEPT_COHORT:]
    if len(latest) < OFFER_ACCEPT_COHORT:
        return None
    took = 0
    for _, pid in latest:
        row = (pipe or {}).get(pid) or {}
        if last_verdict(row.get("notes") or "", "connection_request")[0] == "accepted" \
                or (row.get("stage") or "").strip().upper() in ZALO_STAGES:
            took += 1
    if took < OFFER_ACCEPT_MIN:
        return (f"{took} accepted of the latest {OFFER_ACCEPT_COHORT} requests aged "
                f"{OFFER_ACCEPT_AGE} days or more, under {OFFER_ACCEPT_MIN} (10 percent)")
    return None


def apply_holds(cfg, day, per_day, why):
    """The LinkedIn hold lines of config.md on top of a number: (per day, why)."""
    for action, until in cfg["holds"]:
        m = re.match(r"(?i)^(?:(invitations|connection requests|requests|messages)\s+)?"
                     r"(stopped|cap\s+(\d+))$", action.strip())
        u = re.match(r"(?i)^until\s+(\d{4}-\d{2}-\d{2})$", until.strip())
        if u and day > u.group(1):
            continue
        if not m:
            per_day = 0
            why += f"; an unreadable LinkedIn hold line ({action.strip()!r}) stops it"
            continue
        if (m.group(1) or "").lower() == "messages":
            continue
        if m.group(2).lower() == "stopped":
            per_day = 0
            why += f"; the hold `linkedin | {action.strip()} | {until.strip()}` stops it"
        elif int(m.group(3)) < per_day:
            per_day = int(m.group(3))
            why += f"; the hold `linkedin | {action.strip()} | {until.strip()}` caps it at {per_day}"
    return per_day, why


def pace_dated_stops(cfg, day, since):
    """The pace's dated stops on `day`, newest first: every `linkedin_ramp_stop:` line and every
    LinkedIn warning event dated from `since` to `day`, wherever the line sits in config.md (QA,
    2026-10-16: a stop line above the old one of 2026-10-12 was ignored). The newest names the
    stop, so a new warning is a new stop for the accept report."""
    dated = []
    for stop_day, stop_why in cfg["stops"]:
        if stop_day != "none" and since <= stop_day <= day:
            dated.append((stop_day, f"linkedin_ramp_stop {stop_day}{(' ' + stop_why) if stop_why else ''}"))
    for when, what in cfg["warnings"]:
        if since <= when <= day:
            dated.append((when, f"the LinkedIn warning event of {when} ({what[:60]})"))
    return [text for _, text in sorted(dated, key=lambda d: d[0], reverse=True)]


def pace_number(cfg, day, pending, pace, log=None, pipe=None):
    """The number on `day` under the offer owner pace: (per day, per 7 days, None, why)."""
    start, a_day, a_week = pace
    per_day, per_week = min(a_day, OFFER_CEILING[0]), min(a_week, OFFER_CEILING[1])
    since = max(start, cfg.get("restart") or "")
    why = f"{OFFER_PACE} from {start}: {per_day} a day, {per_week} in 7 days, Monday to Friday"
    fired = pace_dated_stops(cfg, day, since)
    live = [p for p in cfg.get("pending_live") or [] if day_minus(day, PENDING_LIVE_DAYS) <= p[0] <= day]
    src = ""
    if live:
        # The newest day, and on that day the LAST line in the file (a count read after the
        # withdrawals follows the one read before them).
        newest = max(p[0] for p in live)
        pending, src = [p for p in live if p[0] == newest][-1][1], " (the live Sent count)"
    if pending > OFFER_PENDING_STOP:
        fired.append(f"about {pending} pending invitations{src}, over {OFFER_PENDING_STOP}")
    floor = accept_floor(log, pipe, since, day) if log is not None else None
    if floor:
        fired.append(floor)
    if fired:
        per_day = 0
        why += (f"; STOPPED by {fired[0]}. A stop rule of the pace: nothing more goes out until it "
                "clears, and a dated stop clears only with Zalo's `linkedin_ramp_restart: "
                "YYYY-MM-DD` line")
    elif datetime.date.fromisoformat(day).weekday() >= 5:
        per_day = 0
        why += "; a Saturday or a Sunday, and the pace is Monday to Friday only"
    per_day, why = apply_holds(cfg, day, per_day, why)
    return per_day, per_week, None, why


def li_number(cfg, day, pending=0, log=None, pipe=None):
    """(per day, per 7 days, the step in force or None, one line saying why) on `day`. Under the
    offer owner pace the step is None; `log` and `pipe` feed the pace's acceptance stop."""
    pace = offer_pace(cfg, day)
    if pace:
        return pace_number(cfg, day, pending, pace, log, pipe)
    steps, on = cfg["steps"], None
    for k in sorted(steps):
        s = steps[k]
        if s["from"] > day or (on is None and k != 0) or (on is not None and k != on + 1):
            break
        if not s["gate"].lower().startswith("none"):
            verdict, when = cfg["decisions"].get(k, ("pending", None))
            if verdict != "applied" or not when or when > day or when < s["from"]:
                break
        on = k
    if on is None:
        return 0, 0, None, f"no LinkedIn ramp step is in force on {day} (step 0 from {steps[0]['from']})"
    restart = cfg["restart"]
    fired = []
    stop_day, stop_why = cfg["stops"][-1] if cfg["stops"] else ("none", "")
    if stop_day != "none" and stop_day <= day and stop_day >= restart:
        fired.append(f"linkedin_ramp_stop {stop_day}{(' ' + stop_why) if stop_why else ''}")
    for when, what in cfg["warnings"]:
        if LI_RULES_FROM <= when <= day and when >= restart:
            fired.append(f"the LinkedIn warning event of {when} ({what[:60]})")
    if pending > PENDING_STOP:
        fired.append(f"about {pending} pending invitations, over {PENDING_STOP}")
    why = f"step {on}"
    if fired and on > 0:
        why = f"step 0, dropped from step {on} by {fired[0]}"
        on = 0
    elif fired:
        why = f"step 0, held there by {fired[0]}"
    per_day = min(steps[on]["day"], LI_CEILING[0])
    per_week = min(steps[on]["week"], LI_CEILING[1])
    per_day, why = apply_holds(cfg, day, per_day, why)
    return per_day, per_week, on, why


def withdraw_block(cfg, day):
    """Why no withdrawal may go on `day`, or None (QA, 2026-10-16). A bare `stopped` LinkedIn
    hold (or `invitations stopped`) binds every action on the channel, an unreadable hold line
    fails closed, and under the pace a dated stop (a LinkedIn warning or a stop line since it
    began) stops the day. The pending and acceptance stops do not block a withdrawal: it lowers
    pending."""
    for action, until in cfg["holds"]:
        u = re.match(r"(?i)^until\s+(\d{4}-\d{2}-\d{2})$", until.strip())
        if u and day > u.group(1):
            continue
        m = re.match(r"(?i)^(?:(invitations|connection requests|requests|messages)\s+)?"
                     r"(stopped|cap\s+(\d+))$", action.strip())
        if not m:
            return f"an unreadable LinkedIn hold line ({action.strip()!r})"
        if m.group(2).lower() == "stopped" and (m.group(1) or "invitations").lower() == "invitations":
            return f"the hold `linkedin | {action.strip()} | {until.strip()}`"
    pace = offer_pace(cfg, day)
    if pace:
        dated = pace_dated_stops(cfg, day, max(pace[0], cfg.get("restart") or ""))
        if dated:
            return dated[0]
    return None


def withdraw_failure(e, pid, row, sent, withdrawn, day, requests=None, stale_ok=False):
    """Rule d, per entry. None when the withdrawal may go. With `stale_ok` (the offer owner ICP
    is switched on), a note-less request STALE_DAYS days old or more may be withdrawn too."""
    if day < WITHDRAW_FROM:
        return (f"FAIL entry {e}: withdrawals of the September note invites start "
                f"{WITHDRAW_FROM} ({LI_RULES})")
    noted = [r for r in sent.get(pid, []) if (r.get("stage") or "").strip().upper() == "CONNECT"
             and (r.get("timestamp_et") or "").strip()[:10] < NOTE_COHORT_BEFORE]
    if not noted:
        asked = ((requests or {}).get(pid) or {}).get("CONNECT")
        if not stale_ok or asked is None:
            return (f"FAIL entry {e}: prospect {pid} has no CONNECT row that carried a note before "
                    f"{NOTE_COHORT_BEFORE}. Only the September note invites are withdrawn ({LI_RULES})"
                    + (f"; from the switch, a note-less request {STALE_DAYS} days old or more too, "
                       "and this prospect has no note-less CONNECT row either" if stale_ok else ""))
        if not asked or asked > day_minus(day, STALE_DAYS):
            age = (datetime.date.fromisoformat(day) - datetime.date.fromisoformat(asked)).days \
                if asked else None
            return (f"FAIL entry {e}: prospect {pid}'s note-less request went out "
                    + (f"on {asked}, {age} days before {day}" if asked else "on a day sent-log.csv "
                       "does not show") +
                    f". {STALE_WITHDRAW}: only once it is {STALE_DAYS} days old or more")
    if (row.get("stage") or "").strip().upper() in ZALO_STAGES:
        return (f"FAIL entry {e}: prospect {pid} replied, so the thread is Zalo's and nothing is "
                "withdrawn")
    verdict = last_verdict(row.get("notes") or "", "connection_request")[0]
    if verdict == "accepted":
        return f"FAIL entry {e}: prospect {pid} accepted, so there is no pending invitation to withdraw"
    if verdict == "withdrawn" or pid in withdrawn:
        return f"FAIL entry {e}: prospect {pid}'s invitation was already withdrawn"
    return None


def ty_marks(prow, row):
    """Ty's two profile marks: {label: (value, where)}, the pipeline's latest mark first (the send
    pass's re-check), else the prospect file's (the hunt's)."""
    out = {}
    for label, rx in TY_RE.items():
        for txt, where in (((row or {}).get("notes"), "the pipeline notes"),
                           ((prow or {}).get("notes"), "the prospect file")):
            found = list(rx.finditer(txt or ""))
            if found:
                out[label] = (found[-1].group(1).lower(), where)
                break
    return out


def ty_failure(e, pid, prow, row):
    """Ty's photo and headline checks on an offer owner row: why it may not get a request, or
    None. The 30 day activity check is rule b (active_failure)."""
    marks, bad = ty_marks(prow, row), []
    for label in TY_RE:
        if label not in marks:
            bad.append(f"no {label} mark")
        elif marks[label][0] != "yes":
            bad.append(f"{label}: {marks[label][0]} in {marks[label][1]}")
    if not bad:
        return None
    return (f"FAIL entry {e}: prospect {pid} ({'; '.join(bad)}). {TY_CHECKS}. The hunt writes "
            "both marks and the send pass writes a later one when the profile shows otherwise; "
            "with no row left that passes, send fewer")


def linkedin_failures(notes, folder, pipe, sent, requests, day):
    """Rules a to d over the batch. (failures, the summary line for a pass)."""
    connects = [n for n in notes if note_kind(n) == "connect" and note_channel(n) == "linkedin"]
    withdraws = [n for n in notes if note_kind(n) == "withdraw"]
    if day < LI_RULES_FROM or not (connects or withdraws):
        return [], ""
    out = []
    try:
        cfg = load_li_config(folder)
        prospects, log = load_li_rows(folder)
    except (ValueError, OSError) as e:
        return [f"FAIL batch: {e}"], ""
    counts = li_log(log, day)
    pending = pending_estimate(pipe, log, day)
    per_day, per_week, step, why = li_number(cfg, day, pending, log, pipe)
    offer_on = active_icp(cfg, day) == "offer"
    cite = OFFER_PACE if offer_pace(cfg, day) else LI_RULES
    supply = None
    for i, n in enumerate(connects, 1):
        e, pid = n.get("entry"), pid_of(n.get("prospect_id"))
        nth_day, nth_week = counts["today"] + i, counts["week"] + i
        if nth_day > per_day:
            out.append(f"FAIL entry {e}: LinkedIn connection request number {nth_day} on {day}, and "
                       f"the number in force is {per_day} a day ({why}); {counts['today']} already "
                       f"in sent-log.csv today. {cite}")
        elif nth_week > per_week:
            out.append(f"FAIL entry {e}: LinkedIn connection request number {nth_week} in the 7 days "
                       f"ending {day}, and the number in force is {per_week} in 7 days ({why}); "
                       f"{counts['week']} already in sent-log.csv. {cite}")
        if not pid:
            continue
        prow, row = prospects.get(pid), pipe.get(pid)
        why_inactive = active_failure(e, pid, prow, row, day)
        if why_inactive:
            out.append(why_inactive)
        if icp_of(prow, row) == "offer" or pid in offer_ids(folder):
            why_ty = ty_failure(e, pid, prow, row)
            if why_ty:
                out.append(why_ty)
        if icp_of(prow, row) == "backup":
            if supply is None:
                supply = primary_supply(prospects, pipe, sent, requests, day)
            if supply >= BACKUP_MIN_PRIMARY:
                out.append(f"FAIL entry {e}: prospect {pid} is in the backup tier (agencies), used "
                           f"only while fewer than {BACKUP_MIN_PRIMARY} active primary prospects "
                           f"are left unsent, and {supply} are. {LI_RULES}")
    blocked = withdraw_block(cfg, day) if withdraws else None
    for i, n in enumerate(withdraws, 1):
        e, pid = n.get("entry"), pid_of(n.get("prospect_id"))
        if blocked:
            out.append(f"FAIL entry {e}: withdrawals wait on {day}: {blocked} stops every LinkedIn "
                       "action while it is in force (the stop on warning rule; a warning or a stop "
                       "line ends only with Zalo's restart line, a hold on its date)")
            continue
        if counts["withdrawn_today"] + i > WITHDRAW_PER_DAY:
            out.append(f"FAIL entry {e}: withdrawal number {counts['withdrawn_today'] + i} on {day}; "
                       f"at most {WITHDRAW_PER_DAY} a day ({LI_RULES})")
        if pid:
            why_w = withdraw_failure(e, pid, pipe.get(pid) or {}, sent, counts["withdrawn"], day,
                                     requests, stale_ok=offer_on)
            if why_w:
                out.append(why_w)
    line = (f" LinkedIn: {len(connects)} connection requests in this batch, "
            f"{counts['today'] + len(connects)} of {per_day} today and "
            f"{counts['week'] + len(connects)} of {per_week} in 7 days ({why}), every one active "
            f"in {ACTIVE_DAYS} days.")
    if withdraws:
        line += (f" Withdrawals: {len(withdraws)}, {counts['withdrawn_today'] + len(withdraws)} of "
                 f"{WITHDRAW_PER_DAY} today.")
    return out, line


def offer_files(folder):
    """The offer owner prospect files beside prospects.csv (prospects-offer-owners*.csv)."""
    try:
        return sorted(n for n in os.listdir(folder) if OFFER_FILE_RE.match(n))
    except OSError:
        return []


def offer_ids(folder):
    """Every prospect id in the offer owner files: such a row IS an offer row, whatever a marker
    in its notes says."""
    ids = set()
    for name in offer_files(folder):
        ids |= {pid_of(r.get("prospect_id")) for r in read_csv(os.path.join(folder, name))[1]}
    ids.discard("")
    return ids


def icp_switches(txt):
    return sorted((m.group(2), m.group(1).lower()) for m in ICP_SWITCH_RE.finditer(txt or ""))


def active_icp(cfg, day):
    """The LinkedIn ICP in force on `day`: the latest `linkedin_icp:` line dated on or before it,
    else primary. `cfg` is load_li_config's dict or config.md's text."""
    txt = cfg if isinstance(cfg, str) else (cfg or {}).get("text", "")
    icp = "primary"
    for since, which in icp_switches(txt):
        if since <= day:
            icp = which
    return icp


def icp_failures(notes, folder, pipe, day):
    """The ICP switch (2026-10-16). (failures, the summary line). Before config.md switches the
    offer owner ICP on, no entry of any kind goes to an offer row; from the switch, no LinkedIn
    connection request goes to a row that is not one, and the rail is CONNECTIONS ONLY: no
    LinkedIn message to any row, and an offer row takes a LinkedIn connect entry and nothing
    else (no message, no friend request, on any channel)."""
    out = []
    try:
        txt = open(os.path.join(folder, "config.md"), encoding="utf-8-sig").read()
    except OSError:
        txt = None
    try:
        prospects, _ = load_li_rows(folder)
    except (ValueError, OSError) as e:
        return [f"FAIL batch: {e}"], ""
    icp = active_icp(txt or "", day)
    # A row in an offer owner file IS an offer row, whatever a marker in its notes says: a
    # pipeline note copied from a home service row, or a URL carrying "li_icp:", cannot move it.
    offer_pids = offer_ids(folder)
    offer_rows = 0
    for n in notes:
        e, pid = n.get("entry"), pid_of(n.get("prospect_id"))
        kind, ch = note_kind(n), note_channel(n)
        # Connections only: read before the prospect id, so a LinkedIn message with no id, or
        # to an id nobody knows, is refused as one too.
        if icp == "offer" and kind == "message" and ch == "linkedin":
            out.append(f"FAIL entry {e}: a LinkedIn message ({n.get('variant')}), and from the "
                       f"switch in config.md the rail is {CONNECTIONS_ONLY}. No LinkedIn message "
                       "of any kind goes out, to any row: not a first touch, not the message after "
                       "the accept, not a follow up, not an open profile message or an InMail. "
                       "Zalo writes every LinkedIn DM himself; an accepted connection goes into "
                       "the accept report (scripts/accept-report.py), not into a batch")
        if not pid:
            continue
        in_file = pid in offer_pids
        which = "offer" if in_file else icp_of(prospects.get(pid), pipe.get(pid))
        if which == "offer" and not in_file and icp == "offer" and note_kind(n) == "connect" \
                and note_channel(n) == "linkedin":
            out.append(f"FAIL entry {e}: prospect {pid} is marked li_icp: offer but is in no "
                       "prospects-offer-owners*.csv file; offer rows come only from those files "
                       "(the hunt's Step 2O)")
            continue
        if which == "offer":
            offer_rows += 1
            if txt is None:
                out.append(f"FAIL entry {e}: prospect {pid} is an offer owner row and config.md "
                           "cannot be read, so the ICP switch cannot be checked. On iCloud run "
                           "`brctl download` on it")
            elif icp != "offer":
                out.append(f"FAIL entry {e}: prospect {pid} is in {OFFER_ICP}, which is prepared "
                           "but NOT switched on: config.md has no `linkedin_icp: offer | from "
                           f"YYYY-MM-DD` line dated on or before {day}. M writes that line on "
                           "Zalo's go (RUNBOOK.md, \"Switching on the offer owner ICP\"); "
                           "Astra never does")
            elif ch != "linkedin" or kind not in ("connect", "message", "withdraw"):
                # A LinkedIn message was refused above already, and the withdrawal of a stale
                # request is rule d's (linkedin_failures); this is everything else.
                out.append(f"FAIL entry {e}: prospect {pid} is in {OFFER_ICP}, and an offer owner "
                           "row takes a LinkedIn connection request with no note and nothing else "
                           f"(a {kind} entry on {ch}): {CONNECTIONS_ONLY}")
        elif icp == "offer" and kind == "connect" and ch == "linkedin":
            out.append(f"FAIL entry {e}: prospect {pid} is not an offer owner row, and from the "
                       f"switch in config.md the LinkedIn ICP is {OFFER_ICP}: the home service ICP "
                       "is retired for new LinkedIn prospects (RETIRED 2026-10-16)")
    line = (f" ICP: {icp}" + (f", {offer_rows} offer owner entries." if offer_rows else "."))
    return out, line


def main(argv=None):
    ap = argparse.ArgumentParser(description="The batch gate: copy laws plus the one message rule.")
    ap.add_argument("notes", nargs="?", default="notes.json")
    ap.add_argument("--folder", help="the working folder holding pipeline.csv and sent-log.csv "
                    "(default: the nearest one at or above notes.json)")
    ap.add_argument("--no-history", action="store_true",
                    help="copy checks only; exits 2 on a copy pass, because it is not a send gate")
    ap.add_argument("--fixture", action="store_true",
                    help="allow a history folder inside this skill (the test fixtures); exits 2 "
                    "on a pass, because a fixture is not a send gate")
    ap.add_argument("--date", help="lint as of YYYY-MM-DD instead of today (US Eastern), for "
                    "tests and for reading an old batch as history; exits 2 on a pass unless "
                    "it is today, because only a run dated today is a send gate")
    args = ap.parse_args(argv)
    today = today_et()
    if args.date is not None and not DAY_RE.match(args.date.strip()):
        print(f"FAIL: --date {args.date!r} is not YYYY-MM-DD"); sys.exit(1)
    day = args.date.strip() if args.date else today
    try:
        datetime.date.fromisoformat(day)
    except ValueError:
        print(f"FAIL: --date {args.date!r} is not a real day"); sys.exit(1)
    notes = json.load(open(args.notes))
    if not isinstance(notes, list) or not all(isinstance(n, dict) for n in notes):
        print("FAIL: notes.json must be a list of objects, one per entry"); sys.exit(1)
    if not notes:
        print("FAIL: notes.json is empty. A batch with nothing in it has cleared nothing: a "
              "friend request is a \"kind\": \"friend\" entry and a connection request a "
              "\"kind\": \"connect\" entry, each with an empty text"); sys.exit(1)
    failed = 0
    for n in notes:
        r = check(n, day)
        tag = "PASS" if not r else "FAIL"
        failed += bool(r)
        kind = f", {note_kind(n)}" if note_kind(n) != "message" else ""
        print(f"{tag} entry {n.get('entry')} ({n.get('channel')}, {n.get('variant')}{kind}, "
              f"{len(n.get('text') or '')} chars)" + ("" if not r else ": " + "; ".join(r)))
    for r in one_message_batch(notes) + joke_row_cap(notes):
        failed += 1; print(r)
    # The history check is the half of the one message rule a single note cannot show: has
    # this prospect already been messaged? It is ON unless --no-history says otherwise, and a
    # run without it cannot print ALL PASS or exit 0.
    folder, li_line = None, ""
    if not args.no_history:
        folder = args.folder or find_folder(args.notes)
        if not folder:
            failed += 1
            print(f"FAIL batch: no pipeline.csv at or above {os.path.dirname(os.path.abspath(args.notes))}, "
                  "so the one message rule cannot be checked. Lint the batch's notes.json inside "
                  "the working folder, or pass --folder <working folder>")
        elif not args.fixture and os.path.realpath(folder).startswith(os.path.realpath(SKILL_DIR) + os.sep):
            failed += 1
            print(f"FAIL batch: the history folder {folder} is inside the skill itself (a template "
                  "or a test fixture), not the working folder, so nothing real was checked")
        else:
            try:
                pipe, sent, known, requests = load_history(folder)
            except ValueError as e:
                failed += 1; print(f"FAIL batch: {e}")
            else:
                for r in history_failures(notes, pipe, sent, known, requests, day):
                    failed += 1; print(r)
                # The LinkedIn number, the active only rule, the backup tier and the
                # withdrawals (Zalo, 2026-10-06). They read config.md and prospects.csv.
                li_fail, li_line = linkedin_failures(notes, folder, pipe, sent, requests, day)
                for r in li_fail:
                    failed += 1; print(r)
                # The ICP switch (2026-10-16): offer owner rows wait for config.md's line.
                icp_fail, icp_line = icp_failures(notes, folder, pipe, day)
                for r in icp_fail:
                    failed += 1; print(r)
                if icp_line.strip() != "ICP: primary.":
                    li_line += icp_line
    # Opener diversity is about how a first touch OPENS, so it reads every message. A connect
    # entry has no text and is not in this population.
    openers = [n for n in notes if note_kind(n) == "message" and (n.get("text") or "").strip()]
    over, shapes = diversity_failures(openers)
    for line in over:
        failed += 1; print(line)
    # The cap also runs PER CHANNEL, because the whole file cap is diluted by the other
    # channels: five byte identical group posts in a batch that also carries ten LinkedIn
    # notes passed a cap of eight, which is exactly the saturation failure the groups channel
    # is warned about (2026-09-14 QA pass). Only shapes the whole file check did not already
    # name are reported, so nothing is printed twice.
    named = {line.split("(")[1].split(")")[0] for line in over}
    per_ch = {}
    for n in openers: per_ch.setdefault(note_channel(n), []).append(n)
    for chan, group in sorted(per_ch.items(), key=lambda kv: str(kv[0])):
        if len(per_ch) < 2: break
        more, _ = diversity_failures(group, label=str(chan))
        for line in more:
            if line.split("(")[1].split(")")[0] in named: continue
            failed += 1; print(line)
    tail = f"{len(notes)} notes, {len(openers)} openers, {len(shapes)} opener shapes"
    if failed:
        print(f"{failed} FAILURE(S): {tail}"); sys.exit(1)
    if args.no_history:
        print(f"COPY PASS, HISTORY NOT CHECKED (--no-history): {tail}. Not a send gate: lint "
              "it inside the working folder to check the one message rule"); sys.exit(2)
    if args.fixture:
        print(f"FIXTURE PASS: {tail}. Checked against {folder} in --fixture mode, as of {day}."
              f"{li_line} Not a send gate"); sys.exit(2)
    if day != today:
        print(f"DATED PASS: {tail}. Checked against {folder} as of {day}, not today ({today})."
              f"{li_line} Not a send gate: lint it again without --date before anything is typed")
        sys.exit(2)
    people = len({pid_of(n.get('prospect_id')) for n in notes
                  if family(n.get('variant', '')) != 'group' and note_kind(n) != 'withdraw'})
    rule = (" Request first rule checked: every Facebook and LinkedIn message goes into an "
            "accepted thread." if day >= CONNECT_FIRST_FROM else "")
    asks = {k: sum(1 for n in notes if note_kind(n) == k) for k in REQUEST_KINDS}
    if any(asks.values()):
        rule += (f" Requests with nothing typed: {asks['friend']} friend, {asks['connect']} "
                 "connect, none to a prospect who already has that request out.")
    print(f"ALL PASS: {tail}. One message rule checked against {folder}: {people} prospects, "
          f"none already messaged, none replied or dead.{rule}{li_line}"); sys.exit(0)


if __name__ == "__main__":
    main()
