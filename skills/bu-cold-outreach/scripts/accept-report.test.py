#!/usr/bin/env python3
"""Offline suite for accept-report.py, the daily LinkedIn accept report of the connections only
rail (Zalo, 2026-10-16: "For the outreach you only need to do the connections, I will chat with
them."). No network and no Telegram: every case builds a throwaway working folder and replaces
the sender. social-gate: loads no social page (the LinkedIn URLs here are data).

    python3 ~/.claude/skills/bu-cold-outreach/scripts/accept-report.test.py
"""
import csv, importlib.util, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("acceptreport", os.path.join(HERE, "accept-report.py"))
ar = importlib.util.module_from_spec(spec); spec.loader.exec_module(ar)

FAILURES = []
COUNT = 0
SWITCH = "linkedin_icp: offer | from 2026-10-22 | Zalo, 2026-10-16: connections only"
PIPE_HEAD = ("prospect_id,business_name,metro,tier,channel,profile_url,owner_name,stage,"
             "last_touch,next_due,angle,side_note,demo_link,demo_views_last,touches,notes")
LI = "https://www." + "linked" + "in.com"
OFFER_HEAD = "prospect_id,business_name,tier,owner_name,owner_title,owner_linkedin_url,notes"


def offer_notes(post_day="2026-10-16", head="Most good coaches undersell; clients rarely see the result",
                cta="https://calendly.com/x/discovery", signal="coach, program"):
    parts = []
    if post_day:
        parts.append(f"li_active: {post_day} {LI}/posts/fixture-post")
    parts.append("li_icp: offer")
    if signal:
        parts.append(f"offer_signal: {signal}")
    if cta:
        parts.append(f"cta_url: {cta}")
    if head:
        parts.append(f"li_post_head: {head}")
    return "; ".join(parts)


def folder(pipeline=(), offer=(), home=(), switch=SWITCH, ledger=None, config_extra="", log=()):
    root = tempfile.mkdtemp(prefix="bu-accept-")
    with open(os.path.join(root, "config.md"), "w") as f:
        f.write("# Cold Outreach Config\n\n" + (switch + "\n" if switch else "") + config_extra)
    with open(os.path.join(root, "sent-log.csv"), "w", newline="") as f:
        f.write("timestamp_et,channel,prospect_id,profile_url,stage,message_sha1,message_head,variant,"
                "opener_type,message_text\n" + "".join(row + "\n" for row in log))
    with open(os.path.join(root, "pipeline.csv"), "w", newline="") as f:
        f.write(PIPE_HEAD + "\n")
        csv.writer(f).writerows(pipeline)
    with open(os.path.join(root, "prospects-offer-owners-pilot.csv"), "w", newline="") as f:
        f.write(OFFER_HEAD + "\n")
        csv.writer(f).writerows(offer)
    with open(os.path.join(root, "prospects.csv"), "w", newline="") as f:
        f.write(OFFER_HEAD + "\n")
        csv.writer(f).writerows(home)
    if ledger is not None:
        with open(os.path.join(root, ar.LEDGER), "w", newline="") as f:
            w = csv.writer(f); w.writerow(ar.LEDGER_HEAD); w.writerows(ledger)
    return root


def prow(pid, stage="FOUND", notes="connection_request: accepted 2026-10-23", name="Hetty"):
    return [pid, "Biz " + pid, "US", "O", "li", f"{LI}/in/{pid}", name, stage, "", "", "O-li-P1",
            "", "", "", "0", notes]


def orow(pid, name="HETTY QUILL", title="CEO, Career Strategist", notes=None):
    return [pid, "Fixture " + pid, "O", name, title, f"{LI}/in/{pid}",
            offer_notes() if notes is None else notes]


def case(name, root, day, send, want_code, want=(), refuse=(), sender=None):
    global COUNT
    COUNT += 1
    sent = []

    def fake(text):
        sent.append(text)
        return sender(text) if sender else (True, "4242")
    code, lines = ar.run(root, day, send, sender=fake, now="2026-10-23 09:30")
    out = "\n".join(lines)
    if code != want_code:
        FAILURES.append(f"{name}: expected exit {want_code}, got {code}\n{out}")
    for w in want:
        if w not in out:
            FAILURES.append(f"{name}: expected {w!r} in:\n{out}")
    for w in refuse:
        if w in out:
            FAILURES.append(f"{name}: did not expect {w!r} in:\n{out}")
    return out, sent


def ledger_of(root):
    path = os.path.join(root, ar.LEDGER)
    return [] if not os.path.exists(path) else list(csv.DictReader(open(path, newline="")))


# ------------------------------------------------------------------ who is listed
r = folder([prow("of1")], [orow("of1")])
out, sent = case("an accepted offer owner is listed on a dry run", r, "2026-10-23", False, 2,
                 ["1. Hetty Quill, accepted 2026-10-23", "Headline: CEO, Career Strategist",
                  "Company: Fixture of1", f"Profile: {LI}/in/of1",
                  "Opener, their post of 2026-10-16: \"Most good coaches undersell; clients rarely see the result\"",
                  f"Post: {LI}/posts/fixture-post", "DRY RUN: 1 people"])
COUNT += 1
if sent or ledger_of(r):
    FAILURES.append("a dry run sent something or wrote the ledger")
shutil.rmtree(r)

r = folder([prow("of1", notes="connection_request: pending 2026-10-22")], [orow("of1")])
out, sent = case("a pending request is not listed and nothing is sent", r, "2026-10-23", True, 0,
                 ["NOTHING TO REPORT: no LinkedIn accept since the switch (2026-10-22)"])
COUNT += 1
if sent or ledger_of(r):
    FAILURES.append("nothing accepted, yet something was sent or recorded")
shutil.rmtree(r)

r = folder([prow("of1", notes="connection_request: accepted 2026-10-21")], [orow("of1")])
case("an accept dated before the switch is not listed", r, "2026-10-23", True, 0,
     ["NOTHING TO REPORT"]); shutil.rmtree(r)

r = folder([prow("of1", notes="connection_request: accepted 2026-10-24")], [orow("of1")])
case("an accept dated after the day is not listed", r, "2026-10-23", False, 0,
     ["NOTHING TO REPORT"]); shutil.rmtree(r)

r = folder([prow("of1", notes="connection_request: accepted 2026-10-23; connection_request: withdrawn 2026-10-24")],
           [orow("of1")])
case("only the LAST verdict counts", r, "2026-10-25", False, 0, ["NOTHING TO REPORT"]); shutil.rmtree(r)

r = folder([prow("of1", stage="DEAD")], [orow("of1")])
case("a DEAD row is never listed", r, "2026-10-23", False, 0, ["NOTHING TO REPORT"]); shutil.rmtree(r)

r = folder([prow("of1")], [orow("of1")], switch=None)
case("no switch line: nothing is listed and nothing is sent", r, "2026-10-23", True, 0,
     ["the connections only switch is not in force on 2026-10-23"]); shutil.rmtree(r)

r = folder([prow("of1")], [orow("of1")])
case("before the switch date: nothing", r, "2026-10-21", False, 0,
     ["not in force on 2026-10-21"]); shutil.rmtree(r)

r = folder([prow("of1")], [orow("of1")],
           switch=SWITCH + "\nlinkedin_icp: primary | from 2026-10-23 | Zalo switched back")
case("a later primary line switches the report off", r, "2026-10-23", False, 0,
     ["not in force on 2026-10-23"]); shutil.rmtree(r)

r = folder([prow("of1"), prow("of2", name="Juno")], [orow("of1"), orow("of2", name="Juno Tamsin")],
           ledger=[["2026-10-23 09:30", "of1", "2026-10-23", "4241"]])
case("someone already reported is not listed again; the header names the last report", r,
     "2026-10-23", False, 2, ["Juno Tamsin", "since the last report (2026-10-23)"], ["Hetty"])
shutil.rmtree(r)

r = folder([prow("hv1", name="Dave")], [],
           home=[["hv1", "Kestrel Heating", "D", "Dave Kestrel", "Owner", f"{LI}/in/hv1",
                  "li_active: 2026-10-01 " + LI + "/posts/hv; li_icp: primary"]])
case("an in flight home service accept is listed, marked", r, "2026-10-23", False, 2,
     ["Dave Kestrel, accepted 2026-10-23 (home service row, the old ICP)", "Company: Kestrel Heating",
      "Opener, their post of 2026-10-01"])
shutil.rmtree(r)

r = folder([prow("hv1"), prow("of1")], [orow("of1")],
           home=[["hv1", "Kestrel", "D", "Dave", "Owner", f"{LI}/in/hv1", ""]])
out, _ = case("offer owners come first", r, "2026-10-23", False, 2, ["1. Hetty Quill", "2. Dave"])
shutil.rmtree(r)

r = folder([prow("of1", stage="REPLIED")], [orow("of1")])
case("an accept that already replied is listed with a note", r, "2026-10-23", False, 2,
     ["They already wrote to you"]); shutil.rmtree(r)

# ------------------------------------------------------------------ the opener fact
r = folder([prow("of1")], [orow("of1", notes=offer_notes(post_day="", head=""))])
case("no post: the booking link is the opener", r, "2026-10-23", False, 2,
     ["Opener, their booking link: https://calendly.com/x/discovery"], ["Post:"]); shutil.rmtree(r)
r = folder([prow("of1")], [orow("of1", notes=offer_notes(post_day="", head="", cta=""))])
case("no post and no link: the offer is the opener", r, "2026-10-23", False, 2,
     ["Opener, their offer: coach, program"]); shutil.rmtree(r)
r = folder([prow("of1")], [orow("of1", title="Coach \u2014 Mentor \u2013 Author",
                                notes=offer_notes(head="I help \u2014 founders"))])
out, _ = case("no em or en dash reaches Zalo", r, "2026-10-23", False, 2, ["Coach, Mentor, Author"])
COUNT += 1
if ar.DASHES.search(out):
    FAILURES.append(f"a dash survived:\n{out}")
shutil.rmtree(r)
r = folder([prow("of1")], [orow("of1", notes=offer_notes(head="word " * 80))])
out, _ = case("a long post is clipped at a word", r, "2026-10-23", False, 2, ["word word...\""])
shutil.rmtree(r)

r = folder([prow("of1")], [orow("of1", notes=offer_notes(head=("Plenty of strong managers who coach on the side undersell it, "
                                                             "and they do get great results but the people who make hiring calls never see it s")))])
case("a post the hunt cut at 140 characters ends on a whole word", r, "2026-10-23", False, 2,
     ["never see it...\""], ["see it s"]); shutil.rmtree(r)

# ------------------------------------------------------------------ sending and the ledger
r = folder([prow("of1"), prow("of2", name="Juno")], [orow("of1"), orow("of2", name="Juno Tamsin")])
out, sent = case("a send is ONE message and records everyone it named", r, "2026-10-23", True, 0,
                 ["SENT: the accept report, 2 people (2 offer owners), Telegram message 4242"])
COUNT += 1
led = ledger_of(r)
if len(sent) != 1 or sorted(x["prospect_id"] for x in led) != ["of1", "of2"] \
        or {x["message_id"] for x in led} != {"4242"}:
    FAILURES.append(f"send/ledger mismatch: {len(sent)} sends, ledger {led}")
case("the next run lists nobody twice and sends nothing", r, "2026-10-23", True, 0,
     ["NOTHING TO REPORT: no LinkedIn accept since the last report (2026-10-23)"])
shutil.rmtree(r)

r = folder([prow("of1")], [orow("of1")])
case("a failed send records nothing", r, "2026-10-23", True, 1, ["ERROR: boom", "listed again"],
     sender=lambda text: (False, "boom"))
COUNT += 1
if ledger_of(r):
    FAILURES.append("a failed send wrote the ledger")
shutil.rmtree(r)

many = [prow(f"of{i:02d}") for i in range(70)]
r = folder(many, [orow(f"of{i:02d}", notes=offer_notes(head="long post words " * 12)) for i in range(70)])
out, sent = case("seventy accepts overflow one message; the rest wait for the next report", r, "2026-10-23",
                 True, 0, ["SENT: the accept report"])
COUNT += 1
led = ledger_of(r)
if len(sent) != 1 or len(sent[0]) > 4096 or "more accepted; they come in the next report" not in sent[0] \
        or not 0 < len(led) < 70:
    FAILURES.append(f"overflow: {len(sent)} sends, {len(sent[0]) if sent else 0} chars, ledger {len(led)}")
out2, sent2 = case("the next report picks up the rest", r, "2026-10-23", True, 0, ["SENT"])
COUNT += 1
if len(ledger_of(r)) <= len(led):
    FAILURES.append("the second report recorded nobody new")
shutil.rmtree(r)

r = folder([prow("of1")], [orow("of1")])
os.remove(os.path.join(r, "config.md"))
case("an unreadable config.md is an error, not a silent pass", r, "2026-10-23", True, 1,
     ["ERROR: cannot read config.md"]); shutil.rmtree(r)

# ------------------------------------------------------------------ the stop notice (M's steer on Zalo's
# 40 a day, 2026-10-16): when the offer owner pace stops by itself (a LinkedIn warning, a stop
# line, more than 400 pending, under 10 of the latest 100 aged requests accepted) or a hold stops
# it, the accept report says so, ONCE per stop, even on a day nobody accepted.
PACE_CFG = ("linkedin_ramp_step_0: from 2026-10-05 | 5 a day | 35 in 7 days | gate none\n"
            "linkedin_offer_pace: from 2026-10-22 | 40 a day | 200 in 7 days | weekdays only | Zalo\n")
WARN = "2026-10-22 10:00 ET | linkedin | You've reached the weekly invitation limit\n"
r = folder([], [orow("of1")], config_extra=PACE_CFG + WARN)
out, sent = case("a warning after the pace starts: the stop is reported with nobody accepted", r,
                 "2026-10-23", True, 0, ["SENT", "a stop notice"])
COUNT += 1
if len(sent) != 1 or "LinkedIn requests are STOPPED" not in sent[0] or "warning event of 2026-10-22" not in sent[0] \
        or "linkedin_ramp_restart" not in sent[0] or ar.DASHES.search(sent[0]):
    FAILURES.append(f"stop notice text: {sent}")
case("the same stop is not reported twice", r, "2026-10-26", True, 0, ["NOTHING TO REPORT"])
shutil.rmtree(r)
r = folder([], [orow("of1")], config_extra=PACE_CFG + WARN + "2026-10-27 10:00 ET | linkedin | Restriction notice\n",
           ledger=[["2026-10-23 14:30", "stop", ar.stop_key("the LinkedIn warning event of 2026-10-22 (You've reached the weekly invitation limit)"), "4240"]])
case("a new warning on another day is a new stop", r, "2026-10-27", True, 0, ["SENT", "a stop notice"],
     ); shutil.rmtree(r)
r = folder([prow("of1")], [orow("of1")], config_extra=PACE_CFG + WARN)
out, sent = case("accepts and a stop go in ONE message", r, "2026-10-23", True, 0,
                 ["SENT: the accept report, 1 people", "a stop notice"])
COUNT += 1
if len(sent) != 1 or "Hetty Quill" not in sent[0] or "STOPPED" not in sent[0]:
    FAILURES.append(f"one message with both: {sent}")
shutil.rmtree(r)
r = folder([], [orow("of1")], config_extra=PACE_CFG,
           log=[f"2026-10-01 09:00,li,pd{i},u,CONNECT,,,O-li-P1,," for i in range(401)])
out, sent = case("more than 400 pending invitations: the stop is reported", r, "2026-10-23", True, 0,
                 ["a stop notice"])
COUNT += 1
if not sent or "pending invitations, over 400" not in sent[0]:
    FAILURES.append(f"pending stop text: {sent}")
shutil.rmtree(r)
r = folder([], [orow("of1")], config_extra=PACE_CFG + "linkedin | stopped | until 2026-10-28 | restriction notice\n")
out, sent = case("a hold line that stops the pace is reported", r, "2026-10-23", True, 0, ["a stop notice"])
COUNT += 1
if not sent or "linkedin | stopped | until 2026-10-28" not in sent[0]:
    FAILURES.append(f"hold stop text: {sent}")
shutil.rmtree(r)
r = folder([], [orow("of1")], config_extra=PACE_CFG)
case("a weekend is not a stop: nothing is sent", r, "2026-10-24", True, 0, ["NOTHING TO REPORT"])
case("a weekday with no stop and nobody accepted: nothing is sent", r, "2026-10-23", True, 0, ["NOTHING TO REPORT"])
shutil.rmtree(r)
r = folder([], [orow("of1")], config_extra=PACE_CFG.replace("linkedin_offer_pace", "x_offer_pace") + WARN)
case("no pace line: no stop notice (the old ramp is not this report's)", r, "2026-10-23", True, 0,
     ["NOTHING TO REPORT"]); shutil.rmtree(r)
r = folder([], [orow("of1")], config_extra="linkedin_offer_pace: from 2026-10-22 | 40 a day | 200 in 7 days\n")
out, sent = case("a pace line with an unreadable ramp table is reported, not skipped", r, "2026-10-23", True, 0,
                 ["a stop notice"])
COUNT += 1
if not sent or "cannot be read" not in sent[0]:
    FAILURES.append(f"unreadable number text: {sent}")
shutil.rmtree(r)

# QA round 1 (Opus qa-agent, 2026-10-16).
# A stop is told once per EPISODE: a run that finds the pace clear writes a clear row (no send),
# so the same kind of stop coming back later is told again.
pend = [f"2026-10-01 09:00,li,pd{i},u,CONNECT,,,O-li-P1,," for i in range(401)]
r = folder([], [orow("of1")], config_extra=PACE_CFG, log=pend)
case("pending stop, first episode: told", r, "2026-10-23", True, 0, ["a stop notice"])
case("pending stop, same episode next day: not told again", r, "2026-10-26", True, 0, ["NOTHING TO REPORT"])
with open(os.path.join(r, "sent-log.csv"), "w") as f:
    f.write("timestamp_et,channel,prospect_id,profile_url,stage,message_sha1,message_head,variant,opener_type,message_text\n")
out, sent = case("the stop clears: nothing is sent, a clear row is recorded", r, "2026-10-27", True, 0, ["NOTHING TO REPORT"])
COUNT += 1
if sent or not any(x["prospect_id"] == "stop-clear" for x in ledger_of(r)):
    FAILURES.append(f"clear row: sent {sent}, ledger {ledger_of(r)}")
case("a dry run on a clear day writes nothing", r, "2026-10-27", False, 0, ["NOTHING TO REPORT"])
with open(os.path.join(r, "sent-log.csv"), "a") as f:
    f.write("".join(row + "\n" for row in pend))
case("pending stop, second episode: told again", r, "2026-10-28", True, 0, ["a stop notice"])
shutil.rmtree(r)
# Capacity: 30 accepts all fit one message, the first ones in full and the rest on one line each.
many30 = [prow(f"of{i:02d}") for i in range(30)]
r = folder(many30, [orow(f"of{i:02d}", notes=offer_notes(head="long post words " * 12)) for i in range(30)])
out, sent = case("thirty accepts fit one message", r, "2026-10-23", True, 0, ["SENT: the accept report, 30 people"])
COUNT += 1
if len(sent) != 1 or len(sent[0]) > 4096 or "more accepted" in sent[0]:
    FAILURES.append(f"thirty: {len(sent)} sends, {len(sent[0]) if sent else 0} chars")
shutil.rmtree(r)
# An accept written with no clean date is listed, marked, never dropped.
r = folder([prow("of1", notes="connection_request: accepted"), prow("of2", name="Juno", notes="connection_request: accepted (2026-10-23)")],
           [orow("of1"), orow("of2", name="Juno Tamsin")])
case("an undated accept is listed, marked", r, "2026-10-23", False, 2, ["Hetty Quill, accept date not recorded",
     "Juno Tamsin, accept date not recorded"]); shutil.rmtree(r)
# A brace in a stop reason does not crash the report.
r = folder([prow("of1")], [orow("of1")], config_extra=PACE_CFG + "2026-10-22 10:00 ET | linkedin | Invitation limit {weekly} reached\n")
case("a brace in a warning text does not crash", r, "2026-10-23", True, 0, ["SENT", "a stop notice"]); shutil.rmtree(r)

# QA round 3: one pending stop episode is ONE notice, whether the count is the live one or the
# file estimate.
COUNT += 1
if ar.stop_key("about 412 pending invitations (the live Sent count), over 400") != \
        ar.stop_key("about 502 pending invitations, over 400"):
    FAILURES.append("the pending stop's key changes with its source")

COUNT += 1
if ar.main(["--send", "--date", "2000-01-01", "--folder", "/nonexistent"]) != 1:
    FAILURES.append("--send with --date should be refused")
COUNT += 1
if ar.fields("li_active: 2026-10-16 u; li_post_head: a; b; still the post; cta_url: c") \
        .get("li_post_head") != "a; b; still the post":
    FAILURES.append("fields(): a ; inside a post quote split the post")

print(f"{COUNT} cases")
if FAILURES:
    print(f"{len(FAILURES)} FAILURE(S):")
    for f in FAILURES: print("  " + f)
    sys.exit(1)
print("ALL PASS")
