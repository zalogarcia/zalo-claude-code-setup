#!/usr/bin/env python3
"""Tests for fable-verify.py, the weekly audit's verify-only pass.

Run:  python3 ~/.claude/scripts/fable-verify.test.py

No model is ever called: codex-run.sh and claude are fakes on disk that record
every call, and the wall state is a temp file. The real 2026-10-13 facets file
is only ever read, from a temp COPY, and its hash is checked before and after.

What this gates (2026-10-13 P1):
  - a Codex answer is written back atomically (temp file + rename) with
    verifier_family, verified_at, verify_only and the prior block
  - a failed engine leaves the file byte for byte unchanged and prints the
    schedule.mjs command for a rerun at the Fable reset
  - --engine auto picks Codex while Fable is walled and Fable when it is not,
    and falls through to Codex when the Fable call hits the wall
  - a legacy facets file (no verify_prompt) is rebuilt exactly as the workflow
    builds it: a node run of the workflow and this rebuild give the same prompt
  - --dry-run calls nothing and writes nothing
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import shlex
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "fable-verify.py")
WORKFLOW = os.path.join(os.path.dirname(HERE), "workflows", "fable-insights.js")
REAL_FACETS = os.path.expanduser("~/.claude/usage-data/fable-facets-weekly-2026-10-13.json")

_spec = importlib.util.spec_from_file_location("fable_verify", SCRIPT)
fv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fv)

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("  ok   %s" % name)
    else:
        failed += 1
        print("  FAIL %s%s" % (name, " :: %s" % str(detail)[:600] if detail else ""))


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


ANSWER = {
    "trustworthy": True,
    "saturated_fields": ["satisfaction"],
    "invented_slugs": [],
    "sampling_honest": True,
    "other_bucket_pct": 3.1,
    "verdict": "Satisfaction is saturated; everything else holds.",
}
OLD_BLOCK = {"pending": True, "unavailable": True, "error_class": "fable_limit",
             "fable_until": "2099-01-01T10:00:01.000Z", "next_step": "python3 ..."}
FAR_UNTIL = "2099-01-01T10:00:01.000Z"

FAKE_CODEX = r'''#!/usr/bin/env bash
echo "codex $*" >> "$FAKE_CALL_LOG"
OUT=""; PF=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --prompt-file) PF="$2"; shift 2 ;;
    *) shift ;;
  esac
done
mkdir -p "$OUT"
[ -n "$FAKE_SEEN_PROMPT" ] && cp "$PF" "$FAKE_SEEN_PROMPT"
if [ -n "$FAKE_CODEX_ANSWER_FILE" ]; then cp "$FAKE_CODEX_ANSWER_FILE" "$OUT/last.md"; fi
if [ "${FAKE_CODEX_EXIT:-0}" = "0" ]; then
  echo "CODEX ask ok in 1s · tokens not reported · model=default · $OUT"
else
  echo "CODEX ask FAILED (exit ${FAKE_CODEX_EXIT}) in 1s · tokens not reported · model=default · $OUT"
  echo "--- no answer written; stderr tail ---"
  echo "${FAKE_CODEX_STDERR:-error: stream disconnected}"
fi
exit "${FAKE_CODEX_EXIT:-0}"
'''

FAKE_CLAUDE = r'''#!/usr/bin/env bash
echo "claude $* CLAUDECODE=${CLAUDECODE:-unset}" >> "$FAKE_CALL_LOG"
if [ -n "$FAKE_SEEN_PROMPT" ]; then cat > "$FAKE_SEEN_PROMPT"; else cat > /dev/null; fi
cat "$FAKE_CLAUDE_STDOUT_FILE"
exit "${FAKE_CLAUDE_EXIT:-0}"
'''

WORK = tempfile.mkdtemp(prefix="fable-verify-test-")
BIN = os.path.join(WORK, "bin")  # fakes live apart from the data they read
os.makedirs(BIN)
for name, body in (("codex-run.sh", FAKE_CODEX), ("claude", FAKE_CLAUDE)):
    p = os.path.join(BIN, name)
    with open(p, "w") as fh:
        fh.write(body)
    os.chmod(p, 0o755)


def state_file(d, blocked, until):
    p = os.path.join(d, "model-limits.json")
    with open(p, "w") as fh:
        json.dump({"updatedAt": "x", "models": {"fable": {"blocked": blocked, "until": until, "percent": 100}}}, fh)
    return p


def facets_fixture(d, legacy=False, sampling_ok=True, name="fable-facets-weekly-2026-10-13.json"):
    data = {
        "facets": [
            {"goal": "g", "outcome": "fully_achieved", "primary_repo": "delta-agents", "friction": [],
             "verification_quality": "ground_truth",
             "verification_quality_derived_from": {"done_claims": 1, "evidenced": 1, "overclaim_frictions": 0}},
            {"session_id": "x", "failed": True},
        ],
        "stubs": [{"session_id": "s1", "gist": "g", "category": "quick_task"}],
        "failed": ["x"],
        "coverage": {"facet_coverage_pct": 50, "complete": False},
        "partial_run": True,
        "sampling": {"method": "census", "population": 2, "selected": 2, "bias_statement": "Census."},
        "taxonomy_version": 2,
        "manifest_counts": {"generated_on": "2026-10-13", "window_start": "2026-10-06", "window_end": "2026-10-13"},
        "manifest_path": "/tmp/manifest.json",
        "verification": OLD_BLOCK,
        "sampling_check": {"ok": True, "errors": []} if sampling_ok else
        {"ok": False, "errors": ["the deep stratum is labelled 'census' but drew 40 of 99"]},
        "field_check": [],
        "synthesis_protocol": "~/.claude/workflows/fable-insights-synthesis.md",
    }
    if not legacy:
        data["verify_prompt"] = "SAVED VERIFY PROMPT: judge the week. ## The data {\"facet_count\":1}"
        data["verify_schema"] = fv.VERIFY_SCHEMA
    path = os.path.join(d, name)
    with open(path, "w") as fh:
        fh.write(json.dumps(data, indent=1))
    return path, data


def run(args, d, blocked=True, until=FAR_UNTIL, codex_answer=ANSWER, codex_exit=0,
        claude_stdout=None, claude_exit=0, extra_env=None):
    """Run the script with fakes; return (code, stdout, calls, seen_prompt)."""
    log = os.path.join(d, "calls.log")
    seen = os.path.join(d, "seen-prompt.md")
    for p in (log, seen):
        if os.path.exists(p):
            os.unlink(p)
    env = dict(os.environ)
    env.update({
        "FABLE_VERIFY_STATE_FILE": state_file(d, blocked, until),
        "FABLE_VERIFY_CODEX_RUN": os.path.join(BIN, "codex-run.sh"),
        "FABLE_VERIFY_CLAUDE": os.path.join(BIN, "claude"),
        "FAKE_CALL_LOG": log,
        "FAKE_SEEN_PROMPT": seen,
        "FAKE_CODEX_EXIT": str(codex_exit),
        "CLAUDECODE": "1",
    })
    env.pop("FABLE_VERIFY_STATUS_DIR", None)
    if codex_answer is not None:
        af = os.path.join(d, "codex-answer.md")
        with open(af, "w") as fh:
            fh.write(codex_answer if isinstance(codex_answer, str) else json.dumps(codex_answer))
        env["FAKE_CODEX_ANSWER_FILE"] = af
    else:
        env.pop("FAKE_CODEX_ANSWER_FILE", None)
    if claude_stdout is not None:
        cf = os.path.join(d, "claude-stdout.json")
        with open(cf, "w") as fh:
            fh.write(claude_stdout)
        env["FAKE_CLAUDE_STDOUT_FILE"] = cf
        env["FAKE_CLAUDE_EXIT"] = str(claude_exit)
    env.update(extra_env or {})
    r = subprocess.run([sys.executable, SCRIPT] + args, capture_output=True, text=True, env=env, timeout=60)
    calls = open(log).read().splitlines() if os.path.exists(log) else []
    seen_text = open(seen).read() if os.path.exists(seen) else ""
    return r.returncode, r.stdout + r.stderr, calls, seen_text


def status_lines(d, day="2026-10-13"):
    p = os.path.join(d, "run-status-%s.jsonl" % day)
    if not os.path.exists(p):
        return []
    with open(p) as fh:
        return [json.loads(x) for x in fh if x.strip()]


def claude_result(text, is_error=False):
    return json.dumps({"type": "result", "subtype": "success", "is_error": is_error, "result": text})


print("fable-verify.py")

# ---- 1. codex success: the block is written back atomically ---------------------
with tempfile.TemporaryDirectory() as d:
    path, before = facets_fixture(d)
    os.chmod(path, 0o640)
    ino = os.stat(path).st_ino
    code, out, calls, seen = run(["--facets", path, "--engine", "codex"], d)
    after = json.load(open(path))
    ver = after.get("verification", {})
    check("codex success exits 0", code == 0, out)
    check("the verification block carries Codex's answer",
          all(ver.get(k) == v for k, v in ANSWER.items()), json.dumps(ver))
    check("the block names verifier_family codex", ver.get("verifier_family") == "codex")
    check("verified_at is a UTC ISO stamp",
          bool(re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", str(ver.get("verified_at")))),
          ver.get("verified_at"))
    check("verify_only is true", ver.get("verify_only") is True)
    check("the old block is kept as prior_verification", ver.get("prior_verification") == OLD_BLOCK)
    check("every other key of the facets file is unchanged",
          {k: v for k, v in after.items() if k != "verification"}
          == {k: v for k, v in before.items() if k != "verification"})
    check("the write is a rename (new inode), not an in-place rewrite", os.stat(path).st_ino != ino)
    check("no temp file is left behind", not [n for n in os.listdir(d) if n.startswith(".fable-verify-")],
          os.listdir(d))
    check("the file mode survives the rename", stat.S_IMODE(os.stat(path).st_mode) == 0o640,
          oct(stat.S_IMODE(os.stat(path).st_mode)))
    check("the indent of the saved file is kept", open(path).read().startswith('{\n "facets"'))
    check("codex runs read-only and ephemeral within the total timeout budget",
          len(calls) == 1 and "--mode ask" in calls[0] and "--ephemeral" in calls[0]
          and 0 < int(re.search(r"--timeout (\d+)", calls[0]).group(1)) <= 525
          and ("--cwd %s" % os.path.expanduser("~/.claude/usage-data")) in calls[0], calls)
    check("codex gets the saved prompt plus the one-JSON-object instruction and the schema",
          "SAVED VERIFY PROMPT" in seen and "Answer with ONE JSON object" in seen
          and '"required": ["trustworthy"' in seen, seen[-400:])
    lines = status_lines(d)
    check("one ok status line is appended",
          len(lines) == 1 and lines[0]["phase"] == "verify" and lines[0]["ok"] is True
          and lines[0]["verifier_family"] == "codex" and lines[0]["error_class"] is None
          and lines[0]["at"].endswith("Z"), json.dumps(lines))

# ---- 2. codex failure: the file is untouched and a schedule command is printed ---
with tempfile.TemporaryDirectory() as d:
    path, _ = facets_fixture(d)
    h, ino = sha(path), os.stat(path).st_ino
    code, out, calls, _ = run(["--facets", path, "--engine", "codex"], d, codex_answer=None, codex_exit=2)
    check("codex failure exits non-zero", code == 2, out)
    check("codex failure leaves the file byte-identical", sha(path) == h and os.stat(path).st_ino == ino)
    until = datetime(2099, 1, 1, 10, 0, 1, tzinfo=timezone.utc)
    when = (until + timedelta(minutes=5)).replace(second=0) + timedelta(minutes=1)
    local = when.astimezone()
    task = ('Run python3 ~/.claude/scripts/fable-verify.py --facets %s --engine auto '
            'and re-render the report banner from the saved verification' % shlex.quote(os.path.abspath(path)))
    want = ('node ~/dev/claude-telegram-bridge/schedule.mjs add once %s %s %s --run'
            % (local.strftime("%Y-%m-%d"), local.strftime("%H:%M"), shlex.quote(task)))
    check("the exact schedule command for the Fable reset is printed", want in out, out)
    check("the schedule command is printed, never run", not any("schedule.mjs" in c for c in calls), calls)
    lines = status_lines(d)
    check("a failed status line names the engine and the class",
          len(lines) == 1 and lines[0]["ok"] is False and lines[0]["verifier_family"] == "codex"
          and lines[0]["error_class"] == "codex_exit_2", json.dumps(lines))

with tempfile.TemporaryDirectory() as d:
    path, _ = facets_fixture(d)
    h = sha(path)
    bad = dict(ANSWER)
    del bad["verdict"]
    code, out, _, _ = run(["--facets", path, "--engine", "codex"], d, codex_answer=bad)
    check("an answer missing a required key is refused and the file is unchanged",
          code == 2 and sha(path) == h and "invalid_answer" in out, out)
    code, out, _, _ = run(["--facets", path, "--engine", "codex"], d,
                          codex_answer=dict(ANSWER, trustworthy="yes"))
    check("an answer with a wrong type is refused", code == 2 and sha(path) == h, out)
    code, out, _, _ = run(["--facets", path, "--engine", "codex"], d, codex_answer="I could not decide.")
    check("an answer with no JSON object is refused", code == 2 and sha(path) == h and "codex_no_json" in out, out)
    code, out, _, _ = run(["--facets", path, "--engine", "codex"], d, blocked=False, codex_answer=None,
                          codex_exit=2)
    check("with no Fable wall the rerun is scheduled in one hour", "in one hour" in out and "schedule.mjs add once" in out, out)

# ---- 3. auto picks codex when walled, fable when not ---------------------------
with tempfile.TemporaryDirectory() as d:
    path, _ = facets_fixture(d)
    code, out, calls, _ = run(["--facets", path], d, blocked=True,
                              claude_stdout=claude_result(json.dumps(ANSWER)))
    check("auto with Fable walled calls codex and not claude",
          code == 0 and len(calls) == 1 and calls[0].startswith("codex "), calls)
    check("auto with Fable walled writes a codex verdict",
          json.load(open(path))["verification"]["verifier_family"] == "codex")

with tempfile.TemporaryDirectory() as d:
    path, _ = facets_fixture(d)
    fenced = "```json\n%s\n```" % json.dumps(ANSWER)
    code, out, calls, seen = run(["--facets", path], d, blocked=False, claude_stdout=claude_result(fenced))
    ver = json.load(open(path))["verification"]
    check("auto with Fable open calls claude on fable and not codex",
          code == 0 and len(calls) == 1 and calls[0].startswith("claude -p --model fable --output-format json"),
          calls)
    check("a fable answer (code fence stripped) is written with verifier_family fable",
          ver.get("verifier_family") == "fable" and ver.get("verdict") == ANSWER["verdict"], json.dumps(ver))
    check("the prompt reaches claude on stdin with the JSON instruction",
          "SAVED VERIFY PROMPT" in seen and "Answer with ONE JSON object" in seen)
    check("the nested claude runs without CLAUDECODE", "CLAUDECODE=unset" in calls[0], calls)

with tempfile.TemporaryDirectory() as d:
    path, _ = facets_fixture(d)
    code, out, calls, _ = run(
        ["--facets", path], d, blocked=False, claude_exit=1,
        claude_stdout=claude_result("You've reached your Fable limit. Switch to another model.", is_error=True))
    ver = json.load(open(path))["verification"]
    lines = status_lines(d)
    check("auto falls through to codex when the Fable call hits the wall",
          code == 0 and [c.split()[0] for c in calls] == ["claude", "codex"]
          and ver.get("verifier_family") == "codex", (calls, out))
    check("the status line records the Fable wall it fell through",
          lines and lines[-1]["ok"] is True
          and lines[-1]["attempts"][0]["error_class"] == "fable_limit", json.dumps(lines))

with tempfile.TemporaryDirectory() as d:
    path, _ = facets_fixture(d)
    h = sha(path)
    code, out, calls, _ = run(
        ["--facets", path, "--engine", "fable"], d, blocked=False, claude_exit=1,
        claude_stdout=claude_result("You've hit your session limit · resets 2pm", is_error=True))
    check("--engine fable does not fall back, names usage_limit and leaves the file",
          code == 2 and sha(path) == h and len(calls) == 1 and "usage_limit" in out, (calls, out))

# ---- 4. the deterministic sampling check still outranks the verifier ----------
with tempfile.TemporaryDirectory() as d:
    path, _ = facets_fixture(d, sampling_ok=False)
    code, out, _, _ = run(["--facets", path, "--engine", "codex"], d)
    ver = json.load(open(path))["verification"]
    check("a failed sampling_check overrides a trusting verify-only answer",
          code == 0 and ver["trustworthy"] is False and ver["sampling_honest"] is False
          and ver["verdict"].startswith("SAMPLING CONTRADICTS MANIFEST")
          and ANSWER["verdict"] in ver["verdict"], json.dumps(ver))

# ---- 5. --dry-run calls nothing and writes nothing -----------------------------
with tempfile.TemporaryDirectory() as d:
    path, _ = facets_fixture(d)
    h = sha(path)
    listing = sorted(os.listdir(d))
    code, out, calls, _ = run(["--facets", path, "--dry-run"], d, blocked=True)
    check("--dry-run exits 0", code == 0, out)
    check("--dry-run calls no engine", calls == [], calls)
    check("--dry-run leaves the facets file and writes no status line",
          sha(path) == h and not status_lines(d)
          and [n for n in sorted(os.listdir(d)) if n not in ("model-limits.json", "codex-answer.md")] == listing,
          os.listdir(d))
    check("--dry-run prints the engine choice, the prompt size and the command",
          "engine: codex (auto: Fable walled until %s)" % FAR_UNTIL in out
          and re.search(r"prompt: saved in the facets file, \d+ chars", out)
          and "command (codex):" in out and "--mode ask" in out, out)

# ---- 6. --wall-state reads the wall the way the workflow probe does ------------
with tempfile.TemporaryDirectory() as d:
    for blocked, until, want in ((True, FAR_UNTIL, True), (True, "2001-01-01T00:00:00Z", False),
                                 (False, FAR_UNTIL, False), (True, "", False)):
        code, out, calls, _ = run(["--wall-state"], d, blocked=blocked, until=until)
        w = json.loads(out.strip().splitlines()[-1])
        check("--wall-state blocked=%s until=%r is walled=%s" % (blocked, until, want),
              code == 0 and w["fable_walled"] is want and w["read_ok"] is True and calls == [], out)
    bad = os.path.join(d, "broken.json")
    with open(bad, "w") as fh:
        fh.write("{not json")
    code, out, _, _ = run(["--wall-state"], d, extra_env={"FABLE_VERIFY_STATE_FILE": bad})
    w = json.loads(out.strip().splitlines()[-1])
    check("an unreadable state file is not a wall", w["fable_walled"] is False and w["read_ok"] is False, out)
    code, out, _, _ = run(["--wall-state"], d, extra_env={"FABLE_VERIFY_STATE_FILE": os.path.join(d, "nope.json")})
    w = json.loads(out.strip().splitlines()[-1])
    check("a missing state file is not a wall", w["fable_walled"] is False and w.get("read_error") == "missing", out)

with tempfile.TemporaryDirectory() as d:
    code, out, _, _ = run(["--facets", os.path.join(d, "missing.json")], d)
    check("a missing facets file is a usage error (exit 1), not a verify failure", code == 1, out)
    code, out, _, _ = run([], d)
    check("no --facets and no --wall-state is a usage error (exit 1)", code == 1, out)

# ---- 7. the legacy rebuild, on a temp COPY of the real 2026-10-13 file ---------
if os.path.exists(REAL_FACETS):
    real_hash = sha(REAL_FACETS)
    with tempfile.TemporaryDirectory() as d:
        copy = os.path.join(d, os.path.basename(REAL_FACETS))
        shutil.copyfile(REAL_FACETS, copy)
        data = json.load(open(copy))
        payload = fv.build_verify_payload(data)
        prompt, schema, source = fv.prompt_and_schema(data)
        check("the real 10-13 file is legacy (no saved prompt)", "verify_prompt" not in data)
        check("the legacy rebuild of the real 10-13 file has facet_count 80",
              payload["facet_count"] == 80, payload["facet_count"])
        check("the rebuilt prompt carries the payload and the pinned schema",
              source.startswith("rebuilt") and '"facet_count":80' in prompt
              and "## The data" in prompt and schema == fv.VERIFY_SCHEMA)
        code, out, calls, _ = run(["--facets", copy, "--dry-run"], d, blocked=True)
        check("a dry run on the copy reports the rebuild and facet_count 80",
              code == 0 and "rebuilt from a legacy facets file" in out and "facet_count 80" in out
              and calls == [], out)
        check("the copy is unchanged", sha(copy) == real_hash)
    check("the real 10-13 facets file is unchanged", sha(REAL_FACETS) == real_hash)
else:
    check("the real 2026-10-13 facets file exists for the legacy test", False, REAL_FACETS)

# ---- 8. drift: the Python copy of the workflow's verify prompt ------------------
src = open(WORKFLOW).read()
for sentence in (
    "You are the LAST stage of a weekly self-audit. Every analysis above was produced by opus agents.",
    'verification_quality answered "ground_truth" on 79 of 80 sessions',
    "sampling_check is DETERMINISTIC: it compares every stratum's label and weight with what was drawn",
    "field_check lists facets with a required key ABSENT or a required analyst field empty",
    "Lead your verdict with whatever is WRONG.",
    "A verdict that flatters the input is worse than no verdict",
):
    check("the JS template and the Python copy both say: %s" % sentence[:50],
          sentence in src and sentence in fv.VERIFY_TEMPLATE)
m = re.search(r"const FRICTION_TYPES = \[(.*?)\];", src, re.S)
check("the Python FRICTION_TYPES equals the workflow's",
      m and re.findall(r'"([a-z_]+)"', m.group(1)) == fv.FRICTION_TYPES)

# Exact parity: run the workflow in node with stubbed agents, drop the saved
# prompt from its return, and rebuild it here. Any drift in the template, the
# payload fields, their order or the JSON form fails this.
HARNESS = r'''
import fs from "node:fs";
const SRC = fs.readFileSync(process.argv[2], "utf8").replace(/^export const/m, "const");
const session = (id, over = {}) => ({ id, path: `/tmp/${id}.jsonl`, transcript_dir: "dev", start: "2026-10-01",
  last_activity: "2026-10-12", lines: 500, bytes: 900000, band: "all", weight: 1, user_msgs: 10, typed_msgs: 10,
  repos_touched: ["delta-agents"], primary_repo: "delta-agents", in_progress: false, carried_over: false, ...over });
const facet = (over) => ({ goal: "café naïve ü goal", outcome: "fully_achieved", outcome_evidence: "e",
  satisfaction: "satisfied", session_type: "bug_fix", friction: [], done_claims: 2,
  done_claims_with_fresh_evidence: 2, verification_evidence: "v", brief_summary: "b", validates_prior_work: "",
  deferred_verification: false, ...over });
const manifest = {
  generated_on: "2026-10-13", window_start: "2026-10-06", window_end: "2026-10-13",
  manifest_path: "/tmp/manifest-7d-2026-10-13.json", candidate_total: 6, accounted_total: 6,
  substantive_count: 4, trivial_count: 2, not_selected_ids: [], stub_target_count: 2, trivial_clusters: [],
  excluded: [], script_error: "",
  selected: [session("aaaaaaaa-1"), session("bbbbbbbb-2", { primary_repo: "" }), session("cccccccc-3", { primary_repo: "café-repo" }), session("dddddddd-4")],
  sampling: { method: "census", population: 4, selected: 4, coverage_pct: 100, seed: "2026-10-13",
    strata: [{ name: "all", population: 4, drawn: 4, weight: 1, draw: "census" }],
    bias_statement: "Census: every substantive session in the window was analysed. No sampling bias (naïve ü)." },
  previous_runs: [{ date: "2026-10-04", manifest: true, facets: false, report: false }],
  missing_runs: ["2026-10-04"], gap_days: 2, previous_window_end: "2026-10-04",
};
const agentFn = async (prompt, opts) => {
  if (opts.label.startsWith("manifest")) return manifest;
  if (opts.label.startsWith("stubs:")) return { sessions: [
    { session_id: "t1", gist: "g", category: "quick_task" }, { session_id: "t2", gist: "g", category: "aborted" }] };
  if (opts.label.includes("aaaaaaaa")) return facet({ friction: [
    { type: "schema_guess", detail: "d", root_cause: "r", avoidable: true }, null, { detail: "no type" }] });
  if (opts.label.includes("bbbbbbbb")) return facet({ outcome: "", done_claims: 3, done_claims_with_fresh_evidence: 3,
    friction: [{ type: "overclaimed_verification", detail: "d", root_cause: "r", avoidable: true }] });
  if (opts.label.includes("cccccccc")) return facet({ goal: "", done_claims: 0, done_claims_with_fresh_evidence: 0 });
  if (opts.label.includes("dddddddd")) return null;
  return null;
};
const parallel = async (thunks) => Promise.all(thunks.map((t) => Promise.resolve().then(() => t()).catch(() => null)));
const pipeline = async (items, ...stages) => Promise.all(items.map(async (item, i) => {
  let acc = item;
  for (const s of stages) { try { acc = await s(acc, item, i); } catch { return null; } }
  return acc;
}));
const fn = new Function("agent", "parallel", "pipeline", "log", "phase", "args", `return (async () => {\n${SRC}\n})();`);
const out = await fn(agentFn, parallel, pipeline, () => {}, () => {}, { days: 7 });
process.stdout.write(JSON.stringify(out));
'''
node = shutil.which("node")
if node:
    hdir = tempfile.mkdtemp(prefix="fable-verify-harness-")
    hp = os.path.join(hdir, "harness.mjs")
    with open(hp, "w") as fh:
        fh.write(HARNESS)
    r = subprocess.run([node, hp, WORKFLOW], capture_output=True, text=True, timeout=60)
    shutil.rmtree(hdir, ignore_errors=True)
    try:
        ret = json.loads(r.stdout)
    except ValueError:
        ret = {}
    check("the node harness ran the workflow", isinstance(ret.get("verify_prompt"), str), r.stderr[-400:])
    if isinstance(ret.get("verify_prompt"), str):
        check("the harness week has a failed facet, a null friction and non-ASCII text",
              len(ret["failed"]) == 1 and "café" in ret["verify_prompt"])
        legacy = {k: v for k, v in ret.items() if k not in ("verify_prompt", "verify_schema")}
        rebuilt, schema, source = fv.prompt_and_schema(legacy)
        check("the Python rebuild of a legacy file equals the workflow's prompt exactly",
              source.startswith("rebuilt") and rebuilt == ret["verify_prompt"],
              next((("at %d: js %r py %r" % (i, ret["verify_prompt"][i:i + 60], rebuilt[i:i + 60]))
                    for i in range(min(len(rebuilt), len(ret["verify_prompt"])))
                    if rebuilt[i] != ret["verify_prompt"][i]), "lengths %d vs %d" % (
                        len(rebuilt), len(ret["verify_prompt"]))))
        check("the Python VERIFY_SCHEMA equals the workflow's", ret["verify_schema"] == fv.VERIFY_SCHEMA,
              json.dumps(ret["verify_schema"])[:300])
        saved, _, source2 = fv.prompt_and_schema(ret)
        check("a new-style file's saved prompt is used verbatim",
              saved == ret["verify_prompt"] and source2.startswith("saved"))
        check("the workflow return carries the run history",
              ret.get("run_history", {}).get("missing_runs") == ["2026-10-04"])
else:
    check("node is on PATH for the exact-parity drift test", False)

# ---- 9. small units --------------------------------------------------------------
check("a fenced JSON answer is extracted",
      fv.extract_json_object("```json\n{\"a\": 1}\n```") == {"a": 1})
check("JSON after prose is extracted", fv.extract_json_object("Here it is: {\"a\": {\"b\": 2}} done") == {"a": {"b": 2}})
check("no JSON gives None", fv.extract_json_object("nothing here") is None)
check("the out dir is read from codex-run.sh's first line",
      fv.out_dir_from_summary("CODEX ask ok in 8s · 33,983 in / 202 out tokens · model=default · /tmp/codex-x")
      == "/tmp/codex-x")

check("array item types in verifier answer are checked",
      bool(fv.validate_answer(dict(ANSWER, invented_slugs=[42]), fv.VERIFY_SCHEMA)))
check("optional verifier fields are checked",
      bool(fv.validate_answer(dict(ANSWER, other_bucket_pct="invalid"), fv.VERIFY_SCHEMA)))
check("valid verifier answer remains accepted", not fv.validate_answer(ANSWER, fv.VERIFY_SCHEMA))
odd_path = os.path.join(WORK, "facets-$(touch nope)-`id`-'quote.json")
schedule, _ = fv.schedule_command(odd_path, {})
argv = shlex.split(schedule)
check("scheduled task is exactly one safely quoted shell argument",
      len(argv) == 8 and argv[-1] == "--run" and shlex.quote(odd_path) in argv[-2], argv)

shutil.rmtree(WORK, ignore_errors=True)
print("\n%d passed, %d failed" % (passed, failed))
sys.exit(0 if failed == 0 else 1)
