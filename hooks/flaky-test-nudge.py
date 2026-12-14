#!/usr/bin/env python3
"""
PostToolUse (Edit|Write|MultiEdit): a test that sleeps or re-runs until green gets a nudge.

Why this exists
---------------
A sleep or a retry in a test hides the cause instead of fixing it. Find the
cause, wait on the real condition, or delete the test and write down why. The
rule itself is prose in ~/.claude/brief-sections/review-rounds.md, because which
wait is legitimate is a judgement. This hook is the mechanical half: it fires the
moment an edit ADDS one of the shapes, while the author still has the context.

What it does
------------
On an Edit, Write or MultiEdit of a test file (x.test.*, x.spec.*, test_*.py,
*_test.py, *_test.go, a tests/ __tests__/ e2e/ folder) or a test runner config
(vitest, vite, jest, playwright config, conftest.py, pytest.ini, pyproject.toml,
setup.cfg, tox.ini), it counts the sleep and retry shapes in the new text and in the
text it replaced. When the new text has more of a shape than the old, it injects
one additionalContext line naming the file and the snippet.

Sleeps: time.sleep, asyncio.sleep(n>0), a bare sleep(n), Go time.Sleep, shell
`sleep N`, a setTimeout wrapped in a Promise, page.waitForTimeout, await delay(n).
Retries: a test runner retry option, describe.configure retries, jest.retryTimes,
this.retries, pytest.mark.flaky, @flaky, --reruns, reruns=, a `retry:` or
`retries:` key in a runner config file, and a retry loop.

Silent on purpose:
- a Promise-wrapped setTimeout when the SAME edit turns fake timers on;
- a retry option set to 0, false, null or undefined, and a `retry:` key passed to
  the code under test in a test file;
- an edit that keeps an existing shape.

Not covered: a test file written through Bash. It nudges, never blocks: exit 0
always, and any error exits 0 with no output (fail open).
Tests: python3 ~/.claude/hooks/flaky-test-nudge.test.py
"""
import json
import os
import re
import subprocess
import sys

TEST_PATH = re.compile(
    r"(\.(test|spec)\.[A-Za-z0-9]+$)"           # a.test.ts, a.spec.js, x.test.py, x.test.sh
    r"|((^|/)test_[^/]*\.py$)|(_test\.(py|go)$)"
    r"|((^|/)(tests?|__tests__|e2e|spec)/[^/]+\.(py|[cm]?[jt]sx?|sh|go|rb)$)"
)
CONFIG_PATH = re.compile(
    r"((^|/)(vitest|vite|jest|playwright)\.config\.[cm]?[jt]s$)"
    r"|((^|/)(conftest\.py|pytest\.ini|pyproject\.toml|setup\.cfg|tox\.ini)$)"
)

OFF = r"(?!(0|false|null|undefined|None|False)\b)"
SLEEPS = [
    re.compile(r"\btime\.sleep\s*\("),
    re.compile(r"\basyncio\.sleep\s*\(\s*(?!0\s*\))[\d.]"),
    re.compile(r"(?<![.\w])sleep\s*\(\s*[\d.]"),
    re.compile(r"\btime\.Sleep\s*\("),
    re.compile(r"(^|[;&|(]\s*|\n\s*)sleep\s+[0-9]"),
    re.compile(r"\bwaitForTimeout\s*\("),
    re.compile(r"\bawait\s+(delay|wait|pause)\s*\(\s*[\d.]"),
]
PROMISE_SLEEP = re.compile(r"new\s+Promise\s*(<[^>]*>)?\s*\([^)]*\)?\s*=>\s*\{?\s*setTimeout\s*\(")
RETRIES_ANYWHERE = [
    # a runner option object after the test title, on one line or broken over lines
    re.compile(r"\b(it|test|describe)(\.\w+)*\s*\(\s*(['\"`])[^'\"`]*\3\s*,\s*\{[^}]*\bretry\s*:\s*" + OFF + r"[\w.]"),
    re.compile(r"\.configure\s*\(\s*\{[^}]*\bretries\s*:\s*" + OFF + r"[\w.]"),
    re.compile(r"\bjest\.retryTimes\s*\("),
    re.compile(r"\bthis\.retries\s*\(\s*[1-9]"),
    re.compile(r"@pytest\.mark\.flaky\b|^\s*@flaky\b", re.M),
    re.compile(r"--reruns\b|\breruns\s*=\s*[1-9]|pytest-rerunfailures"),
    re.compile(r"\bfor\s+(attempt|retry|retries|tries|try_n)\w*\s+in\s+range\s*\("),
    re.compile(r"\bfor\s*\(\s*(let|var)\s+(attempt|retry|tries)\w*\s*="),
    re.compile(r"\bwhile\s*\(?\s*(attempt|retry|retries|tries)\w*\s*<"),
]
RETRY_CONFIG_KEY = re.compile(r"\bretr(y|ies)['\"]?\s*[:=]\s*" + OFF + r"[\w.]")
FAKE_TIMERS = re.compile(r"useFakeTimers|installFakeTimers|install_fake_timers|clock\.tick|advanceTimersBy")
REAL_TIMERS = re.compile(r"useRealTimers|uninstall|clock\.restore")

NUDGE = (
    "flaky-test-nudge: {path} gains {what}: {snips}. The flaky test rule "
    "(~/.claude/brief-sections/review-rounds.md, \"Flaky tests and property tests\"): no "
    "fixed sleep as a wait and no re-runs until green. Wait on the condition itself: "
    "fake timers, an awaited event, vi.waitFor or expect.poll, or a loop that re-checks "
    "the state until a deadline. If this sleep is the short tick of such a loop, it is "
    "that fix and you can ignore this. Otherwise find why it fails, or delete the test "
    "and write down why in the commit; a reviewer files a fixed sleep or a re-run as an "
    "INTRODUCED MEDIUM finding. This only warns."
)


def line_at(text, pos):
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return start, text[start: end if end != -1 else len(text)]


def hits(text, is_config, fake_timers):
    """(kind, shape id, line) for every shape in text."""
    text = text or ""
    found = []

    def add(kind, rx):
        for m in rx.finditer(text):
            found.append((kind, rx.pattern, line_at(text, m.start())[1].strip()[:80]))

    for rx in SLEEPS:
        add("sleep", rx)
    if not fake_timers:
        add("sleep", PROMISE_SLEEP)
    for rx in RETRIES_ANYWHERE:
        add("retry", rx)
    if is_config:
        add("retry", RETRY_CONFIG_KEY)
    return found


def committed_copy(path):
    try:
        d = os.path.dirname(path) or "."
        if not os.path.isdir(d):
            return ""
        top = subprocess.run(["git", "-C", d, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=5)
        if top.returncode != 0:
            return ""
        rel = os.path.relpath(os.path.realpath(path), os.path.realpath(top.stdout.strip()))
        old = subprocess.run(["git", "-C", top.stdout.strip(), "show", "HEAD:" + rel],
                             capture_output=True, text=True, timeout=5)
        return old.stdout if old.returncode == 0 else ""
    except Exception:
        return ""


def pairs(tool, inp, path):
    """(old, new) text pairs the edit wrote."""
    if tool == "Edit":
        return [(str(inp.get("old_string") or ""), str(inp.get("new_string") or ""))]
    if tool == "MultiEdit":
        return [(str(e.get("old_string") or ""), str(e.get("new_string") or ""))
                for e in (inp.get("edits") or []) if isinstance(e, dict)]
    if tool == "Write":
        return [(committed_copy(path), str(inp.get("content") or ""))]
    return []


def main():
    raw = sys.stdin.read()
    if not raw.strip():
        return
    d = json.loads(raw)
    if not isinstance(d, dict):
        return
    tool = d.get("tool_name")
    if tool not in ("Edit", "Write", "MultiEdit"):
        return
    inp = d.get("tool_input") or {}
    path = str(inp.get("file_path") or "")
    is_config = bool(CONFIG_PATH.search(path))
    if not path or not (is_config or TEST_PATH.search(path)):
        return
    edits = pairs(tool, inp, path)
    new_hits = []
    for old, new in edits:
        # fake timers count only when this edit turns them on and not off again
        fake = bool(FAKE_TIMERS.search(new)) and not REAL_TIMERS.search(new)
        old_n = {}
        for _, pat, _ in hits(old, is_config, fake):
            old_n[pat] = old_n.get(pat, 0) + 1
        seen = {}
        for kind, pat, line in hits(new, is_config, fake):
            seen[pat] = seen.get(pat, 0) + 1
            if seen[pat] > old_n.get(pat, 0):
                new_hits.append((kind, line))
    if not new_hits:
        return
    kinds = sorted({k for k, _ in new_hits})
    what = " and ".join({"sleep": "a sleep", "retry": "a retry or re-run"}[k] for k in kinds)
    snips = "; ".join("`%s`" % line for _, line in new_hits[:3])
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": d.get("hook_event_name") or "PostToolUse",
        "additionalContext": NUDGE.format(path=os.path.basename(path), what=what, snips=snips),
    }}))


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    sys.exit(0)
