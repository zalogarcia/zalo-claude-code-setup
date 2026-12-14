#!/usr/bin/env python3
"""
PostToolUse (Agent|Task): a concerned qa-agent verdict must not route as a
clean pass.

Why this exists
---------------
`~/.claude/agents/qa-agent.md` gives the agent a THREE value verdict
(PASS / PASS WITH CONCERNS / FAIL) and `~/.claude/rules/agent-contracts.md` gives
it TWO non blocked markers. Orchestrators route on the marker alone, so a return
that says PASS WITH CONCERNS under a pass marker reads as a clean pass. The
contract maps PASS WITH CONCERNS and FAIL onto `## ISSUES FOUND`; this hook
catches a return that did not follow it, at the moment the orchestrator is about
to route it.

What it does
------------
The two verdict checks fire only on a return carrying a `## VERIFICATION
PASSED` marker line; the origin and verdict line checks also fire on
`## ISSUES FOUND`. All four are pure regex, no model call:

  MISMATCH   the body's own verdict contradicts the pass marker
             (Assessment is PASS WITH CONCERNS or FAIL, or Status is
             DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED).
  INCOMPLETE the pass marker is missing one of the two mandated fields:
             an `Assessment:` line, or an evidence line carrying a command and
             its result (`**Commands run:**` or `**Verification:**`).
  UNTAGGED   a finding heading (`**[HIGH] ...**`) whose block carries no origin
             tag, INTRODUCED or PRE-EXISTING, in capitals. Only INTRODUCED
             findings can block a ship or start a fix round, so an untagged
             finding cannot be routed.
  NO LINE    no `VERDICT:` line. A script that counts reviews reads only that
             line, so a return without one counts as no review.

On any of them, it injects `hookSpecificOutput.additionalContext` naming the
routing target and the consequence. It does NOT block: the audit already ran,
and blocking a returned verdict throws the whole audit away.

What it reads, and what it deliberately does not
------------------------------------------------
The Agent tool's result carries the DISPATCH PROMPT next to the return, and the
prompt routinely quotes the marker names. When the response carries a `content`
key, ONLY `content` is read.

False positive control:
- closed fenced code blocks are stripped, so an agent that QUOTES the contract
  is not flagged. An UNCLOSED fence is left alone.
- the verdict is the LAST `Assessment:` line, and the template echo
  `PASS / PASS WITH CONCERNS / FAIL` is never read as a verdict.
- prose that merely mentions "PASS WITH CONCERNS" is ignored.
- the concern test is the PHRASE "WITH CONCERNS", so
  `Assessment: PASS (no concerns)` is a clean pass.

Scope: qa-agent's markers only. Fail open: any internal error exits 0 with no
output. It must never exit non zero.

Tests: python3 ~/.claude/hooks/qa-verdict-guard.test.py
"""
import json
import re
import sys

AGENT_TOOLS = ("Task", "Agent")

# Never read: the dispatch prompt quotes markers and field names, and the
# description is the caller's words, not the agent's verdict.
SKIP_KEYS = ("prompt", "description", "tool_use_id", "id", "type", "usage",
             "uuid", "agentId", "agentType", "resolvedModel", "outputFile")

# The qa-agent pass marker, as an H2 at the start of a line. A trailing tail
# (the "## VERIFICATION PASSED WITH CONCERNS" superstring shape) is captured so
# it can be reported: that marker is not in the registry, and under a prefix
# match it would read as a clean pass, which is the defect this hook exists for.
PASS_MARKER = re.compile(
    r"(?m)^[ \t]{0,3}##[ \t]*\**[ \t]*VERIFICATION[ \t]+PASSED\**[ \t]*(.*)$")

# Field lines. The leading class absorbs list bullets, quote markers, table
# pipes and bold stars, all of which appear in the real population.
ASSESSMENT = re.compile(r"(?mi)^[\s>*\-|#]{0,8}\**\s*Assessment\**\s*[:|]\**\s*(.+)$")
STATUS = re.compile(r"(?mi)^[\s>*\-|#]{0,8}\**\s*Status\**\s*[:|]\**\s*(.+)$")

# Two accepted forms, and nothing else. The real population carries this field
# both as "**Commands run:** <value>" and as a bare "### Commands run" heading
# with the commands in a numbered list underneath. The alternation must NOT
# swallow the marker line itself: "## VERIFICATION PASSED" has neither a colon
# nor an end of line after the field word, so it does not match.
EVIDENCE = re.compile(
    r"(?mi)^[\s>*\-|#]{0,8}\**\s*(?:Verification|Commands?\s+run)\**\s*"
    r"(?:[:|]\**[ \t]*(?P<inline>.*)$|[ \t]*\**[ \t]*$)"
)

# The qa-agent.md template line, echoed verbatim by an agent that pasted the
# output format instead of filling it in. Never a verdict.
TEMPLATE_ECHO = re.compile(r"(?i)PASS\s*/\s*PASS\s+WITH\s+CONCERNS\s*/\s*FAIL")

# Only CLOSED fences are stripped. An unclosed fence used to swallow every
# marker after it, which is a silent false negative on the one tier that
# matters.
FENCE = re.compile(r"(?ms)^[ \t]{0,3}(`{3,}|~{3,})[^\n]*\n.*?^[ \t]{0,3}\1[ \t]*$")

# qa-agent's findings marker. `## UI ISSUES FOUND` (live-test) does not match:
# "UI" sits between the hashes and the words.
ISSUES_MARKER = re.compile(r"(?m)^[ \t]{0,3}##[ \t]*\**[ \t]*ISSUES[ \t]+FOUND\b")

# A finding heading: a bracketed severity at the start of a line, after any
# bullet, number, quote, table pipe, heading hashes or bold stars.
FINDING = re.compile(r"(?mi)^[ \t>*\-|#\d.)]{0,12}\**[ \t]*\[(CRITICAL|HIGH|MEDIUM|LOW)\][^\n]*$")
# A finding's block ends at the next finding heading or the next ##/### heading.
BLOCK_END = re.compile(r"(?m)^[ \t]{0,3}#{2,3}[ \t]")
# The verdict line a round counter reads. The Agent tool can add its own text after a
# return, so here it may sit on any line; the ledger holds the saved return to
# the last line.
VERDICT_LINE = re.compile(
    r"(?m)^VERDICT: (?:PASS|REEVALUATE|BLOCKED"
    r"|FINDINGS (?:critical=\d+ high=\d+ medium=\d+ low=\d+|p0=\d+ p1=\d+ p2=\d+ p3=\d+))[ \t]*$")
# The origin tag: capitals only, so prose ("introduced last week") is not a tag.
ORIGIN = re.compile(r"\b(INTRODUCED|PRE[-_ ]?EXISTING)\b")

CONCERN_STATUSES = ("DONE_WITH_CONCERNS", "NEEDS_CONTEXT", "BLOCKED")
OWN_BRANCH_STATUSES = ("NEEDS_CONTEXT", "BLOCKED")

# An evidence line whose value is one of these carries no command and no
# result, so it does not satisfy the Iron Law.
EMPTY_EVIDENCE = re.compile(
    r"(?i)^\W*(none|n/?a|nil|nothing|not\s+applicable|no\s+commands?)\b")

# A field line directly under an empty evidence field means the evidence field
# was left blank, not filled in by a list underneath it.
NEXT_FIELD = re.compile(
    r"(?i)^[*_#>\s]*(Files\s+reviewed|Status|Summary|Assessment|Concerns|"
    r"Blockers|Verification|Commands?\s+run|Files\s+changed|VERDICT)\**\s*[:|]")

MAX_BODY = 600000
MAX_QUOTE = 160


def collect_text(node, out, budget, depth=0):
    """Collect every string in a tool_response, shape agnostically.

    The Agent tool's response shape is not pinned by any contract we own, so
    this handles a plain string, {content: [...]}, nested blocks, and degrades
    to "found no marker" rather than to a crash on an unknown future shape.
    `budget` is a one element list used as a running total, so the size cap
    costs O(1) per node instead of re-summing `out` on every call.
    """
    if depth > 8 or budget[0] > MAX_BODY:
        return
    if isinstance(node, str):
        out.append(node)
        budget[0] += len(node)
    elif isinstance(node, list):
        for x in node:
            collect_text(x, out, budget, depth + 1)
    elif isinstance(node, dict):
        for k, v in node.items():
            if k in SKIP_KEYS:
                continue
            collect_text(v, out, budget, depth + 1)


def return_text(resp):
    """The agent's RETURN only, never the dispatch prompt beside it."""
    parts = []
    budget = [0]
    if isinstance(resp, dict) and resp.get("content") is not None:
        collect_text(resp["content"], parts, budget)
    else:
        collect_text(resp, parts, budget)
    return "\n".join(parts)[:MAX_BODY]


def strip_fences(text):
    return FENCE.sub("\n", text)


def clean(value):
    """Strip markdown emphasis without mangling the value.

    Underscores are stripped only at the edges: DONE_WITH_CONCERNS must survive
    verbatim so the nudge can quote the agent's own words back at it.
    """
    value = re.sub(r"[`*]", "", value or "")
    return re.sub(r"^[\s_]+|[\s_]+$", "", value)


def norm_status(value):
    """DONE WITH CONCERNS, DONE-WITH-CONCERNS and DONE\\_WITH\\_CONCERNS are all
    the same status. Collapse the separators before comparing."""
    return re.sub(r"[\\\s_\-]+", "_", (value or "").upper())


def last_field(rx, text, skip=None):
    vals = [clean(m.group(1)) for m in rx.finditer(text)]
    if skip:
        vals = [v for v in vals if not skip.search(v)]
    vals = [v for v in vals if v]
    return vals[-1] if vals else None


def _has_content_after(body, match):
    """True when the commands sit on the lines BELOW a blank field line.

    A sub-heading between the field and its list is allowed (real returns write
    "**Commands run:**" then "#### Tests" then the list); what disqualifies the
    field is the NEXT contract field starting right underneath it, which means
    the evidence field was simply left blank.
    """
    tail = body[match.end():match.end() + 400].lstrip()
    for line in tail.split("\n"):
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        return not NEXT_FIELD.match(line)
    return False


def _q(value):
    value = " ".join((value or "").split())
    return value[:MAX_QUOTE] + ("..." if len(value) > MAX_QUOTE else "")


def evaluate(body):
    """Return (kind, reasons, status) or None. kind is mismatch or incomplete."""
    m = PASS_MARKER.search(body)
    if not m:
        return None
    tail = clean(m.group(1))

    assessment = last_field(ASSESSMENT, body, skip=TEMPLATE_ECHO)
    status_raw = last_field(STATUS, body)
    status = norm_status(status_raw)
    hit_status = next((c for c in CONCERN_STATUSES if status.startswith(c)), None)

    has_evidence = False
    for match in EVIDENCE.finditer(body):
        value = clean(match.group("inline") or "")
        if value:
            if not EMPTY_EVIDENCE.match(value):
                has_evidence = True
                break
        elif _has_content_after(body, match):
            has_evidence = True
            break

    reasons = []
    # PASS_WITH_CONCERNS, PASS-WITH-CONCERNS and PASS WITH CONCERN are the same
    # verdict; FAILED / FAILURE / FAILING are the same as FAIL.
    up = norm_status(assessment)
    if assessment and (re.match(r"^\W*FAIL", up) or re.match(r"^\W*NOT_PASS", up)):
        reasons.append("its body says `Assessment: %s`" % _q(assessment))
    elif assessment and "WITH_CONCERN" in up:
        reasons.append("its body says `Assessment: %s`" % _q(assessment))
    if hit_status:
        reasons.append("its body says `Status: %s`" % _q(status_raw))
    if tail:
        reasons.append(
            "its marker line reads `## VERIFICATION PASSED %s`, which is not a "
            "registered marker" % _q(tail))
    if reasons:
        return ("mismatch", reasons, hit_status)

    missing = []
    if not assessment:
        missing.append("an `Assessment:` line (PASS / PASS WITH CONCERNS / FAIL)")
    if not has_evidence:
        missing.append("a `**Commands run:**` or `**Verification:**` line carrying a "
                       "command and its result")
    if missing:
        return ("incomplete", missing, hit_status)
    return None


def untagged_findings(body):
    """Return (untagged titles, total findings) for a qa-agent return, or None
    when the return carries neither qa-agent marker."""
    if not (PASS_MARKER.search(body) or ISSUES_MARKER.search(body)):
        return None
    heads = list(FINDING.finditer(body))
    untagged = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        stop = BLOCK_END.search(body, m.end(), end)
        block = body[m.start():stop.start() if stop else end]
        if not ORIGIN.search(block):
            untagged.append(_q(clean(m.group(0)).strip(" -|>#")))
    return untagged, len(heads)


LINE_NUDGE = (
    "qa-verdict-guard: this qa-agent return has no `VERDICT:` line. "
    "The contract counts a return without it as no review at all. Route it by its "
    "marker as usual. If this review has to count as a pass, dispatch the audit once "
    "more and require the line (agents/qa-agent.md, Verdict line); do not write the "
    "line in by hand."
)

ORIGIN_NUDGE = (
    "qa-verdict-guard: {n} of {total} findings in this qa-agent return carry no "
    "origin tag, INTRODUCED or PRE-EXISTING ({titles}). Per "
    "~/.claude/rules/agent-contracts.md only an INTRODUCED finding can block a ship "
    "or start a fix round; a PRE-EXISTING one goes to the Follow ups list and never "
    "starts a fix round. Before you start a fix round, tag each untagged finding "
    "yourself: run git blame on its file:line against the diff's base. A line the "
    "diff adds or changes, or newly makes reachable, is INTRODUCED; a line blame "
    "puts on the base, which the diff does not make worse, is PRE-EXISTING. Do not "
    "re dispatch the audit just to get the tags."
)


MISMATCH_NUDGE = (
    "qa-verdict-guard: this return carries `## VERIFICATION PASSED` but {why}. "
    "Per ~/.claude/rules/agent-contracts.md this is NOT a clean pass. {route} "
    "Do not report QA as passed.\n"
    "Consequence, pick exactly one by reading the concern:\n"
    "1. it names a finding: fix CRITICAL and HIGH, defer MEDIUM and LOW as the "
    "ISSUES FOUND branch already does.\n"
    "2. it names a check that did not run (a mock stood in for the real system, a "
    "coverage claim with no denominator, a surface not live verified): run that one "
    "check yourself now. If you cannot, cap the run's terminal claim at "
    "CODE-COMPLETE, NOT LIVE-VERIFIED and list the unproven surface first in "
    "Remaining Issues.\n"
    "3. it is an observation only: say it to the user in the report and proceed.\n"
    "Then STOP this audit round: do not re dispatch the same audit for the same "
    "concern, and do not loop waiting for the concern to disappear. The verdict is "
    "already in."
)

ROUTE_ISSUES = "Route it as `## ISSUES FOUND`."
ROUTE_OWN = ("Route it to the `{status}` branch, not to the clean pass branch "
             "(supply what is missing and re dispatch for NEEDS_CONTEXT, Tiered "
             "Decision Protocol for BLOCKED).")

INCOMPLETE_NUDGE = (
    "qa-verdict-guard: this return carries `## VERIFICATION PASSED` but is missing "
    "{what}. Per ~/.claude/rules/agent-contracts.md a pass class marker requires "
    "both, and a return missing either is treated as NOT passing. Route it as "
    "`## ISSUES FOUND` with the concern 'contract fields missing', or re dispatch "
    "that one agent ONCE with the field names quoted. Do not report QA as passed "
    "on an unevidenced marker."
)


def build_nudge(kind, detail, status):
    if kind == "mismatch":
        route = (ROUTE_OWN.format(status=status)
                 if status in OWN_BRANCH_STATUSES else ROUTE_ISSUES)
        return MISMATCH_NUDGE.format(why=", and ".join(detail), route=route)
    return INCOMPLETE_NUDGE.format(what=" and ".join(detail))


def main():
    raw = sys.stdin.read()
    if not raw.strip():
        return
    data = json.loads(raw)
    if not isinstance(data, dict):
        return
    if data.get("tool_name") not in AGENT_TOOLS:
        return
    resp = data.get("tool_response")
    if resp is None:
        return
    body = return_text(resp)
    if "VERIFICATION" not in body and "ISSUES" not in body:
        return
    body = strip_fences(body)
    nudges = []
    verdict = evaluate(body)
    if verdict:
        nudges.append(build_nudge(*verdict))
    tags = untagged_findings(body)
    if tags and tags[0]:
        untagged, total = tags
        shown = "; ".join(untagged[:4]) + ("; ..." if len(untagged) > 4 else "")
        nudges.append(ORIGIN_NUDGE.format(n=len(untagged), total=total, titles=shown))
    if (PASS_MARKER.search(body) or ISSUES_MARKER.search(body)) and not VERDICT_LINE.search(body):
        nudges.append(LINE_NUDGE)
    if not nudges:
        return
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": data.get("hook_event_name") or "PostToolUse",
        "additionalContext": "\n\n".join(nudges),
    }}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    sys.exit(0)
