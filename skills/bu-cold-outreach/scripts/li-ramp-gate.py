#!/usr/bin/env python3
"""The LinkedIn ramp gate (Zalo's plan of 2026-10-06, "Ok go w recommendations"): measure the
acceptance of ACTIVE connection requests, read the stop rules, and decide the next step of the
ramp table in config.md, so a session (or a scheduled check) can decide a step by itself and
every decision lands in config.md and learnings.md the same way.

The plan, as config.md carries it (`linkedin_ramp_step_N:` lines; note-lint.py enforces the
number in force):
  step 0  5 a day,  35 in 7 days  through 2026-10-12
  step 1  10 a day, 50 in 7 days  from 2026-10-13 (Zalo's word, no gate)
  step 2  15 a day, 75 in 7 days  from about 2026-10-27, only if 4 or more of the FIRST 20
          active invites were accepted at 14 days (20 percent)
  step 3  20 a day, 100 in 7 days from about 2026-11-10, only if 6 or more of the LATEST 20
          active invites aged 14 days were accepted (30 percent), and only after step 2
  Stop rules, at every step: any LinkedIn warning event, acceptance under 10 percent on the
  latest 20 active invites aged 14 days, or more than 300 pending invitations. A stop drops
  the ramp to step 0 (5 a day) until Zalo writes `linkedin_ramp_restart: YYYY-MM-DD`.

The measurement, deterministic from the working folder:
  * An ACTIVE invite is a LinkedIn CONNECT row in sent-log.csv with nothing typed, sent on or
    after 2026-10-06, to a prospect whose notes (pipeline.csv or prospects.csv) carry a dated
    `li_active: YYYY-MM-DD <post link>` between 30 days before the send and the send day.
  * It is ACCEPTED when the pipeline row records `connection_request: accepted YYYY-MM-DD`, or
    its stage shows the accept happened (SENT or COLD after the one message, or a reply).
    Step 2b of the daily loop writes the marker the day a session sees the accept in the
    invitation manager or the thread.
  * It counts once it is 14 days old on the day measured. Fewer than 20 aged active invites
    means the gate is not readable yet, and nothing is decided.
  * Pending is the file estimate in note-lint.py (CONNECT rows of the last 180 days with no
    accept, reply or withdrawal, plus the two requests outside this rail), or the live Sent
    manager count when a session passes it with --pending-live N.

Usage:
  li-ramp-gate.py [--folder <working folder>] [--date YYYY-MM-DD] [--pending-live N] [--apply]
  Without --apply it writes nothing. With --apply it writes, only when there is a decision:
    a stop that fired     linkedin_ramp_stop: <day> <the rule and its numbers>
    a gate that holds     linkedin_ramp_step_N_decision: applied <day> (<A> of 20 ...)
                          and, at step 2, removes the `linkedin | invitations cap 10 |` hold
                          line whose condition (a measured accept number) is now met
    a gate that failed    linkedin_ramp_step_N_decision: refused <day> (<A> of 20 ...)
  and one dated line per decision under "LinkedIn ramp decisions" in learnings.md. config.md is
  backed up as config.md.bak-YYYYMMDD-ramp before the first write of the day.
  Exit: 0 a step may apply (or was applied), 1 the gate failed (refused), 2 not readable yet,
  3 a stop rule fired, 4 nothing to decide today, 5 an error.

Run it only while codex-bare is idle or from Astra's own session: config.md is Astra's file
during a session.
"""
import argparse, datetime, importlib.util, os, re, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("notelint", os.path.join(HERE, "note-lint.py"))
lint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lint)

DEFAULT_FOLDER = os.path.join(os.path.expanduser("~"), "Documents", "Clients", "Black Umbrella",
                              "Delta Division", "AI Division", "Cold Outreach")
GATES = {2: (4, "first"), 3: (6, "latest")}     # accepted needed of 20, which 20
FLOOR_OF_20 = 2                                  # under 10 percent: 0 or 1 of 20
COHORT = 20
AGE_DAYS = 14
DECISIONS_HEADER = "## LinkedIn ramp decisions"
DECISIONS_MARK = "<!-- li-ramp-gate.py writes here, newest first -->"


def active_dates(notes_txt):
    out = []
    for m in lint.ACTIVE_RE.finditer(notes_txt or ""):
        if lint.DAY_RE.match(m.group(1)) and lint.EVIDENCE_LINK_RE.match(m.group(2) or ""):
            out.append(m.group(1))
    return out


def measure(folder, day):
    pipe, sent, known, requests = lint.load_history(folder)
    prospects, log = lint.load_li_rows(folder)
    invites = []
    for r in log:
        ch = lint.CHANNEL_ALIASES.get((r.get("channel") or "").strip().lower(), "")
        stage = (r.get("stage") or "").strip().upper()
        when = (r.get("timestamp_et") or "").strip()
        typed = any((r.get(k) or "").strip() not in ("", lint.EMPTY_SHA1)
                    for k in ("message_text", "message_sha1", "message_head"))
        pid = lint.pid_of(r.get("prospect_id"))
        if ch != "linkedin" or stage != "CONNECT" or typed or not pid:
            continue
        sent_day = when[:10]
        if not lint.DAY_RE.match(sent_day) or sent_day < lint.LI_RULES_FROM or sent_day > day:
            continue
        row = pipe.get(pid) or {}
        dates = active_dates(row.get("notes")) + active_dates((prospects.get(pid) or {}).get("notes"))
        if not any(lint.day_minus(sent_day, lint.ACTIVE_DAYS) <= d <= sent_day for d in dates):
            continue
        stage_p = (row.get("stage") or "").strip().upper()
        accepted = bool(re.search(r"(?i)\bconnection_request\s*:\s*accepted\b", row.get("notes") or "")) \
            or stage_p in ({"SENT", "COLD"} | lint.ZALO_STAGES)
        age = (datetime.date.fromisoformat(day) - datetime.date.fromisoformat(sent_day)).days
        invites.append({"pid": pid, "when": when, "day": sent_day, "age": age, "accepted": accepted})
    invites.sort(key=lambda x: x["when"])
    seen, uniq = set(), []
    for i in invites:
        if i["pid"] not in seen:
            seen.add(i["pid"]); uniq.append(i)
    return uniq, pipe, log


def describe(group):
    a = sum(1 for g in group if g["accepted"])
    return a, (f"{a} of {len(group)} accepted ({round(100 * a / len(group))} percent), sent "
               f"{group[0]['day']} to {group[-1]['day']}, the youngest {min(g['age'] for g in group)} days old")


def write_line(text, pattern, new_line):
    """Replace the one line matching `pattern` (a full line regex), or fail."""
    found = list(re.finditer(pattern, text, flags=re.M))
    if len(found) != 1:
        raise SystemExit(f"FAIL: expected one line matching {pattern!r} in config.md, found {len(found)}")
    m = found[0]
    return text[:m.start()] + new_line + text[m.end():]


def log_decision(folder, day, line):
    path = os.path.join(folder, "learnings.md")
    text = open(path, encoding="utf-8").read()
    entry = f"- {day}: {line}\n"
    if DECISIONS_MARK in text:
        text = text.replace(DECISIONS_MARK + "\n", DECISIONS_MARK + "\n" + entry, 1)
    else:
        text = text.rstrip("\n") + f"\n\n{DECISIONS_HEADER}\n\n{DECISIONS_MARK}\n{entry}"
    tmp = path + ".tmp"
    open(tmp, "w", encoding="utf-8").write(text)
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description="The LinkedIn ramp gate (Zalo's plan of 2026-10-06).")
    ap.add_argument("--folder", default=DEFAULT_FOLDER)
    ap.add_argument("--date", help="measure as of YYYY-MM-DD (default: today, US Eastern)")
    ap.add_argument("--pending-live", type=int, help="the live Sent manager count, when read")
    ap.add_argument("--apply", action="store_true", help="write the decision, if there is one")
    args = ap.parse_args(argv)
    day = args.date or lint.today_et()
    try:
        cfg = lint.load_li_config(args.folder)
        invites, pipe, log = measure(args.folder, day)
    except (ValueError, OSError) as e:
        print(f"FAIL: {e}"); sys.exit(5)
    pending = lint.pending_estimate(pipe, log, day)
    if args.pending_live is not None:
        pending = args.pending_live
    per_day, per_week, step, why = lint.li_number(cfg, day, pending, log, pipe)
    print(f"LinkedIn ramp gate as of {day} (li-ramp-gate.py, the plan of 2026-10-06)")
    print(f"In force: {per_day} a day, {per_week} in 7 days ({why})")
    if lint.offer_pace(cfg, day):
        # Zalo, 2026-10-16: "We need to do 40 requests per day". From the pace line, while the
        # offer owner ICP is on, the pace replaces the ramp table: no step is decided and no stop
        # line is written here, so the retired home service cohort's acceptance can never stop
        # the pace. The pace's own stops are automatic in note-lint.py (pace_number).
        print("VERDICT: NOTHING TO DECIDE: the offer owner pace is in force, so the ramp table "
              "and its stop rules are not read and nothing is written. The pace's stops (a "
              "LinkedIn warning, a stop line, more than 400 pending, under 10 of the latest 100 "
              "aged 7 days accepted) are automatic in note-lint.py")
        sys.exit(4)
    aged = [i for i in invites if i["age"] >= AGE_DAYS]
    print(f"Active invites logged since {lint.LI_RULES_FROM}: {len(invites)}, {len(aged)} of them "
          f"{AGE_DAYS} days old or more")

    # The stop rules, at every step.
    fired = []
    restart = cfg["restart"]
    warns = [w for w in cfg["warnings"] if lint.LI_RULES_FROM <= w[0] <= day and w[0] >= restart]
    if warns:
        fired.append(f"a LinkedIn warning event on {warns[-1][0]} ({warns[-1][1][:80]})")
    latest = aged[-COHORT:]
    floor_line = "not readable yet (fewer than 20 aged active invites)"
    if len(latest) == COHORT:
        a, text = describe(latest)
        floor_line = text
        if a < FLOOR_OF_20:
            fired.append(f"acceptance under 10 percent on the latest 20 active invites aged "
                         f"{AGE_DAYS} days: {text}")
    if pending > lint.PENDING_STOP:
        fired.append(f"{pending} pending invitations ({'live Sent count' if args.pending_live is not None else 'file estimate'}), over {lint.PENDING_STOP}")
    print(f"Stop rules: LinkedIn warnings since {lint.LI_RULES_FROM}: {len(warns)}. Acceptance on "
          f"the latest 20 aged: {floor_line}, floor 10 percent. Pending: {pending} "
          f"({'live' if args.pending_live is not None else 'file estimate'}), stop over "
          f"{lint.PENDING_STOP}. {'FIRED: ' + '; '.join(fired) if fired else 'None fired.'}")
    stop_day = (cfg["stops"][-1][0] if cfg["stops"] else "none")
    stopped = stop_day != "none" and stop_day <= day and stop_day >= restart

    text = open(cfg["path"], encoding="utf-8-sig").read()
    backup = os.path.join(args.folder, f"config.md.bak-{day.replace('-', '')}-ramp")

    def save(new_text):
        if not os.path.exists(backup):
            shutil.copy2(cfg["path"], backup)
        tmp = cfg["path"] + ".tmp"
        open(tmp, "w", encoding="utf-8").write(new_text)
        os.replace(tmp, cfg["path"])

    if fired:
        if stopped:
            print(f"VERDICT: STOP RULE FIRED, already recorded (linkedin_ramp_stop {stop_day}). "
                  "Only Zalo restarts the ramp (linkedin_ramp_restart: YYYY-MM-DD)")
            sys.exit(3)
        reason = fired[0]
        print(f"VERDICT: STOP RULE FIRED: {reason}. The ramp drops to step 0, 5 a day")
        if args.apply:
            save(write_line(text, r"^linkedin_ramp_stop\s*:.*$", f"linkedin_ramp_stop: {day} {reason}"))
            log_decision(args.folder, day, f"STOP: {reason}. linkedin_ramp_stop written; LinkedIn "
                                           "back to step 0 (5 a day, 35 in 7 days) until Zalo "
                                           "writes linkedin_ramp_restart. (li-ramp-gate.py --apply)")
            print("APPLIED: linkedin_ramp_stop written to config.md, decision logged in learnings.md")
        sys.exit(3)
    if stopped:
        print(f"VERDICT: the ramp is stopped since {stop_day}; no step is decided while it is. "
              "Only Zalo restarts it")
        sys.exit(4)

    # The next gated step whose date has arrived and whose decision is pending.
    nxt = None
    for k in sorted(cfg["steps"]):
        s = cfg["steps"][k]
        if s["gate"].lower().startswith("none") or (step is not None and k <= step):
            continue
        verdict, when = cfg["decisions"].get(k, ("pending", None))
        if verdict == "pending" and s["from"] <= day and (k - 1 == step):
            nxt = k
        break
    if nxt is None:
        print(f"VERDICT: NOTHING TO DECIDE on {day}: no gated step is due with a pending decision "
              f"(step in force: {step})")
        sys.exit(4)
    need, which = GATES[nxt]
    group = aged[:COHORT] if which == "first" else aged[-COHORT:]
    if which == "first":
        firsts = invites[:COHORT]
        if len(firsts) < COHORT or any(i["age"] < AGE_DAYS for i in firsts):
            print(f"Step {nxt} gate: NOT READABLE YET: {len(firsts)} active invites logged in the "
                  f"first 20, {sum(1 for i in firsts if i['age'] >= AGE_DAYS)} of them {AGE_DAYS} days old")
            print(f"VERDICT: NOT READABLE YET for step {nxt}; read again tomorrow")
            sys.exit(2)
        group = firsts
    elif len(group) < COHORT:
        print(f"Step {nxt} gate: NOT READABLE YET: {len(group)} active invites aged {AGE_DAYS} days")
        print(f"VERDICT: NOT READABLE YET for step {nxt}; read again tomorrow")
        sys.exit(2)
    a, desc = describe(group)
    s = cfg["steps"][nxt]
    print(f"Step {nxt} gate ({s['day']} a day, {s['week']} in 7 days): the {which} 20 active invites: "
          f"{desc}; needs {need} of 20")
    if a >= need:
        print(f"VERDICT: GATE HOLDS: step {nxt} may apply from {day}")
        if args.apply:
            new = write_line(text, rf"^linkedin_ramp_step_{nxt}_decision\s*:.*$",
                             f"linkedin_ramp_step_{nxt}_decision: applied {day} ({a} of 20 {which} "
                             f"active invites accepted at {AGE_DAYS} days, li-ramp-gate.py)")
            removed = ""
            if nxt == 2:
                lines = [ln for ln in new.split("\n") if ln.strip().startswith("linkedin | invitations cap 10 |")]
                if lines:
                    new = new.replace(lines[0] + "\n", "", 1)
                    removed = " The `linkedin | invitations cap 10` hold line came off: its condition, a measured accept number, is met."
            save(new)
            log_decision(args.folder, day, f"STEP {nxt} APPLIED: {s['day']} a day, {s['week']} in 7 "
                                           f"days. Gate: the {which} 20 active invites, {desc}; "
                                           f"needed {need}.{removed} (li-ramp-gate.py --apply)")
            print(f"APPLIED: step {nxt} decision written to config.md, logged in learnings.md.{removed}")
        sys.exit(0)
    print(f"VERDICT: GATE NOT MET: step {nxt} is refused; LinkedIn stays at step {step}")
    if args.apply:
        save(write_line(text, rf"^linkedin_ramp_step_{nxt}_decision\s*:.*$",
                        f"linkedin_ramp_step_{nxt}_decision: refused {day} ({a} of 20 {which} active "
                        f"invites accepted at {AGE_DAYS} days, needed {need}; li-ramp-gate.py)"))
        log_decision(args.folder, day, f"STEP {nxt} REFUSED: the {which} 20 active invites, {desc}; "
                                       f"needed {need}. LinkedIn stays at step {step}; only Zalo "
                                       "reopens it. (li-ramp-gate.py --apply)")
        print(f"APPLIED: step {nxt} refusal written to config.md, logged in learnings.md")
    sys.exit(1)


if __name__ == "__main__":
    main()
