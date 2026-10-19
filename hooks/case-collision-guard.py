#!/usr/bin/env python3
"""PreToolUse (Write|Edit|MultiEdit) guard for file names that differ from an
existing file only by letter case.

Why this exists
---------------
This Mac's disk ignores letter case, so `x-PLAN-1005.md` and `x-plan-1005.md`
are ONE file. On 2026-10-05 a worker wrote its plan to
`da-twilio-standard-brand-PLAN-1005.md` in the folder that held its own brief,
`da-twilio-standard-brand-plan-1005.md`. The Write succeeded and the brief was
gone (restored whole from the queue). Nothing warned: the tool call looks like
"create a new file" and the disk treats it as "replace that one".

What it BLOCKS
--------------
A Write, Edit or MultiEdit whose path resolves to an existing FILE whose stored
name differs from the requested name by letter case only. Write replaces that
file. Edit changes a file the caller named wrongly, so it may not be the file
the caller thinks it is.

What it ALLOWS
--------------
A new file, an existing file named exactly, a different case in a FOLDER name
(the same folder either way), a name that differs only by unicode form, and
every case this hook cannot decide. It asks the disk and never guesses: on a
disk that keeps letter case apart the requested path does not exist, so it
passes. It fails OPEN on every error.

Not covered: files written through Bash (cp, mv, a redirect). No parser can
read those paths reliably.

Exit 0 = allow. Exit 2 = block (stderr is shown to Claude).
Tests: python3 ~/.claude/hooks/case-collision-guard.test.py
"""

import json
import os
import sys
import unicodedata


def nfc(name):
    return unicodedata.normalize("NFC", name)


def stored_twin(path):
    """The stored name this path aliases by letter case, or None."""
    if not os.path.lexists(path) or os.path.isdir(path):
        return None  # a new file, or a folder: nothing to replace
    parent, base = os.path.split(path)
    if not base:
        return None
    entries = os.listdir(parent)
    if base in entries:
        return None  # named exactly: an ordinary overwrite or edit
    want = nfc(base)
    for entry in entries:
        have = nfc(entry)
        if have != want and have.casefold() == want.casefold():
            return entry
    return None  # the disk matched it some other way (unicode form): allow


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        if payload.get("tool_name") not in ("Write", "Edit", "MultiEdit"):
            return 0
        raw = payload["tool_input"]["file_path"]
        if not isinstance(raw, str) or not raw:
            return 0
        path = os.path.expanduser(raw)
        if not os.path.isabs(path):
            path = os.path.join(payload.get("cwd") or os.getcwd(), path)
        path = os.path.normpath(path)
        twin = stored_twin(path)
    except Exception:
        return 0  # never block on a payload or a disk this hook cannot read

    if twin is None:
        return 0

    existing = os.path.join(os.path.dirname(path), twin)
    print(
        "BLOCKED (case-collision-guard): this path names an existing file in "
        "another letter case.\n\n"
        f"  you asked for:  {path}\n"
        f"  already there:  {existing}\n\n"
        "This disk ignores letter case, so both names are ONE file. A Write "
        "here replaces the existing file. An Edit here changes it.\n\n"
        f"1. To change the existing file, use its exact name: {existing}\n"
        "2. To make a NEW file, pick a name that differs by more than letter "
        "case (add or change a word).\n\n"
        "There is no in-band override. Do not write the file through Bash to "
        "get past this guard: the disk replaces the existing file there too.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
