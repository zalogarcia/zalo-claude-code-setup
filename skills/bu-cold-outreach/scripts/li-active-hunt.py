#!/usr/bin/env python3
"""The LinkedIn active rail hunt (hunting-playbook.md Step 2L): find people in the primary
LinkedIn ICP who posted on LinkedIn in the last 30 days, through Apify, and append them to
prospects.csv with the post as evidence.

Zalo approved the plan on 2026-10-06 ("Ok go w recommendations"): LinkedIn connection
requests go only to a person with their own post or comment on LinkedIn in the last 30 days,
and the list is built on Apify, so the hunt loads no LinkedIn page on Zalo's account. The
primary ICP: general managers, operations managers, call center or CSR managers, marketing
managers and owners at home service companies (HVAC, plumbing, electrical, roofing) with 20
to 200 staff, anywhere in the US.

Per query (one trade word, for example "HVAC") it runs four stages, each saved to disk so a
later invocation picks up where the last one stopped:

  1. search   harvestapi/linkedin-profile-search: current title in the ICP titles, current
              company headcount 11 to 50 or 51 to 200 (LinkedIn's bands for 20 to 200), United
              States, the trade contractor industries, and LinkedIn's own filter "posted on
              LinkedIn in the last 30 days".
  2. posts    harvestapi/linkedin-profile-posts on the candidates that pass the title, trade,
              franchise and seen filters: their newest OWN post (a repost with no words of
              their own does not count), with its date and link. That post is the evidence.
  3. company  harvestapi/linkedin-company on the companies of the people with a dated own post
              in the last 30 days: website, headcount band, headquarters, description.
  4. write    one row per business (prospect_id = sha1 of the domain, the seed builder's own
              rule in ~/dev/bu-cold-outreach/scripts/lib/norm.mjs), deduplicated against
              prospects.csv, pipeline.csv and sent-log.csv by prospect_id, domain and profile,
              appended to prospects.csv with the evidence in `notes`:
                li_active: YYYY-MM-DD <post link>; li_icp: primary; li_source: ...
              No new column: the 38 column contract of prospects.csv holds.

Money and pacing:
  * Every actor run goes through the social pacing gate first (social-gate.py acquire, route
    remote, the LinkedIn remote budget). A refusal (exit 4, 5 or 2) ends the hunt there.
  * --cap-usd is the spend cap of the hunt id (default: today), summed over every run in its
    ledger across invocations. A run starts only when what is spent plus that run's worst case
    stays under the cap AND under what is left of the Apify account's monthly limit, and it
    starts with Apify's own maxTotalChargeUsd set to that worst case, so Apify stops it there.
  * The real cost of every run (Apify's usageTotalUsd, and the charged events times the
    highest tier price, whichever is higher) goes in the ledger:
    <folder>/evidence/<hunt id>/li-hunt/ledger.json.

Usage:
  li-active-hunt.py --actor-name astra --cap-usd 5 --month-cap-usd 20 --query HVAC [--query ...]
                    [--pages 8] [--want 60] [--max-seconds 480] [--dry-run] [--no-write]
  Exit 0: done (the want reached or the queries exhausted). Exit 75: stopped on the time
  budget with work left: run the same command again. Exit 3: stopped on the spend cap, the
  Apify monthly limit or the pacing gate. Exit 1: an error (nothing half written: prospects.csv
  is checked after the append and restored from its backup if the check fails).

The offer owner ICP (--icp offer, added 2026-10-16, switched on in config.md from 2026-10-22). Zalo, Telegram
2026-10-16 about 3:25 PM ET: "So for the ICP on LinkedIn, I want to target offer owners", and
about 3:45 PM ET, asked whether that meant agency owners or people who sell an offer: "I mean
who sell offers". So coaches, consultants, course and program creators and others who sell a
program or service through sales calls or DMs. The same four stages with their own titles,
industries, headcount (1 to 50), filters (an offer shown in the headline or on the company page;
no agency, recruiter, software, AI or automation seller, regulated or clinical practice, or home
service trade) and row shape (tier O, `li_icp: offer`). Its rows go to their OWN file, never to
prospects.csv: `--out` names it, default prospects-offer-owners.csv, and it must match
prospects-offer-owners*.csv, the files note-lint.py reads beside prospects.csv. The lint refuses
every entry to an `li_icp: offer` row until config.md carries the switch line
`linkedin_icp: offer | from YYYY-MM-DD`, which only Zalo's go puts there.

Ty's checks (Zalo, 2026-10-16 about 6:15 PM ET: coaches and consultants ACTIVE per Ty's guide):
the offer hunt drops a profile with no real photo (photo_check) or an empty or generic headline
(headline_check) and writes `li_photo: yes; li_headline_ok: yes` on every row it keeps.
`--ty-backfill` writes those marks on older offer rows from the posts evidence on disk (no actor
run, no page load). `--next-slice` runs the ONE next query and start page that no offer ledger
has paid for yet (the daily 03:45 block, one 4 page slice a weekday inside the month cap).

  li-active-hunt.py --icp offer --actor-name astra --cap-usd 15 --month-cap-usd 20
                    --out prospects-offer-owners-pilot.csv --want 50 --query "coaching program"

Personal data stays in the working folder: this script prints row ids, first names and
businesses, never a full name or a profile link.
"""
import argparse, csv, datetime, glob, hashlib, json, os, re, shutil, subprocess, sys, time
import urllib.error, urllib.parse, urllib.request
import ssl


def ssl_context():
    """python.org Python 3.12 on this Mac ships no CA bundle: certifi when installed, else the
    system bundle at /etc/ssl/cert.pem, else the default (which then fails loudly)."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        if os.path.exists("/etc/ssl/cert.pem"):
            return ssl.create_default_context(cafile="/etc/ssl/cert.pem")
        return ssl.create_default_context()


SSL = ssl_context()

HOME = os.path.expanduser("~")
GATE = os.path.join(HOME, ".claude", "scripts", "social-gate.py")
DEFAULT_FOLDER = os.path.join(HOME, "Documents", "Clients", "Black Umbrella", "Delta Division",
                              "AI Division", "Cold Outreach")
DEFAULT_ENV = os.path.join(HOME, "dev", "competitor-ad-intel", ".env")
# The franchise and roll up brand list lives in the private seed builder, not here, so no
# company name enters this public repo. Unreadable means the hunt refuses to write rows.
FRANCHISE_SRC = os.path.join(HOME, "dev", "bu-cold-outreach", "scripts", "lib", "norm.mjs")
API = "https://api.apify.com/v2"
ACT_SEARCH = "harvestapi~linkedin-profile-search"
ACT_POSTS = "harvestapi~linkedin-profile-posts"
ACT_COMPANY = "harvestapi~linkedin-company"
LI = "https://www.linkedin.com"

ACTIVE_DAYS = 30
SEARCH_TITLES = ["General Manager", "Operations Manager", "Director of Operations",
                 "Call Center Manager", "Customer Service Manager",
                 "Customer Experience Manager", "Marketing Manager", "Marketing Director",
                 "Owner", "President", "CEO"]
# LinkedIn headcount bands C (11 to 50) and D (51 to 200): the closest bands to 20 to 200.
HEADCOUNT = ["C", "D"]
# Specialty Trade Contractors, Building Equipment Contractors (HVAC, plumbing, electrical),
# Building Structure and Exterior Contractors (roofing), Construction.
INDUSTRIES = ["435", "453", "436", "48"]
DEFAULT_QUERIES = ["HVAC", "plumbing", "heating and air", "electrical contractor", "roofing",
                   "home services"]

TITLE_RE = re.compile(
    r"(?i)\b(general manager|gm|operations manager|manager of operations|director of operations|"
    r"director of (field |service |customer )?operations|(field |service |customer )operations "
    r"(manager|director)|customer operations|"
    r"operations director|vp of operations|vice president of operations|chief operating officer|"
    r"coo|call cent(er|re) manager|contact cent(er|re) manager|csr manager|customer service "
    r"manager|customer experience manager|customer care manager|dispatch manager|marketing "
    r"manager|marketing director|director of marketing|head of marketing|owner|co-owner|"
    r"president|ceo|c\.e\.o|chief executive officer|founder|co-founder)\b")
# "Vice President" contains "President": a vice president of sales is not the buyer.
VICE_RE = re.compile(r"(?i)\b(vice|vp|svp|evp)\b")
VICE_OK_RE = re.compile(r"(?i)\b(operations|customer|marketing|service)\b")
VICE_NOT_RE = re.compile(r"(?i)(sales|business development|finance|financial|construction|estimat|"
                         r"project|engineering|strategy|strategic|client|people|human|talent|"
                         r"design|preconstruction|safety|purchasing|of\b)")
TRADE_RE = re.compile(
    r"(?i)(hvac|heating|cooling|air condition|\bair\b|comfort|climate|plumb|drain|sewer|rooter|"
    r"water heater|electric|roof|home service|mechanical)")
NOT_ICP_RE = re.compile(
    r"(?i)(recruit|staffing|talent|consult|estimat|software|saas|insurance|real estate|realty|"
    r"property management|manufactur|distribut|supply|wholesale|data cent|industrial|"
    r"engineering firm|design build|general contract|construction management|marketing agency|"
    r"\bagency\b|university|college|school|institute|union|association|foundation|church|"
    r"government|county|city of|municipal)")
# The offer is residential service call economics, so a company has to SHOW residential work
# (its description, specialities or tagline): commercial mechanical contractors and HVAC
# manufacturer reps carry the trade words and are not the buyer (first run, 2026-10-06).
RESIDENTIAL_RE = re.compile(r"(?i)(residential|homeowner|\bhomes?\b|household|\bhouse\b)")
SOCIAL_HOSTS = ("linkedin.com", "facebook.com", "instagram.com", "x.com", "twitter.com",
                "tiktok.com", "youtube.com", "yelp.com", "google.com", "angi.com",
                "homeadvisor.com", "thumbtack.com", "bbb.org",
                # Shared link and booking hosts are not a business's own website, and as a
                # bare domain they would give every coach on them the same prospect_id.
                "linktr.ee", "calendly.com", "skool.com", "stan.store", "beacons.ai",
                "linkin.bio", "bio.link", "hoo.be", "substack.com", "medium.com")

# ------------------------------------------------- the offer owner ICP (2026-10-16, NOT ON)
# Zalo, 2026-10-16: "I want to target offer owners" ... "I mean who sell offers". People who
# sell a program or service through sales calls or DMs: coaches, consultants, course and
# program creators. Each assumption below is one line Zalo can change.
OFFER_TITLES = ["Founder", "Co-Founder", "Owner", "CEO", "Coach", "Business Coach",
                "Consultant", "Course Creator", "Creator", "Mentor"]
# LinkedIn bands B (1 to 10) and C (11 to 50): big enough to have an offer and a lead flow,
# small enough that the founder still feels every unanswered DM. Self employed (A) has no
# company page, so no website, so no demo to train.
OFFER_HEADCOUNT = ["B", "C"]
OFFER_MAX_STAFF = 50
# Professional Training and Coaching, E-Learning Providers, Business Consulting and Services,
# Strategic Management Services, Wellness and Fitness Services. Marketing and advertising
# services are left out on purpose: agencies were the other reading of "offer owners", and
# Zalo chose people who sell offers.
OFFER_INDUSTRIES = ["105", "132", "11", "102", "124"]
OFFER_QUERIES = ["coaching program", "business coach", "online course", "high ticket",
                 "mastermind", "consultant", "sales coach", "accelerator"]
OFFER_TITLE_RE = re.compile(
    r"(?i)\b(founder|co-founder|cofounder|owner|co-owner|ceo|c\.e\.o|chief executive officer|"
    r"president|principal|managing partner|managing director|coach|consultant|creator|mentor|"
    r"trainer|advisor|adviser|strategist|educator|instructor)\b")
OFFER_TITLE_NOT_RE = re.compile(
    r"(?i)\b(assistant|intern|student|aspiring|recruit\w*|sales rep|account executive|sdr|bdr|"
    r"setter|closer|appointment|virtual assistant|volunteer|vice president|vice|vp|svp|evp|"
    r"director of|manager|associate|employee|senior consultant|sr\.? consultant|lead consultant|"
    r"staff consultant|"
    r"contractor|consultant at|coach at)\b")
# What an offer looks like in a headline, a title, a company name or the company page.
OFFER_SIGNAL_RE = re.compile(
    r"(?i)\b(i help|coach|coaches|coaching|consulting|consultant|consultancy|program|"
    r"programme|course|courses|mastermind|academy|accelerator|incubator|cohort|bootcamp|"
    r"workshop|workshops|masterclass|certification|1:1|one on one|one-on-one|book a call|"
    r"strategy call|discovery call|dm me|apply now|mentorship|mentoring|retreat|done with you)\b")
# The strong half: a funnel or a packaged offer (a program, a cohort, a call to book) in the
# PERSON's own headline, About opening or title, the shape where an AI setter has DMs and calls
# to answer, or a booking link as the company page's call to action. Program words in a company
# description alone are plain: almost every page has them (first slices, 2026-10-16, read 74 of
# 74 as strong that way). Rows carry `offer_strength: strong` or `plain` in the notes.
BOOKING_HOSTS_RE = re.compile(
    r"(?i)(calendly|acuityscheduling|oncehub|tidycal|savvycal|youcanbook|zcal|cal\.com|"
    r"meetings\.hubspot|hubspot\.com/meetings|leadconnectorhq|msgsndr|/book|/schedule|/apply|"
    r"/consult|/call|/strategy|/discovery)")
OFFER_STRONG_RE = re.compile(
    r"(?i)\b(book a call|strategy call|discovery call|free consult\w*|dm me|apply now|"
    r"application|program|programme|mastermind|accelerator|incubator|cohort|bootcamp|course|"
    r"courses|academy|masterclass|1:1|one on one|one-on-one|done with you|retreat|certification|"
    r"group coaching|membership)\b")
# Not the buyer, read on the company name, its industry and the title: agencies (the reading
# Zalo did not choose), recruiters, software, AI and automation sellers (they sell what we
# sell), regulated or clinical practices, schools and non profits, and the home service trades
# (the retired ICP).
OFFER_NOT_COMPANY_RE = re.compile(
    r"(?i)(recruit|staffing|talent acquisition|headhunt|\bagency\b|agencies|lead gen|"
    r"credit union|\bbank\b|\bleague\b|association|chamber of commerce|impact hub|"
    r"appointment setting|\bsaas\b|software|\bai\b|a\.i\.|artificial intelligence|automation|"
    r"chatbot|real estate|realty|realtor|mortgage|insurance|financial advis|financial plan|"
    r"wealth manag|wealth advis|wealth plan|investment|brokerage|\bcpa\b|accounting|attorney|"
    r"lawyer|law firm|\blegal\b|"
    r"therap|counsel(?:or|ing|ling)|psycholog|psychiatr|lcsw|clinic|medical|dental|chiropract|"
    r"physician|hospital|pharma|university|college|(?:high|elementary|middle|charter|public|"
    r"private) school|school district|church|ministr|nonprofit|"
    r"non-profit|foundation|government|county|city of|marketing services|advertising|"
    r"staffing and recruiting|it services|mental health|hvac|plumb|roofing|heating|"
    r"electrical contractor|\bgym\b|fitness club|fitness center|health club|crossfit|"
    r"yoga studio|pilates studio|coworking|co-working|individual and family services|"
    r"public relations|outreach cent|\bretail\b(?!\s+coach)|manufactur|wholesale|e-commerce|ecommerce|"
    r"consumer goods)")
# Read on the person's search summary (the headline or the opening of the About text): the
# PHRASES that say they sell a service we compete with, a regulated one or a trade. Phrases, not
# words: on the first slice (2026-10-16) the bare words "AI", "psychology" and "recruiter" threw
# out 18 of 22 real coaches who only mentioned them. "I help agency owners" stays in.
OFFER_NOT_HEADLINE_RE = re.compile(
    r"(?i)(appointment sett|high[- ]ticket clos|remote clos|sales closer|\bclosers? for\b|"
    r"lead gen|\bai (?:automation|agency|agencies|agents?|receptionists?|setters?|chatbots?|"
    r"consult\w*|strateg\w*|advis\w*|implementation|transformation|adoption|solutions?|"
    r"tools? for|systems? for)|automation agency|\bautomations?\b|chatbot|voice ai|"
    r"generative ai|\bgenai\b|gohighlevel|realtor|real estate agent|real estate brokerage|"
    r"mortgage|insurance agent|insurance agency|financial advis|financial planner|wealth manag|"
    r"licensed therapist|psychotherapist|\blpc\b|\blcsw\b|\blmft\b|clinical psycholog|"
    r"licensed clinical|social worker|with ai\b|using ai\b|ai[- ]powered|"
    r"licensed psycholog|attorney at|\blawyer\b|law firm|recruiter at|staffing agency|"
    r"recruiting firm|executive search|\bhvac\b|plumbing|roofing)")

# Ty's profile checks (Zalo, 2026-10-16 about 6:15 PM ET: the offer owner ICP is coaches and
# consultants who are ACTIVE on LinkedIn per Ty's guide, which checks "the photo, the headline and
# the last post or comment"). The last post is the li_active evidence; these two are the others.
# A real photo is a LinkedIn profile photo (media.licdn.com ... profile-displayphoto); no URL is
# LinkedIn's grey ghost. An empty headline has no words; a generic one says nothing about what
# the person sells: bare role words ("Founder", "Owner, CEO", "Coach", "Open to work"), LinkedIn's
# own default "<title> at <company>" (a company tail with no separator and no "help" in it), or
# only their name or their company's name.
# A framed photo (the "open to work" or "hiring" ring) is still the person's own photo.
PHOTO_RE = re.compile(r"(?i)^https://media\.licdn\.com/dms/image/\S*profile-(?:displayphoto|framedphoto)")
GENERIC_ROLE = (r"(?:co-?founder|cofounder|founder|co-owner|business owner|owner|ceo|c\.e\.o\.?|"
                r"chief executive officer|president|principal|managing partner|partner|"
                r"managing director|director|manager|coach|consultant|entrepreneur|"
                r"self[- ]employed|freelancer|freelance|mentor|creator|advisor|adviser|speaker|"
                r"author|student|retired|open to work|seeking (?:new )?opportunities|"
                r"looking for (?:new )?opportunities)")
GENERIC_HEADLINE_RE = re.compile(
    rf"(?i)^(?:{GENERIC_ROLE})(?:\s*(?:&|\band\b|,|/|\||\+)\s*(?:{GENERIC_ROLE}))*"
    r"(?:\s+(?:at|@)\s+(?!.*\s[-\u2013\u2014]\s)(?!.*\bhelp)[^|;:!?,/\u2022\u00b7]{1,60})?$")


def photo_check(url):
    """Ty's photo check on a profile photo URL: `yes` or `no`."""
    return "yes" if PHOTO_RE.match((url or "").strip()) else "no"


def headline_check(headline, name="", company=""):
    """Ty's headline check: `yes`, `empty` or `generic` (see GENERIC_HEADLINE_RE)."""
    h = " ".join((headline or "").split()).strip(" .-|\u2013\u2014\u2022\u00b7")
    if len(re.findall(r"[A-Za-z]", h)) < 2 or h.lower() in ("n/a", "na", "none", "null"):
        return "empty"
    low = h.lower()
    if GENERIC_HEADLINE_RE.match(h) or low == " ".join((name or "").lower().split()) \
            or low == " ".join((company or "").lower().split()):
        return "generic"
    return "yes"


STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL",
    "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
    "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT",
    "virginia": "VA", "washington": "WA", "west virginia": "WV", "wisconsin": "WI",
    "wyoming": "WY"}
CODES = set(STATES.values())

HEADER = ["prospect_id", "source_rail", "metro", "city", "state", "business_name", "category",
          "website", "domain", "phone", "google_maps_url", "review_count", "rating", "size_flag",
          "category_flag", "franchise_flag", "qualified", "drop_reason", "tier", "tier_reason",
          "meta_ads_active_count", "meta_ads_offer", "meta_ads_evidence", "indeed_role",
          "indeed_posted", "indeed_evidence", "multi_location", "tech_signals", "chat_widget",
          "site_fetch", "business_facebook_url", "business_instagram_url",
          "business_linkedin_url", "owner_name", "owner_title", "owner_linkedin_url",
          "owner_facebook_url", "notes"]


class Stop(Exception):
    """A clean stop with an exit code: 3 for the cap, the monthly limit or the gate, 75 for
    the time budget."""
    def __init__(self, code, line):
        super().__init__(line)
        self.code, self.line = code, line


def today_et():
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("America/New_York")).date()
    except Exception:
        return datetime.date.today()


def read_token(env_file):
    with open(env_file) as f:
        for line in f:
            m = re.match(r"\s*APIFY_TOKEN\s*=\s*(.*)$", line)
            if m:
                return m.group(1).strip().strip("'\"")
    raise SystemExit(f"FAIL: no APIFY_TOKEN line in {env_file}")


def norm_domain(url):
    """The seed builder's normDomain: lower case, no scheme, no www, host only."""
    u = (url or "").strip().lower()
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    u = re.split(r"[/?#]", u)[0]
    return u.rstrip(".")


def chunk_key(inputs):
    """A stage chunk is saved under a hash of exactly what it asked for, so a later run with a
    different candidate list never reuses (or wrongly reads) an older chunk's answers."""
    return hashlib.sha1("\n".join(sorted(inputs)).encode()).hexdigest()[:8]


def prospect_id(domain):
    return hashlib.sha1(domain.encode()).hexdigest()[:10]


def profile_key(url):
    """The slug after /in/, lower case, unquoted, with no query or trailing slash."""
    m = re.search(r"/in/([^/?#]+)", url or "")
    return urllib.parse.unquote(m.group(1)).strip().lower() if m else ""


def norm_name(s):
    s = (s or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\b(inc|llc|ltd|co|corp|corporation|company|the)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def load_franchise():
    try:
        src = open(FRANCHISE_SRC).read()
    except OSError as e:
        raise SystemExit(f"FAIL: cannot read the franchise list at {FRANCHISE_SRC} ({e}); "
                         "the hunt writes no row it cannot check for a franchise")
    m = re.search(r"FRANCHISE_BRANDS\s*=\s*\[(.*?)\];", src, re.S)
    brands = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    if len(brands) < 20:
        raise SystemExit(f"FAIL: the franchise list in {FRANCHISE_SRC} did not parse")
    return [norm_name(b) for b in brands if norm_name(b)]


def franchise_hit(name, domain, brands):
    n = " " + norm_name(name) + " "
    d = re.sub(r"[^a-z0-9]", "", domain or "")
    for b in brands:
        if f" {b} " in n:
            return b
        key = b.replace(" ", "")
        if len(key) >= 8 and key in d:
            return b
    return ""


GENERIC = {"heating", "heat", "cooling", "cool", "air", "conditioning", "plumbing", "electric",
           "electrical", "services", "service", "and", "hvac", "mechanical", "roofing", "home",
           "solutions", "contractors", "contractor", "group", "of", "llc", "inc"}


def same_company(asked, found):
    """A company found by NAME search is the one asked for only when the distinctive words of
    one name are all in the other ("Acme Heating" and "Acme Heating and Air" match, "Acme" and
    "Apex Air" do not)."""
    a = set(norm_name(asked).split()) - GENERIC
    b = set(norm_name(found).split()) - GENERIC
    if not a or not b:
        return norm_name(asked) == norm_name(found)
    return a <= b or b <= a


def title_ok(title):
    t = title or ""
    if not TITLE_RE.search(t):
        return False
    # A plain "Vice President" at a company this size is usually family or a partner; a VP of
    # sales, construction or business development is not the buyer.
    if VICE_RE.search(t) and not VICE_OK_RE.search(t) and VICE_NOT_RE.search(t):
        return False
    return not re.search(r"(?i)\b(assistant|intern|recruit|sales rep|technician)\b", t)


OWNER_WORD_RE = re.compile(r"(?i)\b(founder|co-founder|cofounder|owner|co-owner|ceo|"
                           r"chief executive officer|president|principal|managing partner)\b")


def offer_title_ok(title):
    """An owner, founder, coach or consultant title. An owner word wins over the employee words
    ("Founder | Executive Coach at Acme" is an owner); "Vice President" is never an owner."""
    t = title or ""
    if not OFFER_TITLE_RE.search(t):
        return False
    if re.search(r"(?i)\b(vice president|vice|vp|svp|evp)\b", t):
        return False
    if OWNER_WORD_RE.search(t):
        return not re.search(r"(?i)\b(assistant|intern|student|aspiring)\b", t)
    return not OFFER_TITLE_NOT_RE.search(t)


def offer_signals(text):
    """The distinct offer words a text shows, lower case, in order of first appearance."""
    out = []
    for m in OFFER_SIGNAL_RE.finditer(text or ""):
        w = m.group(1).lower()
        if w not in out:
            out.append(w)
    return out


def offer_category(text):
    t = (text or "").lower()
    if "coach" in t:
        return "coaching"
    if re.search(r"consult|advis", t):
        return "consulting"
    if re.search(r"course|academy|e-learning|elearning|masterclass|cohort|bootcamp", t):
        return "course"
    if re.search(r"mastermind|accelerator|incubator|program", t):
        return "program"
    if re.search(r"train|workshop|mentor", t):
        return "training"
    return ""


def flat(text, n):
    """A free text cut for the notes column: one line, no field separators, no dashes."""
    t = re.sub(r"[\r\n\t]+", " ", text or "")
    t = re.sub("[\u2012\u2013\u2014\u2015]", ",", t)
    t = t.replace(";", ",").replace("|", "/")
    t = re.sub(r"(?i)\bli_(active|icp|photo|headline_ok)\b", "li", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:n].rstrip()


def scrub_url(url):
    """A URL for the notes column: no spaces, no `;` or `|`, and never a token the lint reads
    as a field (`li_icp:` or `li_active:` inside a query string, QA 2026-10-16)."""
    u = re.sub(r"\s+", "", url or "").replace(";", "%3B").replace("|", "%7C")
    return re.sub(r"(?i)li_(active|icp|photo|headline_ok)", "li-", u)


def category_of(text):
    t = text.lower()
    hv = bool(re.search(r"hvac|heating|cooling|air condition|\bair\b|comfort|climate", t))
    pl = bool(re.search(r"plumb|drain|sewer|rooter|water heater", t))
    if hv and pl:
        return "both"
    if hv:
        return "hvac"
    if pl:
        return "plumbing"
    if "electric" in t:
        return "electrical"
    if "roof" in t:
        return "roofing"
    return ""


def city_state(text):
    """('City', 'ST') from 'City, State, United States' or 'City, ST', else ('', '')."""
    parts = [p.strip() for p in (text or "").split(",") if p.strip()]
    parts = [p for p in parts if p.lower() not in ("united states", "us", "usa")]
    if len(parts) >= 2:
        st = parts[1]
        code = st.upper() if st.upper() in CODES else STATES.get(st.lower(), "")
        if code:
            return parts[0], code
    return "", ""


# The offer owner rows live in their own files beside prospects.csv, read by note-lint.py
# by this same pattern. Backups end in .bak-YYYYMMDD, not .csv, so they never match.
OFFER_FILE_RE = re.compile(r"^prospects-offer-owners[A-Za-z0-9._-]*\.csv$")


def out_name(icp, out):
    """The file a hunt appends to: prospects.csv for the primary ICP, a
    prospects-offer-owners*.csv file for the offer owner ICP, and never the other way round."""
    if icp != "offer":
        if out not in (None, "", "prospects.csv"):
            raise SystemExit("FAIL: --out is for the offer owner ICP only; the primary hunt "
                             "appends to prospects.csv")
        return "prospects.csv"
    name = out or "prospects-offer-owners.csv"
    if os.path.basename(name) != name or not OFFER_FILE_RE.match(name):
        raise SystemExit("FAIL: an offer owner hunt writes only to a prospects-offer-owners*.csv "
                         "file in the working folder (the files note-lint.py reads), never to "
                         f"prospects.csv; got {name!r}")
    return name


def offer_files(folder):
    try:
        return sorted(n for n in os.listdir(folder) if OFFER_FILE_RE.match(n))
    except OSError:
        return []


def offer_pick(p, pos):
    """The current position that makes this person an offer owner, or (None, the reason)."""
    headline = p.get("summary") or ""
    if OFFER_NOT_HEADLINE_RE.search(headline):
        return None, "headline sells a service we compete with, a regulated one or a trade"
    titled = [x for x in pos if offer_title_ok(x.get("title"))]
    if not titled:
        return None, "no owner, founder, coach or consultant title"
    clean = [x for x in titled if not OFFER_NOT_COMPANY_RE.search(
        " ".join([x.get("companyName") or "", x.get("title") or ""]))]
    if not clean:
        return None, "not an offer owner company (agency, recruiter, software, regulated, trade)"
    for x in clean:
        if offer_signals(" ".join([headline, x.get("companyName") or "", x.get("title") or ""])):
            return x, ""
    return None, "no offer shown in the headline, title or company name"


# ------------------------------------------------------------------ Apify and the gate
class Apify:
    def __init__(self, token):
        self.token = token

    def call(self, method, path, body=None, timeout=120):
        req = urllib.request.Request(API + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=SSL) as r:
                return json.loads(r.read().decode() or "null")
        except urllib.error.HTTPError as e:
            raise SystemExit(f"FAIL: Apify {method} {path.split('?')[0]} answered {e.code}: "
                             f"{e.read().decode()[:300]}")

    def prices(self, actor):
        """Every charge event of the actor at its HIGHEST tier price: an upper bound."""
        cache = self.__dict__.setdefault("_prices", {})
        if actor in cache:
            return cache[actor]
        data = self.call("GET", f"/acts/{actor}")["data"]
        events = data["pricingInfos"][-1]["pricingPerEvent"]["actorChargeEvents"]
        out = {}
        for name, ev in events.items():
            tiers = [t.get("tieredEventPriceUsd") or 0
                     for t in (ev.get("eventTieredPricingUsd") or {}).values()]
            out[name] = max(tiers + [ev.get("eventPriceUsd") or 0])
        cache[actor] = cache[data["id"]] = out
        return out

    def monthly_left(self):
        d = self.call("GET", "/users/me/limits")["data"]
        return d["limits"]["maxMonthlyUsageUsd"] - d["current"]["monthlyUsageUsd"], d


def gate(actor_name, url):
    """One slot from the social pacing gate, route remote, before one actor run."""
    for _ in range(12):
        p = subprocess.run([sys.executable, GATE, "acquire", "--url", url, "--actor",
                            actor_name, "--route", "remote", "--max-wait", "100"],
                           capture_output=True, text=True)
        line = (p.stdout or p.stderr).strip().splitlines()[-1:] or [""]
        if p.returncode == 0:
            return line[0]
        if p.returncode != 3:
            raise Stop(3, f"social pacing gate refused: {line[0]}")
    raise Stop(3, "social pacing gate kept the slot waiting for 20 minutes; stopped")


class Hunt:
    def __init__(self, args):
        self.args = args
        self.folder = args.folder
        self.day = args.date or today_et().isoformat()
        self.icp = getattr(args, "icp", "primary") or "primary"
        # An offer owner hunt keeps its own ledger folder, so its slices and spend never mix
        # with the HVAC hunt of the same day; the month cap still sums both (month_spent).
        self.hunt_id = args.hunt_id or (self.day + "-offer" if self.icp == "offer" else self.day)
        self.out_name = out_name(self.icp, getattr(args, "out", None))
        self.dir = os.path.join(self.folder, "evidence", self.hunt_id, "li-hunt")
        os.makedirs(self.dir, exist_ok=True)
        self.ledger_path = os.path.join(self.dir, "ledger.json")
        self.ledger = (json.load(open(self.ledger_path)) if os.path.exists(self.ledger_path)
                       else {"hunt_id": self.hunt_id, "cap_usd": args.cap_usd, "runs": [],
                             "pending": {}, "written": []})
        self.ledger["cap_usd"] = args.cap_usd
        self.seen_path = os.path.join(self.folder, "evidence", "li-hunt-seen.json")
        self.seen = json.load(open(self.seen_path)) if os.path.exists(self.seen_path) else {}
        self.api = Apify(read_token(args.env_file))
        self.start = time.time()

    # ---------------------------------------------------------------- bookkeeping
    def save(self):
        tmp = self.ledger_path + ".tmp"
        json.dump(self.ledger, open(tmp, "w"), indent=1)
        os.replace(tmp, self.ledger_path)
        tmp = self.seen_path + ".tmp"
        json.dump(self.seen, open(tmp, "w"), indent=1)
        os.replace(tmp, self.seen_path)

    def spent(self):
        """Settled runs at their real cost; a run whose charges have not settled yet at its hard
        maximum (Apify's maxTotalChargeUsd for it), so the cap can never be passed by a charge
        that lands after the run reads finished (seen 2026-10-06: 21 company rows read as
        0.0001 USD at finish, 0.084 a minute later)."""
        return round(sum((r.get("cost_usd") or 0) if r.get("settled")
                         else max(r.get("cost_usd") or 0, r.get("max_usd") or 0)
                         for r in self.ledger["runs"]), 4)

    def month_spent(self):
        """Every hunt ledger of this calendar month, this one included (its live figures)."""
        total = self.spent()
        root = os.path.join(self.folder, "evidence")
        for name in sorted(os.listdir(root)):
            path = os.path.join(root, name, "li-hunt", "ledger.json")
            if name == self.hunt_id or not name.startswith(self.day[:7]) or not os.path.exists(path):
                continue
            for r in json.load(open(path)).get("runs", []):
                total += max(r.get("cost_usd") or 0, 0 if r.get("settled") else (r.get("max_usd") or 0))
        return round(total, 4)

    def settle(self):
        """Re-read every finished run of the ledger. A run read 60 s or more after it finished
        is settled: its cost is Apify's usageTotalUsd or its charged events at the highest
        tier price, whichever is higher."""
        for r in self.ledger["runs"]:
            if r.get("settled") or not r.get("run_id"):
                continue
            d = self.api.call("GET", f"/actor-runs/{r['run_id']}")["data"]
            if d["status"] in ("READY", "RUNNING"):
                continue
            prices = self.api.prices(d.get("actId") or r["actor"]) if r.get("actor") else {}
            events = d.get("chargedEventCounts") or {}
            by_events = sum(prices.get(k, 0) * v for k, v in events.items())
            r.update({"cost_usd": round(max(d.get("usageTotalUsd") or 0, by_events), 5),
                      "usage_total_usd": d.get("usageTotalUsd"), "events": events,
                      "status": d["status"]})
            done = d.get("finishedAt")
            if done:
                age = (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(
                    done.replace("Z", "+00:00"))).total_seconds()
                r["settled"] = age >= 60
        self.save()

    def time_left(self):
        return self.args.max_seconds - (time.time() - self.start)

    # ---------------------------------------------------------------- one actor run
    def run_actor(self, key, actor, body, max_usd, gate_url):
        """Run one actor (or resume its pending run) and return its dataset items. The output
        is saved as <key>.json in the hunt folder, so a finished stage is never paid twice."""
        out_path = os.path.join(self.dir, f"{key}.json")
        if os.path.exists(out_path):
            return json.load(open(out_path))
        pending = self.ledger["pending"].get(key)
        if not pending:
            max_usd = round(max_usd, 4)
            if self.spent() + max_usd > self.args.cap_usd:
                raise Stop(3, f"spend cap: {self.spent():.2f} USD spent, this run could cost "
                              f"{max_usd:.2f}, cap {self.args.cap_usd:.2f}")
            if self.args.month_cap_usd is not None:
                month = self.month_spent()
                if month + max_usd > self.args.month_cap_usd:
                    raise Stop(3, f"month cap: {month:.2f} USD spent on LinkedIn hunts in "
                                  f"{self.day[:7]}, this run could cost {max_usd:.2f}, cap "
                                  f"{self.args.month_cap_usd:.2f}")
            left, _ = self.api.monthly_left()
            if max_usd > left - 0.5:
                raise Stop(3, f"Apify monthly limit: {left:.2f} USD left this cycle, this run "
                              f"could cost {max_usd:.2f}")
            if self.args.dry_run:
                print(f"DRY RUN {key}: would gate and start {actor}, worst case {max_usd:.2f} USD")
                return []
            print(gate(self.args.actor_name, gate_url))
            q = urllib.parse.urlencode({"maxTotalChargeUsd": f"{max_usd:.4f}"})
            run = self.api.call("POST", f"/acts/{actor}/runs?{q}", body)["data"]
            pending = {"run_id": run["id"], "actor": actor, "max_usd": max_usd,
                       "dataset": run["defaultDatasetId"]}
            self.ledger["pending"][key] = pending
            self.ledger["runs"].append({"key": key, "actor": actor, "run_id": run["id"],
                                        "max_usd": max_usd, "cost_usd": None,
                                        "started": datetime.datetime.now().isoformat(timespec="seconds")})
            self.save()
        run_id = pending["run_id"]
        while True:
            run = self.api.call("GET", f"/actor-runs/{run_id}?waitForFinish=50", timeout=90)["data"]
            if run["status"] not in ("READY", "RUNNING"):
                break
            if self.time_left() < 60:
                raise Stop(75, f"time budget: run {key} ({run_id}) still {run['status']}; "
                               "run the same command again to collect it")
        time.sleep(3)  # the charge counters settle a moment after the status does
        run = self.api.call("GET", f"/actor-runs/{run_id}")["data"]
        prices = self.api.prices(pending["actor"])
        events = run.get("chargedEventCounts") or {}
        by_events = sum(prices.get(k, 0) * v for k, v in events.items())
        cost = round(max(run.get("usageTotalUsd") or 0, by_events), 5)
        for r in self.ledger["runs"]:
            if r["run_id"] == run_id:
                r.update({"cost_usd": cost, "usage_total_usd": run.get("usageTotalUsd"),
                          "events": events, "status": run["status"]})
        items = self.api.call("GET", f"/datasets/{pending['dataset']}/items?clean=true&format=json",
                              timeout=180) or []
        if run["status"] != "SUCCEEDED" and not items:
            self.ledger["pending"].pop(key, None)
            self.save()
            raise Stop(3, f"run {key} ({run_id}) ended {run['status']} with no items")
        json.dump(items, open(out_path, "w"))
        self.ledger["pending"].pop(key, None)
        self.save()
        print(f"run {key}: {run['status']}, {len(items)} items, {cost:.4f} USD; "
              f"hunt total {self.spent():.4f} of {self.args.cap_usd:.2f}")
        return items

    # ---------------------------------------------------------------- the four stages
    def search(self, query, slug):
        price = self.api.prices(ACT_SEARCH).get("search-page", 0.1)
        offer = self.icp == "offer"
        body = {"profileScraperMode": "Short", "searchQuery": query,
                "maxItems": 25 * self.args.pages, "takePages": self.args.pages,
                "startPage": self.args.start_page,
                "locations": ["United States"],
                "currentJobTitles": OFFER_TITLES if offer else SEARCH_TITLES,
                "companyHeadcount": OFFER_HEADCOUNT if offer else HEADCOUNT,
                "industryIds": OFFER_INDUSTRIES if offer else INDUSTRIES,
                "recentlyPostedOnLinkedIn": True}
        url = f"{LI}/search/results/people/?keywords={urllib.parse.quote(query)}"
        return self.run_actor(f"{slug}-search-p{self.args.start_page}x{self.args.pages}", ACT_SEARCH, body,
                              price * self.args.pages + 0.01, url)

    def candidates(self, people, brands, known):
        """People worth paying a posts check for: an ICP title at a trade company, no franchise,
        not already checked inactive in the last 14 days, not already known to the folder."""
        out, why = [], {}
        for p in people:
            sid = p.get("id") or p.get("profileIdInSearch") or ""
            pos = [x for x in (p.get("currentPositions") or []) if x.get("current", True)]
            pick = None
            if self.icp == "offer":
                pick, reason = offer_pick(p, pos)
                if pick is None:
                    why[reason] = why.get(reason, 0) + 1
                    continue
            for x in ([] if pick is not None else pos):
                if title_ok(x.get("title")) and TRADE_RE.search(x.get("companyName") or "") \
                        and not NOT_ICP_RE.search(x.get("companyName") or ""):
                    pick = x
                    break
            if pick is None:
                for x in ([] if self.icp == "offer" else pos):
                    text = " ".join([x.get("companyName") or "", x.get("title") or "",
                                     (p.get("summary") or "")[:300]])
                    if title_ok(x.get("title")) and TRADE_RE.search(text) and \
                            not NOT_ICP_RE.search(x.get("companyName") or ""):
                        pick = x
                        break
            if pick is None:
                why["title or trade"] = why.get("title or trade", 0) + 1
                continue
            hit = franchise_hit(pick.get("companyName"), "", brands) if self.icp != "offer" else ""
            if hit:
                why["franchise"] = why.get("franchise", 0) + 1
                continue
            if norm_name(pick.get("companyName")) in known["names"]:
                why["business already in the folder"] = why.get("business already in the folder", 0) + 1
                continue
            s = self.seen.get(sid) or {}
            if s.get("verdict") in ("inactive", "ty_fail") and s.get("checked", "") >= \
                    (datetime.date.fromisoformat(self.day) - datetime.timedelta(days=14)).isoformat():
                label = ("checked inactive in the last 14 days" if s["verdict"] == "inactive"
                         else "failed Ty's photo or headline check in the last 14 days")
                why[label] = why.get(label, 0) + 1
                continue
            if s.get("verdict") in ("written", "duplicate"):
                why["already handled"] = why.get("already handled", 0) + 1
                continue
            out.append({"sid": sid, "url": p.get("linkedinUrl"), "first": p.get("firstName") or "",
                        "last": p.get("lastName") or "", "title": pick.get("title") or "",
                        "company": pick.get("companyName") or "",
                        "company_url": pick.get("companyLinkedinUrl") or "",
                        "location": (p.get("location") or {}).get("linkedinText", "")
                        if isinstance(p.get("location"), dict) else str(p.get("location") or ""),
                        "summary": (p.get("summary") or "")[:400],
                        "picture": p.get("pictureUrl") or ""})
        return out, why

    def posts(self, slug, cands):
        prices = self.api.prices(ACT_POSTS)
        per = max(prices.get("post", 0.002) * 2, prices.get("no-result", 0.001))
        found = {}
        # A person found active in the last 7 days keeps that evidence: no second payment.
        week_ago = (datetime.date.fromisoformat(self.day) - datetime.timedelta(days=7)).isoformat()
        for c in cands:
            s = self.seen.get(c["sid"]) or {}
            if s.get("verdict") == "active" and s.get("checked", "") >= week_ago and s.get("post") \
                    and s["post"].get("headline") is not None:
                found[(c["url"] or "").rstrip("/")] = s["post"]
        todo = [c for c in cands if (c["url"] or "").rstrip("/") not in found]
        for i in range(0, len(todo), 40):
            chunk = todo[i:i + 40]
            body = {"targetUrls": [c["url"] for c in chunk], "maxPosts": 2,
                    "postedLimit": "month", "includeReposts": False, "includeQuotePosts": True}
            items = self.run_actor(f"{slug}-posts-{chunk_key([c['url'] for c in chunk])}", ACT_POSTS, body,
                                   per * len(chunk) + prices.get("apify-actor-start", 0.0001) * 4 + 0.01,
                                   f"{LI}/in/{profile_key(chunk[0]['url']) or 'batch'}/recent-activity/all/")
            for it in items:
                target = ((it.get("query") or {}).get("targetUrl") or "").rstrip("/")
                a = it.get("author") or {}
                own = it.get("type") == "post" and a.get("type") == "profile"
                quoted_only = bool(it.get("repost")) and not (it.get("content") or "").strip()
                stamp = (it.get("postedAt") or {}).get("date") or ""
                when = stamp[:10]
                link = it.get("linkedinUrl") or (it.get("socialContent") or {}).get("shareUrl") or ""
                if not (own and not quoted_only and re.match(r"^\d{4}-\d{2}-\d{2}$", when) and link):
                    continue
                prev = found.get(target)
                # The NEWEST post by its full timestamp: two posts on one day used to tie on the
                # date, and the first in the actor's output won, so the evidence link could name
                # an older post than the one a draft quotes (QA, 2026-10-16).
                if not prev or stamp > prev.get("stamp", prev["when"]):
                    av = a.get("avatar")
                    found[target] = {"when": when, "stamp": stamp, "link": link.split("?")[0],
                                     "author_name": a.get("name") or "",
                                     "public": a.get("publicIdentifier") or "",
                                     "head": flat(it.get("content") or "", 160),
                                     # Ty's checks: the author's headline (None when the actor
                                     # gave none) and profile photo.
                                     "headline": a.get("info") if "info" in a else None,
                                     "photo": (av.get("url") if isinstance(av, dict) else av) or ""}
        day = datetime.date.fromisoformat(self.day)
        active = []
        for c in cands:
            f = found.get((c["url"] or "").rstrip("/"))
            ok = False
            if f:
                age = (day - datetime.date.fromisoformat(f["when"])).days
                same = norm_name(f["author_name"]).split()[:1] == norm_name(c["first"]).split()[:1]
                ok = 0 <= age <= ACTIVE_DAYS and same and bool(f["public"])
            self.seen[c["sid"]] = {"checked": self.day, "verdict": "active" if ok else "inactive"}
            if ok:
                self.seen[c["sid"]]["post"] = f
                c.update({"post_date": f["when"], "post_link": f["link"],
                          "post_head": f.get("head") or "",
                          "profile": f"{LI}/in/{f['public']}",
                          "headline": f.get("headline"), "photo": f.get("photo") or ""})
                active.append(c)
        self.save()
        return active

    def companies(self, slug, people):
        price = self.api.prices(ACT_COMPANY).get("apify-default-dataset-item", 0.004)
        urls = sorted({p["company_url"] for p in people if p["company_url"]})
        info = {}
        for i in range(0, len(urls), 50):
            chunk = urls[i:i + 50]
            items = self.run_actor(f"{slug}-company-{chunk_key(chunk)}", ACT_COMPANY, {"companies": chunk},
                                   price * len(chunk) + 0.01, chunk[0])
            for it in items:
                asked = ((it.get("originalQuery") or {}).get("search") or "").rstrip("/")
                ids = {str(it.get(k)) for k in ("id", "universalName") if it.get(k)}
                for u in chunk:
                    tail = u.rstrip("/").rsplit("/", 1)[-1]
                    if asked == u.rstrip("/") or tail in ids:
                        info[u] = it
        # A position with no linked company page (common at this size) is looked up by its
        # name, and the answer counts only when its name matches the one asked (same_company).
        names = sorted({p["company"] for p in people if not p["company_url"] and p["company"]})
        for i in range(0, len(names), 50):
            chunk = names[i:i + 50]
            items = self.run_actor(f"{slug}-company-name-{chunk_key(chunk)}", ACT_COMPANY,
                                   {"searches": chunk}, price * len(chunk) + 0.01,
                                   f"{LI}/search/results/companies/?keywords={urllib.parse.quote(chunk[0])}")
            for it in items:
                asked = ((it.get("originalQuery") or {}).get("search") or "").strip()
                if asked in chunk and same_company(asked, it.get("name")):
                    info["name:" + asked] = it
        return info

    # ---------------------------------------------------------------- the folder
    def known(self):
        """Everything the folder already knows, so nothing is written twice."""
        k = {"pids": set(), "domains": set(), "profiles": set(), "names": set()}
        for name in ["prospects.csv", "pipeline.csv", "sent-log.csv"] + offer_files(self.folder):
            try:
                open(os.path.join(self.folder, name), "rb").read(1)
            except OSError as e:
                raise SystemExit(f"FAIL: cannot read {name} ({e.strerror or e}). On iCloud run "
                                 "`brctl download` on it, wait a few seconds, and run again")
            with open(os.path.join(self.folder, name), newline="") as f:
                for r in csv.DictReader(f):
                    r = {(a or "").strip(): (b or "") for a, b in r.items()}
                    k["pids"].add(r.get("prospect_id", "").strip().lower())
                    if r.get("domain"):
                        k["domains"].add(norm_domain(r["domain"]))
                    if r.get("website"):
                        k["domains"].add(norm_domain(r["website"]))
                    for col in ("owner_linkedin_url", "profile_url"):
                        if profile_key(r.get(col)):
                            k["profiles"].add(profile_key(r.get(col)))
                    if r.get("business_name"):
                        k["names"].add(norm_name(r["business_name"]))
        k["pids"].discard("")
        k["domains"].discard("")
        return k

    def build_rows(self, people, info, brands, known, query):
        rows, why = [], {}

        def drop(reason):
            why[reason] = why.get(reason, 0) + 1

        if self.icp == "offer":
            return self.build_offer_rows(people, info, known, query)
        for p in sorted(people, key=lambda x: x["post_date"], reverse=True):
            co = info.get(p["company_url"] or "name:" + p["company"]) or {}
            website = co.get("website") or co.get("websiteUrl") or ""
            domain = norm_domain(website)
            rng = co.get("employeeCountRange") or {}
            lo, hi = rng.get("start"), rng.get("end")
            count = co.get("employeeCount")
            band = f"{lo}-{hi}" if lo else (str(count) if count else "")
            desc = (co.get("description") or "")[:1500]
            industry = " ".join(i if isinstance(i, str) else (i.get("name") or "")
                                for i in (co.get("industries") or co.get("industry") or [])) \
                if isinstance(co.get("industries") or co.get("industry"), list) \
                else str(co.get("industry") or "")
            locs = [x for x in (co.get("locations") or []) if isinstance(x, dict)]
            hq = next((x for x in locs if x.get("headquarter")), locs[0] if locs else {})
            country = (hq.get("country") or "").upper()
            shown = " ".join([co.get("name") or p["company"], co.get("tagline") or "", desc,
                              " ".join(str(s) for s in (co.get("specialities") or []))])
            if not co:
                drop("no company data")
                continue
            if not domain or any(domain == h or domain.endswith("." + h) for h in SOCIAL_HOSTS):
                drop("no website")
                continue
            if lo is not None and hi is not None and (hi < 11 or lo > 200):
                drop("headcount outside 11 to 200")
                continue
            if country and country not in ("US", "USA", "UNITED STATES"):
                drop("headquarters outside the US")
                continue
            if franchise_hit(co.get("name") or p["company"], domain, brands):
                drop("franchise")
                continue
            if NOT_ICP_RE.search((co.get("name") or p["company"]) + " " + industry):
                drop("not a trade contractor")
                continue
            cat = category_of(" ".join([p["company"], co.get("name") or "", desc]))
            if not cat:
                drop("no home service trade")
                continue
            if not RESIDENTIAL_RE.search(shown):
                drop("no residential work shown")
                continue
            pid = prospect_id(domain)
            prof = profile_key(p["profile"])
            if pid in known["pids"] or domain in known["domains"] or prof in known["profiles"]:
                drop("already in prospects, pipeline or sent log")
                self.seen[p["sid"]] = {"checked": self.day, "verdict": "duplicate"}
                continue
            city, st = city_state(", ".join(x for x in (hq.get("city"), hq.get("geographicArea"))
                                            if x)) if hq else ("", "")
            if not st:
                city, st = city_state(p["location"])
            notes = (f"li_active: {p['post_date']} {p['post_link']}; li_icp: primary; "
                     f"li_source: apify {ACT_SEARCH} recently posted filter, query {query!r}, "
                     f"then {ACT_POSTS} {self.day}; headcount: {band or 'unknown'}; "
                     f"company_li: {p['company_url'] or co.get('linkedinUrl') or ''}")
            row = dict.fromkeys(HEADER, "")
            row.update({
                "prospect_id": pid, "source_rail": "linkedin", "metro": "LinkedIn active rail (US)",
                "city": city, "state": st, "business_name": co.get("name") or p["company"],
                "category": cat, "website": website, "domain": domain,
                "franchise_flag": "false", "qualified": "true", "tier": "D",
                "tier_reason": "LinkedIn active rail: own post within 30 days; hiring and ad "
                               "signals not checked",
                "business_linkedin_url": p["company_url"] or co.get("linkedinUrl") or "",
                "owner_name": f"{p['first']} {p['last']}".strip(), "owner_title": p["title"],
                "owner_linkedin_url": p["profile"], "notes": notes})
            rows.append(row)
            known["pids"].add(pid); known["domains"].add(domain); known["profiles"].add(prof)
            self.seen[p["sid"]] = {"checked": self.day, "verdict": "written"}
        return rows, why

    def build_offer_rows(self, people, info, known, query):
        """The offer owner rows (2026-10-16): the company page shows a website of its own, 50
        staff or fewer, a US headquarters, no agency, recruiter, software, regulated or trade
        business, and an offer in the headline, the title or the company page."""
        rows, why = [], {}

        def drop(reason):
            why[reason] = why.get(reason, 0) + 1

        for p in sorted(people, key=lambda x: x["post_date"], reverse=True):
            co = info.get(p["company_url"] or "name:" + p["company"]) or {}
            if not co:
                drop("no company data")
                continue
            website = co.get("website") or co.get("websiteUrl") or ""
            domain = norm_domain(website)
            rng = co.get("employeeCountRange") or {}
            lo, hi = rng.get("start"), rng.get("end")
            count = co.get("employeeCount")
            band = f"{lo}-{hi}" if lo else (str(count) if count else "")
            desc = (co.get("description") or "")[:1500]
            industry = " ".join(i if isinstance(i, str) else (i.get("name") or "")
                                for i in (co.get("industries") or co.get("industry") or [])) \
                if isinstance(co.get("industries") or co.get("industry"), list) \
                else str(co.get("industry") or "")
            locs = [x for x in (co.get("locations") or []) if isinstance(x, dict)]
            hq = next((x for x in locs if x.get("headquarter")), locs[0] if locs else {})
            country = (hq.get("country") or "").upper()
            name = co.get("name") or p["company"]
            shown = " ".join([name, co.get("tagline") or "", desc,
                              " ".join(str(s) for s in (co.get("specialities") or []))])
            if not domain or any(domain == h or domain.endswith("." + h) for h in SOCIAL_HOSTS):
                drop("no website of its own")
                continue
            if lo is not None and lo > OFFER_MAX_STAFF:
                drop(f"headcount over {OFFER_MAX_STAFF}")
                continue
            if country and country not in ("US", "USA", "UNITED STATES"):
                drop("headquarters outside the US")
                continue
            if OFFER_NOT_COMPANY_RE.search(name + " " + industry) or \
                    re.search(r"(?i)higher education|primary and secondary", industry):
                drop("not an offer owner company (agency, recruiter, software, regulated, trade)")
                continue
            sig = offer_signals(" ".join([p.get("summary") or "", p["title"], shown]))
            cat = offer_category(" ".join([p["title"], p.get("summary") or "", shown]))
            if not sig or not cat:
                drop("no offer shown")
                continue
            # Ty's photo and headline checks (Zalo, 2026-10-16 about 6:15 PM ET).
            if photo_check(p.get("photo") or p.get("picture")) != "yes":
                drop("no real profile photo (Ty's check)")
                self.seen[p["sid"]] = {"checked": self.day, "verdict": "ty_fail"}
                continue
            if p.get("headline") is None:
                drop("headline not read (the posts stage gave no author headline)")
                continue
            if headline_check(p["headline"], f"{p['first']} {p['last']}", name) != "yes":
                drop("empty or generic headline (Ty's check)")
                self.seen[p["sid"]] = {"checked": self.day, "verdict": "ty_fail"}
                continue
            pid = prospect_id(domain)
            prof = profile_key(p["profile"])
            if pid in known["pids"] or domain in known["domains"] or prof in known["profiles"]:
                drop("already in prospects, pipeline or sent log")
                self.seen[p["sid"]] = {"checked": self.day, "verdict": "duplicate"}
                continue
            city, st = city_state(", ".join(x for x in (hq.get("city"), hq.get("geographicArea"))
                                            if x)) if hq else ("", "")
            if not st:
                city, st = city_state(p["location"])
            cta = scrub_url(co.get("callToActionUrl"))
            strong = bool(BOOKING_HOSTS_RE.search(cta)) or bool(OFFER_STRONG_RE.search(
                " ".join([(p.get("summary") or "")[:300], p["title"]])))
            notes = (f"li_active: {p['post_date']} {p['post_link']}; li_icp: offer; "
                     f"offer_signal: {', '.join(sig[:5])}; "
                     f"offer_strength: {'strong' if strong else 'plain'}; "
                     f"li_source: apify {ACT_SEARCH} recently posted filter, offer owner ICP, "
                     f"query {query!r}, then {ACT_POSTS} {self.day}; "
                     f"headcount: {band or 'unknown'}; "
                     f"company_li: {scrub_url(p['company_url'] or co.get('linkedinUrl'))}; "
                     f"cta_url: {cta}; li_photo: yes; li_headline_ok: yes; "
                     f"li_headline: {flat(p.get('headline') or p.get('summary'), 140)}; "
                     f"li_post_head: {flat(p.get('post_head'), 140)}")
            row = dict.fromkeys(HEADER, "")
            row.update({
                "prospect_id": pid, "source_rail": "linkedin",
                "metro": "LinkedIn offer owner rail (US)", "city": city, "state": st,
                "business_name": name, "category": cat, "website": website, "domain": domain,
                "franchise_flag": "false", "qualified": "true", "tier": "O",
                "tier_reason": "LinkedIn offer owner rail: own post within 30 days and an offer "
                               "shown; ad and hiring signals not checked",
                "business_linkedin_url": p["company_url"] or co.get("linkedinUrl") or "",
                "owner_name": f"{p['first']} {p['last']}".strip(), "owner_title": p["title"],
                "owner_linkedin_url": p["profile"], "notes": notes})
            rows.append(row)
            known["pids"].add(pid); known["domains"].add(domain); known["profiles"].add(prof)
            self.seen[p["sid"]] = {"checked": self.day, "verdict": "written"}
        return rows, why

    def append(self, rows):
        path = os.path.join(self.folder, self.out_name)
        if self.out_name != "prospects.csv" and not os.path.exists(path):
            # A new offer owner file starts as the bare 38 column header.
            with open(path, "w", newline="") as f:
                csv.writer(f, lineterminator="\n").writerow(HEADER)
        with open(path, newline="") as f:
            head = [h.strip() for h in next(csv.reader(f))]
        if head != HEADER:
            raise SystemExit(f"FAIL: {self.out_name} header is not the 38 column contract; nothing written")
        # The main seed's backup keeps its old name; an offer file's backup does not end in
        # .csv, so it never matches prospects-offer-owners*.csv and is never read as rows.
        backup = (os.path.join(self.folder, f"prospects.bak-{self.day.replace('-', '')}-li-active.csv")
                  if self.out_name == "prospects.csv"
                  else path + f".bak-{self.day.replace('-', '')}")
        if not os.path.exists(backup):
            shutil.copy2(path, backup)
        before = sum(1 for _ in csv.reader(open(path, newline=""))) - 1
        with open(path, "rb+") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")
        with open(path, "a", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            for r in rows:
                w.writerow([r[h] for h in HEADER])
        check = list(csv.reader(open(path, newline="")))
        bad = [i for i, r in enumerate(check) if len(r) != 38]
        if bad or len(check) - 1 != before + len(rows):
            shutil.copy2(backup, path)
            raise SystemExit(f"FAIL: the append check failed (rows with a wrong column count: "
                             f"{bad[:5]}); {self.out_name} restored from {backup}")
        return before, len(check) - 1




def next_offer_slice(folder, pages=4, queries=None):
    """(query, start page) of the next offer owner search slice: the first, start page by start
    page and query by query (OFFER_QUERIES order), whose key is in the `done` list of no offer
    hunt ledger (evidence/*-offer/li-hunt/ledger.json). So a daily block never pays for the same
    search page twice. None when every slice up to page 40 is done."""
    done = set()
    for path in glob.glob(os.path.join(folder, "evidence", "*-offer", "li-hunt", "ledger.json")):
        try:
            done |= set(json.load(open(path)).get("done") or [])
        except (OSError, ValueError):
            continue
    for start in range(1, 41, pages):
        for q in queries or OFFER_QUERIES:
            slug = re.sub(r"[^a-z0-9]+", "-", q.lower()).strip("-")
            if f"{slug}-p{start}x{pages}" not in done:
                return q, start
    return None


def ty_backfill(folder):
    """Ty's two marks on offer owner rows hunted before the checks existed (the 2026-10-16 pilot
    and reserve). It reads the posts evidence already on disk (evidence/*/li-hunt/*-posts-*.json:
    the author's headline and profile photo), runs no actor and loads no page, and appends
    `li_photo: yes|no; li_headline_ok: yes|empty|generic` to each row it finds evidence for. A row
    that already carries a mark, or has no evidence, is left as it is: the lint refuses an
    unmarked offer row, so it waits for the send pass's live look or a later hunt."""
    authors = {}
    pattern = os.path.join(folder, "evidence", "*", "li-hunt", "*-posts-*.json")
    for path in sorted(glob.glob(pattern)):
        try:
            items = json.load(open(path))
        except (OSError, ValueError):
            continue
        for it in items if isinstance(items, list) else []:
            a = (it or {}).get("author") or {}
            pub = urllib.parse.unquote(a.get("publicIdentifier") or "").strip().lower()
            if a.get("type") != "profile" or not pub or "info" not in a:
                continue
            av = a.get("avatar")
            authors[pub] = {"headline": a.get("info"),
                            "photo": (av.get("url") if isinstance(av, dict) else av) or ""}
    stamp = today_et().strftime("%Y%m%d")
    tally = {"yes": 0, "no photo": 0, "empty or generic headline": 0, "no evidence": 0,
             "already marked": 0}
    for name in offer_files(folder):
        path = os.path.join(folder, name)
        with open(path, newline="") as f:
            rows = list(csv.reader(f))
        if not rows or [h.strip() for h in rows[0]] != HEADER:
            raise SystemExit(f"FAIL: {name} header is not the 38 column contract; nothing written")
        ni, ui = HEADER.index("notes"), HEADER.index("owner_linkedin_url")
        oi, bi = HEADER.index("owner_name"), HEADER.index("business_name")
        changed = 0
        for r in rows[1:]:
            if len(r) != len(HEADER):
                raise SystemExit(f"FAIL: {name} has a row with {len(r)} columns; nothing written")
            if re.search(r"(?i)\bli_(photo|headline_ok)\s*:", r[ni]):
                tally["already marked"] += 1
                continue
            a = authors.get(profile_key(r[ui]))
            if not a:
                tally["no evidence"] += 1
                continue
            photo = photo_check(a["photo"])
            head = headline_check(a["headline"], r[oi], r[bi])
            r[ni] = r[ni].rstrip("; ") + f"; li_photo: {photo}; li_headline_ok: {head}"
            tally["yes" if photo == head == "yes" else
                  "no photo" if photo != "yes" else "empty or generic headline"] += 1
            changed += 1
        if not changed:
            continue
        backup = f"{path}.bak-{stamp}-ty"
        if not os.path.exists(backup):
            shutil.copy2(path, backup)
        tmp = path + ".tmp"
        with open(tmp, "w", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(rows)
        check = list(csv.reader(open(tmp, newline="")))
        if len(check) != len(rows) or any(len(r) != len(HEADER) for r in check):
            os.remove(tmp)
            raise SystemExit(f"FAIL: the rewrite check of {name} failed; nothing written")
        os.replace(tmp, path)
        print(f"{name}: Ty's marks written on {changed} rows (backup {os.path.basename(backup)})")
    print("Ty's checks on the offer owner files: " + ", ".join(f"{k} {v}" for k, v in tally.items()))
    return 0


def supply(folder, day=None, icp=None):
    """The Step 2L supply check: is the active list of the ICP in force shorter than a week of
    requests? It reads the folder through note-lint.py, so it counts exactly what the lint
    would let through tomorrow. The ICP is the one config.md switches on for tomorrow
    (`linkedin_icp: offer | from YYYY-MM-DD`, else primary) unless --icp names one."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "notelint", os.path.join(os.path.dirname(os.path.abspath(__file__)), "note-lint.py"))
    lint = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lint)
    day = day or today_et().isoformat()
    tomorrow = (datetime.date.fromisoformat(day) + datetime.timedelta(days=1)).isoformat()
    try:
        pipe, sent, known, requests = lint.load_history(folder)
        prospects, log = lint.load_li_rows(folder)
        cfg = lint.load_li_config(folder)
    except (ValueError, OSError) as e:
        # Exit 5, never 1: the 03:45 block reads 1 as "the list holds a week" (QA, 2026-10-16).
        print(f"FAIL: the supply check cannot read the working folder: {e}")
        return 5
    icp = icp or lint.active_icp(cfg, tomorrow)
    left = lint.icp_supply(prospects, pipe, sent, requests, tomorrow, icp)
    per_day, per_week, step, why = lint.li_number(cfg, tomorrow, lint.pending_estimate(pipe, log, tomorrow),
                                                  log, pipe)
    due = left < per_week
    print(f"LinkedIn active supply for {tomorrow}: {left} unsent active {icp} rows; the 7 day "
          f"number in force is {per_week} ({why}). "
          + (f"HUNT DUE: run Step {'2O' if icp == 'offer' else '2L'}" if due else "No hunt needed"))
    return 0 if due else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="The LinkedIn active rail hunt (Step 2L).")
    ap.add_argument("--folder", default=DEFAULT_FOLDER)
    ap.add_argument("--env-file", default=DEFAULT_ENV)
    ap.add_argument("--actor-name", help="who is loading, for the gate ledger")
    ap.add_argument("--month-cap-usd", type=float,
                    help="spend cap over every hunt ledger of this calendar month")
    ap.add_argument("--cap-usd", type=float,
                    help="spend cap for this hunt id, over every invocation")
    ap.add_argument("--icp", choices=("primary", "offer"),
                    help="the LinkedIn ICP to hunt: primary (home service, the default for a hunt) "
                         "or offer (offer owners, 2026-10-16, prepared, not switched on). For "
                         "--supply the default is the ICP config.md switches on")
    ap.add_argument("--out", help="offer owner ICP only: the prospects-offer-owners*.csv file in "
                                  "the working folder the rows go to (default "
                                  "prospects-offer-owners.csv)")
    ap.add_argument("--query", action="append", help="one query; repeatable")
    ap.add_argument("--pages", type=int, default=8, help="search pages of 25 per query")
    ap.add_argument("--start-page", type=int, default=1,
                    help="first search page; the next slice of the same query starts after the last")
    ap.add_argument("--want", type=int, default=60, help="stop once this many rows are written")
    ap.add_argument("--max-seconds", type=int, default=480)
    ap.add_argument("--hunt-id", help="default: today")
    ap.add_argument("--date", help="judge the 30 days as of YYYY-MM-DD (default today, ET)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-write", action="store_true",
                    help="run and pay the stages, print the rows it would write, append nothing")
    ap.add_argument("--next-slice", action="store_true",
                    help="offer owner ICP only, with no --query: run the ONE next search slice "
                         "(query and start page) that no offer hunt ledger has done yet")
    ap.add_argument("--ty-backfill", action="store_true",
                    help="write Ty's photo and headline marks on offer owner rows that lack them, "
                         "from the posts evidence on disk (no actor run, no page load)")
    ap.add_argument("--supply", action="store_true",
                    help="print the unsent active rows for tomorrow against the 7 day number in "
                         "force; exit 0 when a hunt is due, 1 when it is not, 5 when the folder "
                         "cannot be read")
    args = ap.parse_args(argv)
    if args.ty_backfill:
        sys.exit(ty_backfill(args.folder))
    if args.supply:
        sys.exit(supply(args.folder, args.date, args.icp))
    args.icp = args.icp or "primary"
    if args.next_slice:
        if args.icp != "offer" or args.query:
            raise SystemExit("FAIL: --next-slice is for --icp offer, without --query")
        pick = next_offer_slice(args.folder, args.pages)
        if pick is None:
            raise SystemExit("FAIL: every offer owner query slice up to page 40 is done; add queries")
        args.query, args.start_page = [pick[0]], pick[1]
        print(f"next slice: {pick[0]!r} from page {pick[1]}, {args.pages} pages")
    if not args.actor_name or args.cap_usd is None:
        raise SystemExit("FAIL: a hunt needs --actor-name (for the pacing gate ledger) and --cap-usd")
    if args.pages < 1 or args.pages > 40:
        raise SystemExit("FAIL: --pages is 1 to 40")
    h = Hunt(args)
    h.settle()
    brands = load_franchise() if args.icp == "primary" else []
    queries = args.query or (OFFER_QUERIES if args.icp == "offer" else DEFAULT_QUERIES)
    code, line = 0, ""
    try:
        for q in queries:
            if len(h.ledger["written"]) >= args.want:
                break
            slug = re.sub(r"[^a-z0-9]+", "-", q.lower()).strip("-")
            if f"{slug}-p{args.start_page}x{args.pages}" in h.ledger.get("done", []):
                continue
            known = h.known()
            people = h.search(q, slug)
            if args.dry_run:
                continue
            cands, why1 = h.candidates(people, brands, known)
            print(f"query {q!r}: {len(people)} profiles, {len(cands)} candidates; filtered {why1}")
            active = h.posts(slug, cands)
            print(f"query {q!r}: {len(active)} with an own post in the last {ACTIVE_DAYS} days")
            info = h.companies(slug, active)
            known = h.known()
            rows, why2 = h.build_rows(active, info, brands, known, q)
            print(f"query {q!r}: {len(rows)} rows to write; dropped {why2}")
            if args.no_write:
                for r in rows:
                    print(f"  would write {r['prospect_id']}: {r['owner_name'].split(' ')[0]}, "
                          f"{r['owner_title'][:40]}, {r['business_name'][:40]}, {r['state']}, "
                          f"{r['category']}, post {r['notes'].split(' ')[1]}")
                continue
            if rows:
                before, after = h.append(rows)
                print(f"{h.out_name}: {before} rows before, {after} after")
                h.ledger["written"] += [{"prospect_id": r["prospect_id"], "query": q,
                                         "first_name": r["owner_name"].split(" ")[0],
                                         "business": r["business_name"], "title": r["owner_title"],
                                         "post_date": r["notes"].split(" ")[1]} for r in rows]
            h.ledger.setdefault("done", []).append(f"{slug}-p{args.start_page}x{args.pages}")
            h.save()
    except Stop as s:
        code, line = s.code, s.line
        h.save()
    h.settle()
    left, _ = h.api.monthly_left()
    month = (f" LinkedIn hunts this month: {h.month_spent():.2f} of the {args.month_cap_usd:.2f} "
             "USD month cap." if args.month_cap_usd is not None else "")
    print(f"hunt {h.hunt_id}: {len(h.ledger['written'])} rows written in total, "
          f"{h.spent():.4f} USD spent of the {args.cap_usd:.2f} cap, Apify cycle has "
          f"{left:.2f} USD left.{month} Ledger: {h.ledger_path}")
    if line:
        print(("STOPPED: " if code == 3 else "PAUSED: ") + line)
    sys.exit(code)


if __name__ == "__main__":
    main()
