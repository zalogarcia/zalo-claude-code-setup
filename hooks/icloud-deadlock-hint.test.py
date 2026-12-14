#!/usr/bin/env python3
"""Tests for icloud-deadlock-hint.py. Run: python3 icloud-deadlock-hint.test.py

The error texts are the shapes seen in real transcripts (md5, ugrep, cat, the
Python errno, the Node EDEADLK form the Read tool reports).
"""

import json
import os
import subprocess
import sys
import tempfile

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icloud-deadlock-hint.py")
TMP = tempfile.mkdtemp(prefix="icloud-hint-test-")
ENV = dict(os.environ, ICLOUD_HINT_LOG=os.path.join(TMP, "hint.log"))
DOC = "/Users/alex/Documents/Claude Artifacts/project-v2/my notes.md"
passed = failed = 0


def run(payload, raw=False):
    p = subprocess.run([sys.executable, HOOK], input=payload if raw else json.dumps(payload),
                       capture_output=True, text=True, env=ENV)
    return p.returncode, p.stdout


def bash_ok(stdout, stderr=""):
    return {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "x"},
            "tool_response": {"stdout": stdout, "stderr": stderr, "interrupted": False}}


def bash_fail(error):
    return {"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "tool_input": {"command": "x"},
            "error": error}


def ctx(res):
    code, out = res
    if code != 0 or not out.strip():
        return ""
    return json.loads(out)["hookSpecificOutput"]["additionalContext"]


def check(label, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("  PASS  " + label)
    else:
        failed += 1
        print("  FAIL  %s %s" % (label, str(detail)[:400]))


c = ctx(run(bash_ok("---\nmd5: %s: Resource deadlock avoided\nugrep: warning: cannot read %s: Resource deadlock avoided" % (DOC, DOC))))
check("md5 and ugrep forms give the hint", "brctl download" in c, c)
check("the folder form comes first, quoted for spaces",
      "(cd '/Users/alex/Documents/Claude Artifacts/project-v2' && brctl download .)" in c, c)
check("the per file form names the file, quoted", "brctl download '%s'" % DOC in c, c)
check("the dataless check is there", "ls -lO" in c and "dataless" in c, c)
check("the count warning is there", "count the files you actually opened" in c, c)
check("the same file twice is listed once", c.count("brctl download '%s'" % DOC) == 1, c)

c = ctx(run(bash_fail("Exit code 1\ncat: /Users/alex/Documents/My Videos/Daily/nightly-run.md: Resource deadlock avoided")))
check("a failing cat on the failure rail gives the hint", "nightly-run.md" in c, c)
check("the hint goes out on the PostToolUseFailure rail",
      json.loads(run(bash_fail("cat: /Users/a/Documents/x.md: Resource deadlock avoided"))[1])["hookSpecificOutput"]["hookEventName"]
      == "PostToolUseFailure")

c = ctx(run(bash_ok("", "Traceback...\nOSError: [Errno 11] Resource deadlock avoided: '/Users/alex/Documents/Work/x/report.md'")))
check("the Python errno form gives the path", "report.md" in c, c)

c = ctx(run({"hook_event_name": "PostToolUseFailure", "tool_name": "Read",
             "tool_input": {"file_path": "/Users/alex/Documents/Big Project/04-pipeline.json"},
             "error": "EDEADLK: unknown error, read"}))
check("a Read failure uses the Read tool's own path", "04-pipeline.json" in c and "Big Project" in c, c)

c = ctx(run(bash_ok("grep: some file: Resource deadlock avoided")))
check("no absolute path still gives the generic steps", "brctl download" in c and "<the file>" in c, c)

check("ordinary output is quiet", run(bash_ok("all good\n")) == (0, ""))
# the words in ordinary text are not the error
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icloud-deadlock-hint.py")).read()
check("a successful Read of a file that names the error is quiet",
      run({"hook_event_name": "PostToolUse", "tool_name": "Read", "tool_input": {"file_path": "/x/icloud-deadlock-hint.py"},
           "tool_response": {"type": "text", "file": {"filePath": "/x/icloud-deadlock-hint.py", "content": SRC}}}) == (0, ""))
check("cat or grep of code that names the error is quiet", run(bash_ok(SRC + "\nEDEADLK or Resource deadlock avoided, see the memory")) == (0, ""))
c = ctx(run(bash_ok("logs/run.log:12: cat: /Users/a/Documents/x.md: Resource deadlock avoided")))
check("a log line that holds the real error still gives the hint", "x.md" in c, c)
c = ctx(run(bash_ok("", "rg: /Users/a/Documents/y.md: Resource deadlock avoided (os error 11)")))
check("the ripgrep form (os error 11) gives the hint", "y.md" in c, c)
# the shapes tools really print
c = ctx(run(bash_ok("pitch.png: ERROR: cannot read `pitch.png' (Resource deadlock avoided)")))
check("the file utility form gives the hint", "brctl download" in c, c)
c = ctx(run(bash_ok("", "ERROR: cannot read config.md in /Users/a/Documents/Proj (Resource deadlock avoided)")))
check("a cannot read ... (Resource deadlock avoided) line gives the hint", "brctl download" in c, c)
c = ctx(run(bash_ok("", "node:fs:1: Error: EDEADLK: unknown error, open '/Users/a/Documents/z.md'")))
check("the libuv form with another message gives the path", "z.md" in c, c)
c = ctx(run({"hook_event_name": "PostToolUseFailure", "tool_name": "Read",
             "tool_input": {"file_path": "/Users/a/Documents/q.md"}, "error": "Resource deadlock avoided"}))
check("a Read error with the words in any form gives the hint", "q.md" in c, c)
check("a non Read or Bash tool is ignored", run({"tool_name": "Write", "tool_response": "Resource deadlock avoided"}) == (0, ""))
check("malformed payload is allowed", run("{nope", raw=True)[0] == 0)
check("the error is logged", "hook error" in open(ENV["ICLOUD_HINT_LOG"]).read())

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
