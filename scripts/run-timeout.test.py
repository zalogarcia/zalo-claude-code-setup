#!/usr/bin/env python3
"""Tests for run-timeout.py: real processes, bounded by their own deadlines."""
from pathlib import Path
import subprocess
import sys
import time

SCRIPT = str(Path(__file__).with_name("run-timeout.py"))
PASS = FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def sh(script, limit=60):
    t0 = time.monotonic()
    p = subprocess.run(["/bin/zsh", "-c", script], capture_output=True, text=True, timeout=limit)
    return p.returncode, p.stdout, p.stderr, time.monotonic() - t0


RT = f"python3 {SCRIPT}"
rc, out, _, took = sh(f"{RT} 1 sleep 30; echo EXIT=$?")
check("a slow command is ended at the deadline with 124", (out.strip(), took < 15), ("EXIT=124", True))
rc, out, _, took = sh(f"{RT} 1 sh -c 'sleep 30 & sleep 30; wait' | cat; echo EXIT=$?")
check("the whole group ends, so a pipe it feeds closes too", (out.strip(), took < 15), ("EXIT=0", True))
rc, out, _, _ = sh(f"{RT} 1 sh -c 'sleep 30 & echo $! > /tmp/rt-test-$$.pid; sleep 30'; kill -0 $(cat /tmp/rt-test-$$.pid) 2>/dev/null && echo ALIVE || echo GONE; rm -f /tmp/rt-test-$$.pid")
check("a background child of the command is ended too", out.strip(), "GONE")
rc, out, _, _ = sh(f"{RT} 5 sh -c 'exit 7'; echo EXIT=$?")
check("the command's own exit code passes through", out.strip(), "EXIT=7")
rc, out, _, _ = sh(f"{RT} 0 sh -c 'sleep 1.2; echo done'; echo EXIT=$?")
check("0 means no limit", out.split(), ["done", "EXIT=0"])
rc, out, _, took = sh(f"{RT} 0.5s sleep 30; echo EXIT=$?")
check("a fractional duration with a suffix", (out.strip(), took < 15), ("EXIT=124", True))
rc, out, _, _ = sh(f"{RT} 1m sh -c 'echo quick'; echo EXIT=$?")
check("a minutes suffix leaves a quick command alone", out.split(), ["quick", "EXIT=0"])
rc, out, err, _ = sh(f"{RT} 5x true; echo EXIT=$?")
check("a bad duration is 125", (out.strip(), "invalid time interval" in err), ("EXIT=125", True))
rc, out, _, _ = sh(f"{RT} 5 /nonexistent-rt-cmd; echo EXIT=$?")
check("a missing command is 127", out.strip(), "EXIT=127")
rc, out, _, _ = sh(f"{RT} 5 sh -c 'kill -TERM $$'; echo EXIT=$?")
check("a command ended by a signal reports 128 + N", out.strip(), "EXIT=143")
rc, out, _, _ = sh(f"{RT} 2 sh -c 'trap \"\" TERM; sleep 30'; echo EXIT=$?", limit=40)
check("a command that ignores SIGTERM is killed after the grace", out.strip(), "EXIT=124")
print(f"{PASS} passed, {FAIL} failed")
sys.exit(bool(FAIL))
