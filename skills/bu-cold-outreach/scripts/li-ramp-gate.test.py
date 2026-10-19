#!/usr/bin/env python3
"""Tests for li-ramp-gate.py, the LinkedIn ramp gate of Zalo's plan of 2026-10-06. Run:
python3 li-ramp-gate.test.py

Every case builds a throwaway working folder (config.md with the ramp table and the
`invitations cap 10` hold, prospects.csv with dated li_active evidence, pipeline.csv with the
accepts, sent-log.csv with the CONNECT rows, learnings.md) and runs the script as of a day.
"""
import datetime, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GATE = os.path.join(HERE, "li-ramp-gate.py")
POST = "https://www." + "linked" + "in.com/posts/fixture"
RAMP = """linkedin_ramp_step_0: from 2026-10-05 | 5 a day | 35 in 7 days | gate none
linkedin_ramp_step_1: from 2026-10-13 | 10 a day | 50 in 7 days | gate none (Zalo's word, 2026-10-06)
linkedin_ramp_step_2: from 2026-10-27 | 15 a day | 75 in 7 days | gate 4 or more of the first 20 active invites accepted at 14 days
linkedin_ramp_step_3: from 2026-11-10 | 20 a day | 100 in 7 days | gate 6 or more of the latest 20 active invites aged 14 days accepted
linkedin_ramp_step_2_decision: pending
linkedin_ramp_step_3_decision: pending
linkedin_ramp_stop: none
"""
HOLD = "linkedin | invitations cap 10 | until the accept gate has a measured number, no date | ramp hold\n"
FAILURES, COUNT = [], 0


def day_plus(d, n):
    return (datetime.date.fromisoformat(d) + datetime.timedelta(days=n)).isoformat()


def folder(invites, ramp=RAMP, warnings="", extra_log=()):
    """invites: (pid, send day, accepted, active) tuples."""
    root = tempfile.mkdtemp(prefix="bu-gate-")
    with open(os.path.join(root, "config.md"), "w") as f:
        f.write("# Config\n\n```\n" + ramp + "```\n\nHolds:\n\n```\n" + HOLD + "```\n\nWarnings:\n\n```\n"
                + warnings + "```\n")
    with open(os.path.join(root, "prospects.csv"), "w") as f:
        f.write("prospect_id,metro,qualified,notes\n")
        for pid, d, acc, active in invites:
            note = f"li_active: {day_plus(d, -3)} {POST}; li_icp: primary" if active else ""
            f.write(f"{pid},US,true,{note}\n")
    with open(os.path.join(root, "pipeline.csv"), "w") as f:
        f.write("prospect_id,business_name,metro,tier,channel,profile_url,owner_name,stage,last_touch,"
                "next_due,angle,side_note,demo_link,demo_views_last,touches,notes\n")
        for pid, d, acc, active in invites:
            v = f"connection_request: accepted {day_plus(d, 3)}" if acc else f"connection_request: pending {d}"
            f.write(f"{pid},Fixture,US,D,li,u,P,FOUND,,,D-li-P1,,,,0,{v}\n")
    with open(os.path.join(root, "sent-log.csv"), "w") as f:
        f.write("timestamp_et,channel,prospect_id,profile_url,stage,message_sha1,message_head,variant,"
                "opener_type,message_text\n")
        for pid, d, acc, active in invites:
            f.write(f"{d} 09:00,li,{pid},u,CONNECT,,,D-li-P1,,\n")
        for row in extra_log:
            f.write(row + "\n")
    with open(os.path.join(root, "learnings.md"), "w") as f:
        f.write("## Current read\n\nnothing yet\n")
    return root


def run(root, day, *extra):
    r = subprocess.run([sys.executable, GATE, "--folder", root, "--date", day] + list(extra),
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def case(name, invites, day, want_exit, *want, apply=False, ramp=RAMP, warnings="", extra_log=(),
         config_has=(), config_lacks=(), learnings_has=(), extra=()):
    global COUNT
    COUNT += 1
    root = folder(invites, ramp, warnings, extra_log)
    try:
        before = open(os.path.join(root, "config.md")).read()
        code, out = run(root, day, *(["--apply"] if apply else []), *extra)
        cfg = open(os.path.join(root, "config.md")).read()
        learn = open(os.path.join(root, "learnings.md")).read()
        if code != want_exit:
            FAILURES.append(f"{name}: expected exit {want_exit}, got {code}\n{out}")
        for w in want:
            if w not in out:
                FAILURES.append(f"{name}: expected {w!r} in:\n{out}")
        for w in config_has:
            if w not in cfg:
                FAILURES.append(f"{name}: expected {w!r} in config.md:\n{cfg}")
        for w in config_lacks:
            if w in cfg:
                FAILURES.append(f"{name}: did not expect {w!r} in config.md")
        for w in learnings_has:
            if w not in learn:
                FAILURES.append(f"{name}: expected {w!r} in learnings.md:\n{learn}")
        if not apply and cfg != before:
            FAILURES.append(f"{name}: a run without --apply changed config.md")
        if not apply and os.path.exists(os.path.join(root, f"config.md.bak-{day.replace('-', '')}-ramp")):
            FAILURES.append(f"{name}: a run without --apply wrote a backup")
    finally:
        shutil.rmtree(root)


def cohort(n, accepted, start="2026-10-07", per_day=5, active=True, prefix="i"):
    """n invites, 5 a day from `start`; `accepted` of them, spread evenly through the first 20
    (so the latest 20 hold accepts too, as a real cohort would)."""
    m = min(n, 20)
    idx = {int(j * m / accepted) for j in range(accepted)} if accepted else set()
    return [(f"{prefix}{i}", day_plus(start, i // per_day), i in idx, active) for i in range(n)]


# Nothing is due before a gated step's date.
case("step 0: nothing to decide", cohort(10, 0), "2026-10-08", 4, "NOTHING TO DECIDE")
case("step 1 in force before 2026-10-27: nothing to decide", cohort(20, 5), "2026-10-20", 4,
     "(step 1)", "NOTHING TO DECIDE")
# Step 2 on the first 20 active invites.
case("step 2 gate holds: 5 of the first 20 accepted, read only", cohort(25, 5), "2026-10-27", 0,
     "GATE HOLDS: step 2 may apply", "5 of 20 accepted")
case("step 2 gate holds and --apply writes it, the cap 10 hold comes off, learnings logged",
     cohort(25, 5), "2026-10-27", 0, "APPLIED", apply=True,
     config_has=["linkedin_ramp_step_2_decision: applied 2026-10-27 (5 of 20 first"],
     config_lacks=["linkedin | invitations cap 10 |"],
     learnings_has=["- 2026-10-27: STEP 2 APPLIED", "## LinkedIn ramp decisions"])
case("step 2 gate exactly at 4 of 20 holds", cohort(20, 4), "2026-10-27", 0, "GATE HOLDS")
case("step 2 gate fails at 3 of 20 and --apply writes refused", cohort(20, 3), "2026-10-27", 1,
     "GATE NOT MET", apply=True,
     config_has=["linkedin_ramp_step_2_decision: refused 2026-10-27 (3 of 20", "linkedin | invitations cap 10 |"],
     learnings_has=["STEP 2 REFUSED"])
case("step 2 not readable while the 20th active invite is under 14 days old",
     cohort(20, 10, start="2026-10-14"), "2026-10-27", 2, "NOT READABLE YET")
case("inactive invites do not count toward the cohort", cohort(20, 10, active=False), "2026-10-27", 2,
     "Active invites logged since 2026-10-06: 0")
case("note-less requests before 2026-10-06 do not count", cohort(20, 10, start="2026-09-25"),
     "2026-10-27", 2, "NOT READABLE YET")
# Step 3 on the latest 20 aged, after step 2.
S2 = RAMP.replace("linkedin_ramp_step_2_decision: pending", "linkedin_ramp_step_2_decision: applied 2026-10-27")
case("step 3 holds on the latest 20 aged: 7 accepted", cohort(20, 2) + cohort(20, 7, start="2026-10-20", prefix="j"),
     "2026-11-10", 0, "GATE HOLDS: step 3", ramp=S2)
case("step 3 fails at 5 of the latest 20", cohort(20, 9) + cohort(20, 5, start="2026-10-20", prefix="j"),
     "2026-11-10", 1, "GATE NOT MET", ramp=S2)
BOTH = cohort(20, 10) + cohort(20, 10, start="2026-10-20", prefix="j")
case("step 3 is not due before its date", BOTH, "2026-11-03", 4, "NOTHING TO DECIDE", ramp=S2)
case("step 3 is not decided while step 2 is pending", BOTH, "2026-11-10", 0,
     "GATE HOLDS: step 2", "first 20")
# Stop rules, at every step.
case("a LinkedIn warning fires the stop and --apply writes it",
     cohort(10, 1), "2026-10-15", 3, "STOP RULE FIRED", apply=True,
     warnings="2026-10-14 09:00 ET | linkedin | You've reached the weekly invitation limit\n",
     config_has=["linkedin_ramp_stop: 2026-10-15 a LinkedIn warning event on 2026-10-14"],
     learnings_has=["STOP:"])
case("a Facebook warning is not a LinkedIn stop", cohort(10, 1), "2026-10-15", 4,
     "None fired", warnings="2026-10-14 09:00 ET | facebook | Can't Send Request\n")
case("acceptance under 10 percent on the latest 20 aged fires the stop", cohort(20, 1), "2026-10-27", 3,
     "acceptance under 10 percent")
case("2 of 20 is not under 10 percent", cohort(20, 2), "2026-10-24", 4, "None fired")
case("more than 300 pending fires the stop", cohort(5, 0), "2026-10-15", 3, "over 300",
     extra_log=[f"2026-09-01 10:00,li,old{i},u,CONNECT,,,D-li-P1,," for i in range(300)])
case("a live pending count overrides the estimate", cohort(5, 0), "2026-10-15", 3, "live Sent count",
     extra=("--pending-live", "301"))
case("a recorded stop is reported and nothing is decided after it", cohort(25, 5), "2026-10-27", 4,
     "the ramp is stopped since 2026-10-20",
     ramp=RAMP.replace("linkedin_ramp_stop: none", "linkedin_ramp_stop: 2026-10-20 warning"))
case("Zalo's restart lifts the recorded stop", cohort(25, 5), "2026-10-27", 0, "GATE HOLDS",
     ramp=RAMP.replace("linkedin_ramp_stop: none", "linkedin_ramp_stop: 2026-10-20 warning")
     + "linkedin_ramp_restart: 2026-10-26\n")

# The offer owner pace (Zalo, 2026-10-16: "We need to do 40 requests per day") replaces the ramp
# from its line, while the offer owner ICP is on: the gate decides nothing, writes nothing, and
# never turns the home service cohort's low acceptance into a stop line that would stop the pace.
PACE = ("linkedin_icp: offer | from 2026-10-22 | Zalo\n"
        "linkedin_offer_pace: from 2026-10-22 | 40 a day | 200 in 7 days | weekdays only | Zalo\n")
case("the pace in force: nothing to decide, nothing written", cohort(25, 5), "2026-10-27", 4,
     "offer owner pace", "40 a day", apply=True, ramp=RAMP + PACE,
     config_lacks=["linkedin_ramp_step_2_decision: applied", "linkedin_ramp_stop: 2026-10-27"])
case("the pace in force: a low home service acceptance writes no stop", cohort(20, 1), "2026-10-27", 4,
     "offer owner pace", apply=True, ramp=RAMP + PACE, config_lacks=["linkedin_ramp_stop: 2026-10-27"])
case("the pace line before its date: the ramp is read as before", cohort(25, 5), "2026-10-21", 4,
     "NOTHING TO DECIDE", ramp=RAMP + PACE.replace("2026-10-22", "2026-10-30"))

print(f"{COUNT} cases")
if FAILURES:
    print(f"{len(FAILURES)} FAILURE(S):")
    for f in FAILURES:
        print("  " + f)
    sys.exit(1)
print("ALL PASS")
