#!/usr/bin/env python3
"""Tests for case-collision-guard.py. Run: python3 case-collision-guard.test.py

Every case runs the real hook as a subprocess against a temp folder, so the
answer comes from the disk the suite runs on. On a disk that keeps letter case
apart the collision cases cannot happen and are counted as skipped.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "case-collision-guard.py")
ALLOW, BLOCK = 0, 2
passed = failed = skipped = 0


def run(payload, raw=False):
    p = subprocess.run(
        [sys.executable, HOOK],
        input=payload if raw else json.dumps(payload),
        capture_output=True,
        text=True,
    )
    return p.returncode, p.stderr


def check(label, payload, expected, expect_in_stderr=None, raw=False):
    global passed, failed
    code, err = run(payload, raw)
    ok = code == expected and (not expect_in_stderr or expect_in_stderr in err)
    if ok:
        passed += 1
        print(f"  PASS  {label}")
    else:
        failed += 1
        print(f"  FAIL  {label}: exit {code} (wanted {expected}) stderr: {err[:300]}")


def call(tool, path, cwd=None):
    payload = {"tool_name": tool, "tool_input": {"file_path": path}}
    if cwd:
        payload["cwd"] = cwd
    return payload


tmp = os.path.realpath(tempfile.mkdtemp(prefix="case-collision-"))
try:
    brief = os.path.join(tmp, "da-brand-plan-1005.md")
    plan = os.path.join(tmp, "da-brand-PLAN-1005.md")
    with open(brief, "w") as fh:
        fh.write("the brief\n")
    os.mkdir(os.path.join(tmp, "docs"))
    with open(os.path.join(tmp, "docs", "notes.md"), "w") as fh:
        fh.write("notes\n")
    folds = os.path.exists(plan)  # True on a disk that ignores letter case

    print("allowed on every disk")
    check("exact name, Write", call("Write", brief), ALLOW)
    check("exact name, Edit", call("Edit", brief), ALLOW)
    check("new file", call("Write", os.path.join(tmp, "new.md")), ALLOW)
    check("new file with a distinct name", call("Write", os.path.join(tmp, "da-brand-plan-1005.PLAN.md")), ALLOW)
    check("parent folder missing", call("Write", os.path.join(tmp, "nope", "x.md")), ALLOW)
    check("folder name in another case", call("Edit", os.path.join(tmp, "DOCS", "notes.md")), ALLOW)
    check("path is a folder in another case", call("Write", os.path.join(tmp, "DOCS")), ALLOW)
    check("other tool", {"tool_name": "Bash", "tool_input": {"command": "ls"}}, ALLOW)
    check("no file_path", {"tool_name": "Write", "tool_input": {}}, ALLOW)
    check("file_path not a string", call("Write", 7), ALLOW)
    check("payload is a list", [], ALLOW)
    check("payload is not JSON", "not json", ALLOW, raw=True)

    # A name that differs only by unicode form is the same file on this disk
    # and the same NAME to a person, so it must pass.
    composed = unicodedata.normalize("NFC", "café.md")
    with open(os.path.join(tmp, composed), "w") as fh:
        fh.write("x\n")
    check("unicode form only", call("Edit", os.path.join(tmp, unicodedata.normalize("NFD", composed))), ALLOW)

    print("the collision (needs a disk that ignores letter case)")
    if not folds:
        skipped = 6
        print("  SKIP  this disk keeps letter case apart: 6 cases skipped")
        check("other case is a NEW file here", call("Write", plan), ALLOW)
    else:
        check("Write in another case", call("Write", plan), BLOCK, "da-brand-plan-1005.md")
        check("Edit in another case", call("Edit", plan), BLOCK, "use its exact name")
        check("MultiEdit in another case", call("MultiEdit", plan), BLOCK)
        check("relative path with cwd", call("Write", "da-brand-PLAN-1005.md", cwd=tmp), BLOCK)
        check("extension in another case", call("Write", os.path.join(tmp, "da-brand-plan-1005.MD")), BLOCK)
        with open(brief) as fh:
            content = fh.read()
        if content == "the brief\n" and "da-brand-plan-1005.md" in os.listdir(tmp):
            passed += 1
            print("  PASS  the hook itself changed nothing on disk")
        else:
            failed += 1
            print("  FAIL  the existing file or its name changed")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{passed} passed, {failed} failed, {skipped} skipped")
sys.exit(1 if failed else 0)
