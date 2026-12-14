#!/usr/bin/env python3
"""
PostToolUse hint (macOS): EDEADLK means iCloud evicted the file, and how to get it back.

Why this exists
---------------
"Resource deadlock avoided" (EDEADLK) on files under ~/Documents or ~/Desktop
means the files are iCloud evicted (dataless). They are not locked and not lost,
but a count over such a folder silently skips them.

What it does
------------
PostToolUse and PostToolUseFailure on Read and Bash: when the output or the
error holds the error as a tool prints it (SIGNAL; for Read only its error,
never the content of a file that was read), inject the recovery with the paths
it found: the folder form of `brctl download`, then the per file form for
whatever `ls -lO` still shows as dataless, then the retry. It never blocks.

Any error allows (exit 0) and logs to ~/.claude/logs/icloud-deadlock-hint.log.
Tests: python3 ~/.claude/hooks/icloud-deadlock-hint.test.py
"""

import json
import os
import re
import shlex
import sys
import time

HOME = os.path.expanduser("~")
LOG = os.environ.get("ICLOUD_HINT_LOG") or os.path.join(HOME, ".claude", "logs", "icloud-deadlock-hint.log")
# The error as tools print it, not a bare mention of the words (a Read of
# this hook's own source, or a grep of code that names the error, must not get
# the hint). The forms: the path, a
# colon and the words at the end of a line (ripgrep adds its os error 11);
# Python's Errno 11 line; the words in parentheses, as `file` prints them;
# and Node's (libuv's) form, the code, a colon, any message, a comma and the
# system call. The Read tool prints the libuv
# form with "unknown error" as the message, so the message is not fixed. A
# failed Read's error never holds file content, so for Read any mention in
# the error counts (READ_SIGNAL). Keep the forms out of these comments: a
# cat of this file must stay quiet.
SIGNAL = re.compile(r"(?im):[ \t]*Resource deadlock avoided[ \t]*(?:\(os error 11\)[ \t]*)?$|"
                    r"\[Errno 11\] Resource deadlock avoided|\(Resource deadlock avoided\)|"
                    r"\bEDEADLK: [^\n,]{1,60}, \w+")
READ_SIGNAL = re.compile(r"EDEADLK|Resource deadlock", re.I)
PATH_FORMS = [
    re.compile(r"(/[^\n:'\"]*?[^\s:'\"])\s*:\s*Resource deadlock avoided", re.I),
    re.compile(r"Resource deadlock avoided:\s*'(/[^'\n]+)'", re.I),
    re.compile(r"EDEADLK[^\n']*'(/[^'\n]+)'", re.I),
    re.compile(r"resource deadlock would occur[^\n']*'(/[^'\n]+)'", re.I),
]
MAX_PATHS = 5
MAX_SCAN = 500_000


def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a") as fh:
            fh.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), msg[:600]))
    except OSError:
        pass


def text_of(payload):
    """The output and error text to scan. For Read only the error: the
    content of a file that was read is never an error, whatever it says."""
    parts = []
    resp = payload.get("tool_response")
    read = payload.get("tool_name") == "Read"
    if isinstance(resp, str) and not read:
        parts.append(resp)
    elif isinstance(resp, dict):
        for k in (("error",) if read else ("stdout", "stderr", "output", "error", "content")):
            v = resp.get(k)
            if isinstance(v, str):
                parts.append(v)
    if isinstance(payload.get("error"), str):
        parts.append(payload["error"])
    return "\n".join(parts)[:MAX_SCAN]


def paths_in(text, payload):
    found = []
    if payload.get("tool_name") == "Read":
        fp = (payload.get("tool_input") or {}).get("file_path")
        if isinstance(fp, str) and fp:
            found.append(os.path.expanduser(fp))
    for rx in PATH_FORMS:
        for m in rx.finditer(text):
            p = m.group(1).strip()
            p = re.sub(r"^(?:.*?\s)?(?=/(?:Users|Volumes|private|tmp|var)/)", "", p)
            if p.startswith("/") and p not in found:
                found.append(p)
    return found[:MAX_PATHS]


def main():
    try:
        payload = json.load(sys.stdin)
        if payload.get("tool_name") not in ("Read", "Bash"):
            return 0
        text = text_of(payload)
        if not (READ_SIGNAL if payload.get("tool_name") == "Read" else SIGNAL).search(text):
            return 0
        paths = paths_in(text, payload)
        dirs = []
        for p in paths:
            d = os.path.dirname(p)
            if d and d not in dirs:
                dirs.append(d)
        steps = []
        if dirs:
            steps.append("1. Download the folder first: " + "; ".join(
                "(cd %s && brctl download .)" % shlex.quote(d) for d in dirs[:3]))
            steps.append("2. Then the per file form for each file: " + "; ".join(
                "brctl download %s" % shlex.quote(p) for p in paths))
            steps.append("3. Check what is still evicted: " + "; ".join(
                "ls -lO %s | grep dataless" % shlex.quote(d) for d in dirs[:3])
                + " (a file listed there gets step 2 again).")
        else:
            steps.append("1. Find the file in the error above, then run `(cd '<its folder>' && brctl "
                         "download .)` and `brctl download '<the file>'`.")
            steps.append("2. Check `ls -lO '<its folder>' | grep dataless` for what is still evicted.")
        steps.append("%d. Retry the read (a short loop of 3 tries, a few seconds apart). Neither "
                     "brctl form is reliable alone."
                     % (len(steps) + 1))
        msg = ("⚠ icloud-deadlock-hint: \"Resource deadlock avoided\" (EDEADLK) means iCloud evicted the "
               "file: it is not locked and not lost.\n%s\nA count or grep over that folder skipped every "
               "unreadable file: count the files you actually opened before you quote a total."
               % "\n".join(steps))
        log("HINT %s" % ", ".join(paths) if paths else "HINT (no path found)")
        event = payload.get("hook_event_name") or "PostToolUse"
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": msg}}))
        return 0
    except Exception as e:  # deny safe
        log("ALLOW (hook error %s: %s)" % (type(e).__name__, e))
        return 0


if __name__ == "__main__":
    sys.exit(main())
