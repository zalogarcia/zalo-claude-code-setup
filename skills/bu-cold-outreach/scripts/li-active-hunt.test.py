#!/usr/bin/env python3
"""Offline suite for li-active-hunt.py: the offer owner ICP filters (Zalo, 2026-10-16: "I mean
who sell offers"), the file rule (offer rows never go to prospects.csv) and the row it writes.
No network, no Apify, no pacing gate: every case calls a pure function or builds rows from
stage data held in memory. social-gate: loads no social page (the LinkedIn URLs here are data).

    python3 ~/.claude/skills/bu-cold-outreach/scripts/li-active-hunt.test.py
"""
import importlib.util, os, re, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("hunt", os.path.join(HERE, "li-active-hunt.py"))
hunt = importlib.util.module_from_spec(spec); spec.loader.exec_module(hunt)
lspec = importlib.util.spec_from_file_location("notelint", os.path.join(HERE, "note-lint.py"))
lint = importlib.util.module_from_spec(lspec); lspec.loader.exec_module(lint)

FAILURES = []
COUNT = 0


def check(name, got, want):
    global COUNT
    COUNT += 1
    if got != want:
        FAILURES.append(f"{name}: expected {want!r}, got {got!r}")


def raises(name, fn):
    global COUNT
    COUNT += 1
    try:
        fn()
    except SystemExit:
        return
    FAILURES.append(f"{name}: expected a refusal (SystemExit), got none")


# ------------------------------------------------------------------ titles
for t in ["Founder", "Founder & CEO", "Executive Coach", "Business Coach", "Owner",
          "Principal Consultant", "Course Creator", "Managing Partner"]:
    check(f"title in: {t}", hunt.offer_title_ok(t), True)
for t in ["Founder | Executive Coach at Acme", "Owner and Lead Consultant"]:
    check(f"title in, an owner word wins: {t}", hunt.offer_title_ok(t), True)
for t in ["Vice President and Coach", "Founder's Assistant"]:
    check(f"title out, never an owner: {t}", hunt.offer_title_ok(t), False)
for t in ["Senior Consultant", "Sr. Consultant / Team Coach", "Coach at BetterUp",
          "Account Executive", "Appointment Setter", "High Ticket Closer", "Vice President",
          "Marketing Manager", "Executive Assistant", "Director of Operations", "Student"]:
    check(f"title out: {t}", hunt.offer_title_ok(t), False)

# ------------------------------------------------------------------ the offer shown
check("signals: a coach headline", "coaching" in hunt.offer_signals("Leadership coaching for founders"), True)
check("signals: 'helping' alone is not an offer", hunt.offer_signals("Helping people grow"), [])
check("signals: 'I help' is", hunt.offer_signals("I help founders scale"), ["i help"])
check("category: coaching first", hunt.offer_category("Coach and consultant"), "coaching")
check("category: consulting", hunt.offer_category("Strategy consulting firm"), "consulting")
check("category: course", hunt.offer_category("Online academy for designers"), "course")
check("category: program", hunt.offer_category("Founder mastermind"), "program")
check("category: none", hunt.offer_category("Plumbing and drains"), "")

# ------------------------------------------------------------------ the headline exclusions
for h, want in [("Executive coach. Leaders are learning to lead next to AI every single day.", False),
                ("Former hiring manager, now a resume writer and career coach.", False),
                ("Psychology based coaching for leaders", False),
                ("I build AI automation for coaches", True),
                ("High ticket closer for coaching offers", True),
                ("Appointment setting for consultants", True),
                ("Licensed therapist and coach", True),
                ("Realtor and mindset coach", True),
                ("I help agency owners scale to 1M", False),
                ("I help coaches book more calls with AI", True),
                ("Licensed Clinical Social Worker and coach", True)]:
    check(f"headline exclusion: {h[:40]}", bool(hunt.OFFER_NOT_HEADLINE_RE.search(h)), want)

# ------------------------------------------------------------------ the company exclusions
for c, want in [("Acme Marketing Agency", True), ("Bright Path Coaching", False),
                ("Talent Recruiting Partners", True), ("Smith Consulting Group", False),
                ("Iron Gym", True), ("Family Outreach Center Individual and Family Services", True),
                ("Peak Heating and Air", True), ("Lamplight Mastermind", False),
                ("School of Sales", False), ("Retail Coach Co", False),
                ("Legacy Wealth Builders Mastermind", False), ("Lincoln High School", True),
                ("Acme Wealth Management", True), ("Retail", True)]:
    check(f"company exclusion: {c}", bool(hunt.OFFER_NOT_COMPANY_RE.search(c)), want)

# ------------------------------------------------------------------ the pick
pos = [{"title": "Founder & Head Coach", "companyName": "Bright Path Coaching"}]
check("pick: a founder coach", hunt.offer_pick({"summary": "I help leaders"}, pos)[0] is not None, True)
check("pick: an AI automation seller is out",
      hunt.offer_pick({"summary": "I build AI automation for coaches"}, pos)[0], None)
check("pick: no owner title",
      hunt.offer_pick({"summary": "I help leaders"}, [{"title": "Account Manager", "companyName": "Bright Path Coaching"}])[1],
      "no owner, founder, coach or consultant title")
check("pick: an agency company",
      hunt.offer_pick({"summary": "I help leaders"}, [{"title": "Founder", "companyName": "Bright Marketing Agency"}])[1],
      "not an offer owner company (agency, recruiter, software, regulated, trade)")

# ------------------------------------------------------------------ the file rule
check("out: primary appends to prospects.csv", hunt.out_name("primary", None), "prospects.csv")
check("out: offer default", hunt.out_name("offer", None), "prospects-offer-owners.csv")
check("out: offer pilot", hunt.out_name("offer", "prospects-offer-owners-pilot.csv"),
      "prospects-offer-owners-pilot.csv")
raises("out: offer rows never go to prospects.csv", lambda: hunt.out_name("offer", "prospects.csv"))
raises("out: offer rows stay in the working folder", lambda: hunt.out_name("offer", "../prospects-offer-owners.csv"))
raises("out: --out is offer only", lambda: hunt.out_name("primary", "prospects-offer-owners.csv"))
check("the hunt and the lint read the same files",
      [bool(hunt.OFFER_FILE_RE.match(n)) == bool(lint.OFFER_FILE_RE.match(n)) for n in
       ["prospects-offer-owners.csv", "prospects-offer-owners-pilot.csv",
        "prospects-offer-owners-pilot.csv.bak-20261016", "prospects.csv", "prospects-all.csv"]],
      [True] * 5)
tmp = tempfile.mkdtemp(prefix="bu-hunt-")
for n in ["prospects.csv", "prospects-offer-owners-pilot.csv", "prospects-offer-owners-reserve.csv",
          "prospects-offer-owners-pilot.csv.bak-20261016", "prospects.bak-20261006-li-active.csv"]:
    open(os.path.join(tmp, n), "w").write("prospect_id\n")
check("offer_files: the two offer files, never a backup", hunt.offer_files(tmp),
      ["prospects-offer-owners-pilot.csv", "prospects-offer-owners-reserve.csv"])
check("the lint lists the same offer files", lint.offer_files(tmp), hunt.offer_files(tmp))
shutil.rmtree(tmp)

# ------------------------------------------------------------------ URLs in the notes
check("scrub_url: no lint token survives in a URL", hunt.scrub_url("https://x.example/?li_icp:primary;a|b c"),
      "https://x.example/?li-:primary%3Ba%7Cbc")
check("scrub_url: the lint reads no ICP from a scrubbed URL",
      lint.icp_of({"notes": "li_icp: offer; cta_url: " + hunt.scrub_url("https://x.example/?li_icp:primary")}, None),
      "offer")

# ------------------------------------------------------------------ the row it writes
h = hunt.Hunt.__new__(hunt.Hunt)
h.day, h.seen, h.icp = "2026-10-16", {}, "offer"
person = {"sid": "s1", "first": "Zelda", "last": "Fixture", "title": "Founder",
          "company": "Nine Gates Mastermind", "company_url": "https://www.linkedin.com/company/x",
          "location": "Austin, Texas, United States", "summary": "I help founders; build a | business",
          "post_date": "2026-10-15", "post_link": "https://www.linkedin.com/posts/fixture",
          "post_head": "Real talk: a lot of founders sell freedom then", "profile": "https://www.linkedin.com/in/fixture",
          "headline": "Founder, Nine Gates Mastermind | I help founders stop running everything",
          "photo": "https://media.licdn.com/dms/image/v2/D56/profile-displayphoto-shrink_400_400/0/1"}
company = {"name": "Nine Gates Mastermind", "website": "https://ninegatesmastermind.com/",
           "employeeCountRange": {"start": 2, "end": 10}, "description": "A mastermind for founders",
           "industries": [{"name": "Professional Training and Coaching"}],
           "locations": [{"headquarter": True, "country": "US", "city": "Austin", "geographicArea": "Texas"}],
           "callToActionUrl": "https://calendly.com/fixture/intro"}
known = {"pids": set(), "domains": set(), "profiles": set(), "names": set()}
rows, why = h.build_offer_rows([dict(person)], {person["company_url"]: company}, known, "mastermind")
check("row: one written", len(rows), 1)
if rows:
    r = rows[0]
    check("row: tier O", r["tier"], "O")
    check("row: 38 columns", len(r), 38)
    check("row: li_icp offer, read by the lint", lint.icp_of({"notes": r["notes"]}, None), "offer")
    check("row: li_active read by the lint", lint.last_active(r["notes"]),
          ("2026-10-15", "https://www.linkedin.com/posts/fixture"))
    check("row: strong (a booking link)", "offer_strength: strong" in r["notes"], True)
    check("row: free text cannot break the notes fields", ";" in r["notes"].split("li_headline:")[1], True)
    check("row: the headline's own ; and | are flattened",
          re.search(r"li_headline: [^;]*\|", r["notes"]) is None, True)
    check("row: the metro names the rail", r["metro"], "LinkedIn offer owner rail (US)")
    check("row: Texas", (r["city"], r["state"]), ("Austin", "TX"))
    check("row: Ty's photo mark", "li_photo: yes" in r["notes"], True)
    check("row: Ty's headline mark", "li_headline_ok: yes" in r["notes"], True)
    check("row: the lint reads both marks as passing", lint.ty_failure(1, "x", {"notes": r["notes"]}, None), None)
    check("row: li_headline is the real headline", "li_headline: Founder, Nine Gates Mastermind" in r["notes"], True)
for label, co, reason in [
        ("an agency", dict(company, name="Bright Marketing Agency"), "not an offer owner company"),
        ("51 staff", dict(company, employeeCountRange={"start": 51, "end": 200}), "headcount over 50"),
        ("no website", dict(company, website="https://calendly.com/fixture"), "no website of its own"),
        ("outside the US", dict(company, locations=[{"headquarter": True, "country": "GB"}]),
         "headquarters outside the US"),
        ("no offer shown", dict(company, name="Northwind", description="We are a team"),
         "no offer shown")]:
    h.seen = {}
    p2 = dict(person, summary="Founder at Northwind", title="Founder", company=co["name"])
    rows2, why2 = h.build_offer_rows([p2], {person["company_url"]: co},
                                     {"pids": set(), "domains": set(), "profiles": set(), "names": set()}, "q")
    check(f"row dropped: {label}", (len(rows2), any(reason in k for k in why2)), (0, True))

# ------------------------------------------------------------------ Ty's profile checks (Zalo, 2026-10-16
# about 6:15 PM ET: coaches and consultants ACTIVE per Ty's guide; "He checks the photo, the
# headline and the last post or comment"). The hunt skips a profile with no real photo or an
# empty or generic headline, and writes both marks on every row it keeps.
for hl, want in [("", "empty"), ("  ", "empty"), ("--", "empty"), ("n/a", "empty"), (None, "empty"),
                 ("Founder", "generic"), ("CEO", "generic"), ("Owner, CEO", "generic"),
                 ("Founder & CEO at Acme Coaching", "generic"), ("Coach", "generic"),
                 ("Business Owner", "generic"), ("Open to work", "generic"),
                 ("Self-employed", "generic"), ("Entrepreneur", "generic"),
                 ("Founder @ Nine Gates", "generic"), ("Zelda Fixture", "generic"),
                 ("Nine Gates Mastermind", "generic"),
                 ("Business Coach", "yes"), ("Founder | Helping coaches scale to $50k a month", "yes"),
                 ("CEO and Career Coach, example.org", "yes"),
                 ("Career Change Coach and LinkedIn Mentor", "yes"),
                 ("I help founders build teams that run without them", "yes"),
                 ("Founder at QJV - Helping wellness owners prosper", "yes"),
                 ("Founder at Acme helping coaches sell", "yes"),
                 ("Co-founder @ OakesAcademy/ building an E-learning platform", "yes")]:
    check(f"headline: {hl!r} is {want}", hunt.headline_check(hl, "Zelda Fixture", "Nine Gates Mastermind"), want)
for url, want in [("https://media.licdn.com/dms/image/v2/D56/profile-displayphoto-shrink_400_400/0/1", "yes"),
                  ("https://media.licdn.com/dms/image/v2/D56/profile-displayphoto-crop_800_800/B5/0/1", "yes"),
                  ("https://media.licdn.com/dms/image/v2/D4E35AQH/profile-framedphoto-shrink_400_400/0/1", "yes"),
                  ("", "no"), (None, "no"),
                  ("https://static.licdn.com/aero-v1/sc/h/1c5u578iilxfi4m4dvc4q810q", "no"),
                  ("https://media.licdn.com/dms/image/v2/C4E0BAQ/company-logo_200_200/0/1", "no")]:
    check(f"photo: {url!r} is {want}", hunt.photo_check(url), want)
for label, extra, reason in [
        ("no photo", {"photo": "", "picture": ""}, "no real profile photo"),
        ("a generic headline", {"headline": "Founder"}, "empty or generic headline"),
        ("an empty headline", {"headline": ""}, "empty or generic headline"),
        ("no headline read", {"headline": None}, "headline not read")]:
    h.seen = {}
    p3 = dict(person, **extra)
    rows3, why3 = h.build_offer_rows([p3], {person["company_url"]: company},
                                     {"pids": set(), "domains": set(), "profiles": set(), "names": set()}, "q")
    check(f"Ty's check drops: {label}", (len(rows3), any(reason in k for k in why3)), (0, True))
h.seen = {}
rows4, _ = h.build_offer_rows([dict(person, photo="", picture=person["photo"])], {person["company_url"]: company},
                              {"pids": set(), "domains": set(), "profiles": set(), "names": set()}, "q")
check("Ty's check: the search picture counts when the post author has none", len(rows4), 1)

# ------------------------------------------------------------------ the newest post wins a same day tie
class FakeApi:
    def prices(self, actor):
        return {"post": 0.002, "no-result": 0.001, "apify-actor-start": 0.0001}


URL = "https://www.linkedin.com/in/zelda-fixture"
AUTHOR = {"type": "profile", "name": "Zelda Fixture", "publicIdentifier": "zelda-fixture"}
OLDER = {"query": {"targetUrl": URL}, "type": "post", "author": AUTHOR, "content": "older post",
         "postedAt": {"date": "2026-10-16T20:02:53.000Z"}, "linkedinUrl": "https://www.linkedin.com/posts/older"}
NEWER = dict(OLDER, content="newer post", postedAt={"date": "2026-10-16T20:05:03.000Z"},
             linkedinUrl="https://www.linkedin.com/posts/newer")
for label, feed in (("older first", [OLDER, NEWER]), ("newer first", [NEWER, OLDER])):
    tmp2 = tempfile.mkdtemp(prefix="bu-hunt-posts-")
    h2 = hunt.Hunt.__new__(hunt.Hunt)
    h2.day, h2.seen, h2.icp, h2.api = "2026-10-16", {}, "offer", FakeApi()
    h2.ledger = {"runs": [], "pending": {}, "written": []}
    h2.ledger_path, h2.seen_path = os.path.join(tmp2, "ledger.json"), os.path.join(tmp2, "seen.json")
    h2.run_actor = lambda *a, _feed=feed, **k: _feed
    got = h2.posts("t", [{"sid": "s9", "url": URL, "first": "Zelda", "last": "Fixture"}])
    check(f"posts: the newest post of the day wins ({label})",
          (got[0]["post_link"], got[0]["post_date"], got[0]["post_head"]) if got else None,
          ("https://www.linkedin.com/posts/newer", "2026-10-16", "newer post"))
    shutil.rmtree(tmp2)

AUTHOR_TY = dict(AUTHOR, info="Founder | I help founders", avatar={"url": "https://media.licdn.com/dms/image/v2/D/profile-displayphoto-shrink_400_400/0/1"})
tmp3 = tempfile.mkdtemp(prefix="bu-hunt-posts-")
h3 = hunt.Hunt.__new__(hunt.Hunt)
h3.day, h3.seen, h3.icp, h3.api = "2026-10-16", {}, "offer", FakeApi()
h3.ledger = {"runs": [], "pending": {}, "written": []}
h3.ledger_path, h3.seen_path = os.path.join(tmp3, "ledger.json"), os.path.join(tmp3, "seen.json")
h3.run_actor = lambda *a, **k: [dict(NEWER, author=AUTHOR_TY)]
got3 = h3.posts("t", [{"sid": "s9", "url": URL, "first": "Zelda", "last": "Fixture"}])
check("posts: the author's headline is kept", got3[0].get("headline") if got3 else None, "Founder | I help founders")
check("posts: the author's photo is kept", hunt.photo_check(got3[0].get("photo")) if got3 else None, "yes")
# A cached active verdict from before Ty's checks has no headline: it is checked again, not reused.
calls = []
h3.seen = {"s9": {"checked": "2026-10-15", "verdict": "active",
                  "post": {"when": "2026-10-15", "link": "https://www.linkedin.com/posts/x", "author_name": "Zelda Fixture",
                           "public": "zelda-fixture", "head": "x"}}}
h3.run_actor = lambda *a, **k: (calls.append(1), [dict(NEWER, author=AUTHOR_TY)])[1]
got4 = h3.posts("t", [{"sid": "s9", "url": URL, "first": "Zelda", "last": "Fixture"}])
check("posts: a cached post with no headline is paid for again", (len(calls), got4[0].get("headline") if got4 else None),
      (1, "Founder | I help founders"))
shutil.rmtree(tmp3)

# ------------------------------------------------------------------ the backfill of the pilot rows
# The 130 pilot and reserve rows were hunted before Ty's checks: --ty-backfill reads the posts
# evidence already on disk (no Apify run, no page load) and writes both marks on each row.
import csv as _csv, json as _json
tmp4 = tempfile.mkdtemp(prefix="bu-hunt-ty-")
ev = os.path.join(tmp4, "evidence", "2026-10-16-offer", "li-hunt")
os.makedirs(ev)
_json.dump([dict(NEWER, author=dict(AUTHOR_TY, publicIdentifier="good-one", name="Good One")),
            dict(NEWER, author=dict(AUTHOR, publicIdentifier="no-photo", name="No Photo", info="Business Coach", avatar=None)),
            dict(NEWER, author=dict(AUTHOR, publicIdentifier="generic-one", name="Generic One", info="Founder",
                                    avatar={"url": "https://media.licdn.com/dms/image/v2/D/profile-displayphoto-shrink_400_400/0/1"}))],
           open(os.path.join(ev, "q-posts-abc.json"), "w"))
off = os.path.join(tmp4, "prospects-offer-owners-pilot.csv")
with open(off, "w", newline="") as f:
    w = _csv.writer(f, lineterminator="\n"); w.writerow(hunt.HEADER)
    for pid, prof in (("p1", "good-one"), ("p2", "no-photo"), ("p3", "generic-one"), ("p4", "unseen"), ("p5", "good-one")):
        row = dict.fromkeys(hunt.HEADER, "")
        row.update({"prospect_id": pid, "owner_linkedin_url": f"https://www.linkedin.com/in/{prof}",
                    "business_name": "Biz", "notes": "li_active: 2026-10-16 https://www.linkedin.com/posts/x; li_icp: offer"
                    + ("; li_photo: no; li_headline_ok: yes" if pid == "p5" else "")})
        w.writerow([row[k] for k in hunt.HEADER])
code = hunt.ty_backfill(tmp4)
got = {r["prospect_id"]: r["notes"] for r in _csv.DictReader(open(off, newline=""))}
check("backfill: exit 0", code, 0)
check("backfill: a good profile gets two yes marks", ("li_photo: yes" in got["p1"], "li_headline_ok: yes" in got["p1"]), (True, True))
check("backfill: no photo is marked no", "li_photo: no" in got["p2"], True)
check("backfill: a generic headline is marked generic", "li_headline_ok: generic" in got["p3"], True)
check("backfill: a profile with no evidence is left unmarked", "li_photo" in got["p4"], False)
check("backfill: a row already marked keeps its marks", got["p5"].count("li_photo:"), 1)
check("backfill: the lint passes only the good row",
      [pid for pid in ("p1", "p2", "p3", "p4") if lint.ty_failure(1, pid, {"notes": got[pid]}, None) is None], ["p1"])
check("backfill: a backup of the file is kept", any(n.startswith("prospects-offer-owners-pilot.csv.bak-") for n in os.listdir(tmp4)), True)
check("backfill: 38 columns on every row", all(len(r) == 38 for r in _csv.reader(open(off, newline=""))), True)
code2 = hunt.ty_backfill(tmp4)
got2 = {r["prospect_id"]: r["notes"] for r in _csv.DictReader(open(off, newline=""))}
check("backfill: a second run changes nothing", got2, got)
shutil.rmtree(tmp4)

# ------------------------------------------------------------------ the next slice (the daily research block
# runs ONE query slice of 4 pages on each weekday, inside the 20 USD month cap, and never pays twice
# for a search page: the slice is the first query and start page in no offer hunt ledger yet).
tmp5 = tempfile.mkdtemp(prefix="bu-hunt-slice-")
check("slice: an empty folder starts at the first query, page 1", hunt.next_offer_slice(tmp5, 4),
      ("coaching program", 1))
for day, done in (("2026-10-16-offer", ["coaching-program-p1x4", "business-coach-p1x4", "online-course-p1x4",
                                        "high-ticket-p1x4", "mastermind-p1x4"]),
                  ("2026-10-22-offer", ["consultant-p1x4"]), ("2026-10-22", ["sales-coach-p1x4"])):
    os.makedirs(os.path.join(tmp5, "evidence", day, "li-hunt"))
    _json.dump({"done": done}, open(os.path.join(tmp5, "evidence", day, "li-hunt", "ledger.json"), "w"))
check("slice: the next query not done in any offer ledger (an HVAC ledger does not count)",
      hunt.next_offer_slice(tmp5, 4), ("sales coach", 1))
os.makedirs(os.path.join(tmp5, "evidence", "2026-10-23-offer", "li-hunt"))
_json.dump({"done": ["sales-coach-p1x4", "accelerator-p1x4"]},
           open(os.path.join(tmp5, "evidence", "2026-10-23-offer", "li-hunt", "ledger.json"), "w"))
check("slice: every query done at page 1 moves on to page 5", hunt.next_offer_slice(tmp5, 4), ("coaching program", 5))
shutil.rmtree(tmp5)

# QA round 3: an unreadable config.md makes --supply exit 5 with a FAIL line, never 1 (which the
# 03:45 block reads as "the list holds a week").
import io, contextlib
tmp6 = tempfile.mkdtemp(prefix="bu-hunt-supply-")
for name, body in (("config.md", "linkedin_ramp_step_0: from 2026-10-05 | 5 a day | 35 in 7 days | gate none\n"
                                 "linkedin_pending_live: 2026-10-32 412\n"),
                   ("pipeline.csv", "prospect_id,stage,notes\n"), ("sent-log.csv", "prospect_id,stage,channel,timestamp_et\n"),
                   ("prospects.csv", "prospect_id,notes\n")):
    open(os.path.join(tmp6, name), "w").write(body)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code6 = hunt.supply(tmp6, "2026-10-21", "offer")
check("supply: an unreadable config.md exits 5 with a FAIL line", (code6, buf.getvalue().startswith("FAIL")), (5, True))
shutil.rmtree(tmp6)

print(f"{COUNT} cases")
if FAILURES:
    print(f"{len(FAILURES)} FAILURE(S):")
    for f in FAILURES:
        print("  " + f)
    sys.exit(1)
print("ALL PASS")
