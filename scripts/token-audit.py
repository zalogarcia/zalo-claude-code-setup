#!/usr/bin/env python3
"""
token-audit.py - deterministic token + cost audit over Claude Code transcripts.

Walks ~/.claude/projects/**/*.jsonl, dedupes by message.id, and aggregates the FOUR token classes separately,
weighting each by its real published price before calling anything expensive.

Why dedup matters: Claude Code writes one assistant JSONL line per content block,
and every line repeats the SAME message.usage object. Measured on a
25-file sample: 2,960 assistant-usage lines carried only 1,599 distinct
message.id values (46% duplicates, byte-identical usage). Counting lines instead
of messages inflates every total by ~1.85x.

Usage:
  python3 token-audit.py --days 14                 # full pass, print report
  python3 token-audit.py --days 14 --json out.json # also dump raw aggregates
  python3 token-audit.py --days 14 --shard 0/4     # chunked pass (resumable)
  python3 token-audit.py --merge shards/*.json     # merge shard outputs

Every number it prints is MEASURED from the transcripts except the dollar
figures, which are measured tokens x PUBLISHED list prices (see PRICES).
"""
import argparse, collections, datetime as dt, glob, json, os, sys, math

# ---------------------------------------------------------------------------
# PRICES: published Anthropic list prices, USD per 1M tokens.
# Source: the public Anthropic price page, read 2026-11-03. Update it when prices change.
#   cache write = 1.25x input at 5m TTL, 2.00x input at 1h TTL
#   cache read  = 0.10x input, except the flat overrides in the third column
#                 (fable-5-1 $0.25; fable-5-2, mythos-5-2, opus-5-5 $0.20;
#                 sonnet-5-5 $0.10)
# NOTE: Claude Code on a Max subscription is NOT billed per token. These dollars
# are API-EQUIVALENT VALUE - the right currency for comparing sinks and for
# reasoning about rate-limit burn, not an invoice.
# ---------------------------------------------------------------------------
PRICES = {  # model-id prefix -> (input, output, cache_read_override_or_None)
    "claude-fable-5-2":  ( 8.00, 40.00, 0.20),
    "claude-mythos-5-2": ( 8.00, 40.00, 0.20),
    "claude-opus-5-5":   ( 4.00, 20.00, 0.20),
    "claude-sonnet-5-5": ( 2.00, 10.00, 0.10),
    "claude-fable-5-1":  (10.00, 50.00, 0.25),
    "claude-fable-5":    (10.00, 50.00, None),
    "claude-mythos-5-1": (10.00, 50.00, 0.25),
    "claude-mythos-5":   (10.00, 50.00, None),
    "claude-opus-5":     ( 5.00, 25.00, None),
    "claude-opus-4-8":   ( 5.00, 25.00, None),
    "claude-opus-4-7":   ( 5.00, 25.00, None),
    "claude-opus-4-6":   ( 5.00, 25.00, None),
    "claude-sonnet-5":   ( 2.00, 10.00, None),
    "claude-sonnet-4-6": ( 3.00, 15.00, None),
    "claude-haiku-5-5":  ( 0.10,  0.50, None),
    "claude-haiku-4-5":  ( 1.00,  5.00, None),
}
# Second tier: once one message's prompt (input + cache write + cache read)
# passes the threshold, the whole message prices at these rates instead.
# Haiku 5.5 (2026-10-07): $0.10/$0.50 up to 100,000 prompt tokens, $0.50/$2.50
# above; the cache multipliers below hold in both tiers.
LONG_PROMPT = {  # model-id prefix -> (threshold_tokens, input, output)
    "claude-haiku-5-5": (100_000, 0.50, 2.50),
}
CACHE_WRITE_MULT = {"5m": 1.25, "1h": 2.00}
CACHE_READ_MULT = 0.10

def price_for(model):
    if not model:
        return None
    for pfx in sorted(PRICES, key=len, reverse=True):
        if model.startswith(pfx):
            return PRICES[pfx]
    return None

def cost_usd(model, inp, out, cw5, cw1h, cr):
    """Dollar value of one message's four token classes. Returns (total, breakdown)."""
    p = price_for(model)
    if p is None:
        return 0.0, dict(input=0.0, output=0.0, cache_write=0.0, cache_read=0.0)
    pin, pout, cr_override = p
    for pfx, (over, lin, lout) in LONG_PROMPT.items():
        if model.startswith(pfx) and inp + cw5 + cw1h + cr > over:
            pin, pout = lin, lout
    c_in = inp / 1e6 * pin
    c_out = out / 1e6 * pout
    c_cw = (cw5 / 1e6 * pin * CACHE_WRITE_MULT["5m"]) + (cw1h / 1e6 * pin * CACHE_WRITE_MULT["1h"])
    rate_cr = cr_override if cr_override is not None else pin * CACHE_READ_MULT
    c_cr = cr / 1e6 * rate_cr
    return c_in + c_out + c_cw + c_cr, dict(input=c_in, output=c_out, cache_write=c_cw, cache_read=c_cr)

# ---------------------------------------------------------------------------
BUCKET_FIELDS = ("model", "sidechain", "effort", "project", "day", "session",
                 "entrypoint", "skill", "service_tier", "speed")

def new_acc():
    return dict(msgs=0, input=0, output=0, thinking=0, cw5=0, cw1h=0, cr=0,
                usd=0.0, usd_in=0.0, usd_out=0.0, usd_cw=0.0, usd_cr=0.0)

def add(acc, rec):
    acc["msgs"] += 1
    acc["input"] += rec["input"]; acc["output"] += rec["output"]
    acc["thinking"] += rec["thinking"]
    acc["cw5"] += rec["cw5"]; acc["cw1h"] += rec["cw1h"]; acc["cr"] += rec["cr"]
    acc["usd"] += rec["usd"]
    acc["usd_in"] += rec["b"]["input"]; acc["usd_out"] += rec["b"]["output"]
    acc["usd_cw"] += rec["b"]["cache_write"]; acc["usd_cr"] += rec["b"]["cache_read"]

def project_of(cwd):
    if not cwd:
        return "(unknown)"
    home = os.path.expanduser("~")
    if cwd.startswith(home + "/dev/"):
        return "dev/" + cwd[len(home) + 5:].split("/")[0]
    if cwd == home + "/dev":
        return "dev/(root)"
    if cwd.startswith(home + "/Documents/"):
        return "Documents/" + cwd[len(home) + 11:].split("/")[0]
    if cwd.startswith("/tmp") or cwd.startswith("/private/tmp"):
        return "(tmp)"
    if cwd == home:
        return "(home)"
    return cwd.replace(home, "~")

def iter_files(roots):
    for root in roots:
        for p in sorted(glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True)):
            yield p

def scan(files, since_ts, seen_ids, state):
    """Single pass. Mutates state dicts. Returns (lines, bytes)."""
    buckets = state["buckets"]; sess = state["sessions"]; firsts = state["firsts"]
    errors = state["errors"]
    nbytes = 0
    for path in files:
        try:
            fh = open(path, "r", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                nbytes += len(line)
                if '"usage"' not in line:
                    # cheap side-channels that do not carry usage
                    if '"isApiErrorMessage"' in line:
                        try:
                            d = json.loads(line)
                        except Exception:
                            continue
                        txt = json.dumps(d.get("message", {}).get("content", ""))[:400]
                        errors[classify_error(txt)] += 1
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("type") != "assistant":
                    continue
                m = d.get("message") or {}
                u = m.get("usage") or {}
                mid = m.get("id")
                if not mid or mid in seen_ids:
                    continue
                ts = d.get("timestamp") or ""
                if ts and ts < since_ts:
                    continue
                seen_ids.add(mid)
                model = m.get("model") or "(none)"
                cc = u.get("cache_creation") or {}
                cw5 = int(cc.get("ephemeral_5m_input_tokens") or 0)
                cw1h = int(cc.get("ephemeral_1h_input_tokens") or 0)
                cw_total = int(u.get("cache_creation_input_tokens") or 0)
                if cw5 + cw1h == 0 and cw_total:      # older records lack the split
                    cw5 = cw_total
                inp = int(u.get("input_tokens") or 0)
                out = int(u.get("output_tokens") or 0)
                cr = int(u.get("cache_read_input_tokens") or 0)
                think = int((u.get("output_tokens_details") or {}).get("thinking_tokens") or 0)
                usd, b = cost_usd(model, inp, out, cw5, cw1h, cr)
                rec = dict(input=inp, output=out, thinking=think, cw5=cw5, cw1h=cw1h,
                           cr=cr, usd=usd, b=b)
                sid = d.get("sessionId") or "(none)"
                keys = {
                    "model": model,
                    "sidechain": "subagent" if d.get("isSidechain") else "main-thread",
                    "effort": d.get("effort") or "(unset)",
                    "project": project_of(d.get("cwd")),
                    "day": ts[:10] or "(none)",
                    "session": sid,
                    "entrypoint": d.get("entrypoint") or "(none)",
                    "skill": d.get("attributionSkill") or "(none)",
                    "service_tier": u.get("service_tier") or "(none)",
                    "speed": u.get("speed") or "(none)",
                }
                for dim, k in keys.items():
                    add(buckets[dim][k], rec)
                # cross-cut: model x sidechain, effort x sidechain
                add(buckets["model_x_side"][keys["model"] + " | " + keys["sidechain"]], rec)
                add(buckets["effort_x_side"][keys["effort"] + " | " + keys["sidechain"]], rec)
                add(buckets["day_x_side"][keys["day"] + " | " + keys["sidechain"]], rec)
                # session metadata
                s = sess[sid]
                s["msgs"] = s.get("msgs", 0) + 1
                s["usd"] = s.get("usd", 0.0) + usd
                s["project"] = keys["project"]
                s["entrypoint"] = keys["entrypoint"]
                s["file"] = os.path.basename(path)
                s["sub"] = s.get("sub", 0) + (1 if d.get("isSidechain") else 0)
                s["models"] = s.get("models") or {}
                s["models"][model] = s["models"].get(model, 0) + 1
                if not s.get("first") or ts < s["first"]:
                    s["first"] = ts
                if not s.get("last") or ts > s["last"]:
                    s["last"] = ts
                # per-session FIRST main-thread turn = fixed prompt overhead proxy
                if not d.get("isSidechain"):
                    tot_in = inp + cw5 + cw1h + cr
                    cur = firsts.get(sid)
                    if cur is None or ts < cur["ts"]:
                        firsts[sid] = dict(ts=ts, total_input=tot_in, model=model,
                                           project=keys["project"], entrypoint=keys["entrypoint"])
    return nbytes

ERR_PATTERNS = [
    ("usage_limit", ("usage limit", "rate limit", "limit reached", "quota")),
    ("overloaded", ("overloaded", "529")),
    ("api_error", ("api error", "500", "502", "503", "504")),
    ("aborted", ("aborted", "interrupted", "cancel")),
]
def classify_error(txt):
    t = txt.lower()
    for name, pats in ERR_PATTERNS:
        if any(p in t for p in pats):
            return name
    return "other"

def fmt_t(n):
    if n >= 1e9: return f"{n/1e9:.2f}B"
    if n >= 1e6: return f"{n/1e6:.1f}M"
    if n >= 1e3: return f"{n/1e3:.1f}K"
    return str(int(n))

def table(title, acc_map, total_usd, limit=None, keyw=34):
    rows = sorted(acc_map.items(), key=lambda kv: -kv[1]["usd"])
    if limit: rows = rows[:limit]
    print(f"\n### {title}")
    print(f"{'key':<{keyw}} {'msgs':>7} {'in':>8} {'cacheW':>9} {'cacheR':>9} {'out':>8} {'USD':>9} {'%':>6}")
    print("-" * (keyw + 62))
    for k, a in rows:
        pct = (a["usd"] / total_usd * 100) if total_usd else 0
        print(f"{str(k)[:keyw]:<{keyw}} {a['msgs']:>7} {fmt_t(a['input']):>8} "
              f"{fmt_t(a['cw5']+a['cw1h']):>9} {fmt_t(a['cr']):>9} {fmt_t(a['output']):>8} "
              f"{a['usd']:>9.2f} {pct:>5.1f}%")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--roots", default="")
    ap.add_argument("--shard", default="", help="i/N - process only files where idx%%N==i")
    ap.add_argument("--json", default="")
    ap.add_argument("--merge", nargs="*", default=None)
    ap.add_argument("--top", type=int, default=20)
    args = ap.parse_args()

    state = dict(
        buckets=collections.defaultdict(lambda: collections.defaultdict(new_acc)),
        sessions=collections.defaultdict(dict),
        firsts={}, errors=collections.Counter())

    if args.merge:
        seen = set()
        for p in args.merge:
            blob = json.load(open(p))
            for dim, m in blob["buckets"].items():
                for k, a in m.items():
                    for f, v in a.items():
                        state["buckets"][dim][k][f] += v
            for sid, s in blob["sessions"].items():
                state["sessions"][sid] = s
            state["firsts"].update(blob["firsts"])
            state["errors"].update(blob["errors"])
        nbytes, nfiles = blob.get("bytes", 0), blob.get("files", 0)
    else:
        roots = [r for r in args.roots.split(",") if r] or [os.path.expanduser("~/.claude/projects")]
        files = list(iter_files(roots))
        if args.shard:
            i, n = (int(x) for x in args.shard.split("/"))
            files = [f for idx, f in enumerate(files) if idx % n == i]
        since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=args.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        nbytes = scan(files, since, set(), state)
        nfiles = len(files)

    B = state["buckets"]
    total = new_acc()
    for a in B["model"].values():
        for f in total: total[f] += a[f]
    T = total["usd"] or 1.0

    print("=" * 96)
    print(f"TOKEN AUDIT  window={args.days}d  files={nfiles}  bytes={nbytes/1e9:.2f}GB  "
          f"unique messages={total['msgs']}")
    print(f"PRICES USED (published list, USD/MTok): opus-5.5 $4/$20 | opus-5 and 4.x $5/$25 | "
          f"fable-5.2 $8/$40 | fable-5/5.1 $10/$50 | sonnet-5/5.5 $2/$10 | "
          f"haiku-5.5 $0.10/$0.50 ($0.50/$2.50 over 100K prompt) | haiku-4.5 $1/$5")
    print(f"  cache write = 1.25x input (5m TTL) / 2.00x input (1h TTL); "
          f"cache read = 0.10x input (flat: fable-5-1 $0.25; fable-5-2, opus-5-5 $0.20; "
          f"sonnet-5-5 $0.10)")
    print("=" * 96)
    print(f"\nTOTALS  input={fmt_t(total['input'])}  cacheWrite={fmt_t(total['cw5']+total['cw1h'])} "
          f"(5m={fmt_t(total['cw5'])} 1h={fmt_t(total['cw1h'])})  "
          f"cacheRead={fmt_t(total['cr'])}  output={fmt_t(total['output'])} "
          f"(thinking={fmt_t(total['thinking'])})")
    grand = total["input"] + total["cw5"] + total["cw1h"] + total["cr"] + total["output"]
    print(f"        all classes summed = {fmt_t(grand)} tokens")
    print(f"\nDOLLAR VALUE BY CLASS (api-equivalent, not an invoice):")
    for label, k in (("fresh input", "usd_in"), ("cache WRITE", "usd_cw"),
                     ("cache READ", "usd_cr"), ("output", "usd_out")):
        print(f"  {label:<12} ${total[k]:>9.2f}  {total[k]/T*100:>5.1f}%")
    print(f"  {'TOTAL':<12} ${total['usd']:>9.2f}")
    ci = total['input'] + total['cw5'] + total['cw1h'] + total['cr']
    if ci:
        print(f"\nCACHE HIT RATE (cache_read / all input classes) = {total['cr']/ci*100:.1f}%")

    for dim, title, lim in (("model", "BY MODEL", None),
                            ("sidechain", "BY MAIN-THREAD vs SUBAGENT", None),
                            ("model_x_side", "BY MODEL x SIDECHAIN", None),
                            ("effort", "BY EFFORT", None),
                            ("effort_x_side", "BY EFFORT x SIDECHAIN", None),
                            ("entrypoint", "BY ENTRYPOINT", None),
                            ("project", "BY PROJECT (cwd)", args.top),
                            ("day", "BY DAY", None),
                            ("day_x_side", "BY DAY x SIDECHAIN", None),
                            ("skill", "BY ATTRIBUTED SKILL", 12),
                            ("session", "TOP SESSIONS", args.top)):
        if dim == "day" or dim == "day_x_side":
            rows = dict(sorted(B[dim].items()))
            print(f"\n### {title}")
            print(f"{'key':<24} {'msgs':>7} {'in':>8} {'cacheW':>9} {'cacheR':>9} {'out':>8} {'USD':>9} {'%':>6}")
            print("-" * 86)
            for k, a in rows.items():
                print(f"{str(k)[:24]:<24} {a['msgs']:>7} {fmt_t(a['input']):>8} "
                      f"{fmt_t(a['cw5']+a['cw1h']):>9} {fmt_t(a['cr']):>9} {fmt_t(a['output']):>8} "
                      f"{a['usd']:>9.2f} {a['usd']/T*100:>5.1f}%")
        else:
            table(title, B[dim], T, lim)

    # session detail for the worst offenders
    print("\n### TOP SESSIONS - detail")
    sess = sorted(state["sessions"].items(), key=lambda kv: -kv[1].get("usd", 0))[:args.top]
    for sid, s in sess:
        mods = ",".join(f"{k.replace('claude-','')}:{v}" for k, v in
                        sorted(s.get("models", {}).items(), key=lambda kv: -kv[1]))
        print(f"  ${s['usd']:>8.2f}  {s['msgs']:>5} msgs ({s.get('sub',0)} sub)  "
              f"{s.get('project','?'):<22} {s.get('entrypoint','?'):<9} "
              f"{s.get('first','')[:16]} -> {s.get('last','')[11:16]}  [{mods}]  {sid[:8]}")

    # fixed per-session prompt overhead
    F = state["firsts"]
    if F:
        vals = sorted(v["total_input"] for v in F.values())
        n = len(vals)
        def pct(q): return vals[min(n - 1, int(q * n))]
        print(f"\n### PER-SESSION FIXED PROMPT OVERHEAD (first main-thread turn, total input tokens)")
        print(f"  sessions measured: {n}")
        print(f"  min={fmt_t(vals[0])}  p10={fmt_t(pct(.10))}  median={fmt_t(pct(.50))}  "
              f"p90={fmt_t(pct(.90))}  max={fmt_t(vals[-1])}")
        print(f"  sum of all first turns = {fmt_t(sum(vals))} tokens")

    if state["errors"]:
        print("\n### API-ERROR MESSAGES SEEN (main transcripts)")
        for k, v in state["errors"].most_common():
            print(f"  {k:<14} {v}")

    if args.json:
        out = dict(buckets={d: {k: dict(a) for k, a in m.items()} for d, m in B.items()},
                   sessions=dict(state["sessions"]), firsts=F,
                   errors=dict(state["errors"]), bytes=nbytes, files=nfiles,
                   days=args.days, prices=PRICES)
        json.dump(out, open(args.json, "w"))
        print(f"\n[json written: {args.json}]")

if __name__ == "__main__":
    main()
