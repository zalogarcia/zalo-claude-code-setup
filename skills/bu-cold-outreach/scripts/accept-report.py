#!/usr/bin/env python3
"""The daily accept report of the connections only rail (Zalo, 2026-10-16).

Zalo, Telegram, about 6:00 PM ET, after seeing the three drafted first messages: "For the
outreach you only need to do the connections, I will chat with them." From the switch line in
the working folder's config.md (`linkedin_icp: offer | from YYYY-MM-DD`) Astra sends LinkedIn
connection requests with no note and nothing else (note-lint.py refuses every LinkedIn message),
and Zalo DMs the people who accept, by hand. This script tells him who they are: ONE Telegram
message a day, and nothing at all on a day nobody accepted.

Who is listed: every pipeline.csv row whose LAST `connection_request:` verdict is `accepted` with
a real date on or after the switch date and not after the day, that is not DEAD, and that is not
in accept-report-log.csv yet. Astra writes that verdict when a session sees the accept (SKILL.md
Step 2b). Offer owner rows come first; an in flight home service row that accepts is listed too,
marked, because the rail sends it nothing either.

Each person: name, headline, company, profile link, the date they accepted, and the one fact from
the hunt that makes a good opener: their post (date, first words, link), else their booking link,
else their offer.

  accept-report.py [--folder F] [--date YYYY-MM-DD] --dry-run   print the message, send nothing
  accept-report.py [--folder F] --send                            send it to Zalo's Telegram

It also carries the pace's STOP NOTICE (M's steer on Zalo's 40 a day, 2026-10-16: "stop the
day, mark the hold, tell M through the accept report"). While the offer owner pace
(`linkedin_offer_pace:` in config.md) is in force and note-lint.py's number for the day is 0
because a stop fired (a LinkedIn warning event or a `linkedin_ramp_stop:` line after the pace
began, more than 400 pending invitations, fewer than 10 of the latest 100 requests aged 7 days
accepted) or a hold line stops it, the report says which, once per stop, on a day nobody accepted
too. A weekend is not a stop.

The only file it writes is its own ledger, accept-report-log.csv in the working folder: the
people and the stop it sent, only after Telegram answers ok (so a failed send is listed again the
next day), and a `stop-clear` row, with no send, on a `--send` run that finds the pace clear after
a stop it told (so the next stop is told again). Telegram credentials
come from ~/.claude/settings.local.json (they are not in a background worker's environment);
the token goes to curl on stdin, never on the command line.

Exit: 0 sent, or nothing to report (no new accept and no new stop; then nothing is sent); 2 a
dry run; 1 an error (the folder or config.md unreadable, or the send failed).

social-gate: loads no social page. The profile and post links are data read from the CSVs and
go into the Telegram text; the only network call is the Bot API sendMessage.
"""
import argparse, csv, datetime, hashlib, importlib.util, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("notelint", os.path.join(HERE, "note-lint.py"))
lint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lint)

HOME = os.path.expanduser("~")
DEFAULT_FOLDER = os.path.join(HOME, "Documents", "Clients", "Black Umbrella", "Delta Division",
                              "AI Division", "Cold Outreach")
SETTINGS_LOCAL = os.path.join(HOME, ".claude", "settings.local.json")
THROTTLE = os.path.join(HOME, "dev", "claude-telegram-bridge", "tg-throttle.json")
LEDGER = "accept-report-log.csv"
LEDGER_HEAD = ["reported_et", "prospect_id", "accepted", "message_id"]
LIMIT = 3900                     # Telegram caps a message at 4096 characters
HEADLINE_MAX, FACT_MAX = 110, 170
HUNT_HEAD_CUT = 140             # li-active-hunt.py keeps this much of a post in li_post_head
DASHES = re.compile(r"\s*[\u2012\u2013\u2014\u2015\u2212]\s*")
FIELD_SPLIT = re.compile(r";\s*(?=[a-z_]{2,30}\s*:\s)")


def clip(text, n):
    text = " ".join(DASHES.sub(", ", text or "").split())
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0].rstrip(" ,;:.")
    return cut + "..."


def fields(notes):
    """The `key: value` pairs of a prospect's notes. Split only where a new key starts, so a
    `;` inside a post quote stays in the quote."""
    out = {}
    for part in FIELD_SPLIT.split(notes or ""):
        key, sep, value = part.partition(":")
        if sep and re.fullmatch(r"\s*[a-z_]{2,30}\s*", key):
            out.setdefault(key.strip(), value.strip())
    return out


def name_of(raw):
    raw = " ".join(DASHES.sub(", ", raw or "").split())
    return raw.title() if raw.isupper() else raw


def opener(f):
    """(label, text, link) of the one fact that makes a good opener, or None."""
    active = (f.get("li_active") or "").split()
    post_day = active[0] if active and lint.DAY_RE.match(active[0]) else ""
    post_link = active[1] if len(active) > 1 else ""
    head = f.get("li_post_head") or ""
    if head:
        label = f"their post of {post_day}" if post_day else "their post"
        text = clip(head, FACT_MAX)
        if len(head) >= HUNT_HEAD_CUT - 2 and not text.endswith("..."):
            # The hunt keeps 140 characters of the post, cut mid word: end on a whole word.
            text = text.rsplit(" ", 1)[0].rstrip(" ,;:.") + "..."
        return label, f"\"{text}\"", post_link
    if post_day and post_link:
        return f"their post of {post_day}", "", post_link
    if f.get("cta_url"):
        return "their booking link", "", f["cta_url"]
    if f.get("offer_signal"):
        return "their offer", clip(f["offer_signal"], FACT_MAX), ""
    return None


def read_rows(path):
    try:
        return lint.read_csv(path)[1]
    except OSError as e:
        raise ValueError(f"cannot read {path} ({e.strerror or e}). On iCloud run `brctl download` "
                         "on it, wait a few seconds, and run again")


def ledger_rows(folder):
    path = os.path.join(folder, LEDGER)
    if not os.path.exists(path):
        return []
    return read_rows(path)


def switch_day(folder, day):
    """The `from` day of the offer switch in force on `day`, or None when it is not in force."""
    try:
        txt = open(os.path.join(folder, "config.md"), encoding="utf-8-sig").read()
    except OSError as e:
        raise ValueError(f"cannot read config.md in {folder} ({e.strerror or e}). On iCloud run "
                         "`brctl download` on it, wait a few seconds, and run again")
    since = None
    for start, which in lint.icp_switches(txt):
        if start <= day:
            since = start if which == "offer" else None
    return since


def accepted(folder, day):
    """(people to list, the switch day, the last report day). Each person is a dict."""
    since = switch_day(folder, day)
    if since is None:
        return [], None, None
    done = ledger_rows(folder)
    reported = {lint.pid_of(r.get("prospect_id")) for r in done}
    # The last report is the last row that went out (a stop-clear row sends nothing).
    sent_rows = [r for r in done if (r.get("message_id") or "").strip()]
    last = max((r.get("reported_et") or "")[:10] for r in sent_rows) if sent_rows else None
    offer = {}
    for name in lint.offer_files(folder):
        for r in read_rows(os.path.join(folder, name)):
            offer.setdefault(lint.pid_of(r.get("prospect_id")), r)
    home = None
    people = []
    for row in read_rows(os.path.join(folder, "pipeline.csv")):
        pid = lint.pid_of(row.get("prospect_id"))
        stage = (row.get("stage") or "").strip().upper()
        if not pid or pid in reported or stage == "DEAD":
            continue
        verdict, when = lint.last_verdict(row.get("notes") or "", "connection_request")
        # An accept written with no clean date is listed, marked, never dropped (QA, 2026-10-16).
        if verdict != "accepted" or (when and (when < since or when > day)):
            continue
        when = when or ""
        src = offer.get(pid)
        if src is None:
            if home is None:  # prospects.csv is large; read it only when a home row accepted
                home = {lint.pid_of(r.get("prospect_id")): r
                        for r in read_rows(os.path.join(folder, "prospects.csv"))}
            src = home.get(pid) or {}
        f = fields(src.get("notes") or "")
        people.append({
            "pid": pid, "accepted": when, "offer": pid in offer,
            "replied": stage in lint.ZALO_STAGES,
            "name": name_of(src.get("owner_name") or row.get("owner_name")) or "(no name on file)",
            "headline": clip(src.get("owner_title") or f.get("li_headline") or "", HEADLINE_MAX),
            "company": clip(src.get("business_name") or row.get("business_name") or "", 90),
            "profile": (src.get("owner_linkedin_url") or row.get("profile_url") or "").strip(),
            "opener": opener(f),
        })
    people.sort(key=lambda p: (not p["offer"], p["accepted"] or "9999", p["name"].lower()))
    return people, since, last



def stop_key(reason):
    """A stop's ledger key: its words and dates, not its counts, so one stop is reported once
    while its pending number moves, and a warning on another day is a new stop."""
    reason = reason.replace(" (the live Sent count)", "")  # one pending episode, either source
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", reason)
    core = re.sub(r"\d+", "N", re.sub(r"\d{4}-\d{2}-\d{2}", "D", reason))
    return hashlib.sha1((core + "|" + ",".join(dates)).encode()).hexdigest()[:10]


CLEAR = ("clear", "")


def stop_notice(folder, day):
    """(key, line) when the offer owner pace is in force on `day` and stopped; CLEAR when it is
    in force and nothing stops it; None when it is not in force."""
    try:
        txt = open(os.path.join(folder, "config.md"), encoding="utf-8-sig").read()
    except OSError:
        return None  # accepted() has already said so
    if not lint.PACE_RE.search(txt) or lint.active_icp(txt, day) != "offer":
        return None
    try:
        cfg = lint.load_li_config(folder)
        if not lint.offer_pace(cfg, day):
            return None
        pipe = lint.load_history(folder)[0]
        log = lint.load_li_rows(folder)[1]
    except (ValueError, OSError) as e:
        reason = f"the LinkedIn number cannot be read today ({clip(str(e), 200)})"
        return stop_key("unreadable " + day), (f"LinkedIn requests are STOPPED: {reason}. The batch "
                                               "lint refuses every request until it can be read.")
    pending = lint.pending_estimate(pipe, log, day)
    why = lint.li_number(cfg, day, pending, log, pipe)[3]
    m = re.search(r"STOPPED by (.+?)\. A stop rule", why)
    if m:
        reason = m.group(1)
        if "pending invitations" in reason:
            clears = ("It clears by itself once pending is back to 400 or under: the daily "
                      "withdrawals of requests 21 days old lower it.")
        elif "accepted of the latest" in reason:
            clears = ("While it holds no new request goes out, so it clears only as late accepts "
                      "come in, or with your `linkedin_ramp_restart: YYYY-MM-DD` line in "
                      "config.md, which starts a new count from that date.")
        else:
            clears = ("It clears only with your `linkedin_ramp_restart: YYYY-MM-DD` line in "
                      "config.md.")
    else:
        m = re.search(r"the hold `([^`]+)` stops it", why)
        if not m:
            return CLEAR
        reason = f"the hold line `{m.group(1)}`"
        clears = "It lifts on its date, or when you lift it."
    return stop_key(reason), (f"LinkedIn requests are STOPPED: {clip(reason, 300)}. Nothing more "
                              f"goes out until it clears. {clears}")


def accepted_on(p):
    return f"accepted {p['accepted']}" if p["accepted"] else "accept date not recorded"


def entry(i, p):
    lines = [f"{i}. {p['name']}, {accepted_on(p)}"
             + ("" if p["offer"] else " (home service row, the old ICP)")]
    if p["headline"]:
        lines.append(f"Headline: {p['headline']}")
    if p["company"]:
        lines.append(f"Company: {p['company']}")
    lines.append(f"Profile: {p['profile'] or '(no link on file)'}")
    if p["opener"]:
        label, text, link = p["opener"]
        lines.append(f"Opener, {label}: {text or link}")
        if text and link:
            lines.append(f"Post: {link}")
    if p["replied"]:
        lines.append("They already wrote to you: the thread is open in your LinkedIn inbox.")
    return "\n".join(lines)


def compact(i, p):
    return f"{i}. {p['name']}, {p['company'] or 'no company on file'}, {accepted_on(p)}: {p['profile']}"


def build(people, since, last, stop=None):
    """(message text, the people it names). At most LIMIT characters. Everyone fits when they
    can: the first ones in full and the rest on one line each, with as many in full as leave room
    for all the others (QA, 2026-10-16: full entries alone held 9 people). Whoever does not fit
    even on one line waits for the next report. `stop` is the stop notice, put first."""
    if not people:
        return stop, []
    after = f"since the last report ({last})" if last else f"since the switch ({since})"
    prefix = stop + "\n\n" if stop else ""

    def head(n):
        # Plain concatenation: a stop reason may hold a brace (QA, 2026-10-16).
        return (prefix + f"LinkedIn accepts for you to DM by hand: {n} new {after}. Astra sent "
                "them a connection request with no note and nothing else. Each thread is yours.")

    def text_for(full, short, rest):
        body = [entry(i + 1, p) for i, p in enumerate(people[:full])]
        body += [compact(full + i + 1, p) for i, p in enumerate(people[full:full + short])]
        if rest:
            body.append(f"{rest} more accepted; they come in the next report.")
        return "\n\n".join([head(full + short)] + body)

    for full in range(len(people), -1, -1):
        text = text_for(full, len(people) - full, 0)
        if len(text) <= LIMIT:
            return text, people
    short = len(people)
    while short > 0 and len(text_for(0, short, len(people) - short)) > LIMIT:
        short -= 1
    return text_for(0, short, len(people) - short), people[:short]


def telegram_send(text):
    """(ok, message_id or the reason). The token goes to curl on stdin, never in argv."""
    try:
        env = json.load(open(SETTINGS_LOCAL)).get("env", {})
    except (OSError, ValueError):
        env = {}
    tok, cid = env.get("TELEGRAM_BOT_TOKEN", ""), env.get("TELEGRAM_CHAT_ID", "")
    if not tok or not cid:
        return False, "no Telegram credentials in settings.local.json"
    try:
        th = json.load(open(THROTTLE))
        if float(th.get("until", 0)) / 1000.0 > time.time():
            return False, "the bridge has Telegram throttled for a few seconds; run again"
    except (OSError, ValueError, TypeError):
        pass
    cfg = 'url = "https://api.telegram.org/bot%s/sendMessage"\n' % tok
    r = subprocess.run(["curl", "-s", "-m", "20", "-K", "-",
                        "--data-urlencode", f"chat_id={cid}",
                        "--data-urlencode", f"text={text}",
                        "--data-urlencode", 'link_preview_options={"is_disabled":true}'],
                       input=cfg, capture_output=True, text=True)
    try:
        reply = json.loads(r.stdout or "{}")
    except ValueError:
        reply = {}
    if r.returncode == 0 and reply.get("ok") is True:
        return True, str((reply.get("result") or {}).get("message_id", ""))
    return False, f"send failed (curl exit {r.returncode}, {reply.get('description', 'no reply')})"


def write_ledger(folder, named, message_id, now, stop_key_=None, clear_day=None):
    path = os.path.join(folder, LEDGER)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(LEDGER_HEAD)
        for p in named:
            w.writerow([now, p["pid"], p["accepted"], message_id])
        if stop_key_:
            w.writerow([now, "stop", stop_key_, message_id])
        if clear_day:
            w.writerow([now, "stop-clear", clear_day, ""])


def run(folder, day, send, sender=telegram_send, now=None):
    """(exit code, the output lines). `sender` is replaceable for the tests."""
    try:
        people, since, last = accepted(folder, day)
    except ValueError as e:
        return 1, [f"ERROR: {e}"]
    if since is None:
        return 0, [f"NOTHING TO REPORT: the connections only switch is not in force on {day} "
                   "(config.md has no `linkedin_icp: offer | from YYYY-MM-DD` line dated on or "
                   "before it). Nothing sent."]
    notice = stop_notice(folder, day)
    # A stop is told once per EPISODE: the stop rows since the latest clear row (QA, 2026-10-16).
    told = set()
    for r in ledger_rows(folder):
        kind = (r.get("prospect_id") or "").strip()
        if kind == "stop-clear":
            told.clear()
        elif kind == "stop":
            told.add((r.get("accepted") or "").strip())
    if notice == CLEAR:
        notice = None
        if told and send:
            write_ledger(folder, [], "", now or datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                         clear_day=day)
    elif notice and notice[0] in told:
        notice = None
    if not people and not notice:
        after = f"the last report ({last})" if last else f"the switch ({since})"
        return 0, [f"NOTHING TO REPORT: no LinkedIn accept since {after}, and no new stop. "
                   "Nothing sent."]
    text, named = build(people, since, last, notice[1] if notice else None)
    with_stop = " and a stop notice" if notice else ""
    if not send:
        return 2, [text, "", f"DRY RUN: {len(named)} people{with_stop}, {len(text)} characters. "
                   "Nothing sent, the ledger is untouched."]
    ok, info = sender(text)
    if not ok:
        return 1, [f"ERROR: {info}. Nothing recorded; they are listed again on the next run."]
    now = now or datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    write_ledger(folder, named, info, now, notice[0] if notice else None)
    offer_n = sum(1 for p in named if p["offer"])
    return 0, [f"SENT: the accept report, {len(named)} people ({offer_n} offer owners){with_stop}, "
               f"Telegram message {info}. Recorded in {LEDGER}."]


def main(argv=None):
    ap = argparse.ArgumentParser(description="The daily LinkedIn accept report for Zalo.")
    ap.add_argument("--folder", default=DEFAULT_FOLDER)
    ap.add_argument("--date", help="read as of YYYY-MM-DD (dry runs only)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="print the message, send nothing")
    mode.add_argument("--send", action="store_true", help="send it as ONE Telegram message")
    args = ap.parse_args(argv)
    today = lint.today_et()
    day = (args.date or today).strip()
    if not lint.DAY_RE.match(day):
        print(f"ERROR: --date {args.date!r} is not YYYY-MM-DD"); return 1
    if args.send and day != today:
        print("ERROR: --send reads today only; use --date with --dry-run"); return 1
    code, lines = run(args.folder, day, args.send)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
