#!/usr/bin/env python3
"""Tests for note-lint.py. Run: python3 note-lint.test.py

Four jobs. One, the control family (P1, P2) still behaves exactly as it did on
2026-09-09: the approved gold notes pass and the returned rounds fail. Two, the test arms
pass their own laws and fail the control's. Three, nothing can ship without a family. Four,
added 2026-09-22 and the reason this file was restructured: the ONE MESSAGE rule (Zalo,
2026-09-22, "we should not send 4 messages with no reply... needs to be a single cold
message"; option A for LinkedIn the same evening, connection requests carry no note).

What 2026-09-22 retired, and what replaced the tests that covered it:

- The joke arm's three bubbles (setup, punchline, ask) and the continuation marker that
  finished them in a later batch (`sent_parts`, `joke_setup`). The 2026-09-12 audit block
  proved that machinery worked; it now proves the machinery is REFUSED: a `part`,
  `sent_parts` or `joke_setup` field fails on sight, two notes on one entry fail the batch,
  and the joke is one message, setup then punchline then the fixed ask, on one line.
- The N1 arm (the LinkedIn connection note with no pitch) and the 300 character invitation
  note. A connection request carries no note now, so N1 fails as retired, a `connect` entry
  with any text fails, and every LinkedIn text is a delivered message held to 420.
- Bumps. A kind other than message, connect or friend, a stage of BUMP1, BUMP2 or SENT_CONT,
  and the follow up phrases ("last one from me") all fail.

Added 2026-10-05, when Zalo restarted the rail with requests only (Facebook friend requests
and LinkedIn connection requests, no notes, no messages): the `friend` kind, the batch of
requests only, the refusal of a second request of the same kind, and the refusal of an empty
notes.json. Those cases close OPEN-GAPS #10 (the lint could not see a friend request).

The history half of the rule (a second message to a prospect who has not replied, on any
channel) needs pipeline.csv and sent-log.csv, so `batch_case` builds a throwaway working
folder for every batch it lints, and the fixture folder `fixtures/single-message/` holds a
hand made passing batch and a hand made refusing batch against a small pipeline and log.
"""
import importlib.util, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LINT = os.path.join(HERE, "note-lint.py")
spec = importlib.util.spec_from_file_location("notelint", LINT)
lint = importlib.util.module_from_spec(spec); spec.loader.exec_module(lint)

FAILURES = []
COUNT = 0
PIPE_HEAD = ("prospect_id,business_name,metro,tier,channel,profile_url,owner_name,stage,"
             "last_touch,next_due,angle,side_note,demo_link,demo_views_last,touches,notes")
LOG_HEAD = ("timestamp_et,channel,prospect_id,profile_url,stage,message_sha1,message_head,"
            "variant,opener_type,message_text")


def case(name, note, want_ok, want_reason=None, day=None):
    """want_ok True means no reasons at all. want_reason is a substring that must appear.
    `day` lints the note as of that YYYY-MM-DD; omitted, it is today in US Eastern."""
    global COUNT
    COUNT += 1
    got = lint.check(note, day)
    ok = not got
    if ok != want_ok:
        FAILURES.append(f"{name}: expected {'PASS' if want_ok else 'FAIL'}, got {got or 'PASS'}")
    elif want_reason and not any(want_reason in r for r in got):
        FAILURES.append(f"{name}: expected a reason containing {want_reason!r}, got {got}")


def run_lint(args):
    r = subprocess.run([sys.executable, LINT] + args, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


# The LinkedIn ramp table as Zalo approved it on 2026-10-06, the shape config.md carries.
RAMP = """linkedin_ramp_step_0: from 2026-10-05 | 5 a day | 35 in 7 days | gate none
linkedin_ramp_step_1: from 2026-10-13 | 10 a day | 50 in 7 days | gate none (Zalo's word, 2026-10-06)
linkedin_ramp_step_2: from 2026-10-27 | 15 a day | 75 in 7 days | gate 4 or more of the first 20 active invites accepted at 14 days
linkedin_ramp_step_3: from 2026-11-10 | 20 a day | 100 in 7 days | gate 6 or more of the latest 20 active invites aged 14 days accepted
linkedin_ramp_step_2_decision: pending
linkedin_ramp_step_3_decision: pending
linkedin_ramp_stop: none
"""
TODAY = lint.today_et()
POST = "https://www." + "linked" + "in.com/posts/fixture-active"
ACTIVE_NOTE = f"li_active: {TODAY} {POST}; li_icp: primary"


def working_folder(pipeline=(), log=(), known=(), config=RAMP, notes=None):
    """A throwaway working folder: pipeline.csv and sent-log.csv with the given rows,
    prospects.csv holding every pipeline id plus `known`, config.md with the LinkedIn ramp
    table, and the evidence/<day>/session-1/ directory a real notes.json lives in. Every
    prospects.csv row carries `notes[id]`, by default a LinkedIn post dated today (the active
    only rule of 2026-10-06), so the older cases reach the rules they test."""
    root = tempfile.mkdtemp(prefix="bu-lint-")
    with open(os.path.join(root, "pipeline.csv"), "w") as f:
        f.write("\n".join([PIPE_HEAD] + list(pipeline)) + "\n")
    with open(os.path.join(root, "sent-log.csv"), "w") as f:
        f.write("\n".join([LOG_HEAD] + list(log)) + "\n")
    ids = [row.split(",")[0] for row in pipeline] + [str(k) for k in known]
    notes = notes or {}
    with open(os.path.join(root, "prospects.csv"), "w") as f:
        f.write("\n".join(["prospect_id,metro,qualified,notes"] +
                          [f"{i},Miami,true,{notes.get(i, ACTIVE_NOTE)}" for i in ids]) + "\n")
    if config is not None:
        with open(os.path.join(root, "config.md"), "w") as f:
            f.write("# Cold Outreach Config\n\n```\n" + config + "```\n")
    ev = os.path.join(root, "evidence", "2026-09-23", "session-1")
    os.makedirs(ev)
    return root, ev


def accepted_history(notes):
    """Pipeline and log rows that make every autofilled Facebook or LinkedIn message a
    message into an ACCEPTED thread: a FRIEND or note-less CONNECT row in the log and the
    accepted marker in the pipeline notes. Since 2026-10-04 (Zalo) a cold message to a
    stranger is refused, so a copy batch that wants to reach the copy laws through the full
    gate has to model prospects who accepted. The rule itself is tested in the hb() block."""
    pipe, log = [], []
    for n in notes:
        if lint.note_kind(n) != "message":
            continue
        ch, pid, var = lint.note_channel(n), n.get("prospect_id"), n.get("variant", "")
        if ch == "facebook":
            pipe.append(f"{pid},Auto,Miami,D,fb,,Auto,FOUND,,,{var},,,,0,friend_request: accepted 2026-10-01")
            log.append(f"2026-09-30 10:00,fb,{pid},u,FRIEND,,,{var},,")
        elif ch == "linkedin":
            pipe.append(f"{pid},Auto,Miami,D,li,,Auto,FOUND,,,{var},,,,0,connection_request: accepted 2026-10-01")
            log.append(f"2026-09-30 10:00,li,{pid},u,CONNECT,,,{var},,")
    return pipe, log


def batch_case(name, notes, want_exit, pipeline=(), log=(), autofill=True, extra=(), known=None):
    """Lint a whole batch as the gate does: inside a working folder, history on. `autofill`
    gives every note without a prospect_id its own id per entry (p<entry>), plus the accepted
    request history the 2026-10-04 rule asks for (accepted_history), so the copy batches
    below exercise the full gate without every one of them naming prospects. Every id in the
    batch is written to prospects.csv unless `known` names the ids that exist."""
    global COUNT
    COUNT += 1
    if autofill:
        filled = [n for n in notes if not n.get("prospect_id")
                  and lint.family(n.get("variant", "")) != "group"]
        notes = [dict(n, prospect_id=n.get("prospect_id") or f"p{n.get('entry')}")
                 if lint.family(n.get("variant", "")) != "group" else n for n in notes]
        auto_pipe, auto_log = accepted_history(
            [dict(n, prospect_id=f"p{n.get('entry')}") for n in filled])
        pipeline, log = list(pipeline) + auto_pipe, list(log) + auto_log
    if known is None:
        known = [n.get("prospect_id") for n in notes if n.get("prospect_id")]
    root, ev = working_folder(pipeline, log, known)
    path = os.path.join(ev, "notes.json")
    with open(path, "w") as f:
        json.dump(notes, f)
    code, out = run_lint([path] + list(extra))
    shutil.rmtree(root)
    if code != want_exit:
        FAILURES.append(f"{name}: expected exit {want_exit}, got {code}\n{out}")
    return out


def li(text, variant="C-li-P1", entry=1, **extra):
    return dict({"entry": entry, "channel": "linkedin", "variant": variant, "text": text}, **extra)


def fb(text, variant="D-fb-P1", entry=1, **extra):
    return dict({"entry": entry, "channel": "facebook", "variant": variant, "text": text}, **extra)


def jtext(joke_index=0, arm="J1", name="Mike"):
    """One whole joke message: the approved setup, the punchline, then the fixed ask."""
    s, p = lint.APPROVED_JOKES[joke_index]
    if arm == "J1":
        ask = (f"Alright {name}, real question and then I'll leave the jokes alone. Would you "
               "be open to talking about the calls that come in after you close?")
    else:
        ask = (f"Okay {name}, that's my one joke of the day. Mind if I ask you something about "
               "the calls that come in after you close?")
    return f"{s} {p} {ask}"


def jrow(entry, joke_index=0, variant="D-fb-J1", name="Mike"):
    """A whole joke prospect: ONE note since 2026-09-22."""
    return [fb(jtext(joke_index, variant[-2:], name), variant, entry=entry)]


# ---------------------------------------------------------------- the control, P1 and P2
GOLD_LI = [
    ("Hi Grant, saw Kimberly's review from June. You reached out to her yourself, almost "
     "immediately. So you're the one on the phone. I trained a demo AI setter on your "
     "website that takes those calls 24/7 and books the job. Want to try and break it?", "C-li-P1"),
    ("Hi Gloria, Kyle's review says Wayne called him back on a Saturday and walked him "
     "through the repair by text. That's Wayne doing it by hand on his weekend. I trained a "
     "demo AI setter on your website that takes those calls 24/7 and books the job. Want to "
     "try and break it?", "D-li-P1"),
    ("Hi Nicholas, Diane's review says you were fast on her Saturday AC call. And your "
     "Facebook ad's running right now, so more of those are coming. I trained a demo AI "
     "setter on your website that answers them 24/7 and books the job. Want to try and "
     "break it?", "C-li-P1"),
    ("Hi Elena, saw Megan's review: after-hours repair, then somebody on your team called "
     "hours later to check in. That's a person doing the follow-up by hand. I built a quick "
     "demo off your website: it picks up when nobody can, day or night, and books the job. "
     "Want to try and break it?", "D-li-P2"),
    ("Hi Dave, Ross's review from July says he called after hours and Raymond came out past "
     "10pm. So somebody at Kestrel's picking up at 10 at night. I trained a demo AI setter "
     "on your website that takes those calls 24/7 and books the job. Want to try and break "
     "it?", "C-li-P1"),
    ("Hi Evan, Patricia's review says she called at 9 pm and you had it fixed the next day. "
     "Your Facebook ad's live too, so the 9 pm calls keep coming. I built a quick demo off "
     "your website: it picks up when nobody can, day or night, and books the job. Want to "
     "try and break it?", "C-li-P2"),
]
for i, (text, var) in enumerate(GOLD_LI):
    case(f"gold LinkedIn note {i + 1} passes", li(text, var, entry=i + 1), True)

GOLD_FB = [
    ("Hey Abe, saw Monica's review from last month: called Clearway, had a quote the same "
     "day. Somebody's picking up fast over there.\n\nI trained a demo AI setter on your "
     "website. It answers your calls and texts in about five seconds, 24/7, and books the "
     "job straight into your calendar. Want to try and break it? Call it, text it, throw it "
     "your weirdest customer.", "D-fb-P1"),
    ("Hey Walter and Linda, saw you're hiring an HVAC Office Manager, and Google has the "
     "office at 8 to 4 weekdays, closed weekends. So every call after 4 is landing "
     "somewhere.\n\nI trained a demo AI setter on your website: it answers calls and texts "
     "in about five seconds, 24/7, and books the job straight into your calendar. Want to "
     "try and break it? Call it, text it, throw it your weirdest customer.", "A-fb-P1"),
]
for i, (text, var) in enumerate(GOLD_FB):
    case(f"gold Facebook note {i + 1} passes", fb(text, var, entry=7 + i), True)

case("the generic note returned on 2026-09-09 still fails",
     li("Hi Dave, saw Atlanta Kestrel Air's June 2 Facebook ads. I went ahead and trained a "
        "demo AI setter on your website. It answers your calls and texts in about five "
        "seconds, 24/7, and books the job straight into your calendar. Want me to send it "
        "over?"), False, "the dare is missing")
case("the robotic note returned on 2026-09-09 still fails",
     li('Hi Dave, Ross\'s 2-month-old review says he called after hours and "Raymond came '
        'out after 10pm" to fix his AC. I trained a demo AI setter on your website: answers '
        'calls and texts in about five seconds, 24/7, books the job into your calendar. '
        'Want to try and break it?'), False, "N-month-old")
case("a P1 row without the P1 line fails",
     li("Hi Mike, Dana's review from July says she waited two days. That's the call this "
        "catches. I built a quick demo off your website: it picks up when nobody can. Want "
        "to try and break it?", "C-li-P1"), False, "P1 row without the P1 line")
case("an em dash still fails",
     li("Hi Grant, saw Kimberly's review from June \u2014 you called her back yourself. So "
        "you're the one on the phone. I trained a demo AI setter on your website that takes "
        "those calls 24/7 and books the job. Want to try and break it?"), False, "em or en dash")

# ------------------------------------------------------ N1 is retired (2026-09-22, option A)
# The two notes Zalo read on 2026-09-12. A connection request carries no note now, so the arm
# has nothing left to measure, and both notes fail as retired on any channel.
N1_A = ("Hi Mike, Dana's review from July says she left two messages before anyone called "
        "her back. That's the call this catches. Mind if I ask you something about it?")
N1_B = ("Hi Rachel, Google has the office closed Sundays and your site's promising emergency "
        "service any time. So somebody's phone is buzzing on a Sunday. Mind if I ask you "
        "something about it?")
case("N1 note A now fails as retired", li(N1_A, "D-li-N1"), False, "N1 was retired 2026-09-22")
case("N1 note B now fails as retired", li(N1_B, "D-li-N1", entry=2), False, "N1 was retired")
case("the reserved C-li-N1 id fails as retired too", li(N1_A, "C-li-N1"), False, "retired")
case("an N1 id on facebook fails as retired", fb(N1_A, "D-fb-N1"), False, "retired")

# ------------------------------------------ the LinkedIn delivered lanes, O1 and I1 (2026-09-12)
# An open profile message or an InMail is a DM and carries the control shape. Since 2026-09-22
# so is the one message after an accepted connection (P1 or P2), and all three take 420.
DM_O1 = ("Hi Mike, Dana's July review says she left two messages before anyone called her back. "
         "Missed calls are the one thing an HVAC shop can't see on its own dashboard.\n\n"
         "I trained a demo AI setter on your website: it answers calls and texts in about five "
         "seconds, 24/7, and books the job straight into your calendar. Want to try and break "
         "it? Call it, text it, throw it your weirdest customer.")
case("an O1 open profile DM under 420 dated 2026-10-03 passes: history before the retirement",
     li(DM_O1, "D-li-O1"), True, day="2026-10-03")
case("an I1 InMail under 420 dated 2026-10-03 passes: history before the retirement",
     li(DM_O1, "A-li-I1"), True, day="2026-10-03")
case("the same text as the P1 message after the accept passes: LinkedIn is 420 now",
     li(DM_O1, "D-li-P1"), True)
case("an O1 id on facebook fails the lane lock",
     fb(DM_O1, "D-fb-O1"), False, "the O1 lane is linkedin only")

# ------------------------------------- O1 and I1 retired as cold first touches (Zalo, 2026-10-04)
# "Lets do the same with linkedin, lets send connection request without a note first." From
# 2026-10-04 every LinkedIn prospect gets a note-less connection request and the one message
# after the accept. The two lanes that messaged a stranger are refused per note, like N1, and
# only from that day: the rows sent before it stay valid history.
case("an O1 open profile message dated 2026-10-04 is refused as retired",
     li(DM_O1, "D-li-O1"), False, "open profile message lane (O1) was retired", day="2026-10-04")
case("an I1 InMail dated 2026-10-04 is refused as retired",
     li(DM_O1, "A-li-I1"), False, "InMail lane (I1) was retired", day="2026-10-04")
case("an O1 open profile message linted today is refused as retired",
     li(DM_O1, "C-li-O1"), False, "open profile message lane (O1) was retired")
case("an I1 InMail linted today is refused as retired",
     li(DM_O1, "A-li-I1"), False, "InMail lane (I1) was retired")
case("an O1 dated later than 2026-10-04 is refused too",
     li(DM_O1, "D-li-O1"), False, "retired as a cold first touch", day="2026-11-01")
case("the P1 message after the accept is not touched by the lane retirement",
     li(DM_O1, "D-li-P1"), True, day="2026-10-04")
case("a LinkedIn message over 420 fails",
     li(DM_O1.replace("Call it, text it,", "Call it, text it, ring it twice at midnight, "
                      "text it from the truck, call it from a roof, then call it again,"), "D-li-P1"),
     False, "over the linkedin limit 420")

# ------------------------------------------ the J arm, trade joke, ONE message (2026-09-22)
SETUP, PUNCH = lint.APPROVED_JOKES[0]
ASK1 = ("Alright Mike, real question and then I'll leave the jokes alone. Would you be open "
        "to talking about the calls that come in after you close?")
ASK2 = ("Okay Mike, that's my one joke of the day. Mind if I ask you something about the "
        "calls that come in after you close?")
J1_MSG = f"{SETUP} {PUNCH} {ASK1}"
J2_MSG = f"{SETUP} {PUNCH} {ASK2}"
case("a J1 joke message, setup punchline and ask on one line, passes", fb(J1_MSG, "D-fb-J1"), True)
case("a J2 joke message passes", fb(J2_MSG, "D-fb-J2"), True)
for i in range(len(lint.APPROVED_JOKES)):
    for arm in ("J1", "J2"):
        case(f"approved joke {i + 1} as one {arm} message passes",
             fb(jtext(i, arm), f"D-fb-{arm}"), True)
# Zalo's screenshot, 2026-09-22: the three bubbles one prospect got on 2026-09-14, as they went.
TERESA = ["My AC and I are fighting again.", "Now it's giving me the cold shoulder.",
          "Alright Teresa, real question and then I'll leave the jokes alone. Would you be "
          "open to talking about the calls that come in after you close?"]
case("the Teresa setup alone fails: a bubble is not a message",
     fb(TERESA[0], "D-fb-J1"), False, "not an approved joke")
case("the Teresa punchline alone fails", fb(TERESA[1], "D-fb-J1"), False, "not an approved joke")
case("the Teresa ask alone fails", fb(TERESA[2], "D-fb-J1"), False, "not an approved joke")
case("the three Teresa bubbles as ONE message pass", fb(" ".join(TERESA), "D-fb-J1"), True)
case("the joke with no ask fails",
     fb(f"{SETUP} {PUNCH}", "D-fb-J1"), False, "not followed by the fixed J1 ask")
case("the joke and the ask on two lines fail: Enter would send the first line alone",
     fb(f"{SETUP} {PUNCH}\n{ASK1}", "D-fb-J1"), False, "a line break in a joke message")
case("a joke message with a part field fails, whatever the part says",
     fb(J1_MSG, "D-fb-J1", part="setup"), False, "a 'part' field")
case("an unapproved joke fails",
     fb(f"Why did the HVAC guy cross the road? To get to the other vent. {ASK1}", "D-fb-J1"),
     False, "not an approved joke")
case("a greeting before the joke fails",
     fb(f"Hey Mike, why don't ducts keep secrets? {PUNCH} {ASK1}", "D-fb-J1"),
     False, "a greeting before the joke")
case("a digit in a joke message fails",
     fb(jtext(2).replace("Only one with", "Only 1 with"), "D-fb-J1"), False, "a digit")
case("the J1 ask on a J2 row fails", fb(J1_MSG, "D-fb-J2"), False, "the fixed J2 ask")
case("a joke message carrying the pitch fails",
     fb(f"{SETUP} {PUNCH} Alright Mike, I trained a demo AI setter on your website. Would you "
        "be open to talking about the calls that come in after you close?", "D-fb-J1"),
     False, "a pitch line in a joke note")
case("a joke message carrying the dare fails",
     fb(f"{J1_MSG} Want to try and break it?", "D-fb-J1"), False, "the dare is in a joke note")

# ------------------------------------------------------------------------- family plumbing
case("an unrecognised variant family fails loudly",
     li(GOLD_LI[0][0], "C-li-P9"), False, "unrecognised variant family")
case("an empty variant fails loudly", li(GOLD_LI[0][0], ""), False, "unrecognised variant family")
case("a link fails on any family", fb(J1_MSG[:-1] + " https://blackumbrella.app?", "D-fb-J1"),
     False, "a link")
case("an unfilled token fails",
     li(GOLD_LI[0][0].replace("Hi Grant", "Hi [First]"), "C-li-P1"), False, "an unfilled token")

# ------------------------------------------------------------------------- batch level
full_batch = ([li(t, v, entry=i + 1) for i, (t, v) in enumerate(GOLD_LI)]
              + [fb(t, v, entry=7 + i) for i, (t, v) in enumerate(GOLD_FB)]
              + jrow(9, 0, "D-fb-J1", "Al") + jrow(10, 3, "D-fb-J2", "Bo"))
out = batch_case("a mixed batch of control and joke messages is ALL PASS", full_batch, 0)
if "ALL PASS" not in out or "One message rule checked" not in out:
    FAILURES.append(f"mixed batch: expected ALL PASS with the history checked, got:\n{out}")

same = ("Hi {n}, {r}'s review says he called after hours and somebody came out past 10pm. "
        "So you're picking up at night. I trained a demo AI setter on your website that "
        "takes those calls 24/7 and books the job. Want to try and break it?")
out = batch_case("three identical openers in a batch of four still trip the diversity cap",
                 [li(same.format(n=n, r=r), "C-li-P1", entry=i + 1) for i, (n, r) in
                  enumerate([("Al", "Ross"), ("Bo", "Dana"), ("Cy", "Eve")])]
                 + [li(GOLD_LI[1][0], "D-li-P1", entry=4)], 1)
if "open the same way" not in out:
    FAILURES.append(f"diversity cap: wrong message:\n{out}")

out = batch_case("a joke message is an opener like any other message",
                 [li(same.format(n="Al", r="Ross"), "C-li-P1", entry=1),
                  li(same.format(n="Bo", r="Dana"), "C-li-P1", entry=2),
                  li(same.format(n="Cy", r="Eve"), "C-li-P1", entry=3)]
                 + jrow(4, 0, "D-fb-J1", "Di"), 1)
if "open the same way" not in out:
    FAILURES.append(f"diversity with a joke message: expected the cap to trip on 3 of 4:\n{out}")

case("a stray part field on a control note fails on sight",
     dict(li(same.format(n="Al", r="Ross"), "C-li-P1"), part="ask"), False, "a 'part' field")

# ------------------------------------------ the retired multi part machinery (2026-09-22)
# The 2026-09-12 audit of 184db72 built a continuation marker so an interrupted three bubble
# joke could be finished in a later batch. Every shape it accepted is a second or third
# message to a prospect who has not replied, so every one of them is now refused.
out = batch_case("the old fresh three bubble joke entry fails the batch",
                 [fb(SETUP, "D-fb-J1", entry=11, part="setup"),
                  fb(PUNCH, "D-fb-J1", entry=11, part="punchline"),
                  fb(ASK1, "D-fb-J1", entry=11, part="ask")], 1)
if "entry 11 carries 3 notes" not in out:
    FAILURES.append(f"three bubble entry: wrong message:\n{out}")

out = batch_case("the old ask only continuation fails",
                 [fb(ASK1, "D-fb-J1", entry=11, part="ask",
                     sent_parts=["setup", "punchline"], joke_setup=SETUP)], 1)
if "a 'sent_parts' field" not in out or "a 'joke_setup' field" not in out:
    FAILURES.append(f"ask only continuation: wrong message:\n{out}")

out = batch_case("the old punchline plus ask continuation fails",
                 [fb(PUNCH, "D-fb-J1", entry=11, part="punchline",
                     sent_parts=["setup"], joke_setup=SETUP),
                  fb(ASK1, "D-fb-J1", entry=11, part="ask",
                     sent_parts=["setup"], joke_setup=SETUP)], 1)
if "entry 11 carries 2 notes" not in out:
    FAILURES.append(f"two part continuation: wrong message:\n{out}")

case("a continuation marker on a control note fails",
     dict(li(GOLD_LI[0][0], "C-li-P1"), sent_parts=["setup"]), False, "a 'sent_parts' field")
case("a joke_setup on a control note fails",
     dict(li(GOLD_LI[0][0], "C-li-P1"), joke_setup=SETUP), False, "a 'joke_setup' field")

# The joke row cap survives the rewrite: six approved jokes against a Facebook day still
# means repeats, and no joke goes to more than 4 rows in one day.
cap_ok = (jrow(1, 0, name="Al") + jrow(2, 0, name="Bo") + jrow(3, 0, name="Cy")
          + jrow(4, 0, name="Di") + jrow(5, 3, name="Ed") + jrow(6, 3, name="Fi")
          + jrow(7, 3, name="Gus") + jrow(8, 3, name="Hal"))
out = batch_case("four rows each on two jokes is at the cap and passes", cap_ok, 0)
if "ALL PASS" not in out:
    FAILURES.append(f"joke cap boundary: expected ALL PASS, got:\n{out}")

cap_trip = cap_ok + jrow(9, 0, name="Ira") + jrow(10, 3, name="Jo")
out = batch_case("five rows on one joke trips the joke row cap", cap_trip, 1)
if "cap is 4" not in out:
    FAILURES.append(f"joke row cap: wrong message:\n{out}")

# Channel and family lock. The J arm is Facebook only.
case("a joke message on linkedin fails", li(J1_MSG, "D-li-J1"), False, "the J arm is facebook only")
case("the control still runs on facebook", fb(GOLD_FB[0][0], "D-fb-P1"), True)
case("the control still runs on linkedin", li(GOLD_LI[0][0], "C-li-P1"), True)


# ============================================================== the offer law (2026-09-14)
# From research/ai-agents-sales-2026-09-12.md: what is SOLD is the outcome, an answered call
# and a booked job, never the technology as a product category. The first block is the
# conflict guard and it is the reason this section exists at all: Zalo wrote and approved
# P1_LINE himself on 2026-09-08 and it contains the words "AI setter", so a law written at
# the level of VOCABULARY would fail every note he has ever approved. The law is the FRAME.


def grp(text, variant="MIA-fg-G1", entry=1, channel="facebook_groups"):
    return {"entry": entry, "channel": channel, "variant": variant, "text": text}


case("the owner approved P1 line survives the offer law",
     li(GOLD_LI[0][0], "C-li-P1"), True)
case("the owner approved P2 line survives the offer law",
     li(GOLD_LI[3][0], "D-li-P2"), True)
case("the approved Facebook control survives the offer law",
     fb(GOLD_FB[0][0], "D-fb-P1"), True)

TECH_OPENER = ("Hi Mike, Dana's review from July says she waited two days. That's the call "
               "this catches. I help businesses with AI receptionists. I trained a demo AI "
               "setter on your website that takes those calls 24/7 and books the job. Want "
               "to try and break it?")
case("the tech as a product category fails in the opener",
     li(TECH_OPENER, "D-li-P1"), False, "the tech as a product category")
case("the reason names the frame and not the word",
     li(TECH_OPENER, "D-li-P1"), False, "Sell the outcome")
case("we build AI agents fails",
     fb("Hey Mike, saw Dana's review from July. That's the call this catches.\n\nWe build AI "
        "agents for home service. I trained a demo AI setter on your website. It answers "
        "your calls and texts in about five seconds, 24/7, and books the job straight into "
        "your calendar. Want to try and break it?", "D-fb-P1"),
     False, "'ai agent'")
case("our AI solution fails",
     fb("Hey Mike, saw Dana's review from July. That's the call this catches.\n\nOur AI "
        "solution is the thing here. I trained a demo AI setter on your website that picks "
        "up and books the job. Want to try and break it?", "D-fb-P1"),
     False, "the tech as a product category")
case("voice AI fails",
     li("Hi Mike, Dana's review from July says she waited two days. That's voice AI's whole "
        "job. I trained a demo AI setter on your website that takes those calls 24/7 and "
        "books the job. Want to try and break it?", "D-li-P1"),
     False, "'voice ai'")
case("artificial intelligence fails",
     li("Hi Mike, Dana's review from July says she waited two days. That's artificial "
        "intelligence for you. I trained a demo AI setter on your website that takes those "
        "calls 24/7 and books the job. Want to try and break it?", "D-li-P1"),
     False, "'artificial intelligence'")
case("the offer law reaches an open profile message too (read as 2026-10-03 history)",
     li("Hi Mike, Dana's July review says she waited two days. That's the call this catches. "
        "I trained a demo AI setter on your website, our AI receptionist, and it answers and "
        "books the job. Want to try and break it?", "D-li-O1"),
     False, "the tech as a product category", day="2026-10-03")
case("the offer law reaches the joke arm too",
     fb(f"{SETUP} {PUNCH} Alright Mike, real question and then I'll leave the AI receptionist "
        "jokes alone. Would you be open to talking about the calls that come in after you "
        "close?", "D-fb-J1"), False, "the tech as a product category")

# The positive half. P1_LINE and P2_LINE are fixed HEADS and their tails are drafted per row,
# so a note can carry the approved head and still stop selling an outcome.
case("a pitch note whose tail drops the booked job fails",
     li("Hi Mike, Dana's review from July says she waited two days. That's the call this "
        "catches. I trained a demo AI setter on your website that picks up 24/7. Want to "
        "try and break it?", "D-li-P1"), False, "no booked job in the offer")
case("a pitch note whose tail drops the answered call fails",
     li("Hi Mike, Dana's review from July says she waited two days. That's the call this "
        "catches. I trained a demo AI setter on your website and it books the job. Want to "
        "try and break it?", "D-li-P1"), False, "no answered call in the offer")
# Every note Zalo has approved already carries both halves, which is what makes the positive
# check a law about his own copy rather than a new constraint on it.
for i, (text, var) in enumerate(GOLD_LI + GOLD_FB):
    COUNT += 1
    low = text.lower()
    if not any(a in low for a in lint.OUTCOME_ANSWER) or not lint.OUTCOME_BOOK_RE.search(text):
        FAILURES.append(f"gold note {i + 1} does not name both halves of the outcome: {text[:60]!r}")

# ------------------------------------------------- the arithmetic bridge guard (2026-09-14)
# The bridge may hand him the SHAPE of his own math, inside what the hours or the review
# already show. It may never assert a number about his results. The lint cannot read the
# fact, so it catches an invented rate and an ROI claim outright, and a money amount or a
# percentage only when it shares a sentence with a result.
case("a money amount in a bridge fails",
     li("Hi Mike, Google has you closed at 5. That's $400 a month of calls landing in "
        "voicemail. I trained a demo AI setter on your website that takes those calls 24/7 "
        "and books the job. Want to try and break it?", "D-li-P1"),
     False, "a money amount")
case("a percentage in a bridge fails",
     li("Hi Mike, Google has you closed at 5. That's 30% of your calls dying there. I "
        "trained a demo AI setter on your website that takes those calls 24/7 and books the "
        "job. Want to try and break it?", "D-li-P1"), False, "a percentage")
case("a missed call rate we invented for him fails",
     li("Hi Mike, Google has you closed at 5. That's 12 calls a week going to voicemail. I "
        "trained a demo AI setter on your website that takes those calls 24/7 and books the "
        "job. Want to try and break it?", "D-li-P1"), False, "a rate we made up for him")
case("an ROI claim in message one fails",
     li("Hi Mike, Google has you closed at 5. One recovered job pays for the year. I "
        "trained a demo AI setter on your website that takes those calls 24/7 and books the "
        "job. Want to try and break it?", "D-li-P1"), False, "an ROI claim")
case("hours arithmetic inside the posted hours passes",
     li("Hi Mike, Google has the office closed at 5 and open at 8. So that's fifteen hours a "
        "day the phone's on somebody. I trained a demo AI setter on your website that takes "
        "those calls 24/7 and books the job. Want to try and break it?", "D-li-P1"), True)
case("counting what the review itself says passes",
     li("Hi Mike, Dana's review from July says she left two messages before anyone called "
        "back. That's two calls you already know about. I trained a demo AI setter on your "
        "website that takes those calls 24/7 and books the job. Want to try and break it?",
        "D-li-P1"), True)
case("24/7 is not a result claim", li(GOLD_LI[0][0], "C-li-P1"), True)
case("five seconds is not a result claim", fb(GOLD_FB[0][0], "D-fb-P1"), True)

# ------------------------------------------- G1, the Facebook group post (channel NOT STARTED)
G1_A = ("Be the only HVAC company in Miami whose phone gets answered after 5 pm. Mine picks "
        "up in about five seconds, day or night, and books the job into the calendar. It's "
        "sitting there right now: 305 555 0142. Want to try and break it?")
G1_B = ("Plumbers in Tampa, your phone rings at 9 on a Friday night and it's going to "
        "voicemail. Mine answers in five seconds and books the job into the calendar. Want "
        "to try and break it? Call it or text it: 813 555 0117.")
case("group post A passes", grp(G1_A), True)
case("group post B passes", grp(G1_B, entry=2), True)
case("a group post on facebook fails the channel lock",
     grp(G1_A, channel="facebook"), False, "the G1 arm is facebook_groups only")
case("a control DM on facebook_groups fails the reverse lock",
     grp(GOLD_FB[0][0], variant="D-fb-P1"), False, "takes G1 posts only")
case("a group post with no demo number fails",
     grp(G1_A.replace("305 555 0142", "the number in my bio")), False, "no demo number")
case("a group post carrying the per prospect demo claim fails",
     grp("Every HVAC shop in Miami loses the 6 pm call. I trained a demo AI setter on your "
         "website that picks up and books the job. It's live at 305 555 0142. Want to try "
         "and break it?"), False, "there is no 'your website' in a group")
case("a group post addressed to one person by name fails",
     grp("Hey Mike, your phone's going to voicemail after 5. Mine picks up in five seconds "
         "and books the job into the calendar. Try it at 305 555 0142. Want to try and "
         "break it?"), False, "not addressed to one person by name")
case("a group post addressed to the room passes",
     grp("Hey HVAC owners, your phone's going to voicemail after 5. Mine picks up in five "
         "seconds and books the job into the calendar. It's live at 305 555 0142. Want to "
         "try and break it?"), True)
case("a group post with a link fails",
     grp(G1_A + " https://blackumbrella.app"), False, "a link")
case("a group post with no dare fails",
     grp(G1_A.replace("Want to try and break it?", "Give it a go.")), False, "the dare is missing")
case("a group post that never names the booked job fails",
     grp("Be the only HVAC company in Miami whose phone gets answered after 5 pm. Mine picks "
         "up in about five seconds, day or night. It's sitting there right now: 305 555 "
         "0142. Want to try and break it?"), False, "no booked job in the offer")
case("a group post selling the tech as a category fails",
     grp("Miami HVAC owners, I've got an AI receptionist that picks up after 5 and books the "
         "job into the calendar. It's live at 305 555 0142. Want to try and break it?"),
     False, "the tech as a product category")
case("a group post over the 600 character limit fails",
     grp(G1_A + " " + G1_B + " " + G1_A), False, "over the facebook_groups limit 600")
case("a group post with no contraction fails",
     grp("Be the only HVAC company in Miami whose phone gets answered after 5 pm. Mine picks "
         "up in about five seconds, day or night, and books the job into the calendar. The "
         "number is 305 555 0142. Want to try and break it?"), False, "no contraction")

# Identical copy across groups is the saturation failure the sweep names by hand (one
# creator's post copied word for word by another). The opener diversity cap already bounds
# it, and the group family is in that population by design.
out = batch_case("five identical group posts fail the diversity cap",
                 [grp(G1_A, entry=i) for i in range(1, 6)], 1)
if "notes open the same way" not in out:
    FAILURES.append(f"identical group posts: wrong message:\n{out}")
out = batch_case("a mixed batch of two distinct group posts passes",
                 [grp(G1_A, entry=1), grp(G1_B, entry=2)], 0)
if "ALL PASS" not in out:
    FAILURES.append(f"two distinct group posts: expected ALL PASS, got:\n{out}")

case("an unknown family still fails and the message lists G1",
     li(GOLD_LI[0][0], "C-li-Z9"), False, "O1, I1 or G1")


# ================================================ the 2026-09-14 QA pass, one case per finding
# Every case below is a defect the QA audit reproduced against the live corpus, not a
# hypothetical. The two HIGH ones are false positives against copy that ALREADY WENT OUT,
# which is the failure class this lint exists to prevent, so they are guarded first.

# HIGH 1. Quoting HIS OWN advertised price is approved opener type 3, and two notes carrying
# one were sent on 2026-09-10. A flat ban on "$" failed both. Real text, from sent-log.csv.
SENT_0910_BONNIE = ("Hi Bonnie, saw your $83-off drain cleaning offer plus a free camera "
                    "inspection; Google lists a 5pm close. So somebody's got to handle the "
                    "evening calls. I trained a demo AI setter on your website that takes "
                    "those calls 24/7 and books the job. Want to try and break it?")
SENT_0910_HAROLD = ("Hi Harold, your $50 referral offer runs through Sept 30, but Google "
                    "lists a 6pm close. That's a reason to catch calls after 6. I built a "
                    "quick demo off your website: it picks up when nobody can, day or night, "
                    "and books the job. Want to try and break it?")
case("a sent note quoting his own $83 promo still passes", li(SENT_0910_BONNIE, "C-li-P1"), True)
case("a sent note quoting his own $50 promo still passes", li(SENT_0910_HAROLD, "C-li-P2"), True)
case("the specificity law's own $79 tune up example passes",
     li("Hi Mike, your $79 tune up ad's running right now, and Google says you close at 5. "
        "So that ad money keeps ringing after hours. I trained a demo AI setter on your "
        "website that takes those calls 24/7 and books the job. Want to try and break it?",
        "C-li-P1"), True)
case("a 0% interest ad quoted from his own page passes",
     li("Hi Mike, your 0% Interest For 60 Months ad's running and Google says you close at "
        "5. So that ad money keeps ringing after hours. I trained a demo AI setter on your "
        "website that takes those calls 24/7 and books the job. Want to try and break it?",
        "C-li-P1"), True)

BRIDGE = ("Hi Mike, Google has you closed at 5. %s I trained a demo AI setter on your "
          "website that takes those calls 24/7 and books the job. Want to try and break it?")
case("a money amount NEXT TO a result still fails",
     li(BRIDGE % "That's $400 a month of calls landing in voicemail.", "D-li-P1"),
     False, "a money amount next to a result")
case("8k of installs fails", li(BRIDGE % "That's 8k of installs sitting in voicemail.",
     "D-li-P1"), False, "a money amount next to a result")
case("eight grand a month of jobs fails",
     li(BRIDGE % "That's eight grand a month of jobs in voicemail.", "D-li-P1"),
     False, "a money amount next to a result")

# HIGH 2. "our ai" is inside "your air", and this is an HVAC skill: prospects.csv carries
# 3,016 businesses with "Air" in the name. Word boundaries, not substrings.
case("a note quoting 'your air conditioning' passes",
     li("Hi Dana, Julian's review says your air conditioning tech was out there past 10 on a "
        "Sunday. So somebody's picking up at 10 at night. I trained a demo AI setter on your "
        "website that takes those calls 24/7 and books the job. Want to try and break it?",
        "D-li-P1"), True)
case("a note naming 'your Air Tahoe' line passes",
     li("Hi Raymond, Google has your Air Tahoe line closing at 7 weekdays. So somebody's "
        "still getting those calls. I trained a demo AI setter on your website that takes "
        "those calls 24/7 and books the job. Want to try and break it?", "D-li-P1"), True)
case("'we do air conditioning too' is not the tech as a category",
     fb("Hey Mike, saw Dana's review from July. That's the call this catches.\n\nWe do air "
        "conditioning work ourselves, so I know the phones. I trained a demo AI setter on "
        "your website. It answers your calls and texts in about five seconds, 24/7, and "
        "books the job straight into your calendar. Want to try and break it?", "D-fb-P1"),
     True)
case("'Our AI does the rest' still fails",
     li(BRIDGE % "Our AI does the rest.", "D-li-P1"), False, "'our ai'")
case("the plural 'AI agents' still fails",
     li(BRIDGE % "We build AI agents for home service.", "D-li-P1"), False, "'ai agent'")
case("the plural 'AI receptionists' still fails",
     li(BRIDGE % "I sell AI receptionists.", "D-li-P1"), False, "the tech as a product category")

# MEDIUM 3. The invented rate has to survive the register the skill teaches, which spells
# numbers out, and the "hundreds OF calls" and one adjective shapes.
for bad in ["So that's about thirty calls a month you're missing.",
            "So that's hundreds of calls a week going to voicemail.",
            "So that's dozens of jobs every month sitting in voicemail.",
            "So that's 30 missed calls a month right there.",
            "So that's 40 calls a week."]:
    case(f"invented rate fails: {bad[:34]}", li(BRIDGE % bad, "D-li-P1"),
         False, "a rate we made up for him")
case("arithmetic on the posted hours still passes",
     li(BRIDGE % "So that's fifteen hours a day where that phone's on somebody.", "D-li-P1"), True)
case("counting what the review says still passes",
     li(BRIDGE % "That's two calls you already know about, and she's the one who wrote it "
        "down.", "D-li-P1"), True)

# MEDIUM 4. The group greeting rule: the room is not a person.
GPOST = ("%s your phone's going to voicemail after 5. Mine picks up in five seconds and "
         "books the job into the calendar. It's live at 305 555 0142. Want to try and break "
         "it?")
for head in ["Hey everyone,", "Hey folks,", "Hi all,", "Hey HVAC owners,", "Contractors,"]:
    case(f"a group post addressed to the room passes: {head}", grp(GPOST % head), True)
for head in ["Hi Mike,", "Hi Mike.", "Hey Mike and Dana,", "Mike,"]:
    case(f"a group post addressed to a person fails: {head}", grp(GPOST % head),
         False, "not addressed to one person by name")

# MEDIUM 6. The whole file diversity cap is diluted by the other channels, so it also runs
# per channel: five identical group posts inside a normal LinkedIn batch used to pass.
MIXED = [grp(G1_A, entry=i) for i in range(1, 6)] + [
    li(t, v, entry=10 + i) for i, (t, v) in enumerate(GOLD_LI)]
out = batch_case("five identical group posts inside a LinkedIn batch fail per channel", MIXED, 1)
if "on facebook_groups" not in out:
    FAILURES.append(f"mixed batch: expected a per channel diversity failure, got:\n{out}")
out = batch_case("a mixed batch with distinct group posts passes",
                 [grp(G1_A, entry=1), grp(G1_B, entry=2)] +
                 [li(t, v, entry=10 + i) for i, (t, v) in enumerate(GOLD_LI)], 0)
if "ALL PASS" not in out:
    FAILURES.append(f"mixed batch, distinct posts: expected ALL PASS, got:\n{out}")

# LOW. Channel aliases: sent-log.csv writes the short codes, and an unknown channel used to
# take LinkedIn's 300 silently.
case("the short channel code 'li' is the linkedin channel",
     {"entry": 1, "channel": "li", "variant": "C-li-P1", "text": GOLD_LI[0][0]}, True)
case("the short channel code 'fb' is the facebook channel and gets its 420",
     {"entry": 1, "channel": "fb", "variant": "D-fb-P1", "text": GOLD_FB[0][0]}, True)
case("an unrecognised channel fails instead of silently taking 300",
     {"entry": 1, "channel": "whatsapp", "variant": "C-li-P1", "text": GOLD_LI[0][0]},
     False, "unrecognised channel")

# LOW. The booking half of the outcome is a shape, not a fixed string list.
for tail in ["books it straight into your calendar", "gets the job on your calendar",
             "books you the job"]:
    case(f"the booked job reads as booked: {tail}",
         li("Hi Mike, Dana waited two days. That's the call this catches. I trained a demo "
            "AI setter on your website. It answers your calls and " + tail + ". Want to try "
            "and break it?", "D-li-P1"), True)

# LOW. The outcome check reads the OFFER, not the whole note: the fact clause used to satisfy
# it while the pitch itself was pure product speak.
case("a fact clause cannot satisfy the outcome check for the offer",
     li("Hi Dana, Dana's review says nobody answers the phone after 5 and she books the job "
        "elsewhere. So that's a lost customer. I trained a demo AI setter on your website, "
        "the same stack the big franchises run. Want to try and break it?", "D-li-P1"),
     False, "no answered call in the offer")


# ============================================ the 2026-09-14 QA pass, round two
# Round one's fixes introduced their own gaps, and a mutation run found three mechanisms
# with ZERO coverage: emptying ROOM_WORDS, cutting RESULT_NOUN down to "calls" and dropping
# the second name from BARE_NAME all left the suite green. These cases close that.

# ROOM_WORDS: addressing the room is the normal shape for a group post, and it has to be
# the ALLOWLIST doing the work, not the shape of the string.
for head in ["Hey everyone,", "Hey folks,", "Hi all,", "Hi guys,", "Hey team,",
             "Alright,", "Okay,", "Look,", "Honestly,", "Hey Tampa,", "Hey Miami,",
             "Plumbers,", "Contractors,", "Morning,"]:
    case(f"the room is not a person: {head}", grp(GPOST % head), True)
for head in ["Hi Dana,", "Hey Dana and Mike,", "Dana,", "Dana and Mike,", "Morning Dana,",
             "Hello Dana."]:
    case(f"a person is a person: {head}", grp(GPOST % head),
         False, "not addressed to one person by name")

# RESULT_NOUN: one case per noun class, because the sentence scoping is only as good as
# this list and a mutation cutting it to "calls" survived the suite.
for noun, claim in [("callers", "Thirty percent of your callers hang up before anyone picks up."),
                    ("business", "That turns into $30,000 of business a year for you."),
                    ("work", "That's $25,000 of work you never see."),
                    ("appointments", "Those are $8,000 of appointments going to the next guy."),
                    ("table", "You're leaving $40,000 on the table every year."),
                    ("door", "Roughly 12k a month walks past your front door."),
                    ("clients", "That's 40% of your clients calling somebody else."),
                    ("voicemail", "That's $8,000 of installs sitting in voicemail.")]:
    case(f"an invented result claim on {noun!r} fails", li(BRIDGE % claim, "D-li-P1"),
         False, "next to a result")
case("a spelled out percentage is still a percentage",
     li(BRIDGE % "Thirty percent of your callers give up.", "D-li-P1"),
     False, "a percentage next to a result")

# F-6: the group post's offer is everything after its opener, so a quoted review in the
# opener cannot satisfy the outcome check. Same bug that was fixed for the pitch family.
case("a review quoted in a group post opener cannot satisfy the offer",
     grp("Plumbers in Tampa, the Google review says nobody answers the phone after 5 and she "
         "books the job somewhere else. Mine is a front desk that never sleeps. It's at 813 "
         "555 0117. Want to try and break it?", "TPA-fg-G1"),
     False, "no answered call in the offer")

# F-5: linkedin_dm is the limit the O1 and I1 lanes borrow, not a channel a note may declare.
# Declaring it bought a 420 character invitation note.
LONG_INVITE = ("Hi Mike, Dana's review from July says she left two messages before anyone "
               "called her back and the same thing happened to her neighbour that week on a "
               "Sunday night. That's the call this catches every time. I trained a demo AI "
               "setter on your website that takes those calls 24/7 and books the job. Want "
               "to try and break it? Call it, text it, throw it your weirdest customer.")
# 2026-09-22: there is no invitation note any more (option A), so the same text is the one
# LinkedIn message after the accept and takes the 420 DM limit.
case("a LinkedIn message between 300 and 420 passes now that there is no invitation note",
     li(LONG_INVITE, "C-li-P1"), True)
case("declaring the internal linkedin_dm limit as a channel fails",
     {"entry": 1, "channel": "linkedin_dm", "variant": "C-li-P1", "text": LONG_INVITE},
     False, "unrecognised channel")

# F-8: the answered half has to match the passive, which is how the offer law's own
# replacement column phrases it.
case("'your phone gets answered' reads as the answered call",
     li("Hi Mike, Dana waited two days. That's the call this catches. I trained a demo AI "
        "setter on your website: your phone gets answered after 5 and it books the job. "
        "Want to try and break it?", "D-li-P1"), True)
case("'schedules the job' reads as the booked job",
     li("Hi Mike, Dana waited two days. That's the call this catches. I trained a demo AI "
        "setter on your website that answers the phone and schedules the job. Want to try "
        "and break it?", "D-li-P1"), True)

# F-4: BANNED is the list common() reads, so appending to it has to work. A plain phrase
# gets substring matching; a tech phrase gets word boundaries.
COUNT += 1
if "ai receptionist" not in lint.BANNED or "leverage" not in lint.BANNED:
    FAILURES.append("BANNED no longer carries both halves of the ban list")
COUNT += 1
if lint.TECH_SET != set(lint.TECH_AS_CATEGORY):
    FAILURES.append("TECH_SET has drifted from TECH_AS_CATEGORY")

# F-7: the diversity buckets and check() have to normalise the channel the same way, or an
# omitted channel key splits one population in two and hides a saturation.
# Four byte identical LinkedIn openers, two of them with the `channel` key omitted, beside
# five distinct Facebook openers. The whole file cap is 5 and 4 is under it, so only the per
# channel pass can see this; when the omitted key bucketed separately it split 4 into 2 and
# 2 and the saturation disappeared entirely.
NOCH = [{"entry": i, "variant": "C-li-P1", "text": GOLD_LI[0][0]} for i in (1, 2)]
WITHCH = [li(GOLD_LI[0][0], "C-li-P1", entry=i) for i in (3, 4)]
OTHER = [fb(t, "D-fb-" + v[-2:], entry=20 + i) for i, (t, v) in enumerate(GOLD_LI[1:])]
out = batch_case("an omitted channel key does not split the diversity population",
                 NOCH + WITHCH + OTHER, 1)
if "on linkedin" not in out:
    FAILURES.append(f"omitted channel key: expected the linkedin population to fail, got:\n{out}")
COUNT += 1
if lint.note_channel({}) != "linkedin" or lint.note_channel({"channel": "LI"}) != "linkedin":
    FAILURES.append("note_channel does not normalise a missing or upper case channel")

# ================================ the one message rule, per note (Zalo, 2026-09-22)
# Refusal 2: a bump, a takeaway or a continuation, whatever the batch calls it.
for kind in ["bump", "bump1", "bump2", "takeaway", "continuation", "followup", "follow_up"]:
    case(f"kind {kind!r} fails", fb(GOLD_FB[0][0], "D-fb-P1", kind=kind), False, f"kind {kind!r}")
for stage in ["BUMP1", "BUMP2", "SENT_CONT", "bump2"]:
    case(f"stage {stage!r} fails", fb(GOLD_FB[0][0], "D-fb-P1", stage=stage), False,
         f"stage {stage!r}")
case("stage SENT is the one message and passes", fb(GOLD_FB[0][0], "D-fb-P1", stage="SENT"), True)
case("kind message said out loud passes", fb(GOLD_FB[0][0], "D-fb-P1", kind="message"), True)
for phrase in ["Last one from me, Grant.", "Just following up on this.",
               "Following up on my note.", "Bumping this up.",
               "In case you missed my last message.", "Circling back on this."]:
    case(f"the follow up phrase fails in any note: {phrase}",
         li(phrase + " " + GOLD_LI[0][0], "C-li-P1"), False, "banned phrase")

# Connection requests: LinkedIn only, NO note (option A, Zalo, 2026-09-22 about 17:10 ET).
case("a connect entry with no text passes", li("", "D-li-P1", kind="connect"), True)
case("a connect entry with the text key missing passes",
     {"entry": 1, "channel": "linkedin", "variant": "D-li-P2", "kind": "connect"}, True)
case("a connect entry with a whitespace only text passes: nothing is typed",
     li("   ", "D-li-P1", kind="connect"), True)
case("a connect entry carrying a note fails",
     li("Hi Rae, saw the Sunday review. Mind if I connect?", "D-li-P1", kind="connect"),
     False, "a connection note")
case("a connect entry carrying the old control note fails",
     li(GOLD_LI[0][0], "C-li-P1", kind="connect"), False, "a connection note")
case("a connect entry on facebook fails",
     fb("", "D-fb-P1", kind="connect"), False, "connection requests are LinkedIn only")
case("a connect entry naming the O1 lane fails",
     li("", "D-li-O1", kind="connect"), False, "<tier>-li-P1 or <tier>-li-P2")
case("a connect entry naming the retired N1 fails",
     li("", "D-li-N1", kind="connect"), False, "<tier>-li-P1 or <tier>-li-P2")

# Friend requests: Facebook only, NOTHING typed (Zalo, 2026-10-04: "Lets add the send friend
# request first rule then"; an entry of their own since the requests only restart, 2026-10-05).
case("a friend entry with no text passes", fb("", "D-fb-J1", kind="friend"), True)
case("a friend entry with the text key missing passes",
     {"entry": 1, "channel": "facebook", "variant": "D-fb-J2", "kind": "friend"}, True)
case("a friend entry with a whitespace only text passes: nothing is typed",
     fb("   ", "C-fb-P1", kind="friend"), True)
for var in ["D-fb-J1", "D-fb-J2", "A-fb-P1", "C-fb-P2"]:
    case(f"a friend entry naming {var} for its accepted thread passes",
         fb("", var, kind="friend"), True)
case("a friend entry on the short channel code fb passes",
     {"entry": 1, "channel": "fb", "variant": "D-fb-J1", "kind": "friend", "text": ""}, True)
case("a friend entry carrying a note fails",
     fb("Hey Mike, saw your truck on 9th. Mind if I add you?", "D-fb-P1", kind="friend"),
     False, "a note on a friend request")
case("a friend entry carrying the approved joke message fails: the message waits for the accept",
     fb(jtext(0, "J1", "Mike"), "D-fb-J1", kind="friend"), False, "a note on a friend request")
case("a friend entry on linkedin fails",
     li("", "D-li-P1", kind="friend"), False, "friend requests are Facebook only")
case("a friend entry on instagram fails",
     {"entry": 1, "channel": "instagram", "variant": "D-ig-P1", "kind": "friend", "text": ""},
     False, "friend requests are Facebook only")
case("a friend entry naming the O1 lane fails",
     fb("", "D-fb-O1", kind="friend"), False, "the variant its accepted thread will carry")
case("a friend entry naming the group post family fails",
     fb("", "MIA-fg-G1", kind="friend"), False, "the variant its accepted thread will carry")
case("a friend entry with no variant fails",
     fb("", "", kind="friend"), False, "the variant its accepted thread will carry")
case("stage FRIEND on a friend entry passes", fb("", "D-fb-J1", kind="friend", stage="FRIEND"), True)
case("stage SENT on a friend entry fails: nothing was sent",
     fb("", "D-fb-J1", kind="friend", stage="SENT"), False, "on a friend entry")
case("stage FRIEND on a message fails: a message is never logged as a request",
     fb(GOLD_FB[0][0], "D-fb-P1", stage="FRIEND"), False, "FRIEND is the sent-log.csv stage of a friend request")
case("stage FRIEND on a connect entry fails",
     li("", "D-li-P1", kind="connect", stage="FRIEND"), False, "on a connect entry")
case("the refusal of an unknown kind names all three kinds",
     fb(GOLD_FB[0][0], "D-fb-P1", kind="poke"), False, "'message', 'connect' and 'friend'")

# ================================ the one message rule, batch and history (2026-09-22)
# Refusals 1 and 3 against a small pipeline and log. `stage` column order is the real one.
PIPE = [
    "fresh1,Fixture Air,Miami,D,fb,,Mike,FOUND,,,D-fb-J1,,,,0,",
    "sent1,Fixture Drains,Miami,D,fb,,Teresa,SENT,2026-09-22,,D-fb-J1,,,,1,",
    "cold1,Fixture Pipes,Houston,D,fb,,Frank,COLD,2026-09-15,,D-fb-J2,,,,1,",
    "rep1,Fixture Flow,Tampa,D,fb,,Heather,REPLIED,2026-09-15,,D-fb-J2,,,,1,",
    "dead1,Fixture Stop,Tampa,D,fb,,Ron,DEAD,2026-09-15,,D-fb-P1,,,,1,",
    "touched1,Fixture Legacy,Tampa,D,fb,,Lee,FOUND,,,D-fb-P1,,,,1,",
    "noted1,Fixture Ducts,Phoenix,C,li,,Bonnie,FOUND,,,C-li-P1,,,,0,",
    "bare1,Fixture Plumbing,Tampa,C,li,,Grant,FOUND,,,C-li-P1,,,,0,connection_request: accepted 2026-09-25",
    "friend1,Fixture Cooling,Orlando,D,fb,,Dan,FOUND,,,D-fb-P2,,,,0,friend_request: accepted 2026-09-20",
    "nochan1,Fixture Nowhere,Miami,D,li,,Pat,NO_CHANNEL,2026-09-14,,D-li-O1,,,,1,",
    # The connect first rule (Zalo, 2026-10-04): requests sent and not accepted, a marker
    # with no request behind it, an owner who already was Zalo's friend, and Instagram, which
    # the rule does not touch.
    "fpend1,Fixture Heat,Orlando,D,fb,,Gus,FOUND,,,D-fb-J1,,,,0,friend_request: pending 2026-10-01",
    "fnotver1,Fixture Breeze,Tampa,D,fb,,Ivy,FOUND,,,D-fb-P1,,,,0,friend_request: not verified accepted 2026-10-02",
    "already1,Fixture Comfort,Miami,D,fb,,Jo,FOUND,,,D-fb-P1,,,,0,friend_request: already_friends",
    "cpend1,Fixture Mechanical,Dallas,D,li,,Kim,FOUND,,,D-li-P1,,,,0,connection_request: pending 2026-10-01",
    "cnolog1,Fixture Service,Austin,D,li,,Lou,FOUND,,,D-li-P1,,,,0,connection_request: accepted 2026-10-02",
    "igfresh1,Fixture Supply,Miami,D,ig,,Max,FOUND,,,D-ig-P1,,,,0,",
    # The 2026-10-04 QA pass: only the LAST verdict counts, the colon is required, and an
    # accept needs a real date inside the request's life. Each row below passed the first cut.
    "fplace1,Fixture Quote,Miami,D,fb,,Ned,FOUND,,,D-fb-J1,,,,0,friend_request: pending 2026-10-01 | then write friend_request: accepted YYYY-MM-DD the day a session sees it",
    "flater1,Fixture Later,Miami,D,fb,,Oli,FOUND,,,D-fb-J1,,,,0,friend_request: accepted 2026-10-02 | friend_request: pending 2026-10-03 Cancel Request visible again",
    "fneg1,Fixture Negative,Miami,D,fb,,Pam,FOUND,,,D-fb-J1,,,,0,friend_request accepted: no",
    "fearly1,Fixture Early,Miami,D,fb,,Quin,FOUND,,,D-fb-J1,,,,0,friend_request: accepted 2026-09-01",
    "ffuture1,Fixture Future,Miami,D,fb,,Rex,FOUND,,,D-fb-J1,,,,0,friend_request: accepted 2099-01-01",
    "fthen1,Fixture Then,Miami,D,fb,,Sid,FOUND,,,D-fb-J1,,,,0,friend_request: pending 2026-10-01 | friend_request: accepted 2026-10-03",
    "cplace1,Fixture Template,Dallas,D,li,,Tia,FOUND,,,D-li-P1,,,,0,connection_request: pending 2026-10-01 | write connection_request: accepted YYYY-MM-DD after the accept",
]
LOG = [
    '2026-09-22 10:00,fb,sent1,u,SENT,aa,My AC,D-fb-J1,joke,"My AC and I are fighting again."',
    '2026-09-22 10:03,fb,sent1,u,SENT_CONT,dd,Now it,D-fb-J1,joke,"Now it\'s giving me the cold shoulder."',
    '2026-09-10 16:21,li,noted1,u,CONNECT,bb,Hi Bonnie,C-li-P1,review,"Hi Bonnie, the note text"',
    '2026-09-23 09:00,li,bare1,u,CONNECT,,,C-li-P1,,',
    '2026-09-14 09:10,fb,friend1,u,FRIEND,,,D-fb-P2,,',
    '2026-09-14 12:00,li,nochan1,u,SENT,cc,Hi Pat,D-li-O1,review,"Hi Pat, the message"',
    '2026-10-01 09:00,fb,fpend1,u,FRIEND,,,D-fb-J1,,',
    '2026-10-02 09:00,fb,fnotver1,u,FRIEND,,,D-fb-P1,,',
    '2026-10-01 09:05,li,cpend1,u,CONNECT,,,D-li-P1,,',
    '2026-10-01 09:10,fb,fplace1,u,FRIEND,,,D-fb-J1,,',
    '2026-10-01 09:11,fb,flater1,u,FRIEND,,,D-fb-J1,,',
    '2026-10-01 09:12,fb,fneg1,u,FRIEND,,,D-fb-J1,,',
    '2026-10-01 09:13,fb,fearly1,u,FRIEND,,,D-fb-J1,,',
    '2026-10-01 09:14,fb,ffuture1,u,FRIEND,,,D-fb-J1,,',
    '2026-10-01 09:15,fb,fthen1,u,FRIEND,,,D-fb-J1,,',
    '2026-10-01 09:16,li,cplace1,u,CONNECT,,,D-li-P1,,',
]


def hb(name, notes, want_exit, *want, extra=()):
    out = batch_case(name, notes, want_exit, pipeline=PIPE, log=LOG, autofill=False, extra=extra,
                     known=["prospectsonly1"])
    for w in want:
        if w not in out:
            FAILURES.append(f"{name}: expected {w!r} in:\n{out}")
    return out


J_FRESH = jtext(1, "J1", "Mike")
hb("a single joke message to a fresh prospect dated 2026-10-03 is judged by its day: DATED PASS",
   [fb(J_FRESH, "D-fb-J1", prospect_id="fresh1")], 2, "DATED PASS", "as of 2026-10-03",
   extra=["--date", "2026-10-03"])
out = hb("a dated pass never prints ALL PASS",
         [fb(J_FRESH, "D-fb-J1", prospect_id="fresh1")], 2, "Not a send gate",
         extra=["--date", "2026-10-03"])
if "ALL PASS" in out:
    FAILURES.append(f"--date printed ALL PASS:\n{out}")
hb("a prospect in prospects.csv and not in the pipeline yet passes its connection request",
   [li("", "D-li-P1", kind="connect", prospect_id="prospectsonly1")], 0, "ALL PASS",
   "One message rule checked", "Request first rule checked")
hb("an id the folder does not know is refused, not read as a fresh prospect",
   [fb(J_FRESH, "D-fb-J1", prospect_id="brandnew")], 1, "is in neither pipeline.csv nor prospects.csv")
hb("a real id with one character dropped is refused (2026-09-22 QA repro)",
   [fb(J_FRESH, "D-fb-J1", prospect_id="sent")], 1, "is in neither pipeline.csv nor prospects.csv")
hb("a real id with the owner's name appended is refused",
   [fb(J_FRESH, "D-fb-J1", prospect_id="sent1 (Teresa)")], 1, "is in neither pipeline.csv nor prospects.csv")
hb("the one message after a note-less connection is accepted passes (option A)",
   [li(GOLD_LI[0][0], "C-li-P1", prospect_id="bare1")], 0, "ALL PASS")
hb("the one message after an accepted friend request passes",
   [fb(GOLD_FB[0][0], "D-fb-P1", prospect_id="friend1")], 0, "ALL PASS")
hb("a connect entry with no note to a fresh prospect passes",
   [li("", "D-li-P1", kind="connect", prospect_id="fresh1")], 0, "ALL PASS")

# ---------------------------------------- the connect first rule (Zalo, 2026-10-04)
# "Lets add the send friend request first rule then" and "lets send connection request
# without a note first". A message on Facebook goes only into an accepted friend thread, and
# on LinkedIn only after an accepted note-less connection request.
hb("a Facebook message to a fresh prospect with no friend request is refused",
   [fb(J_FRESH, "D-fb-J1", prospect_id="fresh1")], 1, "has no FRIEND row in sent-log.csv",
   "request first, message after the accept (Zalo, 2026-10-04)")
hb("a Facebook control message to a prospects.csv only id is refused the same way",
   [fb(GOLD_FB[0][0], "D-fb-P1", prospect_id="prospectsonly1")], 1, "has no FRIEND row")
hb("a Facebook message while the friend request is still pending is refused",
   [fb(J_FRESH, "D-fb-J1", prospect_id="fpend1")], 1, "friend request is not accepted")
hb("'friend_request: not verified accepted' is not an accept",
   [fb(GOLD_FB[0][0], "D-fb-P1", prospect_id="fnotver1")], 1, "friend request is not accepted")
hb("a Facebook message to an owner who already was Zalo's friend passes with no FRIEND row",
   [fb(GOLD_FB[0][0], "D-fb-P1", prospect_id="already1")], 0, "ALL PASS")
hb("a joke message into an accepted friend thread passes",
   [fb(J_FRESH, "D-fb-J1", prospect_id="friend1")], 0, "ALL PASS")
hb("a LinkedIn message to a prospect with no connection request is refused",
   [li(GOLD_LI[0][0], "C-li-P1", prospect_id="fresh1")], 1, "has no note-less CONNECT row")
hb("a LinkedIn message while the connection request is still pending is refused",
   [li(GOLD_LI[0][0], "D-li-P1", prospect_id="cpend1")], 1, "connection request is not accepted")
hb("an accepted marker with no CONNECT row behind it is refused",
   [li(GOLD_LI[0][0], "D-li-P1", prospect_id="cnolog1")], 1, "has no note-less CONNECT row")
hb("an O1 open profile message is refused in a batch, even to an accepted connection",
   [li(DM_O1, "D-li-O1", prospect_id="bare1")], 1, "open profile message lane (O1) was retired")
hb("an I1 InMail to a fresh prospect is refused twice: the lane and the missing request",
   [li(DM_O1, "A-li-I1", prospect_id="fresh1")], 1, "InMail lane (I1) was retired",
   "has no note-less CONNECT row")
hb("an O1 open profile message dated 2026-10-03 is history and passes its day",
   [li(DM_O1, "D-li-O1", prospect_id="fresh1")], 2, "DATED PASS", extra=["--date", "2026-10-03"])
hb("a pre 2026-10-04 O1 row in the log is still that prospect's one message: no request after it",
   [li("", "D-li-P1", kind="connect", prospect_id="nochan1")], 1,
   "prospect nochan1 already got its one message (SENT 2026-09-14 12:00 on li)")
# The 2026-10-04 QA pass (HIGH): the first cut matched the label anywhere in the notes, so the
# note written into the nine leftover rows, which QUOTED the marker as an instruction, read
# as an accept. Only the last verdict counts, and an accept needs a real date.
hb("an instruction that quotes 'friend_request: accepted YYYY-MM-DD' is not an accept",
   [fb(J_FRESH, "D-fb-J1", prospect_id="fplace1")], 1, "has no real date")
hb("a later 'friend_request: pending' overrides an earlier accept",
   [fb(J_FRESH, "D-fb-J1", prospect_id="flater1")], 1, "the last friend_request verdict in the pipeline notes is 'pending'")
hb("'friend_request accepted: no' is not an accept: the colon follows the label",
   [fb(J_FRESH, "D-fb-J1", prospect_id="fneg1")], 1, "carry no friend_request: verdict")
hb("an accept dated before the friend request went out is refused",
   [fb(J_FRESH, "D-fb-J1", prospect_id="fearly1")], 1, "before the request went out on 2026-10-01")
hb("an accept dated after the day the batch is linted is refused",
   [fb(J_FRESH, "D-fb-J1", prospect_id="ffuture1")], 1, "after the day this batch is linted")
hb("pending first and accepted later passes: the last verdict is the accept",
   [fb(J_FRESH, "D-fb-J1", prospect_id="fthen1")], 0, "ALL PASS")
hb("the same quoted placeholder on LinkedIn is not an accept either",
   [li(GOLD_LI[0][0], "D-li-P1", prospect_id="cplace1")], 1, "has no real date")
COUNT += 1
for notes, want in [("friend_request: pending 2026-10-01 | friend_request: accepted 2026-10-03", ("accepted", "2026-10-03")),
                    ("friend_request: accepted YYYY-MM-DD", ("accepted", None)),
                    ("friend_request: accepted 2026-02-30", ("accepted", None)),
                    ("Friend_Request: ALREADY_FRIENDS", ("already_friends", None)),
                    ("friend_request accepted: no", (None, None)),
                    ("", (None, None))]:
    if lint.last_verdict(notes, "friend_request") != want:
        FAILURES.append(f"last_verdict({notes!r}) = {lint.last_verdict(notes, 'friend_request')}, want {want}")

hb("Instagram is not touched by the rule: a first message there still passes",
   [{"entry": 1, "channel": "instagram", "variant": "D-ig-P1", "text": GOLD_FB[0][0],
     "prospect_id": "igfresh1"}], 0, "ALL PASS")
hb("--date that is not a day fails loudly",
   [li("", "D-li-P1", kind="connect", prospect_id="fresh1")], 1, "is not YYYY-MM-DD",
   extra=["--date", "10/04/2026"])
hb("--date that is not a real day fails loudly",
   [li("", "D-li-P1", kind="connect", prospect_id="fresh1")], 1, "is not a real day",
   extra=["--date", "2026-02-30"])
hb("--date set to today is the send gate itself: ALL PASS, exit 0",
   [li("", "D-li-P1", kind="connect", prospect_id="fresh1")], 0, "ALL PASS",
   extra=["--date", lint.today_et()])
hb("a second message to a SENT prospect fails",
   [fb(jtext(3, "J2", "Teresa"), "D-fb-J2", prospect_id="sent1")], 1,
   "already got its one message", "plus 1 more")
hb("a bump to a no reply prospect fails on the kind AND on the history",
   [fb("Last one from me, Teresa. If the after hours calls are already handled, I'll leave "
       "you to it. If they aren't, you know where I am.", "D-fb-J1", kind="bump2",
       prospect_id="sent1")], 1, "kind 'bump2'", "banned phrase: 'last one from me'",
   "already got its one message")
hb("a bump given an innocent kind still fails on the history",
   [fb(jtext(4, "J1", "Teresa"), "D-fb-J1", prospect_id="sent1")], 1,
   "already got its one message")
hb("a second message on ANOTHER channel fails",
   [li(DM_O1, "D-li-O1", prospect_id="sent1")], 1, "already got its one message")
hb("a message to a COLD prospect fails",
   [fb(J_FRESH, "D-fb-J1", prospect_id="cold1")], 1, "is at COLD")
hb("a message after a connection that carried a note fails: the note was the one message",
   [li(GOLD_LI[0][0], "C-li-P1", prospect_id="noted1")], 1,
   "a connection request that carried a note")
hb("a message to a NO_CHANNEL prospect that already had its message fails",
   [fb(J_FRESH, "D-fb-J1", prospect_id="nochan1")], 1, "already got its one message")
hb("pipeline touches with an empty log still fail",
   [fb(J_FRESH, "D-fb-J1", prospect_id="touched1")], 1, "touches 1")
hb("a message to a replied prospect fails: the thread is Zalo's",
   [fb(J_FRESH, "D-fb-J1", prospect_id="rep1")], 1, "the thread is Zalo's")
hb("a message to a DEAD prospect fails",
   [fb(J_FRESH, "D-fb-J1", prospect_id="dead1")], 1, "is DEAD")
hb("a connection request to a prospect already messaged fails",
   [li("", "D-li-P1", kind="connect", prospect_id="sent1")], 1,
   "a connection request included")

# ------------------------- the requests only batch (Zalo's restart, 2026-10-05; OPEN-GAPS #10)
# A friend request is an entry now, so every refusal a message meets in the history, a friend
# request meets too, and a batch of requests with no message text at all is a normal batch.
FR = lambda pid, var="D-fb-J1", entry=1: fb("", var, entry=entry, kind="friend", prospect_id=pid)
CR = lambda pid, var="D-li-P1", entry=1: li("", var, entry=entry, kind="connect", prospect_id=pid)
hb("a friend request to a fresh FOUND prospect passes", [FR("fresh1")], 0, "ALL PASS",
   "Requests with nothing typed: 1 friend, 0 connect")
hb("a friend request to a prospect in prospects.csv only passes", [FR("prospectsonly1")], 0,
   "ALL PASS")
hb("a requests only batch passes: friend requests and connection requests, no text",
   [FR("fresh1", entry=1), CR("prospectsonly1", entry=2)], 0, "ALL PASS",
   "2 notes, 0 openers, 0 opener shapes", "2 prospects, none already messaged",
   "Requests with nothing typed: 1 friend, 1 connect")
out = hb("a message only batch still passes and does not print the request line",
         [fb(GOLD_FB[0][0], "D-fb-P1", prospect_id="friend1")], 0, "ALL PASS")
if "Requests with nothing typed" in out:
    FAILURES.append(f"a message only batch printed the request line:\n{out}")
hb("a friend request to a prospect who already got a message fails",
   [FR("sent1")], 1, "already got its one message", "a friend request included")
hb("a friend request to a COLD prospect fails", [FR("cold1", "D-fb-J2")], 1, "is at COLD")
hb("a friend request to a replied prospect fails: the thread is Zalo's",
   [FR("rep1")], 1, "the thread is Zalo's", "a friend request included")
hb("a friend request to a DEAD prospect fails", [FR("dead1")], 1, "is DEAD")
hb("a friend request to a prospect with pipeline touches fails", [FR("touched1")], 1, "touches 1")
hb("a friend request after a connection note fails: the note was the one message",
   [FR("noted1")], 1, "a connection request that carried a note", "a friend request included")
hb("a friend request after an old open profile message fails",
   [FR("nochan1")], 1, "already got its one message")
hb("a second friend request while the first is pending fails",
   [FR("fpend1")], 1, "prospect fpend1 already has a FRIEND row in sent-log.csv (2026-10-01)",
   "Never a second request")
hb("a second friend request after the first was accepted fails",
   [FR("friend1", "D-fb-P2")], 1, "already has a FRIEND row")
hb("a friend request to an owner who already is Zalo's friend fails: draft the message",
   [FR("already1", "D-fb-P1")], 1, "is already Zalo's friend")
hb("a second connection request while the first is pending fails",
   [CR("cpend1")], 1, "prospect cpend1 already has a note-less CONNECT row in sent-log.csv (2026-10-01)",
   "Never a second request")
hb("a second connection request after the first was accepted fails",
   [CR("bare1", "C-li-P1")], 1, "already has a note-less CONNECT row")
hb("a friend request to a prospect whose LinkedIn request is pending passes: the other "
   "channel's first action", [FR("cpend1")], 0, "ALL PASS")
hb("a connection request to a prospect whose friend request is pending passes the same way",
   [CR("fpend1")], 0, "ALL PASS")
hb("one prospect as a friend request and a connection request in one batch fails",
   [FR("fresh1", entry=1), CR("fresh1", entry=2)], 1, "is in 2 entries")
hb("a friend request to an id the folder does not know fails",
   [FR("brandnew")], 1, "is in neither pipeline.csv nor prospects.csv")
hb("a friend request with no prospect_id fails",
   [fb("", "D-fb-J1", kind="friend")], 1, "no prospect_id")
hb("a friend request carrying a note fails in a batch too",
   [fb("Hey Mike, mind if I add you?", "D-fb-J1", kind="friend", prospect_id="fresh1")], 1,
   "a note on a friend request")
out = hb("a requests only batch with --no-history is a copy pass, never a send gate",
         [FR("fresh1", entry=1), CR("prospectsonly1", entry=2)], 2, "COPY PASS",
         extra=["--no-history"])
if "ALL PASS" in out:
    FAILURES.append(f"a requests only batch with --no-history printed ALL PASS:\n{out}")
hb("an empty notes.json fails: a batch with nothing in it has cleared nothing",
   [], 1, "notes.json is empty")
hb("an empty notes.json fails with --no-history too", [], 1, "notes.json is empty",
   extra=["--no-history"])

# The whole life of a request, as the working folder records it: the request entry passes on
# day one; once its row is in sent-log.csv the same request is refused and so is the message;
# once a session writes the accept into the pipeline notes, the one message passes; and once
# that message is logged, nothing more passes. This is what makes a request readable on the
# day the message is owed.
TODAY = lint.today_et()
LIFE_FB = "life1,Fixture Life,Miami,D,fb,,Lia,FOUND,,,D-fb-J1,,,,0,"
LIFE_LI = "life2,Fixture Link,Miami,D,li,,Lou,FOUND,,,D-li-P1,,,,0,"
FR_ROW = "2026-10-05 09:00,fb,life1,u,FRIEND,,,D-fb-J1,,"
CR_ROW = "2026-10-05 09:05,li,life2,u,CONNECT,,,D-li-P1,,"
MSG_FB = fb(jtext(1, "J1", "Lia"), "D-fb-J1", entry=1, prospect_id="life1")
MSG_LI = li(GOLD_LI[0][0], "D-li-P1", entry=2, prospect_id="life2")


def life(name, notes, want_exit, pipeline, log, *want):
    out = batch_case(name, notes, want_exit, pipeline=pipeline, log=log, autofill=False)
    for w in want:
        if w not in out:
            FAILURES.append(f"{name}: expected {w!r} in:\n{out}")


life("life 1: both requests pass before anything is logged",
     [FR("life1", entry=1), CR("life2", entry=2)], 0, [LIFE_FB, LIFE_LI], [], "ALL PASS",
     "Requests with nothing typed: 1 friend, 1 connect")
life("life 2: the messages are refused before any request went out",
     [MSG_FB, MSG_LI], 1, [LIFE_FB, LIFE_LI], [], "has no FRIEND row", "has no note-less CONNECT row")
life("life 3: with the requests logged and pending, the messages are still refused",
     [MSG_FB, MSG_LI], 1,
     [LIFE_FB + "friend_request: pending 2026-10-05", LIFE_LI + "connection_request: pending 2026-10-05"],
     [FR_ROW, CR_ROW], "friend request is not accepted", "connection request is not accepted")
life("life 4: with the requests logged, the same requests are refused as second requests",
     [FR("life1", entry=1), CR("life2", entry=2)], 1,
     [LIFE_FB + "friend_request: pending 2026-10-05", LIFE_LI + "connection_request: pending 2026-10-05"],
     [FR_ROW, CR_ROW], "already has a FRIEND row", "already has a note-less CONNECT row")
life("life 5: once the accepts are written into the pipeline notes, the one message passes",
     [MSG_FB, MSG_LI], 0,
     [LIFE_FB + f"friend_request: pending 2026-10-05 | friend_request: accepted {TODAY}",
      LIFE_LI + f"connection_request: pending 2026-10-05 | connection_request: accepted {TODAY}"],
     [FR_ROW, CR_ROW], "ALL PASS", "2 prospects, none already messaged")
life("life 6: once the message is logged, nothing more passes, a request included",
     [FR("life1", entry=1), CR("life2", entry=2)], 1,
     ["life1,Fixture Life,Miami,D,fb,,Lia,SENT,2026-10-13,,D-fb-J1,,,,1,friend_request: accepted 2026-10-12",
      "life2,Fixture Link,Miami,D,li,,Lou,SENT,2026-10-13,,D-li-P1,,,,1,connection_request: accepted 2026-10-12"],
     [FR_ROW, CR_ROW,
      '2026-10-13 10:00,fb,life1,u,SENT,aa,Why did,D-fb-J1,joke,"the one message"',
      '2026-10-13 10:05,li,life2,u,SENT,bb,Hi Lou,D-li-P1,review,"the one message"'],
     "prospect life1 already got its one message", "prospect life2 already got its one message")
hb("one prospect in two entries on two channels fails",
   [fb(J_FRESH, "D-fb-J1", entry=1, prospect_id="fresh1"),
    li(GOLD_LI[0][0], "C-li-P1", entry=2, prospect_id="fresh1")], 1, "is in 2 entries")
hb("two notes on one entry fail",
   [fb(J_FRESH, "D-fb-J1", entry=1, prospect_id="fresh1"),
    fb(ASK1, "D-fb-J1", entry=1, prospect_id="fresh1")], 1, "entry 1 carries 2 notes")
hb("two notes with no entry number on one prospect fail",
   [{"channel": "facebook", "variant": "D-fb-J1", "text": J_FRESH, "prospect_id": "fresh1"},
    {"channel": "facebook", "variant": "D-fb-J2", "text": jtext(3, "J2"), "prospect_id": "fresh1"}],
   1, "is in 2 entries")
hb("a note with no prospect_id fails when the history is checked",
   [fb(J_FRESH, "D-fb-J1")], 1, "no prospect_id")
hb("a group post needs no prospect_id", [grp(G1_A)], 0, "ALL PASS")
out = hb("--no-history exits 2, prints COPY PASS and never ALL PASS",
         [fb(J_FRESH, "D-fb-J1", prospect_id="sent1")], 2, "COPY PASS",
         extra=["--no-history"])
if "ALL PASS" in out:
    FAILURES.append(f"--no-history printed ALL PASS:\n{out}")

# The gate has to find the log or refuse. A notes.json outside any working folder fails; the
# same file with --folder pointing at a working folder is checked against it.
COUNT += 1
loose = tempfile.mkdtemp(prefix="bu-lint-loose-")
loose_path = os.path.join(loose, "notes.json")
with open(loose_path, "w") as f:
    json.dump([fb(J_FRESH, "D-fb-J1", prospect_id="sent1")], f)
code, out = run_lint([loose_path])
if code != 1 or "no pipeline.csv" not in out:
    FAILURES.append(f"no working folder: expected exit 1 and 'no pipeline.csv', got {code}:\n{out}")
COUNT += 1
root, _ = working_folder(PIPE, LOG)
code, out = run_lint([loose_path, "--folder", root])
if code != 1 or "already got its one message" not in out:
    FAILURES.append(f"--folder: expected the history refusal, got {code}:\n{out}")
COUNT += 1
os.remove(os.path.join(root, "sent-log.csv"))
code, out = run_lint([loose_path, "--folder", root])
if code != 1 or "cannot read" not in out:
    FAILURES.append(f"missing sent-log.csv: expected 'cannot read', got {code}:\n{out}")
COUNT += 1
with open(os.path.join(root, "sent-log.csv"), "w") as f:
    f.write("timestamp_et,channel,profile_url\n")
code, out = run_lint([loose_path, "--folder", root])
if code != 1 or "has no prospect_id" not in out:
    FAILURES.append(f"sent-log.csv without its columns: expected a column failure, got {code}:\n{out}")
COUNT += 1
os.remove(os.path.join(root, "prospects.csv"))
with open(os.path.join(root, "sent-log.csv"), "w") as f:
    f.write(LOG_HEAD + "\n")
code, out = run_lint([loose_path, "--folder", root])
if code != 1 or "prospects.csv" not in out:
    FAILURES.append(f"missing prospects.csv: expected a failure naming it, got {code}:\n{out}")
shutil.rmtree(root)
# A folder inside the skill (its templates/ or a fixture) is not the working folder.
COUNT += 1
code, out = run_lint([loose_path, "--folder", os.path.join(HERE, "..", "templates")])
if code != 1 or "inside the skill itself" not in out:
    FAILURES.append(f"--folder templates: expected the inside-the-skill refusal, got {code}:\n{out}")
shutil.rmtree(loose)

# A note-less CONNECT logged with the sha1 of the empty string is still a request with no
# note, so the one message after the accept is allowed.
hb_log = LOG + ['2026-09-23 09:05,li,sha1row,u,CONNECT,da39a3ee5e6b4b0d3255bfef95601890afd80709,,D-li-P1,,']
hb_pipe = PIPE + ["sha1row,Fixture Sha,Tampa,D,li,,Sam,FOUND,,,D-li-P1,,,,0,connection_request: accepted 2026-09-30"]
out = batch_case("a CONNECT logged with the empty string's sha1 is not a note",
                 [li(GOLD_LI[0][0], "C-li-P1", prospect_id="sha1row")], 0,
                 pipeline=hb_pipe, log=hb_log, autofill=False)
if "ALL PASS" not in out:
    FAILURES.append(f"empty sha1 CONNECT: expected ALL PASS, got:\n{out}")

# The real template headers carry the columns the history check reads, and a header written
# with spaces after the commas loads too.
COUNT += 1
for name in ("pipeline.csv", "sent-log.csv"):
    head, _ = lint.read_csv(os.path.join(HERE, "..", "templates", name))
    if "prospect_id" not in head or "stage" not in head:
        FAILURES.append(f"templates/{name} lacks prospect_id or stage: {head}")
COUNT += 1
root, _ = working_folder()
with open(os.path.join(root, "pipeline.csv"), "w") as f:
    f.write(PIPE_HEAD.replace(",", ", ") + "\n" + PIPE[1] + "\n")
pipe_rows = lint.load_history(root)[0]
if pipe_rows.get("sent1", {}).get("stage") != "SENT":
    FAILURES.append(f"a spaced header did not load by column name: {pipe_rows}")
shutil.rmtree(root)

# A byte order mark on the header and an upper case id in the batch change nothing: the id
# still matches, so the second message is still refused.
COUNT += 1
root, _ = working_folder(PIPE, LOG)
with open(os.path.join(root, "pipeline.csv")) as f:
    body = f.read()
with open(os.path.join(root, "pipeline.csv"), "w", encoding="utf-8-sig") as f:
    f.write(body)
bom_path = os.path.join(root, "evidence", "2026-09-23", "session-1", "notes.json")
with open(bom_path, "w") as f:
    json.dump([fb(J_FRESH, "D-fb-J1", prospect_id="  SENT1 ")], f)
code, out = run_lint([bom_path])
if code != 1 or "already got its one message" not in out:
    FAILURES.append(f"BOM header plus an upper case id: expected the history refusal, got {code}:\n{out}")
shutil.rmtree(root)

# ------------------------------------------- the LinkedIn plan (Zalo, 2026-10-06)
# "Ok go w recommendations": the dated ramp (5 a day through 2026-10-12, 10 from 2026-10-13,
# 15 and 20 only through their gates, every stop back to 5), connection requests only to
# people active on LinkedIn in the last 30 days, the agency backup tier only when fewer than
# 10 active primary prospects are left, and the withdrawal of the September note invites from
# 2026-10-14, at most 10 a day.
def act(d, icp="primary", ty=True):
    """A prospect note active on `d`. An offer row also carries Ty's two profile checks (Zalo,
    2026-10-16 about 6:15 PM ET), unless `ty` is False."""
    return f"li_active: {d} {POST}; li_icp: {icp}" + (TY_OK if icp == "offer" and ty else "")


TY_OK = "; li_photo: yes; li_headline_ok: yes"


def lic(name, notes, day, want_exit, *want, config=RAMP, prospects=None, pipeline=(), log=(),
        refuse=()):
    """Lint `notes` as of `day` in a folder of its own. `prospects` maps ids to their notes
    (every id in the batch without one gets a post dated the day before). want_exit "pass" is
    0 when `day` is today and 2 (DATED PASS) on any other day. `refuse` lists text that must
    NOT be in the output."""
    global COUNT
    COUNT += 1
    prospects = dict(prospects or {})
    prev = (lint.datetime.date.fromisoformat(day) - lint.datetime.timedelta(days=1)).isoformat()
    for n in notes:
        if n.get("prospect_id"):
            prospects.setdefault(n["prospect_id"], act(prev))
    for row in pipeline:
        prospects.setdefault(row.split(",")[0], "")
    root, ev = working_folder(pipeline, log, known=list(prospects), config=config, notes=prospects)
    path = os.path.join(ev, "notes.json")
    with open(path, "w") as f:
        json.dump(notes, f)
    code, out = run_lint([path, "--date", day])
    shutil.rmtree(root)
    if want_exit == "pass":
        want_exit = 0 if day == TODAY else 2
    if code != want_exit:
        FAILURES.append(f"{name}: expected exit {want_exit}, got {code}\n{out}")
    for w in want:
        if w not in out:
            FAILURES.append(f"{name}: expected {w!r} in:\n{out}")
    for w in refuse:
        if w in out:
            FAILURES.append(f"{name}: did not expect {w!r} in:\n{out}")
    return out


def crs(n, prefix="a", start=1):
    return [CR(f"{prefix}{i}", entry=i) for i in range(start, start + n)]


def connects_on(day, n, prefix="z", hour=9):
    return [f"{day} {hour:02d}:{i % 60:02d},li,{prefix}{i},u,CONNECT,,,D-li-P1,," for i in range(n)]


def wd(pid, entry=1):
    return {"entry": entry, "channel": "linkedin", "kind": "withdraw", "prospect_id": pid, "text": ""}


STEP2 = RAMP.replace("linkedin_ramp_step_2_decision: pending",
                     "linkedin_ramp_step_2_decision: applied 2026-10-27 (5 of 20 accepted at 14 days)")
CAP10 = "linkedin | invitations cap 10 | until the accept gate has a measured number, no date | ramp hold\n"

# a. The number in force on the day linted.
lic("5 active connection requests pass on 2026-10-06 (step 0)", crs(5), "2026-10-06", "pass",
    "5 of 5 today", "(step 0)")
lic("a 6th connection request on 2026-10-06 is refused", crs(6), "2026-10-06", 1,
    "FAIL entry 6: LinkedIn connection request number 6 on 2026-10-06", "5 a day (step 0)",
    refuse=["FAIL entry 5"])
lic("with 5 requests already in sent-log.csv today, one more is refused", crs(1), "2026-10-06", 1,
    "number 6 on 2026-10-06", "5 already in sent-log.csv today", log=connects_on("2026-10-06", 5))
lic("5 pass on 2026-10-12, the last day of step 0", crs(5), "2026-10-12", "pass", "5 of 5 today")
lic("a 6th on 2026-10-12 is refused", crs(6), "2026-10-12", 1, "number 6 on 2026-10-12")
lic("10 pass on 2026-10-13 (step 1, Zalo's word)", crs(10), "2026-10-13", "pass",
    "10 of 10 today", "(step 1)")
lic("an 11th on 2026-10-13 is refused", crs(11), "2026-10-13", 1,
    "FAIL entry 11: LinkedIn connection request number 11 on 2026-10-13", "10 a day (step 1)",
    refuse=["FAIL entry 10"])
lic("the 7 day number binds: 45 in the six days before, the 6th of 6 on 2026-10-13 is refused",
    crs(6), "2026-10-13", 1, "FAIL entry 6: LinkedIn connection request number 51 in the 7 days ending 2026-10-13",
    "50 in 7 days", refuse=["FAIL entry 5"],
    log=sum((connects_on(d, k, prefix=f"w{d[-2:]}") for d, k in
             [("2026-10-07", 8), ("2026-10-08", 8), ("2026-10-09", 8), ("2026-10-10", 8),
              ("2026-10-11", 8), ("2026-10-12", 5)]), []))
lic("rows older than 7 days do not count against the 7 day number", crs(10), "2026-10-13", "pass",
    log=connects_on("2026-10-06", 5))
lic("step 2 is not in force on 2026-10-27 without its decision line: the 11th is refused",
    crs(11), "2026-10-27", 1, "number 11 on 2026-10-27", "(step 1)")
lic("step 2 applied: 15 pass on 2026-10-27 and the 16th is refused", crs(16), "2026-10-27", 1,
    "FAIL entry 16", "15 a day (step 2)", refuse=["FAIL entry 15"], config=STEP2)
lic("a step 2 decision dated after the day is not in force yet", crs(11), "2026-10-26", 1,
    "(step 1)", config=STEP2.replace("from 2026-10-27 | 15", "from 2026-10-20 | 15"))
lic("step 3 applied without step 2 stays at step 1", crs(11), "2026-11-10", 1, "(step 1)",
    config=RAMP.replace("linkedin_ramp_step_3_decision: pending",
                        "linkedin_ramp_step_3_decision: applied 2026-11-10"))
lic("the ceiling: a table that says 30 a day still allows 20", crs(21), "2026-11-10", 1,
    "FAIL entry 21", "20 a day", refuse=["FAIL entry 20"],
    config=STEP2.replace("20 a day | 100 in 7 days", "30 a day | 140 in 7 days").replace(
        "linkedin_ramp_step_3_decision: pending", "linkedin_ramp_step_3_decision: applied 2026-11-10"))
lic("a stop line drops step 1 back to step 0", crs(6), "2026-10-15", 1,
    "FAIL entry 6", "dropped from step 1 by linkedin_ramp_stop 2026-10-14", refuse=["FAIL entry 5"],
    config=RAMP.replace("linkedin_ramp_stop: none",
                        "linkedin_ramp_stop: 2026-10-14 acceptance under 10 percent"))
lic("a LinkedIn warning event drops the ramp to step 0", crs(6), "2026-10-15", 1,
    "FAIL entry 6", "the LinkedIn warning event of 2026-10-14", refuse=["FAIL entry 5"],
    config=RAMP + "2026-10-14 09:12 ET | linkedin | You've reached the weekly invitation limit\n")
lic("a Facebook warning event does not touch the LinkedIn number", crs(10), "2026-10-15", "pass",
    config=RAMP + "2026-10-14 09:12 ET | facebook | Can't Send Request\n")
lic("Zalo's restart line lifts an older stop", crs(10), "2026-10-16", "pass", "(step 1)",
    config=RAMP.replace("linkedin_ramp_stop: none", "linkedin_ramp_stop: 2026-10-14 warning")
    + "linkedin_ramp_restart: 2026-10-16\n")
lic("a bare LinkedIn stopped hold stops every request", crs(1), "2026-10-15", 1,
    "number 1 on 2026-10-15", "stops it",
    config=RAMP + "linkedin | stopped | until 2026-10-20 | restriction notice\n")
lic("a hold whose date has passed binds nothing", crs(1), "2026-10-21", "pass",
    config=RAMP + "linkedin | stopped | until 2026-10-20 | restriction notice\n")
lic("the invitations cap 10 hold caps step 2 at 10 until it is removed", crs(11), "2026-10-27", 1,
    "FAIL entry 11", "caps it at 10", refuse=["FAIL entry 10"], config=STEP2 + CAP10)
lic("a messages stopped hold does not bind connection requests", crs(1), "2026-10-15", "pass",
    config=RAMP + "linkedin | messages stopped | until 2026-10-20 | narrowed by Zalo\n")
lic("more than 300 pending invitations drop the ramp to step 0", crs(6), "2026-10-15", 1,
    "FAIL entry 6", "pending invitations, over 300",
    log=[f"2026-09-01 10:00,li,old{i},u,CONNECT,,,D-li-P1,," for i in range(300)])
lic("no config.md: a LinkedIn connection request fails closed", crs(1), "2026-10-15", 1,
    "cannot read", "config.md", config=None)
lic("no config.md: a Facebook only batch is not touched",
    [fb("", "D-fb-J1", kind="friend", prospect_id="fbonly1")], "2026-10-15", "pass", config=None)
lic("a batch dated before 2026-10-06 is judged by the rules of its day",
    crs(6), "2026-10-03", 2, "DATED PASS", prospects={f"a{i}": "" for i in range(1, 7)})

# b. Active only: an own post or comment on LinkedIn in the last 30 days, with its link.
lic("no li_active anywhere: refused", crs(1), "2026-10-13", 1, "has no li_active",
    prospects={"a1": "found on the maps rail"})
lic("li_active 31 days before the day: refused", crs(1), "2026-10-13", 1,
    "was last active on LinkedIn on 2026-09-12", "31 days before 2026-10-13",
    prospects={"a1": act("2026-09-12")})
lic("li_active exactly 30 days before the day passes", crs(1), "2026-10-13", "pass",
    prospects={"a1": act("2026-09-13")})
lic("li_active: stale in the pipeline notes beats an active prospects marker", crs(1), "2026-10-13", 1,
    "li_active: stale", prospects={"a1": act("2026-10-10")},
    pipeline=["a1,Fixture A,US,D,li,u,A,FOUND,,,D-li-P1,,,,0,li_active: stale 2026-10-12 no post in 30 days"])
lic("a newer li_active in the pipeline notes beats an old prospects marker", crs(1), "2026-10-13",
    "pass", prospects={"a1": act("2026-08-01")},
    pipeline=[f"a1,Fixture A,US,D,li,u,A,FOUND,,,D-li-P1,,,,0,li_active: 2026-10-10 {POST}"])
lic("an li_active without a LinkedIn post link is refused", crs(1), "2026-10-13", 1,
    "no LinkedIn post link", prospects={"a1": "li_active: 2026-10-10 https://example.com/post"})
lic("an li_active dated after the day is refused", crs(1), "2026-10-13", 1,
    "after the day linted", prospects={"a1": act("2026-10-20")})
lic("an li_active that is not a date is refused", crs(1), "2026-10-13", 1, "not a real date",
    prospects={"a1": f"li_active: YYYY-MM-DD {POST}"})

# c. The backup tier: agencies only while fewer than 10 active primary prospects are unsent.
PRIMARY10 = {f"p{i}": act("2026-10-10") for i in range(1, 11)}
lic("a backup agency request is refused while 10 active primary prospects are unsent",
    [CR("ag1")], "2026-10-13", 1, "is in the backup tier", "and 10 are",
    prospects=dict(PRIMARY10, ag1=act("2026-10-10", "backup")))
lic("a backup agency request passes when 9 are left",
    [CR("ag1")], "2026-10-13", "pass",
    prospects=dict({f"p{i}": act("2026-10-10") for i in range(1, 10)}, ag1=act("2026-10-10", "backup")))
lic("primary prospects already requested or gone stale are not supply",
    [CR("ag1")], "2026-10-13", "pass",
    prospects=dict(PRIMARY10, p9=act("2026-09-01"), ag1=act("2026-10-10", "backup")),
    log=["2026-10-12 09:00,li,p10,u,CONNECT,,,D-li-P1,,"])
lic("a backup row still has to be active", [CR("ag1")], "2026-10-13", 1, "was last active",
    prospects={"ag1": act("2026-08-01", "backup")})

# d. Withdrawals of the September note invites.
NOTED = lambda pid: f'2026-09-10 16:21,li,{pid},u,CONNECT,bb,Hi there,C-li-P1,review,"Hi there, the note text"'
COLDROW = lambda pid, notes="": f"{pid},Fixture {pid},US,C,li,u,N,COLD,2026-09-15,,C-li-P1,,,,1,{notes}"
lic("a withdrawal before 2026-10-14 is refused", [wd("n1")], "2026-10-13", 1,
    "withdrawals of the September note invites start 2026-10-14",
    pipeline=[COLDROW("n1")], log=[NOTED("n1")])
lic("a withdrawal of a September note invite passes on 2026-10-14", [wd("n1")], "2026-10-14",
    "pass", "Withdrawals: 1, 1 of 10 today", pipeline=[COLDROW("n1")], log=[NOTED("n1")])
lic("10 withdrawals pass and the 11th is refused",
    [wd(f"n{i}", entry=i) for i in range(1, 12)], "2026-10-14", 1,
    "FAIL entry 11: withdrawal number 11 on 2026-10-14", refuse=["FAIL entry 10"],
    pipeline=[COLDROW(f"n{i}") for i in range(1, 12)], log=[NOTED(f"n{i}") for i in range(1, 12)])
lic("with 10 WITHDRAW rows already today, one more is refused", [wd("n1")], "2026-10-14", 1,
    "withdrawal number 11", pipeline=[COLDROW("n1")],
    log=[NOTED("n1")] + [f"2026-10-14 08:{i:02d},li,x{i},u,WITHDRAW,,,,," for i in range(10)])
lic("a withdrawal of a note-less request is refused", [wd("c1")], "2026-10-14", 1,
    "has no CONNECT row that carried a note before 2026-09-22",
    pipeline=["c1,Fixture C,US,D,li,u,C,FOUND,,,D-li-P1,,,,0,connection_request: pending 2026-10-05"],
    log=["2026-10-05 09:00,li,c1,u,CONNECT,,,D-li-P1,,"])
lic("a withdrawal after an accept is refused", [wd("n1")], "2026-10-14", 1, "accepted",
    pipeline=[COLDROW("n1", "connection_request: accepted 2026-09-20")], log=[NOTED("n1")])
lic("a second withdrawal is refused", [wd("n1")], "2026-10-15", 1, "already withdrawn",
    pipeline=[COLDROW("n1")], log=[NOTED("n1"), "2026-10-14 08:00,li,n1,u,WITHDRAW,,,,,"])
lic("a withdrawal marked in the pipeline notes is not repeated", [wd("n1")], "2026-10-15", 1,
    "already withdrawn", pipeline=[COLDROW("n1", "connection_request: withdrawn 2026-10-14")],
    log=[NOTED("n1")])
lic("a withdrawal is not a message: the one message rule does not refuse it", [wd("n1")],
    "2026-10-14", "pass", refuse=["already got its one message"], pipeline=[COLDROW("n1")],
    log=[NOTED("n1")])
lic("withdrawals do not count against the connection request number",
    crs(10) + [wd("n1", entry=11)], "2026-10-14", "pass", "10 of 10 today",
    pipeline=[COLDROW("n1")], log=[NOTED("n1")])
case("a withdraw entry on facebook fails",
     {"entry": 1, "channel": "facebook", "kind": "withdraw", "text": ""}, False,
     "withdrawals are LinkedIn invitations only")
case("a withdraw entry with a text fails",
     {"entry": 1, "channel": "linkedin", "kind": "withdraw", "text": "sorry"}, False,
     "a withdrawal types nothing")
case("stage WITHDRAW on a connect entry fails", li("", "D-li-P1", kind="connect", stage="WITHDRAW"),
     False, "WITHDRAW is the sent-log.csv stage")
case("a withdraw entry with no text passes the per note check",
     {"entry": 1, "channel": "linkedin", "kind": "withdraw", "text": ""}, True)

# ------------------------------------------- the offer owner ICP (Zalo, 2026-10-16)
# "for the ICP on LinkedIn, I want to target offer owners" ... "I mean who sell offers".
# PREPARED, NOT SWITCHED ON: offer rows (`li_icp: offer`, tier O) live in
# prospects-offer-owners*.csv, and every entry to one fails until config.md carries
# `linkedin_icp: offer | from YYYY-MM-DD`; from that line, a connect entry to any other row fails.
OFFER_A = 'Hey Zelda, "a lot of founders sell freedom, then work every weekend" is a sharp way to put it. That\'s usually the founder answering every new lead too. I trained a demo AI setter on your website that answers new leads by text or phone, day or night, and books the call. Want to try and break it?'
OFFER_B = "Hey Hetty, helping executives stop hiding their value is a smart niche, and your company page on LinkedIn sends people straight to a discovery call. So anyone with a question before they book is waiting on you to write back. I built a quick demo off your website: it picks up when you can't, day or night, answers the question and books the call. Want to try and break it?"
OFFER_C = "Hey Juno, dig the Lamplight concept, a mastermind that doesn't do business card networking. Do you run the sales calls yourself, or do you have a setter? I trained a demo AI setter on your website that answers new leads by text or phone, day or night, and books the call. Want to try and break it?"
case("offer variant A (post opener, P1) passes", li(OFFER_A, "O-li-P1"), True)
case("offer variant B (booking link opener, P2) passes", li(OFFER_B, "O-li-P2", entry=2), True)
case("offer variant C (setter question opener, P1) passes", li(OFFER_C, "O-li-P1", entry=3), True)
case("a tier O note that books the job fails: home service words",
     li(OFFER_A.replace("books the call", "books the job"), "O-li-P1"), False,
     "home service words in a tier O")
case("a tier O note that never names the booked sales call fails",
     li(OFFER_A.replace("and books the call", "and gets them booked"), "O-li-P1"), False,
     "sells the booked sales call")
case("the booked sales call satisfies the outcome law on a home service row too",
     li("Hi Dave, Ross's review from July says he called after hours and Raymond came out past "
        "10pm. So somebody at Kestrel's picking up at 10 at night. I trained a demo AI setter on "
        "your website that takes those calls 24/7 and books the call. Want to try and break it?",
        "D-li-P1"), True)
# QA 2026-10-16: the widened outcome must not let a meeting ask through, and the trade words
# are read on the offer half only.
case("a meeting ask fails on a home service note (the outcome law never reads it as booked)",
     li("Hi Dave, Ross's review from July says he called after hours and Raymond came out past "
        "10pm. So somebody at Kestrel's picking up at 10 at night. I trained a demo AI setter on "
        "your website that takes those calls 24/7. Want to book a call? Want to try and break it?",
        "D-li-P1"), False, "a meeting ask")
case("a meeting ask fails on a tier O note", li(OFFER_A.replace(
     "Want to try and break it?", "Want to try and break it? Let's book a quick call."), "O-li-P1"),
     False, "a meeting ask")
case("a meeting ask with a duration fails (a 15 min call)", li(OFFER_A.replace(
     "Want to try and break it?", "Want to try and break it? Or want to book a 15 min call?"),
     "O-li-P1"), False, "a meeting ask")
case("a meeting ask with a duration fails (a 20-minute call)", li(OFFER_A.replace(
     "Want to try and break it?", "Want to try and break it? Happy to set up a 20-minute call."),
     "O-li-P1"), False, "a meeting ask")
for _ask in ("Open to a quick call?", "Up for a chat this week?", "Free for a 15 min call Thursday?"):
    case(f"a meeting ask with no verb fails ({_ask})", li(OFFER_A.replace(
         "Want to try and break it?", "Want to try and break it? " + _ask), "O-li-P1"),
         False, "a meeting ask")
COUNT += 1
if lint.MEETING_ASK_RE.search("Would you be open to talking about the calls that come in after you close?"):
    FAILURES.append("MEETING_ASK_RE fires on the approved J1 ask")
case("'want to book a call' is not the booked outcome",
     li("Hi Dave, Ross's review from July says he called after hours and Raymond came out past "
        "10pm. So somebody at Kestrel's picking up at 10 at night. I trained a demo AI setter on "
        "your website that takes those calls 24/7, want to book a call to see it. Want to try "
        "and break it?", "D-li-P1"), False, "no booked job in the offer")
case("a tier O opener about tech founders is not a home service word",
     li(OFFER_A.replace("a lot of founders", "a lot of tech founders"),
        "O-li-P1"), True)
case("a tier O opener about the jobs they quit passes",
     li(OFFER_A.replace("is a sharp way to put it", "is a sharp way to put it, after the three jobs you quit"),
        "O-li-P1"), True)
case("a tier O note still obeys the offer law", li(OFFER_A.replace(
     "I trained a demo AI setter on your website that answers",
     "Our AI agent is a demo AI setter. I trained a demo AI setter on your website that answers"),
     "O-li-P1"), False, "the tech as a product category")
case("a tier O connect entry names the variant its accepted thread carries",
     li("", "O-li-P2", kind="connect", prospect_id="of1"), True)
COUNT += 1
if not (lint.tier_of("O-li-P1") == "O" and lint.tier_of("D-li-P1") == "D" and lint.tier_of("P1") == ""):
    FAILURES.append("tier_of: wrong tier letter")


def oic(name, notes, day, want_exit, *want, switch=None, offer=None, prospects=None, pipeline=(),
        log=(), refuse=(), offer_file="prospects-offer-owners-pilot.csv", extra_files=None):
    """Lint `notes` as of `day` in a folder of its own that also holds an offer owner file.
    `offer` maps ids to their notes in that file; `switch` is the `linkedin_icp:` line (or None)."""
    global COUNT
    COUNT += 1
    config = RAMP + (switch + "\n" if switch else "")
    root, ev = working_folder(pipeline, log, known=list(prospects or {}), config=config,
                              notes=prospects or {})
    with open(os.path.join(root, offer_file), "w") as f:
        f.write("\n".join(["prospect_id,metro,qualified,tier,notes"] +
                          [f"{i},LinkedIn offer owner rail (US),true,O,{n}"
                           for i, n in (offer or {}).items()]) + "\n")
    for fname, body in (extra_files or {}).items():
        with open(os.path.join(root, fname), "w") as f:
            f.write(body)
    path = os.path.join(ev, "notes.json")
    with open(path, "w") as f:
        json.dump(notes, f)
    code, out = run_lint([path, "--date", day])
    shutil.rmtree(root)
    if want_exit == "pass":
        want_exit = 0 if day == TODAY else 2
    if code != want_exit:
        FAILURES.append(f"{name}: expected exit {want_exit}, got {code}\n{out}")
    for w in want:
        if w not in out:
            FAILURES.append(f"{name}: expected {w!r} in:\n{out}")
    for w in refuse:
        if w in out:
            FAILURES.append(f"{name}: did not expect {w!r} in:\n{out}")
    return out


OFFER_ROW = act("2026-10-15", "offer")
SWITCH = "linkedin_icp: offer | from 2026-10-20 | Zalo approved the offer owner variants"
oic("an offer owner connect is refused while the ICP is not switched on",
    [CR("of1", "O-li-P1")], "2026-10-21", 1, "prepared but NOT switched on",
    offer={"of1": act("2026-10-19", "offer")})
oic("an offer owner connect is refused when the switch is dated after the day",
    [CR("of1", "O-li-P1")], "2026-10-19", 1, "prepared but NOT switched on", switch=SWITCH,
    offer={"of1": OFFER_ROW})
oic("from the switch, an offer owner connect passes", [CR("of1", "O-li-P1")], "2026-10-21", "pass",
    "ICP: offer, 1 offer owner entries", switch=SWITCH, offer={"of1": act("2026-10-19", "offer")},
    refuse=["NOT switched on"])
oic("from the switch, a home service connect is refused as retired", [CR("hv1")], "2026-10-21", 1,
    "the home service ICP is retired for new LinkedIn prospects", switch=SWITCH,
    prospects={"hv1": act("2026-10-19")})
oic("before the switch, a home service connect still passes", [CR("hv1")], "2026-10-19", "pass",
    prospects={"hv1": act("2026-10-18")}, refuse=["retired for new LinkedIn"])
oic("a message to an offer row is refused before the switch, whatever its history",
    [li(OFFER_A, "O-li-P1", prospect_id="of1")], "2026-10-19", 1, "prepared but NOT switched on",
    offer={"of1": OFFER_ROW},
    pipeline=["of1,Nine Gates,US,O,li,u,Zelda,FOUND,,,O-li-P1,,,,0,connection_request: accepted 2026-10-18"],
    log=["2026-10-16 09:00,li,of1,u,CONNECT,,,O-li-P1,,"])
# CONNECTIONS ONLY (Zalo, 2026-10-16 about 6:00 PM ET, after seeing the three drafts): "For the
# outreach you only need to do the connections, I will chat with them." From the switch the
# LinkedIn batch holds note-less connection requests to offer rows and nothing else: no
# LinkedIn message to anyone (first touch, after the accept, follow up, open profile, InMail),
# and an offer row takes no entry but that request. Zalo writes every DM by hand.
ACCEPTED_OF1 = dict(
    pipeline=["of1,Nine Gates,US,O,li,u,Zelda,FOUND,,,O-li-P1,,,,0,connection_request: accepted 2026-10-21"],
    log=["2026-10-20 09:00,li,of1,u,CONNECT,,,O-li-P1,,"])
HV_MSG = ("Hi Dave, Ross's review from July says he called after hours and Raymond came out past "
          "10pm. So somebody at Kestrel's picking up at 10 at night. I trained a demo AI setter on "
          "your website that takes those calls 24/7 and books the job. Want to try and break it?")
ACCEPTED_HV1 = dict(
    prospects={"hv1": act("2026-10-01")},
    pipeline=["hv1,Kestrel,US,D,li,u,Dave,FOUND,,,D-li-P1,,,,0,connection_request: accepted 2026-10-21"],
    log=["2026-10-10 09:00,li,hv1,u,CONNECT,,,D-li-P1,,"])
oic("connections only: the message into an accepted offer owner thread is refused",
    [li(OFFER_A, "O-li-P1", prospect_id="of1")], "2026-10-21", 1,
    "connections only on LinkedIn", "Zalo writes every LinkedIn DM himself", switch=SWITCH,
    offer={"of1": OFFER_ROW}, **ACCEPTED_OF1)
oic("connections only: a P2 message into an accepted offer owner thread is refused",
    [li(OFFER_B, "O-li-P2", prospect_id="of1")], "2026-10-21", 1,
    "connections only on LinkedIn", switch=SWITCH, offer={"of1": OFFER_ROW}, **ACCEPTED_OF1)
oic("connections only: an open profile message (O1) to an offer row is refused as connections only",
    [li(OFFER_A, "O-li-O1", prospect_id="of1")], "2026-10-21", 1,
    "connections only on LinkedIn", switch=SWITCH, offer={"of1": OFFER_ROW})
oic("connections only: an InMail (I1) to an offer row is refused as connections only",
    [li(OFFER_A, "O-li-I1", prospect_id="of1")], "2026-10-21", 1,
    "connections only on LinkedIn", switch=SWITCH, offer={"of1": OFFER_ROW})
oic("connections only: a follow up message to an offer row is refused as connections only",
    [li(OFFER_C, "O-li-P1", prospect_id="of1")], "2026-10-22", 1,
    "connections only on LinkedIn", switch=SWITCH, offer={"of1": OFFER_ROW},
    pipeline=["of1,Nine Gates,US,O,li,u,Zelda,SENT,2026-10-21,,O-li-P1,,,,1,connection_request: accepted 2026-10-21"],
    log=["2026-10-20 09:00,li,of1,u,CONNECT,,,O-li-P1,,",
         f'2026-10-21 09:00,li,of1,u,SENT,aa,Hey Zelda,O-li-P1,post,"{OFFER_A}"'])
oic("connections only: a note on an offer owner connection request is refused",
    [li("Hi Zelda, loved your post on founders selling freedom. Would be great to connect.",
        "O-li-P1", kind="connect", prospect_id="of1")], "2026-10-21", 1, "a connection note",
    switch=SWITCH, offer={"of1": act("2026-10-19", "offer")})
oic("connections only: five no note requests to offer rows pass within the ramp",
    [CR(f"of{i}", "O-li-P1", entry=i) for i in range(1, 6)], "2026-10-21", "pass",
    "ICP: offer, 5 offer owner entries", switch=SWITCH,
    offer={f"of{i}": act("2026-10-19", "offer") for i in range(1, 6)},
    refuse=["connections only", "FAIL"])
oic("connections only: a message into an accepted home service thread is refused too",
    [li(HV_MSG, "D-li-P1", prospect_id="hv1")], "2026-10-21", 1,
    "connections only on LinkedIn", switch=SWITCH, **ACCEPTED_HV1)
oic("connections only: a friend request to an offer row is refused",
    [fb("", "O-fb-P1", kind="friend", prospect_id="of1")], "2026-10-21", 1,
    "an offer owner row takes a LinkedIn connection request with no note and nothing else",
    switch=SWITCH, offer={"of1": OFFER_ROW})
oic("connections only: a Facebook message into an accepted friend thread of an offer row is refused",
    [fb(OFFER_A, "O-fb-P1", prospect_id="of1")], "2026-10-21", 1,
    "an offer owner row takes a LinkedIn connection request with no note and nothing else",
    switch=SWITCH, offer={"of1": OFFER_ROW},
    pipeline=["of1,Nine Gates,US,O,fb,u,Zelda,FOUND,,,O-fb-P1,,,,0,friend_request: accepted 2026-10-21"],
    log=["2026-10-20 09:00,fb,of1,u,FRIEND,,,O-fb-P1,,"])
oic("before the switch date, a message into an accepted home service thread still lints",
    [li(HV_MSG, "D-li-P1", prospect_id="hv1")], "2026-10-19", "pass", switch=SWITCH,
    prospects={"hv1": act("2026-10-01")},
    pipeline=["hv1,Kestrel,US,D,li,u,Dave,FOUND,,,D-li-P1,,,,0,connection_request: accepted 2026-10-18"],
    log=["2026-10-10 09:00,li,hv1,u,CONNECT,,,D-li-P1,,"], refuse=["connections only"])
oic("connections only does not touch Facebook: a friend request to a home service row passes",
    [FR("hv2", "D-fb-J1")], "2026-10-21", "pass", switch=SWITCH,
    prospects={"hv2": act("2026-10-01")}, refuse=["connections only", "offer owner row takes"])
oic("connections only does not touch a withdrawal of a September note invite",
    [wd("n1")], "2026-10-21", "pass", "Withdrawals: 1", switch=SWITCH,
    pipeline=[COLDROW("n1")], log=[NOTED("n1")], refuse=["connections only"])
oic("an id that exists only in the offer owner file is a known prospect",
    [CR("of1", "O-li-P1")], "2026-10-21", "pass", switch=SWITCH, offer={"of1": OFFER_ROW},
    refuse=["in neither pipeline.csv nor prospects.csv"])
oic("an offer file backup (.csv.bak-YYYYMMDD) is never read as rows",
    [CR("bk1", "O-li-P1")], "2026-10-21", 1, switch=SWITCH, offer={},
    extra_files={"prospects-offer-owners-pilot.csv.bak-20261016":
                 f"prospect_id,metro,qualified,tier,notes\nbk1,x,true,O,{OFFER_ROW}\n"})
oic("a row in an offer file stays an offer row whatever its pipeline note says",
    [CR("of1", "O-li-P1")], "2026-10-19", 1, "prepared but NOT switched on",
    offer={"of1": OFFER_ROW},
    pipeline=[f"of1,Fixture,US,O,li,u,F,FOUND,,,O-li-P1,,,,0,li_active: 2026-10-18 {POST}; li_icp: primary"])
oic("a URL carrying li_icp: primary cannot move an offer row", [CR("of1", "O-li-P1")], "2026-10-19",
    1, "prepared but NOT switched on",
    offer={"of1": OFFER_ROW + "; cta_url: https://x.example/?li_icp:primary"})
oic("from the switch, an offer marker outside the offer files is refused", [CR("mk1", "O-li-P1")],
    "2026-10-21", 1, "is in no prospects-offer-owners*.csv file", switch=SWITCH,
    prospects={"mk1": act("2026-10-19", "offer")})
oic("an offer owner connect still needs a post in the last 30 days", [CR("of1", "O-li-P1")],
    "2026-10-21", 1, "was last active on LinkedIn on 2026-09-01", switch=SWITCH,
    offer={"of1": act("2026-09-01", "offer")})
oic("the offer owner connects count against the ramp number like any request",
    [CR(f"of{i}", "O-li-P1", entry=i) for i in range(1, 12)], "2026-10-21", 1,
    "FAIL entry 11: LinkedIn connection request number 11", switch=SWITCH,
    offer={f"of{i}": act("2026-10-19", "offer") for i in range(1, 12)}, refuse=["FAIL entry 10"])

# THE OFFER OWNER PACE (Zalo, 2026-10-16 about 6:10 PM ET: "We need to do 40 requests per day").
# From its line, on the offer ICP, it replaces the ramp table and the 20 a day ceiling: 40 a day,
# 200 in any 7 days, Monday to Friday. Its stops are automatic and make the number 0.
PACE = ('linkedin_offer_pace: from 2026-10-20 | 40 a day | 200 in 7 days | weekdays only | Zalo, '
        '2026-10-16: "We need to do 40 requests per day"')
SP = SWITCH + "\n" + PACE
OFF = lambda n, d="2026-10-19", p="of": {f"{p}{i}": act(d, "offer") for i in range(1, n + 1)}
CRS = lambda n, p="of": [CR(f"{p}{i}", "O-li-P1", entry=i) for i in range(1, n + 1)]
WARN_1021 = "2026-10-21 10:00 ET | linkedin | You've reached the weekly invitation limit"
oic("the pace: 40 offer owner requests pass on a weekday", CRS(40), "2026-10-21", "pass",
    "40 of 40 today", switch=SP, offer=OFF(40), refuse=["FAIL"])
oic("the pace: request 41 is refused", CRS(41), "2026-10-21", 1,
    "FAIL entry 41: LinkedIn connection request number 41", switch=SP, offer=OFF(41),
    refuse=["FAIL entry 40"])
oic("the pace: a config number over 40 a day is held at 40", CRS(41), "2026-10-21", 1,
    "FAIL entry 41", switch=SP.replace("40 a day | 200", "60 a day | 300"), offer=OFF(41),
    refuse=["FAIL entry 40"])
oic("the pace: a Saturday sends nothing", CRS(1), "2026-10-24", 1,
    "Monday to Friday only", switch=SP, offer=OFF(1, "2026-10-23"))
oic("the pace: a Sunday sends nothing", CRS(1), "2026-10-25", 1,
    "Monday to Friday only", switch=SP, offer=OFF(1, "2026-10-23"))
oic("the pace: request 201 in any 7 days is refused", CRS(31), "2026-10-26", 1,
    "FAIL entry 31: LinkedIn connection request number 201 in the 7 days", switch=SP,
    offer=OFF(31, "2026-10-23"), refuse=["FAIL entry 30"],
    log=connects_on("2026-10-20", 40, "w0") + connects_on("2026-10-21", 40, "w1")
    + connects_on("2026-10-22", 40, "w2") + connects_on("2026-10-23", 40, "w3")
    + connects_on("2026-10-25", 10, "w4"))
oic("the pace: a LinkedIn warning event after the pace starts stops it", CRS(1), "2026-10-22", 1,
    "STOPPED by the LinkedIn warning event of 2026-10-21", switch=SP + "\n" + WARN_1021,
    offer=OFF(1, "2026-10-21"))
oic("the pace: a linkedin_ramp_stop line after the pace starts stops it", CRS(1), "2026-10-22", 1,
    "STOPPED by linkedin_ramp_stop 2026-10-21",
    switch=SP + "\nlinkedin_ramp_stop: 2026-10-21 a LinkedIn warning event", offer=OFF(1, "2026-10-21"))
oic("the pace: the warning and stop of 2026-10-12 come before it and do not stop it", CRS(40),
    "2026-10-21", "pass", "40 of 40 today",
    switch=SP + "\nlinkedin_ramp_stop: 2026-10-12 a LinkedIn warning event on 2026-10-12\n"
    "2026-10-12 09:40 ET | linkedin | To verify this member knows you, please enter their email",
    offer=OFF(40), refuse=["STOPPED"])
oic("the pace: Zalo's restart line after a warning lifts the stop", CRS(1), "2026-10-22", "pass",
    switch=SP + "\n" + WARN_1021 + "\nlinkedin_ramp_restart: 2026-10-22", offer=OFF(1, "2026-10-21"),
    refuse=["STOPPED"])
oic("the pace: a hold line still stops it", CRS(1), "2026-10-21", 1, "stops it",
    switch=SP + "\nlinkedin | stopped | until 2026-10-28 | restriction notice", offer=OFF(1))
oic("the pace: more than 400 pending invitations stop it", CRS(1), "2026-10-21", 1,
    "STOPPED by about 403 pending invitations, over 400", switch=SP, offer=OFF(1),
    log=connects_on("2026-10-01", 401, "pd"))
oic("the pace: 398 pending invitations keep it", CRS(1), "2026-10-21", "pass", switch=SP,
    offer=OFF(1), log=connects_on("2026-10-01", 396, "pd"), refuse=["STOPPED"])
_acc = lambda k: [f"ac{i},Fixture,US,O,li,u,F,FOUND,,,O-li-P1,,,,0,connection_request: accepted 2026-10-23"
                  for i in range(k)]
oic("the pace: 9 accepted of the latest 100 requests aged 7 days stop it", CRS(1), "2026-10-28", 1,
    "STOPPED by 9 accepted of the latest 100 requests", switch=SP, offer=OFF(1, "2026-10-27"),
    log=connects_on("2026-10-20", 100, "ac"), pipeline=_acc(9))
oic("the pace: 10 accepted of the latest 100 keep it", CRS(1), "2026-10-28", "pass", switch=SP,
    offer=OFF(1, "2026-10-27"), log=connects_on("2026-10-20", 100, "ac"), pipeline=_acc(10),
    refuse=["STOPPED"])
oic("the pace: under 100 aged requests the acceptance stop waits", CRS(1), "2026-10-28", "pass",
    switch=SP, offer=OFF(1, "2026-10-27"), log=connects_on("2026-10-20", 99, "ac"),
    refuse=["STOPPED"])
oic("the pace: requests under 7 days old are not in the acceptance cohort", CRS(1), "2026-10-26",
    "pass", switch=SP, offer=OFF(1, "2026-10-23"), log=connects_on("2026-10-20", 100, "ac"),
    refuse=["STOPPED"])
oic("the pace line without the switch does nothing: the ramp number holds",
    [CR(f"hv{i}", entry=i) for i in range(1, 12)], "2026-10-21", 1,
    "FAIL entry 11: LinkedIn connection request number 11", switch=PACE,
    prospects={f"hv{i}": act("2026-10-19") for i in range(1, 12)}, refuse=["FAIL entry 10"])

# STALE WITHDRAWALS (M's steer of 2026-10-16 on Zalo's 40 a day): old pending invitations count
# against LinkedIn's limits, so from the switch a note-less request 21 days old or more, never
# accepted and never answered, may be withdrawn too, inside the same 10 a day.
_pend = lambda pid, notes="connection_request: pending 2026-10-05": \
    f"{pid},Fixture {pid},US,D,li,u,N,FOUND,,,D-li-P1,,,,0,{notes}"
oic("from the switch, a note-less request 21 days old may be withdrawn", [wd("c1")], "2026-10-26",
    "pass", "Withdrawals: 1", switch=SP, pipeline=[_pend("c1")],
    log=["2026-10-05 09:00,li,c1,u,CONNECT,,,D-li-P1,,"])
oic("from the switch, a note-less request 20 days old is not withdrawn yet", [wd("c1")],
    "2026-10-25", 1, "21 days", switch=SP, pipeline=[_pend("c1")],
    log=["2026-10-05 09:00,li,c1,u,CONNECT,,,D-li-P1,,"])
oic("before the switch, a stale note-less request is still not withdrawn", [wd("c1")],
    "2026-10-26", 1, "has no CONNECT row that carried a note", pipeline=[_pend("c1")],
    log=["2026-10-05 09:00,li,c1,u,CONNECT,,,D-li-P1,,"])
oic("a stale request that was accepted is not withdrawn", [wd("c1")], "2026-10-26", 1, "accepted",
    switch=SP, pipeline=[_pend("c1", "connection_request: accepted 2026-10-20")],
    log=["2026-10-05 09:00,li,c1,u,CONNECT,,,D-li-P1,,"])
oic("a stale offer owner request may be withdrawn too", [wd("of1")], "2026-11-12", "pass",
    "Withdrawals: 1", switch=SP, offer=OFF(1, "2026-10-19"),
    pipeline=["of1,Fixture,US,O,li,u,F,FOUND,,,O-li-P1,,,,0,connection_request: pending 2026-10-21"],
    log=["2026-10-21 09:00,li,of1,u,CONNECT,,,O-li-P1,,"])

# TY'S PROFILE CHECKS (Zalo, 2026-10-16 about 6:15 PM ET: coaches and consultants, ACTIVE per
# Ty's guide: "He checks the photo, the headline and the last post or comment"). An offer row
# goes out only with `li_photo: yes` and `li_headline_ok: yes`, written by the hunt.
oic("Ty's check: an offer row with no photo or headline marks is refused", CRS(1), "2026-10-21", 1,
    "a real profile photo and a real headline", switch=SP,
    offer={"of1": act("2026-10-19", "offer", ty=False)})
oic("Ty's check: li_photo: no is refused", CRS(1), "2026-10-21", 1, "li_photo: no", switch=SP,
    offer={"of1": act("2026-10-19", "offer").replace("li_photo: yes", "li_photo: no")})
oic("Ty's check: a generic headline is refused", CRS(1), "2026-10-21", 1, "li_headline_ok: generic",
    switch=SP, offer={"of1": act("2026-10-19", "offer").replace("li_headline_ok: yes", "li_headline_ok: generic")})
oic("Ty's check: an empty headline is refused", CRS(1), "2026-10-21", 1, "li_headline_ok: empty",
    switch=SP, offer={"of1": act("2026-10-19", "offer").replace("li_headline_ok: yes", "li_headline_ok: empty")})
oic("Ty's check: the send pass's mark in the pipeline wins over the hunt's", CRS(1), "2026-10-21", 1,
    "li_photo: no", switch=SP, offer=OFF(1),
    pipeline=[f"of1,Fixture,US,O,li,u,F,FOUND,,,O-li-P1,,,,0,li_active: 2026-10-19 {POST}; li_photo: no"])
# The 30 day window is read again on the SEND date (the send gate is a lint run that day).
oic("send date: a post exactly 30 days old passes", CRS(1), "2026-10-21", "pass", switch=SP,
    offer=OFF(1, "2026-09-21"))
oic("send date: a post 31 days old is refused", CRS(1), "2026-10-21", 1,
    "was last active on LinkedIn on 2026-09-20", switch=SP, offer=OFF(1, "2026-09-20"))
oic("send date: the batch drafted the day before is refused on the send day", CRS(1), "2026-10-22", 1,
    "was last active on LinkedIn on 2026-09-21", switch=SP, offer=OFF(1, "2026-09-21"))
oic("send date: li_active: stale written by the send pass is refused", CRS(1), "2026-10-21", 1,
    "is marked li_active: stale", switch=SP, offer=OFF(1),
    pipeline=["of1,Fixture,US,O,li,u,F,FOUND,,,O-li-P1,,,,0,li_active: stale"])

# Added with the pace (2026-10-16, second pass).
oic("the pace: of two warnings, the newest names the stop", CRS(1), "2026-10-28", 1,
    "STOPPED by the LinkedIn warning event of 2026-10-27",
    switch=SP + "\n" + WARN_1021 + "\n2026-10-27 10:00 ET | linkedin | Restriction notice",
    offer=OFF(1, "2026-10-27"))
oic("the pace: a refusal over the number cites Zalo's pace, not the old plan", CRS(41), "2026-10-21", 1,
    "in sent-log.csv today. Zalo's offer owner pace", switch=SP, offer=OFF(41))
oic("Ty's check is for offer rows only: a home service connect before the switch needs no marks",
    [CR("hv1")], "2026-10-19", "pass", switch=SP, prospects={"hv1": act("2026-10-01")},
    refuse=["Ty's profile check"])
oic("a stale offer owner request 20 days old is not withdrawn yet", [wd("of1")], "2026-11-10", 1,
    "21 days", switch=SP, offer=OFF(1, "2026-10-19"),
    pipeline=["of1,Fixture,US,O,li,u,F,FOUND,,,O-li-P1,,,,0,connection_request: pending 2026-10-21"],
    log=["2026-10-21 09:00,li,of1,u,CONNECT,,,O-li-P1,,"])
oic("a stale request that was answered is not withdrawn", [wd("c1")], "2026-10-26", 1, "replied",
    switch=SP, pipeline=[_pend("c1").replace(",FOUND,", ",REPLIED,")],
    log=["2026-10-05 09:00,li,c1,u,CONNECT,,,D-li-P1,,"])
oic("a stale request is not withdrawn before the switch date, even with the line written", [wd("c1")],
    "2026-10-19", 1, "has no CONNECT row that carried a note", switch=SP, pipeline=[_pend("c1")],
    log=["2026-09-25 09:00,li,c1,u,CONNECT,,,D-li-P1,,"])
oic("a withdrawal of a prospect with no CONNECT row at all is refused", [wd("c9")], "2026-10-26", 1,
    "no note-less CONNECT row either", switch=SP, pipeline=[_pend("c9")])
oic("eleven withdrawals in a day: the eleventh is refused", [wd(f"n{i}", entry=i) for i in range(1, 12)],
    "2026-10-22", 1, "withdrawal number 11", switch=SP,
    pipeline=[COLDROW(f"n{i}") for i in range(1, 12)], log=[NOTED(f"n{i}") for i in range(1, 12)],
    refuse=["withdrawal number 10 "])

# QA round 1 (Opus qa-agent, 2026-10-16): every stop line counts, and withdrawals wait under a
# bare stopped hold or a dated stop of the pace (a warning or a stop line), not under the pending
# or acceptance stops (a withdrawal lowers pending).
oic("the pace: a stop line above an older one still stops it", CRS(1), "2026-10-23", 1,
    "STOPPED by linkedin_ramp_stop 2026-10-23",
    switch=SP + "\nlinkedin_ramp_stop: 2026-10-23 manual pause by Zalo\nlinkedin_ramp_stop: 2026-10-12 old",
    offer=OFF(1))
oic("withdrawals wait under a bare stopped hold", [wd("n1")], "2026-10-22", 1, "withdrawals wait",
    switch=SP + "\nlinkedin | stopped | until 2026-10-28 | restriction notice",
    pipeline=[COLDROW("n1")], log=[NOTED("n1")])
oic("withdrawals wait under a warning stop of the pace", [wd("n1")], "2026-10-22", 1, "withdrawals wait",
    switch=SP + "\n" + WARN_1021, pipeline=[COLDROW("n1")], log=[NOTED("n1")])
oic("withdrawals go on under a messages stopped hold", [wd("n1")], "2026-10-22", "pass", "Withdrawals: 1",
    switch=SP + "\nlinkedin | messages stopped | until 2026-10-28 | x",
    pipeline=[COLDROW("n1")], log=[NOTED("n1")], refuse=["withdrawals wait"])
oic("withdrawals go on under the pending stop (they lower pending)", [wd("n1")], "2026-10-22", "pass",
    "Withdrawals: 1", switch=SP, pipeline=[COLDROW("n1")],
    log=[NOTED("n1")] + connects_on("2026-10-01", 401, "pd"), refuse=["withdrawals wait"])
oic("withdrawals wait under an expired hold no longer", [wd("n1")], "2026-10-22", "pass", "Withdrawals: 1",
    switch=SP + "\nlinkedin | stopped | until 2026-10-19 | restriction notice",
    pipeline=[COLDROW("n1")], log=[NOTED("n1")], refuse=["withdrawals wait"])

# QA round 2 (Opus qa-agent, 2026-10-16): the live Sent count is its own line, not a stop line, so
# the pending stop it raises still clears by itself and never blocks the withdrawals that lower it.
LIVE = "linkedin_pending_live: 2026-10-27 412 | Sent invitations page"
oic("a live pending count over 400 stops the pace", CRS(1), "2026-10-27", 1,
    "STOPPED by about 412 pending invitations (the live Sent count), over 400", switch=SP + "\n" + LIVE,
    offer=OFF(1, "2026-10-26"))
oic("withdrawals go on under a live pending count over 400", [wd("n1")], "2026-10-27", "pass",
    "Withdrawals: 1", switch=SP + "\n" + LIVE, pipeline=[COLDROW("n1")], log=[NOTED("n1")],
    refuse=["withdrawals wait"])
oic("a newer live count of 380 lifts the stop", CRS(1), "2026-10-28", "pass", switch=SP + "\n" + LIVE
    + "\nlinkedin_pending_live: 2026-10-28 380 | Sent invitations page", offer=OFF(1, "2026-10-26"),
    refuse=["STOPPED"])
oic("a live count older than 3 days gives way to the file estimate", CRS(1), "2026-11-02", "pass",
    switch=SP + "\nlinkedin_pending_live: 2026-10-27 412 | x", offer=OFF(1, "2026-10-30"),
    refuse=["STOPPED"])
oic("a sent-log row with the long channel name counts toward the pending stop", CRS(1), "2026-10-21", 1,
    "STOPPED by about 403 pending invitations", switch=SP, offer=OFF(1),
    log=[f"2026-10-01 09:00,linkedin,pl{i},u,CONNECT,,,O-li-P1,," for i in range(401)])

# QA round 3 (Opus qa-agent, 2026-10-16): the live line fails closed when it is not exactly
# `linkedin_pending_live: YYYY-MM-DD N`, and the LAST line of the newest day wins.
oic("a live line with a time fails closed", CRS(1), "2026-10-27", 1, "linkedin_pending_live",
    switch=SP + "\nlinkedin_pending_live: 2026-10-27 09:40 412", offer=OFF(1, "2026-10-26"))
oic("a live line with a thousands comma fails closed", CRS(1), "2026-10-27", 1, "linkedin_pending_live",
    switch=SP + "\nlinkedin_pending_live: 2026-10-27 1,012", offer=OFF(1, "2026-10-26"))
oic("of two live lines on one day, the last one wins", CRS(1), "2026-10-27", "pass",
    switch=SP + "\nlinkedin_pending_live: 2026-10-27 412 | before the withdrawals"
    + "\nlinkedin_pending_live: 2026-10-27 395 | after them", offer=OFF(1, "2026-10-26"), refuse=["STOPPED"])
COUNT += 1
_sup = lint.icp_supply({"a": {"notes": act("2026-10-19", "offer"), "qualified": "true"},
                        "b": {"notes": act("2026-10-19"), "qualified": "true"}}, {}, {}, {},
                       "2026-10-20", "offer")
if _sup != 1:
    FAILURES.append(f"icp_supply: expected 1 active offer row, got {_sup}")
COUNT += 1
if lint.active_icp(SWITCH, "2026-10-19") != "primary" or lint.active_icp(SWITCH, "2026-10-20") != "offer" \
        or lint.active_icp("", "2026-10-20") != "primary":
    FAILURES.append("active_icp: the switch line is not read by its date")

# The hand made batches in fixtures/single-message/: one that passes, one that trips every
# refusal. These are the files to run by hand when you want to see the gate work.
FX = os.path.join(HERE, "fixtures", "single-message")
COUNT += 1
# Linted as of 2026-10-07: the fixture's li_active dates are fixed, and the active only rule
# (Zalo, 2026-10-06) reads them against the day linted.
code, out = run_lint([os.path.join(FX, "notes-pass.json"), "--fixture", "--date", "2026-10-07"])
if code != 2 or "FIXTURE PASS" not in out:
    FAILURES.append(f"fixtures/single-message/notes-pass.json --fixture: expected exit 2 FIXTURE PASS, got {code}:\n{out}")
COUNT += 1
code, out = run_lint([os.path.join(FX, "notes-pass.json")])
if code != 1 or "inside the skill itself" not in out:
    FAILURES.append(f"fixtures/single-message/notes-pass.json without --fixture: expected the inside-the-skill refusal, got {code}:\n{out}")
COUNT += 1
code, out = run_lint([os.path.join(FX, "notes-refuse.json"), "--fixture", "--date", "2026-10-07"])
for want in ["entry 1 carries 2 notes", "kind 'bump2'", "banned phrase: 'last one from me'",
             "prospect fx-sent-fb already got its one message",
             "prospect fx-sent-cross already got its one message",
             "a connection request that carried a note",
             "prospect fx-cold is at COLD", "a connection note",
             "prospect fx-replied is at REPLIED", "prospect fx-dead is DEAD",
             "a 'sent_parts' field",
             # the connect first rule (Zalo, 2026-10-04)
             "prospect fx-prospects-only has no FRIEND row",
             "prospect fx-connect-pending's connection request is not accepted",
             "open profile message lane (O1) was retired",
             "InMail lane (I1) was retired",
             # the friend request kind (2026-10-05)
             "prospect fx-friend-pending already has a FRIEND row",
             "a note on a friend request",
             # the LinkedIn plan (Zalo, 2026-10-06)
             "prospect fx-inactive was last active on LinkedIn on 2026-08-20",
             "withdrawals of the September note invites start 2026-10-14"]:
    if want not in out:
        FAILURES.append(f"fixtures/single-message/notes-refuse.json: missing {want!r}:\n{out}")
if code != 1:
    FAILURES.append(f"fixtures/single-message/notes-refuse.json: expected exit 1, got {code}")
COUNT += 1
code, out = run_lint([os.path.join(HERE, "fixtures", "new-families.json"), "--no-history"])
if code != 2 or "COPY PASS" not in out:
    FAILURES.append(f"fixtures/new-families.json: expected exit 2 COPY PASS, got {code}:\n{out}")


print(f"{COUNT} cases")
if FAILURES:
    print(f"{len(FAILURES)} FAILURE(S):")
    for f in FAILURES: print("  " + f)
    sys.exit(1)
print("ALL PASS")
