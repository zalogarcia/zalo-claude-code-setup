#!/usr/bin/env python3
"""run-timeout.py: GNU `timeout DURATION COMMAND [ARG]...` for a Mac, which ships neither
`timeout` nor `gtimeout`.

Usage: python3 ~/.claude/scripts/run-timeout.py DURATION COMMAND [ARG]...

The shell-mechanics-guard hook points `timeout N cmd` here. It keeps GNU timeout's contract:
  - DURATION is a number with an optional s, m, h or d suffix; fractions work; 0 means no limit.
  - COMMAND runs in its own process group. At the deadline the WHOLE group gets SIGTERM, then
    SIGKILL 5 s later if anything is left, and run-timeout exits 124.
  - Otherwise the exit status is COMMAND's own (128 + N when a signal N ended it).
  - 125: run-timeout itself failed (a bad DURATION); 126: COMMAND cannot run; 127: not found.
  - SIGINT, SIGTERM and SIGHUP sent to run-timeout are passed to the group.
Tests: python3 ~/.claude/scripts/run-timeout.test.py
"""
import os
import re
import signal
import subprocess
import sys
import time

KILL_AFTER = 5.0
UNITS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def seconds(text):
    m = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)([smhd]?)", text)
    if not m:
        raise ValueError(text)
    return float(m.group(1)) * UNITS[m.group(2)]


def signal_group(pgid, sig):
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def main(argv):
    if len(argv) < 2:
        print("usage: run-timeout.py DURATION COMMAND [ARG]...", file=sys.stderr)
        return 125
    try:
        limit = seconds(argv[0])
    except ValueError:
        print(f"run-timeout: invalid time interval {argv[0]!r}", file=sys.stderr)
        return 125
    try:
        child = subprocess.Popen(argv[1:], preexec_fn=os.setpgrp)
    except FileNotFoundError:
        print(f"run-timeout: {argv[1]}: command not found", file=sys.stderr)
        return 127
    except PermissionError:
        print(f"run-timeout: {argv[1]}: permission denied", file=sys.stderr)
        return 126
    except OSError as error:
        print(f"run-timeout: {argv[1]}: {error}", file=sys.stderr)
        return 126

    def forward(signum, _frame):
        signal_group(child.pid, signum)

    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, forward)
    try:
        code = child.wait(timeout=limit if limit > 0 else None)
        return code if code >= 0 else 128 - code
    except subprocess.TimeoutExpired:
        signal_group(child.pid, signal.SIGTERM)
        deadline = time.monotonic() + KILL_AFTER
        while time.monotonic() < deadline:
            try:
                os.killpg(child.pid, 0)
            except (ProcessLookupError, PermissionError):
                break  # the whole group is gone
            child.poll()
            time.sleep(0.05)
        else:
            signal_group(child.pid, signal.SIGKILL)
        try:
            child.wait(timeout=KILL_AFTER)
        except subprocess.TimeoutExpired:
            pass
        return 124


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
