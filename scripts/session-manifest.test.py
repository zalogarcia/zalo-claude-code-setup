#!/usr/bin/env python3
"""Tests for session-manifest.py, the weekly audit's scan and sampling step.

Run:  python3 ~/.claude/scripts/session-manifest.test.py

What this gates (2026-09-19 defects):
  - nothing is dropped: substantive + trivial + excluded == candidates scanned
  - the returned counts are read back OFF THE FILE, so a short write shows up
  - a machine lane is clustered and COUNTED in full, never folded into one record
  - selection is stratified with published weights and a bias statement, and a
    census says so instead of pretending to be a sample
  - the same seed picks the same sessions (a weekly number you cannot reproduce
    is not a measurement)
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "session-manifest.py")

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("  ok   %s" % name)
    else:
        failed += 1
        print("  FAIL %s%s" % (name, " :: %s" % detail if detail else ""))


def write_session(root, group, sid, user_msgs, extra_lines=0, repo="delta-agents",
                  opening="do the thing"):
    d = os.path.join(root, group)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "%s.jsonl" % sid)
    rows = []
    rows.append(json.dumps({"type": "queue-operation", "timestamp": "2026-09-14T10:00:00.000Z"}))
    for i in range(user_msgs):
        rows.append(json.dumps({
            "type": "user", "timestamp": "2026-09-16T10:0%d:00.000Z" % (i % 10),
            "message": {"content": [{"type": "text", "text": "%s in /Users/zalo/dev/%s" % (opening, repo)}]},
        }))
    for i in range(extra_lines):
        rows.append(json.dumps({
            "type": "assistant", "timestamp": "2026-09-17T11:00:00.000Z",
            "message": {"content": [{"type": "text", "text": "x" * 20}]},
        }))
    with open(p, "w") as fh:
        fh.write("\n".join(rows) + "\n")
    return p


def run(root, out, **kw):
    cmd = [sys.executable, SCRIPT, "--projects", root, "--out", out, "--now", "2026-09-19"]
    for k, v in kw.items():
        cmd += ["--" + k.replace("_", "-"), str(v)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError("script exited %d: %s" % (r.returncode, r.stderr[-800:]))
    return json.loads(r.stdout.strip().splitlines()[-1])


print("session-manifest.py")

with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "projects")
    # 6 substantive conversations of increasing size
    for i in range(6):
        write_session(root, "-Users-zalo-dev", "1000000%d-0000-4000-8000-00000000000%d" % (i, i),
                      user_msgs=5, extra_lines=100 * (i + 1))
    # 25 identical machine-lane transcripts: the devi-watch shape
    for i in range(25):
        write_session(root, "-Users-zalo-dev-claude-telegram-bridge-devi-watch-scratch",
                      "2000%04d-0000-4000-8000-000000000000" % i, user_msgs=1)
    # 4 short human sessions in another lane: below the cluster threshold
    for i in range(4):
        write_session(root, "-Users-zalo-dev-second-brain",
                      "3000%04d-0000-4000-8000-000000000000" % i, user_msgs=1)
    out = os.path.join(tmp, "manifest.json")

    s = run(root, out, days=7, cap=80)
    full = json.load(open(out))

    check("every candidate is accounted for",
          s["accounted_total"] == s["candidate_total"] == 35,
          "%s vs %s" % (s["accounted_total"], s["candidate_total"]))
    check("substantive and trivial split on the documented rule",
          s["substantive_count"] == 6 and s["trivial_count"] == 29,
          "%s / %s" % (s["substantive_count"], s["trivial_count"]))
    check("the counts returned are read back off the file",
          len(full["substantive"]) == s["substantive_count"]
          and len(full["trivial"]) == s["trivial_count"])
    check("a machine lane is clustered, not expanded one agent per session",
          any(c["count"] == 25 for c in s["trivial_clusters"]),
          json.dumps(s["trivial_clusters"]))
    check("the clustered lane keeps its true count in the trivial total",
          s["trivial_count"] == 29)
    check("only representatives are queued for gisting",
          s["stub_target_count"] == 2 + 4,
          str(s["stub_target_count"]))
    check("every clustered member id is on disk, so the cluster is not a fold",
          sum(len(c["member_ids"]) for c in full["trivial_clusters"]) == 25)
    check("a below-threshold lane is not clustered",
          all("second-brain" not in c["group"] for c in s["trivial_clusters"]))
    check("a full-coverage run calls itself a census",
          s["sampling"]["method"] == "census" and s["sampling"]["coverage_pct"] == 100.0)
    check("a census says it has no sampling bias",
          "No sampling bias" in s["sampling"]["bias_statement"])
    check("repos are attributed from the transcript, not the directory slug",
          full["substantive"][0]["primary_repo"] == "delta-agents",
          full["substantive"][0]["primary_repo"])
    check("last_activity is separate from start",
          full["substantive"][0]["start"] == "2026-09-14"
          and full["substantive"][0]["last_activity"] == "2026-09-17")

    # --- sampling path -------------------------------------------------------
    s2 = run(root, out, days=7, cap=3)
    check("a capped run draws exactly the cap", len(s2["selected"]) == 3, str(len(s2["selected"])))
    check("a capped run calls itself stratified", s2["sampling"]["method"] == "stratified")
    check("the bias statement leads with the fact that it is not a census",
          s2["sampling"]["bias_statement"].startswith("STRATIFIED SAMPLE, NOT A CENSUS"),
          s2["sampling"]["bias_statement"][:80])
    check("every stratum publishes a population, a draw and a weight",
          all(st["population"] and st["drawn"] is not None and "draw" in st
              for st in s2["sampling"]["strata"]),
          json.dumps(s2["sampling"]["strata"]))
    check("the sessions not analysed are named",
          len(s2["not_selected_ids"]) == 3, json.dumps(s2["not_selected_ids"]))
    check("selected plus not-selected equals the substantive population",
          len(s2["selected"]) + len(s2["not_selected_ids"]) == s2["substantive_count"])
    deep = s2["sampling"]["strata"][0]
    check("the deep band is a real census: drawn equals population, weight 1.0",
          deep["draw"] == "census" and deep["drawn"] == deep["population"]
          and deep["weight"] == 1.0, json.dumps(deep))

    s3 = run(root, out, days=7, cap=3)
    check("the same seed picks the same sessions",
          [x["id"] for x in s2["selected"]] == [x["id"] for x in s3["selected"]])
    s4 = run(root, out, days=7, cap=3, seed="other-seed")
    check("a different seed can pick differently in the random bands",
          [x["id"] for x in s4["selected"]] != [] )

    # --- exclusion -----------------------------------------------------------
    own = full["substantive"][0]["id"]
    s5 = run(root, out, days=7, cap=80, exclude=own)
    check("the audit's own session is excluded by id and recorded",
          any(e["id"] == own and e["reason"] == "own-session" for e in s5["excluded"]))
    check("an exclusion still reconciles against the candidate total",
          s5["accounted_total"] == s5["candidate_total"] == 35)
    check("the excluded session is not analysed",
          own not in [x["id"] for x in s5["selected"]])

# --- 2026-09-27 P1: the deep band was labelled census while taking the top 40 of 99 ---
def stratum_invariants(summary):
    """Every way a stratum record can contradict what was drawn."""
    errs = []
    sampling = summary["sampling"]
    for st in sampling["strata"]:
        if st["draw"] == "census" and not (st["drawn"] == st["population"] and st["weight"] == 1.0):
            errs.append("census label on %s but drawn %s of %s, weight %s"
                        % (st["name"], st["drawn"], st["population"], st["weight"]))
        if st["weight"] not in (None, 1.0) and st["draw"] != "seeded random":
            errs.append("weight %s on %s without a seeded draw" % (st["weight"], st["name"]))
        if st["draw"] == "seeded random" and not (0 < st["drawn"] < st["population"]):
            errs.append("seeded draw on %s with drawn %s of %s" % (st["name"], st["drawn"], st["population"]))
    stripped = sampling["bias_statement"].replace("NOT A CENSUS", "")
    census = [st["name"] for st in sampling["strata"] if st["draw"] == "census"]
    if re.search(r"\bis a census\b", stripped) and not census:
        errs.append("bias statement says census but no stratum is one")
    for st in sampling["strata"]:
        if st["draw"] != "census" and re.search(r"\b%s band\b[^.]*?\bis a census\b" % st["name"], stripped):
            errs.append("bias statement calls the %s band a census" % st["name"])
    return errs


with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "projects")
    # 30 substantive sessions, cap 6, census share 0.5: 3 deep slots against a
    # 10-session third, the exact shape of 2026-09-27 (40 slots, 99-session third).
    for i in range(30):
        write_session(root, "-Users-zalo-dev", "6000%04d-0000-4000-8000-000000000000" % i,
                      user_msgs=5, extra_lines=10 * (i + 1))
    out = os.path.join(tmp, "manifest.json")
    s8 = run(root, out, days=7, cap=6)
    full8 = json.load(open(out))
    errs = stratum_invariants(s8)
    check("no stratum label contradicts its draw (census means drawn == population)",
          not errs, "; ".join(errs))
    deep8 = s8["sampling"]["strata"][0]
    ranked = sorted(full8["substantive"], key=lambda x: (x["bytes"], x["typed_msgs"], x["lines"]),
                    reverse=True)
    top_ids = {x["id"] for x in ranked[:deep8["drawn"]]}
    deep_ids = {x["id"] for x in s8["selected"] if x.get("band") == "deep"}
    check("the deep band IS the top-k by the rank key, and all of it is analysed",
          deep8["population"] == deep8["drawn"] == 3 and deep_ids == top_ids,
          "%s / %s" % (json.dumps(deep8), sorted(deep_ids)))
    check("the other bands are seeded random draws with weight population/drawn",
          all(st["draw"] == "seeded random" and st["weight"] == round(st["population"] / st["drawn"], 3)
              for st in s8["sampling"]["strata"][1:] if st["drawn"]),
          json.dumps(s8["sampling"]["strata"]))
    check("strata partition the population exactly",
          sum(st["population"] for st in s8["sampling"]["strata"]) == 30
          and sum(st["drawn"] for st in s8["sampling"]["strata"]) == len(s8["selected"]) == 6)
    check("every selected record carries bytes, band and weight",
          all(isinstance(x.get("bytes"), int) and x.get("band") and isinstance(x.get("weight"), float)
              for x in s8["selected"]),
          json.dumps([{k: x.get(k) for k in ("id", "bytes", "band", "weight")} for x in s8["selected"]])[:400])
    check("each selected record's weight is its stratum's weight",
          all(x.get("weight") == {st["name"]: st["weight"] for st in s8["sampling"]["strata"]}.get(x.get("band"))
              for x in s8["selected"]))
    check("every substantive record in the file names its band",
          all(x.get("band") in ("deep", "mid", "light") for x in full8["substantive"]))
    check("the script publishes its own sampling self-check, and it passes",
          s8.get("sampling_check", {}).get("ok") is True, json.dumps(s8.get("sampling_check")))
    check("the bias statement does not call a sampled band a census",
          "deep band (the 3 largest" in s8["sampling"]["bias_statement"]
          and "mid and light bands are seeded random" in s8["sampling"]["bias_statement"],
          s8["sampling"]["bias_statement"])
    # the capped 6-session corpus from above also satisfies every invariant
    for cap in (2, 3, 4, 5):
        sx = run(root, out, days=7, cap=cap)
        e = stratum_invariants(sx)
        check("invariants hold at cap %d" % cap, not e and sx.get("sampling_check", {}).get("ok"), "; ".join(e))

# --- the self-check fails loudly on a contradiction ---------------------------
import importlib.util
_spec = importlib.util.spec_from_file_location("session_manifest", SCRIPT)
sm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sm)
bad = {
    "method": "stratified", "population": 298, "selected": 80,
    "strata": [
        {"name": "deep", "population": 99, "drawn": 40, "weight": 2.475, "draw": "census of the band"},
        {"name": "mid", "population": 99, "drawn": 20, "weight": 4.95, "draw": "seeded random"},
        {"name": "light", "population": 100, "drawn": 20, "weight": 5.0, "draw": "seeded random"},
    ],
    "bias_statement": "STRATIFIED SAMPLE, NOT A CENSUS: 80 of 298. The deep band (the 40 largest transcripts by bytes) is a census.",
}
bad_sel = ([{"id": "d%d" % i, "band": "deep", "weight": 2.475, "bytes": 1} for i in range(40)]
           + [{"id": "m%d" % i, "band": "mid", "weight": 4.95, "bytes": 1} for i in range(20)]
           + [{"id": "l%d" % i, "band": "light", "weight": 5.0, "bytes": 1} for i in range(20)])
check_sampling = getattr(sm, "check_sampling", lambda *a: ["check_sampling is missing"])
errs = check_sampling(bad, bad_sel)
check("the 2026-09-27 record (census label, 40 of 99) is caught by the self-check",
      any("deep" in e and "census" in e for e in errs), json.dumps(errs))
good = dict(bad, strata=[
    {"name": "deep", "population": 40, "drawn": 40, "weight": 1.0, "draw": "census"},
    {"name": "mid", "population": 129, "drawn": 20, "weight": 6.45, "draw": "seeded random"},
    {"name": "light", "population": 129, "drawn": 20, "weight": 6.45, "draw": "seeded random"},
], bias_statement="STRATIFIED SAMPLE, NOT A CENSUS: 80 of 298. The deep band (the 40 largest) is a census. "
   "The mid band is a seeded random draw of 20 of 129 at weight 6.45. "
   "The light band is a seeded random draw of 20 of 129 at weight 6.45.")
good_sel = ([{"id": "d%d" % i, "band": "deep", "weight": 1.0, "bytes": 1} for i in range(40)]
            + [{"id": "m%d" % i, "band": "mid", "weight": 6.45, "bytes": 1} for i in range(20)]
            + [{"id": "l%d" % i, "band": "light", "weight": 6.45, "bytes": 1} for i in range(20)])
check("an honest record passes the self-check", check_sampling(good, good_sel) == [],
      json.dumps(check_sampling(good, good_sel)))
check("a record whose weight disagrees with its stratum is caught",
      check_sampling(good, good_sel[:-1] + [dict(good_sel[-1], weight=5.0)]) != [])
check("a selected record with no band is caught",
      check_sampling(good, good_sel[:-1] + [{"id": "x", "bytes": 1}]) != [])
check("band counts that disagree with drawn are caught",
      check_sampling(good, good_sel[:-1]) != [])

# QA 2026-09-27 (round 1): 137/16 = 8.5625 rounds half-to-even to 8.562 in
# Python and half-up to 8.563 in JS; both checks must accept either, since the
# weight is the ratio to 3 places, and reject anything further off.
tie = dict(good, population=177, selected=56, strata=[
    {"name": "deep", "population": 40, "drawn": 40, "weight": 1.0, "draw": "census"},
    {"name": "light", "population": 137, "drawn": 16, "weight": round(137 / 16, 3), "draw": "seeded random"},
], bias_statement="STRATIFIED SAMPLE, NOT A CENSUS: 56 of 177. "
   "The light band is a seeded random draw of 16 of 137 at weight 8.562.")
tie_sel = ([{"id": "d%d" % i, "band": "deep", "weight": 1.0, "bytes": 1} for i in range(40)]
           + [{"id": "l%d" % i, "band": "light", "weight": tie["strata"][1]["weight"], "bytes": 1}
              for i in range(16)])
check("a half-even rounded weight (137/16 = 8.562) passes", check_sampling(tie, tie_sel) == [],
      json.dumps(check_sampling(tie, tie_sel)))
tie_up = dict(tie, strata=[tie["strata"][0], dict(tie["strata"][1], weight=8.563)],
              bias_statement=tie["bias_statement"].replace("8.562", "8.563"))
check("the half-up rounding of the same ratio (8.563) passes too",
      check_sampling(tie_up, tie_sel[:40] + [dict(r, weight=8.563) for r in tie_sel[40:]]) == [])
tie_off = dict(tie, strata=[tie["strata"][0], dict(tie["strata"][1], weight=8.564)])
check("a weight more than half a unit off the ratio (8.564) is caught",
      any("weight" in e for e in check_sampling(tie_off, tie_sel[:40] + [dict(r, weight=8.564) for r in tie_sel[40:]])))

# QA 2026-09-27 (round 2): the bias statement is checked clause by clause
# against the strata, not only for the words "is a census".
def _bias_mut(old, new):
    return check_sampling(dict(good, bias_statement=good["bias_statement"].replace(old, new)), good_sel)
check("a statement calling a sampled band 'analysed in full' is caught",
      any("mid band complete" in e for e in _bias_mut(
          "The mid band is a seeded random draw of 20 of 129 at weight 6.45.",
          "The mid band (129 sessions) was analysed in full, every one at weight 1.0.")))
check("a statement with the wrong weight for a band is caught",
      any("mid band drew 20 of 129 at weight 1.0" in e for e in _bias_mut("20 of 129 at weight 6.45. The light",
                                                                           "20 of 129 at weight 1.0. The light")))
check("a statement that drops a sampled band's clause is caught",
      any("light band's draw" in e for e in _bias_mut(
          " The light band is a seeded random draw of 20 of 129 at weight 6.45.", "")))

# QA 2026-09-27 (round 1): at population = cap + 1 the light band is drawn in
# full; the bias statement must not call it "the N largest" or say it is
# over-represented by design, which is true of the deep band only.
light_full = sm.bias_statement([
    {"name": "deep", "population": 40, "drawn": 40, "weight": 1.0, "draw": "census"},
    {"name": "mid", "population": 21, "drawn": 20, "weight": 1.05, "draw": "seeded random"},
    {"name": "light", "population": 20, "drawn": 20, "weight": 1.0, "draw": "census"},
], 80, 81, 98.8)
check("a non-deep band drawn in full is not called the largest or over-represented",
      "light band (the" not in light_full and "The light band" in light_full
      and light_full.count("over-represented") == 1, light_full)

# --- a lane holding two different jobs is not one cluster -------------------
with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "projects")
    for i in range(22):
        write_session(root, "-Users-zalo-dev", "4000%04d-0000-4000-8000-000000000000" % i,
                      user_msgs=1, opening="you triage inbound email for a solo business owner")
    for i in range(3):
        write_session(root, "-Users-zalo-dev", "5000%04d-0000-4000-8000-000000000000" % i,
                      user_msgs=1, opening="you are drafting a reply email on behalf of zalo")
    out = os.path.join(tmp, "manifest.json")
    s6 = run(root, out, days=7, cap=80)
    kinds = [c["kind"] for c in s6["trivial_clusters"]]
    check("the big repeated job is clustered",
          any(c["count"] == 22 for c in s6["trivial_clusters"]),
          json.dumps(s6["trivial_clusters"]))
    check("a different job in the same lane and size band is NOT swallowed by it",
          len(s6["trivial_clusters"]) == 1 and s6["stub_target_count"] == 2 + 3,
          "%d clusters, %d stub targets" % (len(s6["trivial_clusters"]), s6["stub_target_count"]))
    check("the cluster names the job kind its representatives stand for",
          kinds and "triage inbound email" in kinds[0], json.dumps(kinds))
    check("nothing is lost by clustering",
          s6["accounted_total"] == s6["candidate_total"] == 25)

# --- an empty scan is not a census -----------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "projects")
    os.makedirs(os.path.join(root, "-Users-zalo-dev"))
    out = os.path.join(tmp, "manifest.json")
    s7 = run(root, out, days=7, cap=80)
    check("an empty scan reports zero candidates", s7["candidate_total"] == 0)
    check("an empty scan does NOT call itself a census",
          s7["sampling"]["method"] == "empty", s7["sampling"]["method"])
    check("an empty scan says so where a human reads it",
          s7["sampling"]["bias_statement"].startswith("EMPTY SCAN"),
          s7["sampling"]["bias_statement"][:60])

# --- 2026-10-13 P1: a run that died leaves a manifest and nothing else -------
# The 10-04 run wrote manifest-7d-2026-10-04.json, no facets file and no report,
# and the 10-13 window started two days after it ended. Both must be reported.
def write_manifest(d, day, window_end=None, days=7):
    with open(os.path.join(d, "manifest-%dd-%s.json" % (days, day)), "w") as fh:
        json.dump({"generated_on": day, "window_start": "", "window_end": window_end or day}, fh)


def touch(d, name):
    with open(os.path.join(d, name), "w") as fh:
        fh.write("{}")


def status_lines(d, day="2026-09-19"):
    p = os.path.join(d, "run-status-%s.jsonl" % day)
    if not os.path.exists(p):
        return []
    with open(p) as fh:
        return [json.loads(x) for x in fh if x.strip()]


def snapshot(d):
    return sorted((n, os.path.getsize(os.path.join(d, n)), os.path.getmtime(os.path.join(d, n)))
                  for n in os.listdir(d))


with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "projects")
    write_session(root, "-Users-zalo-dev", "70000000-0000-4000-8000-000000000000",
                  user_msgs=5, extra_lines=100)
    usage = os.path.join(tmp, "usage")
    os.makedirs(usage)
    write_manifest(usage, "2026-09-05")
    touch(usage, "fable-facets-weekly-2026-09-05.json")
    touch(usage, "report-fable-weekly-2026-09-05.html")
    write_manifest(usage, "2026-09-10")  # this run died: no facets, no report
    write_manifest(usage, "2026-09-19")  # the same day as this run: not a previous run
    touch(usage, "fable-facets-weekly-2026-09-19.json")
    s9 = run(root, os.path.join(tmp, "m.json"), days=7, cap=80, usage_dir=usage)
    check("previous_runs lists every earlier manifest with its facets and report",
          s9.get("previous_runs") == [
              {"date": "2026-09-05", "manifest": True, "facets": True, "report": True},
              {"date": "2026-09-10", "manifest": True, "facets": False, "report": False}],
          json.dumps(s9.get("previous_runs")))
    check("a manifest with no facets file is a missing run",
          s9.get("missing_runs") == ["2026-09-10"], json.dumps(s9.get("missing_runs")))
    check("this run's own date is not a previous run",
          all(p["date"] != "2026-09-19" for p in s9.get("previous_runs", [])))
    check("gap_days counts the days between the previous window end and this start",
          s9.get("gap_days") == 2 and s9.get("previous_window_end") == "2026-09-10"
          and s9["window_start"] == "2026-09-12",
          "%s %s %s" % (s9.get("gap_days"), s9.get("previous_window_end"), s9["window_start"]))
    lines = status_lines(usage)
    check("the manifest phase appends one ok line to run-status-<date>.jsonl",
          len(lines) == 1 and lines[0]["phase"] == "manifest" and lines[0]["ok"] is True
          and lines[0]["missing_runs"] == ["2026-09-10"] and lines[0]["gap_days"] == 2
          and lines[0]["at"].endswith("Z"),
          json.dumps(lines))

    # --history-only reads the same history and writes nothing anywhere
    before = snapshot(usage)
    r = subprocess.run([sys.executable, SCRIPT, "--history-only", "--now", "2026-09-19",
                        "--days", "7", "--usage-dir", usage,
                        "--out", os.path.join(tmp, "never.json")],
                       capture_output=True, text=True)
    h = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else {}
    check("--history-only prints the history",
          h.get("missing_runs") == ["2026-09-10"] and h.get("gap_days") == 2
          and len(h.get("previous_runs", [])) == 2, r.stdout[-300:] + r.stderr[-300:])
    check("--history-only writes nothing: no manifest, no status line",
          snapshot(usage) == before and not os.path.exists(os.path.join(tmp, "never.json")))

with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "projects")
    write_session(root, "-Users-zalo-dev", "71000000-0000-4000-8000-000000000000",
                  user_msgs=5, extra_lines=100)
    # The window end is read from the manifest, not guessed from its file name.
    write_manifest(tmp, "2026-09-11", window_end="2026-09-12")
    touch(tmp, "fable-facets-14d-2026-09-11.json")
    s10 = run(root, os.path.join(tmp, "m.json"), days=7, cap=80)
    check("the usage dir defaults to the --out directory",
          len(s10.get("previous_runs", [])) == 1, json.dumps(s10.get("previous_runs")))
    check("the previous window end comes from the manifest file",
          s10.get("previous_window_end") == "2026-09-12" and s10.get("gap_days") == 0,
          "%s %s" % (s10.get("previous_window_end"), s10.get("gap_days")))
    check("any fable-facets-*<date>.json counts as the run's facets file",
          s10.get("missing_runs") == [], json.dumps(s10.get("missing_runs")))

with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "projects")
    write_session(root, "-Users-zalo-dev", "72000000-0000-4000-8000-000000000000",
                  user_msgs=5, extra_lines=100)
    write_manifest(tmp, "2026-09-15", window_end="2026-09-15")  # overlaps 09-12..09-19
    s11 = run(root, os.path.join(tmp, "m.json"), days=7, cap=80)
    check("an overlapping previous window is no gap", s11.get("gap_days") == 0, str(s11.get("gap_days")))

with tempfile.TemporaryDirectory() as tmp:
    root = os.path.join(tmp, "projects")
    write_session(root, "-Users-zalo-dev", "73000000-0000-4000-8000-000000000000",
                  user_msgs=5, extra_lines=100)
    s12 = run(root, os.path.join(tmp, "m.json"), days=7, cap=80)
    check("with no earlier manifest the history is empty, not missing",
          s12.get("previous_runs") == [] and s12.get("missing_runs") == []
          and s12.get("gap_days") == 0 and s12.get("previous_window_end") == "",
          json.dumps({k: s12.get(k) for k in ("previous_runs", "missing_runs", "gap_days")}))

    # A scan that dies still leaves a line saying so.
    saved_argv, saved_build = sys.argv, sm.build
    sys.argv = [SCRIPT, "--projects", root, "--out", os.path.join(tmp, "m2.json"), "--now", "2026-09-19"]

    def boom(*_a):
        raise RuntimeError("scan blew up")

    sm.build = boom
    raised = False
    try:
        sm.main()
    except RuntimeError:
        raised = True
    finally:
        sm.build, sys.argv = saved_build, saved_argv
    last = status_lines(tmp)[-1] if status_lines(tmp) else {}
    check("a manifest run that dies appends an ok:false line and still raises",
          raised and last.get("phase") == "manifest" and last.get("ok") is False
          and last.get("error_class") == "RuntimeError" and last.get("error_detail") == "scan blew up",
          json.dumps(last))

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(0 if failed == 0 else 1)
