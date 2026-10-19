#!/usr/bin/env python3
"""Real concurrent children, isolated state inside this worktree."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).with_name("heavy-slot.py")
spec = importlib.util.spec_from_file_location("slots", SCRIPT)
slots = importlib.util.module_from_spec(spec)
spec.loader.exec_module(slots)
PASS = FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def wait_for(path):
    deadline = time.monotonic() + 8
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    if not path.exists():
        raise RuntimeError(f"child did not signal ready: {path}")


with tempfile.TemporaryDirectory(prefix=".heavy-slot-test-", dir=SCRIPT.parent.parent) as tmp:
    root = Path(tmp)
    state = root / "slots"
    processes = []

    def run(command, wait="3"):
        proc = subprocess.Popen([sys.executable, str(SCRIPT), "--root", str(state), "--wait", wait, "--", *command],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        processes.append(proc)
        return proc

    def sleeper(name):
        ready, release = root / (name + ".ready"), root / (name + ".release")
        source = "import pathlib,time; pathlib.Path(" + repr(str(ready)) + ").touch(); "
        source += "exec(\"while not pathlib.Path(" + repr(str(release)) + ").exists(): time.sleep(0.02)\")"
        return run([sys.executable, "-c", source]), ready, release

    try:
        first, ready1, release1 = sleeper("one")
        second, ready2, release2 = sleeper("two")
        wait_for(ready1)
        wait_for(ready2)
        third, ready3, release3 = sleeper("three")
        time.sleep(0.25)
        check("third gate waits while both slots occupied", ready3.exists(), False)
        check("third is still waiting", third.poll(), None)
        timed = run([sys.executable, "-c", "pass"], "0.1")
        _, err = timed.communicate(timeout=5)
        check("bounded wait returns 75", timed.returncode, 75)
        check("bounded wait explains busy slots", "both heavy gate slots" in err, True)
        release1.touch()
        first.communicate(timeout=5)
        wait_for(ready3)
        check("third enters after a slot frees", ready3.exists(), True)
        release2.touch()
        release3.touch()
        second.communicate(timeout=5)
        third.communicate(timeout=5)
        check("all concurrent gates exit cleanly", [p.returncode for p in (first, second, third)], [0, 0, 0])
        # PID reuse: same live PID but an obsolete start time must not hold a slot.
        for number in range(2):
            (state / str(number) / "owner.json").write_text(json.dumps({"pid": os.getpid(), "start": "old incarnation"}))
        stale = run([sys.executable, "-c", "pass"], "0")
        stale.communicate(timeout=5)
        check("stale PID/start owners reclaimed", stale.returncode, 0)
        for number in range(2):
            (state / str(number) / "owner.json").write_text(json.dumps({"pid": 99999999, "start": "dead"}))
        dead = run([sys.executable, "-c", "pass"], "0")
        dead.communicate(timeout=5)
        check("dead PID reclaimed", dead.returncode, 0)
        # A stale owner pid now held by a root process (launchd, pid 1) cannot be inspected:
        # that is no wrapper of ours, so the slot is reclaimed instead of every gate exiting 70.
        for number in range(2):
            (state / str(number) / "owner.json").write_text(json.dumps({"pid": 1, "start": "a wrapper long gone"}))
        rooted = run([sys.executable, "-c", "pass"], "0")
        rooted.communicate(timeout=5)
        check("root-owned reused PID reclaimed", rooted.returncode, 0)
        failed = run([sys.executable, "-c", "raise SystemExit(23)"])
        failed.communicate(timeout=5)
        check("child failure propagated", failed.returncode, 23)
        bad = run([str(root / "missing-command")])
        bad.communicate(timeout=5)
        check("missing command reports 127", bad.returncode, 127)
        # SIGKILL the wrapper while its child still owns the inherited lock.
        first, ready1, release1 = sleeper("orphan")
        second, ready2, release2 = sleeper("other")
        wait_for(ready1)
        wait_for(ready2)
        first.kill()
        first.wait(timeout=5)
        blocked = run([sys.executable, "-c", "pass"], "0.1")
        blocked.communicate(timeout=5)
        check("killed wrapper does not free a running child slot", blocked.returncode, 75)
        release1.touch()
        release2.touch()
        first.communicate(timeout=5)
        second.communicate(timeout=5)
        recovered = run([sys.executable, "-c", "pass"])
        recovered.communicate(timeout=5)
        check("orphan slot reclaimed after child exits", recovered.returncode, 0)
    finally:
        for path in root.glob("*.ready"):
            path.with_suffix(".release").touch()
        for proc in processes:
            if proc.poll() is None:
                proc.terminate()
                proc.communicate(timeout=5)
print(f"{PASS} passed, {FAIL} failed")
sys.exit(bool(FAIL))
