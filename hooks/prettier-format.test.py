#!/usr/bin/env python3
"""Run: python3 hooks/prettier-format.test.py. Uses the real prettier in a temp git repo.

Tests the prettier-format.sh next to this file: a
tracked file whose HEAD version was never prettier-clean is left alone.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HOOK = Path(__file__).with_name("prettier-format.sh")
PASS = FAIL = 0
UGLY = "const a = {b:1}\n"
CLEAN = "const a = { b: 1 };\n"


def check(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def run(path=None, raw=None):
    data = raw if raw is not None else json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(path)}})
    p = subprocess.run(["bash", str(HOOK)], input=data, text=True, capture_output=True)
    return p.returncode, p.stderr


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


if not shutil.which("prettier"):
    print("SKIP: prettier is not installed")
    sys.exit(0)

tmp = Path(tempfile.mkdtemp(prefix="prettier-format-test-"))
repo = tmp / "repo"
(repo / "src" / "deep dir").mkdir(parents=True)
(repo / "clean.ts").write_text(CLEAN)
(repo / "legacy.ts").write_text(UGLY)
(repo / "src" / "deep dir" / "legacy two.ts").write_text(UGLY)
(repo / "src" / "ok.json").write_text('{ "a": 1 }\n')
git(repo, "init", "-q")
git(repo, "add", "-A")
git(repo, "commit", "-q", "-m", "base")

# 1. HEAD was clean, the edit made it ugly: formatted, exit 2, the re-Read notice.
(repo / "clean.ts").write_text(UGLY)
rc, err = run(repo / "clean.ts")
check("HEAD-clean file is formatted", (rc, (repo / "clean.ts").read_text()), (2, CLEAN))
check("the notice says re-Read", "re-Read before the next exact edit" in err, True)
check("the notice has no em or en dash", any(ch in err for ch in ("\u2014", "\u2013")), False)

# 2. HEAD was never clean: left alone, silent.
(repo / "legacy.ts").write_text(UGLY + "const c = {d:2}\n")
rc, err = run(repo / "legacy.ts")
check("never-formatted file is left alone", (rc, err, (repo / "legacy.ts").read_text()),
      (0, "", UGLY + "const c = {d:2}\n"))
rc, err = run(repo / "src" / "deep dir" / "legacy two.ts")
check("never-formatted file in a subdirectory with spaces is left alone",
      (rc, (repo / "src" / "deep dir" / "legacy two.ts").read_text()), (0, UGLY))

# 3. A new, untracked file: formatted (the whole file is this session's).
(repo / "src" / "new.ts").write_text(UGLY)
check("new untracked file is formatted", (run(repo / "src" / "new.ts")[0], (repo / "src" / "new.ts").read_text()), (2, CLEAN))

# 4. Outside any git repo: formatted as before.
loose = tmp / "loose"
loose.mkdir()
(loose / "x.ts").write_text(UGLY)
check("file outside git is formatted", (run(loose / "x.ts")[0], (loose / "x.ts").read_text()), (2, CLEAN))

# 5. Already clean, other types, odd input: exit 0, untouched.
check("clean file is a no-op", run(repo / "src" / "ok.json"), (0, ""))
(repo / "notes.md").write_text("#  heading\n* a\n")
check("markdown is never touched", (run(repo / "notes.md"), (repo / "notes.md").read_text()), ((0, ""), "#  heading\n* a\n"))
check("missing file exits 0", run(repo / "nope.ts"), (0, ""))
check("malformed input exits 0", run(raw="not json")[0], 0)
check("no file_path exits 0", run(raw='{"tool_input": {}}')[0], 0)

shutil.rmtree(tmp, ignore_errors=True)
print(f"{PASS} passed, {FAIL} failed")
sys.exit(bool(FAIL))
