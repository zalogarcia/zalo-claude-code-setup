#!/usr/bin/env python3
"""Run a foreground gate in one of two machine-wide slots.

Usage: python3 ~/.claude/scripts/heavy-slot.py -- <command> <args>...
The default root is /tmp/claude-heavy-slots-<uid>, independent of cwd/TMPDIR.
--root exists for isolated tests. Wait at most 300 seconds (exit 75).
Permanent slot directories and flock files avoid unlink/recreate lock races.
Owner PID and process start time distinguish dead owners from reused PIDs.
The child inherits the lock descriptor, so killing the wrapper cannot free a
slot while its gate is still running. Gates must run in the foreground.
"""
import argparse
import ctypes
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def process_start(pid):
    if sys.platform == "darwin":
        # Public libproc ABI from the macOS SDK sys/proc_info.h. This gives
        # microseconds, unlike ps lstart's second-resolution presentation.
        class BSDInfo(ctypes.Structure):
            _fields_ = [("ids", ctypes.c_uint32 * 12),
                        ("comm", ctypes.c_char * 16), ("name", ctypes.c_char * 32),
                        ("counts", ctypes.c_uint32 * 6),
                        ("seconds", ctypes.c_uint64), ("micros", ctypes.c_uint64)]
        info = BSDInfo()
        lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        size = lib.proc_pidinfo(int(pid), 3, 0, ctypes.byref(info), ctypes.sizeof(info))
        if size == ctypes.sizeof(info):
            return f"{info.seconds}.{info.micros:06d}"
        if ctypes.get_errno() in (0, 3):
            return ""
        raise OSError(ctypes.get_errno(), "cannot read process start time")
    result = subprocess.run(["ps", "-p", str(int(pid)), "-o", "lstart="],
                            capture_output=True, text=True, timeout=5)
    return result.stdout.strip() if result.returncode == 0 else ""


def acquire(root, wait):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    deadline = time.monotonic() + wait
    while True:
        for number in range(2):
            slot = root / str(number)
            slot.mkdir(mode=0o700, exist_ok=True)
            lock = (slot / "lock").open("a+")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                lock.close()
                continue
            owner_path = slot / "owner.json"
            try:
                old = json.loads(owner_path.read_text())
            except (OSError, ValueError):
                old = {}
            # A live matching owner without a lock is conservatively held.
            try:
                held = bool(old.get("pid")) and old.get("start") == process_start(old["pid"])
            except OSError:
                held = False  # a pid we may not inspect (a root daemon reused it) is no wrapper of ours
            if held:
                lock.close()
                continue
            start = process_start(os.getpid())
            if not start:
                lock.close()
                raise RuntimeError("cannot determine slot owner's process start time")
            owner_path.write_text(json.dumps({"pid": os.getpid(), "start": start}))
            return lock, owner_path
        if time.monotonic() >= deadline:
            raise TimeoutError("both heavy gate slots are busy; bounded wait expired")
        time.sleep(min(0.1, max(0, deadline - time.monotonic())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(f"/tmp/claude-heavy-slots-{os.getuid()}"))
    parser.add_argument("--wait", type=float, default=300)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or not 0 <= args.wait <= 3600:
        parser.error("supply a command after -- and a wait from 0 to 3600 seconds")
    try:
        lock, owner_path = acquire(args.root, args.wait)
    except TimeoutError as error:
        print(f"heavy-slot: {error}", file=sys.stderr)
        return 75
    except Exception as error:
        print(f"heavy-slot: cannot acquire safely: {error}", file=sys.stderr)
        return 70
    child = None
    previous = {}
    try:
        child = subprocess.Popen(command, pass_fds=(lock.fileno(),), start_new_session=True)

        def forward(signum, _frame):
            try:
                os.killpg(child.pid, signum)
            except ProcessLookupError:
                pass

        for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            previous[signum] = signal.signal(signum, forward)
        result = child.wait()
        return result if result >= 0 else 128 - result
    except OSError as error:
        print(f"heavy-slot: cannot start command: {error}", file=sys.stderr)
        return 127
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        # Do not remove lock files/directories: waiters may already hold their inode.
        owner_path.unlink(missing_ok=True)
        lock.close()


if __name__ == "__main__":
    sys.exit(main())
