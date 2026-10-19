#!/usr/bin/env python3
"""Run the fable-insights Verify stage alone, from a saved facets file.

Why this exists (self-audit 2026-10-13 P1): the weekly audit's Verify stage is
its one cross-model check, and it ran once, on Fable. With Fable walled it died
twice and the run record said "empty_return"; nothing finished the job later.
A workflow script cannot read files, and the verify payload is about 28 KB,
too big for a relay agent to retype faithfully, so the fallback is this script:
a NEW session runs it on the saved facets file, on Codex (a different model
family) while Fable is walled, or on Fable after the reset.

Usage:
  python3 fable-verify.py --facets ~/.claude/usage-data/fable-facets-weekly-YYYY-MM-DD.json \\
                          [--engine auto|codex|fable] [--dry-run] [--budget 570]
  python3 fable-verify.py --wall-state

--engine auto (the default): Codex while ~/.claude/state/model-limits.json says
Fable is walled; otherwise Fable, falling through to Codex when the Fable call
fails and time is left. The prompt and schema come from the file
(verify_prompt, verify_schema); a LEGACY file without them is rebuilt here
exactly as the workflow builds its verifyPayload.

On success the answer is written back into the facets file atomically (temp
file + rename) as verification = {...answer, verifier_family, verified_at,
verify_only: true, prior_verification}. On failure the file is left byte for
byte unchanged, the exit code is 2, and the exact schedule.mjs command for a
rerun at the Fable reset is PRINTED (never run). Every real run appends one line
to run-status-<date>.jsonl beside the facets file.

Exit codes: 0 verified and written (or a dry run / wall state printed),
1 usage or input error, 2 every engine failed (file unchanged).

Test overrides: FABLE_VERIFY_STATE_FILE (the wall state file),
FABLE_VERIFY_CODEX_RUN (a fake codex-run.sh), FABLE_VERIFY_CLAUDE (a fake
claude), FABLE_VERIFY_STATUS_DIR (where run-status lines go).
"""

import argparse
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

STATE_FILE = "~/.claude/state/model-limits.json"
CODEX_RUN = "~/.claude/skills/codex/codex-run.sh"
CODEX_CWD = "~/.claude/usage-data"
SCRIPT_TILDE = "~/.claude/scripts/fable-verify.py"
SCHEDULE_TILDE = "~/dev/claude-telegram-bridge/schedule.mjs"
CODEX_TIMEOUT = 540
# The whole run must finish inside the 600 s Bash ceiling of the session that
# runs it, so the engines share one budget.
DEFAULT_BUDGET = 570
# When Codex is the fallback after Fable, Fable gets at most this much so Codex
# still has room for a real answer.
FABLE_TIMEOUT_WITH_FALLBACK = 300
MIN_ENGINE_SECONDS = 60

# ---- Python copies of the workflow's constants, for LEGACY facets files ------
# A file written before 2026-10-13 carries no verify_prompt / verify_schema, so
# the prompt is rebuilt from these. fable-verify.test.py holds the drift tests:
# distinctive sentences of the JS template must appear here, and a node run of
# the workflow must produce exactly the prompt this file rebuilds.
FRICTION_TYPES = [
    "claude_bug",
    "overclaimed_verification",
    "tooling_breakage",
    "usage_limit",
    "wrong_approach",
    "environment",
    "user_change_of_mind",
    "hook_by_design",
    "post_delivery_defect",
    "schema_guess",
    "shell_or_edit_mechanics",
    "gate_or_test_defect",
    "stale_fact_inherited",
    "self_inflicted_regression",
    "harness_limitation",
    "concurrency_collision",
    "unverified_number",
    "owner_visible_side_effect",
    "preexisting_product_defect",
    "other",
]

VERIFY_SCHEMA = {
    "type": "object",
    "required": ["trustworthy", "saturated_fields", "invented_slugs", "sampling_honest", "verdict"],
    "properties": {
        "trustworthy": {
            "type": "boolean",
            "description": "false if this week's output cannot be relied on for decisions, whatever the reason",
        },
        "saturated_fields": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Enum fields where one value dominates so heavily the field carries no information this week",
        },
        "invented_slugs": {
            "type": "array",
            "items": {"type": "string"},
            "description": "friction types outside the pinned taxonomy",
        },
        "sampling_honest": {
            "type": "boolean",
            "description": "true only if the run states its own sampling bias and its counts reconcile",
        },
        "empty_facet_sessions": {"type": "array", "items": {"type": "string"}},
        "other_bucket_pct": {
            "type": "number",
            "description": "share of frictions that landed in 'other', as a percentage",
        },
        "verdict": {
            "type": "string",
            "description": "Two or three sentences a human reads first, leading with whatever is wrong",
        },
    },
}

VERIFY_TEMPLATE = """You are the LAST stage of a weekly self-audit. Every analysis above was produced by opus agents. You are fable, and you are here as a cross-model second opinion on their AGGREGATE output. You are not re-analysing sessions and you have no transcript access.

Judge whether this week's output is trustworthy enough to make decisions from.

## The specific failures you exist to catch
On 2026-09-19 a sweep measured this workflow's own judge as saturated: verification_quality answered "ground_truth" on 79 of 80 sessions while those same rows logged 17 overclaimed_verification frictions, 17 of 17 of them inside ground_truth rows. It also took the 80 LONGEST sessions of 297 and reported them as if they were the week.

Both have been changed: verification_quality is now DERIVED from two counts per facet and repaired when it contradicts the friction log, and selection is a stratified sample with a published bias statement. Your job is to check the new versions, not to assume they work.

## Check all of these
- Every enum field: does its distribution carry information, or has one value swallowed it? Say so bluntly. verification_quality is now derived, so saturation there means the COUNTS are saturated, which is a different and worse problem.
- verification_quality_repaired above zero means analysts are still returning self-contradicting rows. Say how many.
- Friction types outside the pinned taxonomy (version @@TAXONOMY_VERSION@@): @@FRICTION_TYPES@@. Anything else is an invented slug and it breaks week-over-week deltas.
- other_bucket_pct: what share of frictions landed in "other"? Above 10% means the taxonomy is still missing a category; name what the residue looks like if you can tell.
- sampling_honest: the run must state its own sampling bias (sampling.bias_statement) AND reconcile its counts (counts.reconciliation_ok true, counts.folded_exclusions empty). If a count does not add up or a record stands in for a group, say it in the first sentence.
- sampling_check is DETERMINISTIC: it compares every stratum's label and weight with what was drawn, and every selected record's band and weight with its stratum. If sampling_check.ok is false, sampling_honest is false and the run is not trustworthy; the workflow enforces that after you answer, so spend your verdict on what the contradiction means.
- field_check lists facets with a required key ABSENT or a required analyst field empty ("" or []), with the by-design empty keys (validates_prior_work, verification_quality_repaired, an empty friction list) already excluded. Each row there is a failed analysis that did not report itself as failed.

## The data
@@PAYLOAD@@

Lead your verdict with whatever is WRONG. If the week is clean, say so in one sentence and do not pad it. A verdict that flatters the input is worse than no verdict, because the whole point of this stage is that the previous stage cannot audit itself."""

CODEX_PREFACE = (
    "You run this Verify stage in place of fable, as OpenAI Codex: a model family "
    "different from the opus analysts. Where the text below says you are fable, read "
    "it as the cross-family verifier.\n\n"
)


class Parser(argparse.ArgumentParser):
    def error(self, message):  # exit 1, so 2 keeps meaning "every engine failed"
        self.print_usage(sys.stderr)
        sys.stderr.write("fable-verify.py: %s\n" % message)
        sys.exit(1)


def now_utc():
    return datetime.now(timezone.utc)


def iso_z(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


# ---- the Fable wall -------------------------------------------------------------
def read_wall(path=None):
    """The same reading as the workflow's probeFableWall: walled only when
    models.fable.blocked is true AND until parses AND it is in the future."""
    p = os.path.expanduser(path or os.environ.get("FABLE_VERIFY_STATE_FILE") or STATE_FILE)
    out = {"fable_walled": False, "until": "", "read_ok": True, "state_file": p}
    try:
        with open(p) as fh:
            data = json.load(fh)
        f = ((data.get("models") or {}).get("fable")) or {}
        until = str(f.get("until") or "")
        t = parse_iso(until) if until else None
        out["until"] = until
        out["fable_walled"] = bool(f.get("blocked")) and t is not None and t > now_utc()
    except FileNotFoundError:
        out.update(read_ok=False, read_error="missing")
    except Exception as e:  # noqa: BLE001 - an unreadable state is not a wall
        out.update(read_ok=False, read_error=type(e).__name__)
    return out


# ---- the prompt -------------------------------------------------------------------
def clean_facets(d):
    return [f for f in (d.get("facets") or []) if f and not f.get("failed")]


def _friction_type(x):
    # JS: x && x.type
    if isinstance(x, dict):
        return x.get("type")
    return x if not x else None


def build_verify_payload(d):
    """Exactly the workflow's verifyPayload, from the fields a facets file saves."""
    clean = clean_facets(d)
    vq_counts = {}
    vq_repaired = 0
    for f in clean:
        q = f.get("verification_quality") or "unset"
        vq_counts[q] = vq_counts.get(q, 0) + 1
        if f.get("verification_quality_repaired"):
            vq_repaired += 1
    totals = {"claims": 0, "evidenced": 0}
    for f in clean:
        dd = f.get("verification_quality_derived_from") or {}
        totals["claims"] += dd.get("done_claims") or 0
        totals["evidenced"] += dd.get("evidenced") or 0
    friction_types = []
    for f in clean:
        if isinstance(f.get("friction"), list):
            friction_types.extend(_friction_type(x) for x in f["friction"])
    return {
        "counts": d.get("manifest_counts"),
        "coverage": d.get("coverage"),
        "sampling": d.get("sampling"),
        "partial_run": d.get("partial_run"),
        "facet_count": len(clean),
        "stub_count": len(d.get("stubs") or []),
        "failed_count": len(d.get("failed") or []),
        "taxonomy_version": d.get("taxonomy_version"),
        "verification_quality": vq_counts,
        "verification_quality_repaired": vq_repaired,
        "done_claim_totals": totals,
        "outcomes": [f.get("outcome") or None for f in clean],
        "primary_repos": [f.get("primary_repo") or "" for f in clean],
        "friction_types": friction_types,
        "field_check": d.get("field_check"),
        "sampling_check": d.get("sampling_check"),
    }


def js_json(obj):
    """JSON.stringify's compact form."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def render_verify_prompt(payload, taxonomy_version):
    return (
        VERIFY_TEMPLATE.replace("@@TAXONOMY_VERSION@@", str(taxonomy_version))
        .replace("@@FRICTION_TYPES@@", ", ".join(FRICTION_TYPES))
        .replace("@@PAYLOAD@@", js_json(payload)[:60000])
    )


def prompt_and_schema(d):
    """(prompt, schema, source). The saved prompt wins; a legacy file is rebuilt."""
    if isinstance(d.get("verify_prompt"), str) and isinstance(d.get("verify_schema"), dict):
        return d["verify_prompt"], d["verify_schema"], "saved in the facets file"
    payload = build_verify_payload(d)
    tv = d.get("taxonomy_version") if d.get("taxonomy_version") is not None else 2
    return render_verify_prompt(payload, tv), VERIFY_SCHEMA, "rebuilt from a legacy facets file"


def json_instruction(schema):
    return (
        "\n\nAnswer with ONE JSON object and nothing else: no prose, no code fence. "
        "It must validate against this JSON Schema: " + json.dumps(schema)
    )


# ---- answers ----------------------------------------------------------------------
def extract_json_object(text):
    t = (text or "").strip()
    fence = re.match(r"^```[a-zA-Z]*\s*\n(.*?)\n?```\s*$", t, re.S)
    if fence:
        t = fence.group(1).strip()
    try:
        obj = json.loads(t)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        pass
    i = t.find("{")
    while i != -1:
        try:
            obj, _ = json.JSONDecoder().raw_decode(t[i:])
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
        i = t.find("{", i + 1)
    return None


_TYPES = {
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "object": lambda v: isinstance(v, dict),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
}


def validate_answer(ans, schema):
    if not isinstance(ans, dict):
        return ["the answer is not a JSON object"]
    problems = []
    props = schema.get("properties") or {}
    for k in schema.get("required") or []:
        if k not in ans:
            problems.append("missing required key %s" % k)
    for k in ans.keys() & props.keys():
        want = (props.get(k) or {}).get("type")
        if want in _TYPES and not _TYPES[want](ans[k]):
            problems.append("%s is not a %s" % (k, want))
        elif want == "array":
            item_type = (props[k].get("items") or {}).get("type")
            if item_type in _TYPES and any(not _TYPES[item_type](v) for v in ans[k]):
                problems.append("%s has invalid array items" % k)
    return problems


def classify_text(text, engine):
    m = (text or "").lower()
    if "fable limit" in m:
        return "fable_limit"
    if re.search(r"usage limit|rate.limit|session limit|out of usage|\b429\b|limit reached", m):
        return "codex_limit" if engine == "codex" else "usage_limit"
    return ""


# ---- engines ----------------------------------------------------------------------
def codex_command(runner, prompt_file, out_dir, timeout):
    return [
        runner, "--mode", "ask", "--cwd", os.path.expanduser(CODEX_CWD),
        "--prompt-file", prompt_file, "--out", out_dir,
        "--timeout", str(timeout), "--ephemeral",
    ]


def fable_command(claude):
    return [claude, "-p", "--model", "fable", "--output-format", "json"]


def codex_runner():
    return os.environ.get("FABLE_VERIFY_CODEX_RUN") or os.path.expanduser(CODEX_RUN)


def claude_bin():
    return os.environ.get("FABLE_VERIFY_CLAUDE") or shutil.which("claude") or "claude"


def out_dir_from_summary(line):
    """codex-run.sh's first line ends ' · <out dir>' (or 'out=<dir>')."""
    line = (line or "").strip()
    if "out=" in line:
        return line.split("out=", 1)[1].split()[0]
    if " · " in line:
        return line.rsplit(" · ", 1)[1].strip()
    return ""


def run_codex(prompt, schema, timeout):
    work = tempfile.mkdtemp(prefix="fable-verify-codex-")
    pf = os.path.join(work, "prompt.md")
    out = os.path.join(work, "out")
    with open(pf, "w") as fh:
        fh.write(CODEX_PREFACE + prompt + json_instruction(schema))
    cmd = codex_command(codex_runner(), pf, out, timeout)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 45)
    except subprocess.TimeoutExpired:
        return None, "codex_timeout", "no answer in %ds" % (timeout + 45), {}
    except OSError as e:
        return None, "codex_unavailable", str(e)[:80], {}
    first = (r.stdout.splitlines() or [""])[0]
    out_dir = out if os.path.exists(os.path.join(out, "last.md")) else out_dir_from_summary(first)
    extra = {"codex_out_dir": out_dir}
    if r.returncode != 0:
        blob = r.stdout + "\n" + r.stderr
        cls = classify_text(blob, "codex") or "codex_exit_%d" % r.returncode
        return None, cls, (first or r.stderr.strip())[:80], extra
    try:
        text = open(os.path.join(out_dir, "last.md")).read()
    except OSError:
        return None, "codex_no_answer", first[:80], extra
    ans = extract_json_object(text)
    if ans is None:
        return None, "codex_no_json", text.strip()[:80], extra
    return ans, "", "", extra


def run_fable(prompt, schema, timeout, cwd):
    # A nested `claude` refuses to start while CLAUDECODE is set by the parent.
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    try:
        r = subprocess.run(fable_command(claude_bin()), input=prompt + json_instruction(schema),
                           capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env)
    except subprocess.TimeoutExpired:
        return None, "fable_timeout", "no answer in %ds" % timeout, {}
    except OSError as e:
        return None, "fable_unavailable", str(e)[:80], {}
    obj = None
    for cand in [r.stdout.strip()] + r.stdout.strip().splitlines()[::-1]:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                break
            obj = None
        except ValueError:
            continue
    if obj is None:
        blob = r.stdout + "\n" + r.stderr
        cls = classify_text(blob, "fable") or "fable_exit_%d" % r.returncode
        return None, cls, (r.stdout.strip() or r.stderr.strip())[:80], {}
    text = str(obj.get("result") or "")
    if obj.get("is_error") or (obj.get("subtype") not in (None, "success")) or r.returncode != 0:
        return None, classify_text(text, "fable") or "fable_error", text[:80], {}
    ans = obj.get("structured_output") if isinstance(obj.get("structured_output"), dict) else extract_json_object(text)
    if ans is None:
        return None, "fable_no_json", text.strip()[:80], {}
    return ans, "", "", {}


# ---- writing ----------------------------------------------------------------------
def apply_sampling_override(ver, sampling_check):
    """The workflow's rule: the deterministic check outranks the verifier."""
    if not isinstance(sampling_check, dict) or sampling_check.get("ok") is not False:
        return ver
    errs = sampling_check.get("errors") or []
    lead = ("SAMPLING CONTRADICTS MANIFEST (deterministic check, overrides the verifier): %s."
            % "; ".join(str(e) for e in errs))
    out = dict(ver)
    out["trustworthy"] = False
    out["sampling_honest"] = False
    out["verdict"] = ("%s %s" % (lead, ver.get("verdict") or "")).strip()
    return out


def detect_indent(raw):
    if raw.startswith("{\n"):
        second = raw.split("\n", 2)[1]
        n = len(second) - len(second.lstrip(" "))
        return n or None
    return None


def write_back(path, raw, data, verification):
    """Temp file in the same directory, then rename: a reader sees the old file
    or the new one, never half of one."""
    data = dict(data)
    data["verification"] = verification
    text = json.dumps(data, indent=detect_indent(raw))
    if raw.endswith("\n"):
        text += "\n"
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".fable-verify-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, stat.S_IMODE(os.stat(path).st_mode))
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def run_date(path, d):
    m = re.search(r"(\d{4}-\d{2}-\d{2})\.json$", os.path.basename(path))
    if m:
        return m.group(1)
    gen = ((d or {}).get("manifest_counts") or {}).get("generated_on")
    return gen or now_utc().strftime("%Y-%m-%d")


def status_path(facets_path, d, status_dir=None):
    sd = status_dir or os.environ.get("FABLE_VERIFY_STATUS_DIR") or os.path.dirname(os.path.abspath(facets_path))
    return os.path.join(sd, "run-status-%s.jsonl" % run_date(facets_path, d))


def append_status(path, rec):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as fh:
            fh.write(json.dumps(rec) + "\n")
    except OSError as e:
        sys.stderr.write("fable-verify.py: could not append the run status to %s: %s\n" % (path, e))


def schedule_command(facets_path, wall, now=None):
    """The command that reruns this at the Fable reset. Printed, never run."""
    now = now or now_utc()
    until = parse_iso(wall.get("until")) if wall.get("fable_walled") else None
    if until and until > now:
        when = until + timedelta(minutes=5)
        basis = "5 minutes after the Fable reset at %s" % iso_z(until)
    else:
        when = now + timedelta(hours=1)
        basis = "in one hour (no Fable reset time is known)"
    if when.second or when.microsecond:
        when = when.replace(second=0, microsecond=0) + timedelta(minutes=1)
    local = when.astimezone()
    task = "Run python3 %s --facets %s --engine auto and re-render the report banner from the saved verification" % (
        SCRIPT_TILDE, shlex.quote(os.path.abspath(facets_path)))
    cmd = 'node %s add once %s %s %s --run' % (
        SCHEDULE_TILDE, local.strftime("%Y-%m-%d"), local.strftime("%H:%M"), shlex.quote(task))
    return cmd, basis


def engine_ladder(engine, wall):
    if engine == "codex":
        return ["codex"], "codex (asked for)"
    if engine == "fable":
        return ["fable"], "fable (asked for)"
    if wall.get("fable_walled"):
        return ["codex"], "codex (auto: Fable walled until %s)" % (wall.get("until") or "unknown")
    return ["fable", "codex"], "fable (auto: Fable not walled), then codex if the Fable call fails"


# ---- main -------------------------------------------------------------------------
def main(argv=None):
    ap = Parser(description="Run the fable-insights Verify stage alone, from a saved facets file.")
    ap.add_argument("--facets", default="")
    ap.add_argument("--engine", choices=["auto", "codex", "fable"], default="auto")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--wall-state", action="store_true")
    ap.add_argument("--budget", type=int, default=DEFAULT_BUDGET,
                    help="seconds for the whole run, all engines together")
    ap.add_argument("--status-dir", default="")
    a = ap.parse_args(argv)

    wall = read_wall()
    if a.wall_state:
        print(json.dumps(wall))
        return 0
    if not a.facets:
        ap.error("--facets is required (or --wall-state)")

    path = os.path.expanduser(a.facets)
    try:
        with open(path) as fh:
            raw = fh.read()
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as e:
        sys.stderr.write("fable-verify.py: cannot read the facets file %s: %s\n" % (path, e))
        return 1

    prompt, schema, source = prompt_and_schema(data)
    ladder, choice = engine_ladder(a.engine, wall)
    st_path = status_path(path, data, a.status_dir or None)
    old = data.get("verification")

    if a.dry_run:
        print("fable-verify DRY RUN: nothing is called and nothing is written.")
        print("facets: %s" % path)
        print("prompt: %s, %d chars, %d bytes (facet_count %d)"
              % (source, len(prompt), len(prompt.encode("utf-8")), len(clean_facets(data))))
        print("wall: %s" % json.dumps(wall))
        print("engine: %s" % choice)
        for eng in ladder:
            if eng == "codex":
                cmd = codex_command(codex_runner(), "<temp prompt file>", "<temp out dir>", CODEX_TIMEOUT)
                print("command (codex): %s" % " ".join(shlex.quote(c) for c in cmd))
            else:
                print("command (fable): %s < <prompt on stdin>"
                      % " ".join(shlex.quote(c) for c in fable_command(claude_bin())))
        print("existing verification: %s" % json.dumps(old)[:200])
        print("would write: the verification block into %s (temp file + rename), one line to %s"
              % (path, st_path))
        return 0

    if isinstance(old, dict) and not old.get("pending") and not old.get("unavailable"):
        print("note: the file already holds a verification (verifier_family %s); it is kept as "
              "prior_verification" % old.get("verifier_family", "unknown"))

    deadline = time.monotonic() + max(a.budget, MIN_ENGINE_SECONDS)
    attempts = []
    for i, eng in enumerate(ladder):
        remaining = int(deadline - time.monotonic())
        if remaining < MIN_ENGINE_SECONDS:
            attempts.append({"engine": eng, "error_class": "no_time_left", "error_detail": ""})
            continue
        if eng == "codex":
            ans, cls, detail, extra = run_codex(prompt, schema, min(CODEX_TIMEOUT, remaining - 45))
        else:
            t = min(CODEX_TIMEOUT, remaining)
            if i + 1 < len(ladder):
                t = min(t, FABLE_TIMEOUT_WITH_FALLBACK)
            ans, cls, detail, extra = run_fable(prompt, schema, t, os.path.dirname(os.path.abspath(path)))
        if ans is not None:
            problems = validate_answer(ans, schema)
            if problems:
                ans, cls, detail = None, "invalid_answer", "; ".join(problems)[:80]
        if ans is None:
            attempts.append({"engine": eng, "error_class": cls, "error_detail": detail})
            print("%s failed: %s (%s)" % (eng, cls, detail))
            continue
        ver = dict(ans)
        ver.update(extra)
        ver["verifier_family"] = eng
        ver["verified_at"] = iso_z(now_utc())
        ver["verify_only"] = True
        ver["prior_verification"] = old
        ver = apply_sampling_override(ver, data.get("sampling_check"))
        write_back(path, raw, data, ver)
        append_status(st_path, {"at": iso_z(now_utc()), "phase": "verify", "ok": True,
                                "verifier_family": eng, "error_class": None,
                                "verify_only": True, "attempts": attempts})
        print("VERIFIED by %s: trustworthy=%s sampling_honest=%s" % (
            eng, json.dumps(ver.get("trustworthy")), json.dumps(ver.get("sampling_honest"))))
        print("verdict: %s" % ver.get("verdict", ""))
        print("wrote the verification block into %s" % path)
        return 0

    last = attempts[-1] if attempts else {"engine": None, "error_class": "no_engine", "error_detail": ""}
    append_status(st_path, {"at": iso_z(now_utc()), "phase": "verify", "ok": False,
                            "verifier_family": last["engine"], "error_class": last["error_class"],
                            "error_detail": last["error_detail"], "verify_only": True,
                            "attempts": attempts})
    cmd, basis = schedule_command(path, read_wall())
    print("VERIFY-ONLY FAILED: %s. The facets file is unchanged." % "; ".join(
        "%s %s" % (x["engine"], x["error_class"]) for x in attempts))
    print("Schedule a rerun %s with:" % basis)
    print(cmd)
    return 2


if __name__ == "__main__":
    sys.exit(main())
