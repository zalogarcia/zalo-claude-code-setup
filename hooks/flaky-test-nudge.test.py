#!/usr/bin/env python3
"""Tests for flaky-test-nudge.py. Run: python3 ~/.claude/hooks/flaky-test-nudge.test.py"""
import json, os, subprocess, sys, tempfile

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flaky-test-nudge.py")
P = F = 0


def run(payload, raw=None, cwd=None):
    p = subprocess.run([sys.executable, HOOK], input=raw if raw is not None else json.dumps(payload),
                       capture_output=True, text=True, timeout=10, cwd=cwd)
    out = p.stdout.strip()
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else None
    return p.returncode, ctx, p.stderr


def check(name, cond, extra=""):
    global P, F
    if cond:
        P += 1; print("  ok   " + name)
    else:
        F += 1; print("  FAIL %s %s" % (name, extra))


def tool(name, **inp):
    return {"hook_event_name": "PostToolUse", "tool_name": name, "tool_input": inp}


T = "/tmp/nope-repo/src/billing.test.ts"

# --- sleeps in test files nudge ---
rc, c, _ = run(tool("Edit", file_path=T, old_string="x", new_string="await new Promise((r) => setTimeout(r, 500));"))
check("Edit adding a setTimeout promise sleep in a .test.ts nudges", rc == 0 and c and "sleep" in c and "billing.test.ts" in c, c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/tests/test_charge.py", old_string="a", new_string="time.sleep(2)\nassert x"))
check("time.sleep in tests/test_*.py nudges", c and "time.sleep(2)" in c, c)
rc, c, _ = run(tool("Write", file_path="/tmp/nope/e2e/login.spec.ts", content="await page.waitForTimeout(3000);"))
check("Write of a spec with waitForTimeout nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/hooks/x-guard.test.py", old_string="a", new_string="    asyncio.sleep(1.5)"))
check("asyncio.sleep in a .test.py nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/scripts/run.test.sh", old_string="a", new_string="sleep 3\ncurl x"))
check("shell sleep 3 in a .test.sh nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/pkg/queue_test.go", old_string="a", new_string="time.Sleep(100 * time.Millisecond)"))
check("Go time.Sleep in _test.go nudges", bool(c), c)

# --- retries and reruns nudge ---
rc, c, _ = run(tool("Edit", file_path=T, old_string="it('a', () => {", new_string="it('a', { retry: 3 }, () => {"))
check("a vitest per test retry option nudges", c and "retr" in c, c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/vitest.config.ts", old_string="test: {", new_string="test: {\n    retry: 2,"))
check("retry in vitest.config.ts nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/playwright.config.ts", old_string="a", new_string="retries: process.env.CI ? 2 : 0,"))
check("retries in playwright.config.ts nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/src/a.spec.js", old_string="a", new_string="jest.retryTimes(3)"))
check("jest.retryTimes nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/tests/test_a.py", old_string="a", new_string="@pytest.mark.flaky(reruns=3)\ndef test_a():"))
check("pytest.mark.flaky nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/tests/test_a.py", old_string="a", new_string="for attempt in range(5):\n    try:\n        run()\n        break\n    except AssertionError:\n        pass"))
check("a retry loop in a test nudges", bool(c), c)
rc, c, _ = run(tool("MultiEdit", file_path=T, edits=[{"old_string": "a", "new_string": "b"},
                                                     {"old_string": "c", "new_string": "await sleep(200)"}]))
check("MultiEdit adding a sleep in its second edit nudges", bool(c), c)

# --- silent cases ---
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/src/billing.ts", old_string="a", new_string="await new Promise((r) => setTimeout(r, 500));"))
check("a sleep in NON test code is silent", c is None, c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="time.sleep(1)\nfoo", new_string="time.sleep(1)\nbar"))
check("an Edit that keeps an existing sleep (not new) is silent", c is None, c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="await sleep(200)", new_string="await vi.advanceTimersByTimeAsync(200)"))
check("replacing a sleep with fake timers is silent", c is None, c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a", new_string="expect(retryCount).toBe(3); // the code under test retries"))
check("a test ABOUT retry logic (no retry option) is silent", c is None, c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a", new_string="setTimeout(cb, 1000); vi.runAllTimers();"))
check("a bare setTimeout under test (no Promise wait) is silent", c is None, c)
rc, c, _ = run(tool("Bash", command="sleep 3 && npm test"))
check("a Bash call is silent (edits only)", c is None, c)
rc, c, _ = run(tool("Read", file_path=T))
check("a Read is silent", c is None, c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/docs/testing.md", old_string="a", new_string="never use time.sleep(1) in tests"))
check("a Markdown file is silent", c is None, c)

# --- Write compares against the committed copy, so rewriting an old sleep is silent ---
with tempfile.TemporaryDirectory() as d:
    subprocess.run(["git", "init", "-q", d], check=True)
    f = os.path.join(d, "a.test.py")
    with open(f, "w") as fh:
        fh.write("import time\ntime.sleep(1)\n")
    subprocess.run(["git", "-C", d, "add", "a.test.py"], check=True)
    subprocess.run(["git", "-C", d, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], check=True)
    rc, c, _ = run(tool("Write", file_path=f, content="import time\ntime.sleep(1)\nprint(2)\n"))
    check("Write that keeps the committed sleep is silent", c is None, c)
    rc, c, _ = run(tool("Write", file_path=f, content="import time\ntime.sleep(1)\ntime.sleep(5)\n"))
    check("Write that adds a second sleep nudges", bool(c), c)

# --- more shapes ---
poll = "deadline = time.monotonic() + 5\nwhile time.monotonic() < deadline:\n    if ready():\n        break\n    time.sleep(0.05)"
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/tests/test_q.py", old_string="a", new_string=poll))
check("a sleep inside a deadline poll still nudges, and the message names that case as the fix",
      bool(c) and "short tick of such a loop" in c, c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a",
                    new_string="const end = Date.now() + 5000;\nwhile (Date.now() < end && !ready()) {\n  await new Promise((r) => setTimeout(r, 50));\n}"))
check("a JS poll loop sleep nudges with the same note", bool(c) and "ignore this" in c, c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/tests/test_q.py", old_string="a",
                    new_string="client = make(timeout=5)\nrun()\ntime.sleep(2)\nassert done()"))
check("a fixed sleep after a timeout setting but no loop still nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a",
                    new_string="const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });"))
check("retry: false (React Query test setup) is silent", c is None, c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a", new_string="await api.get('/x', { retry: false });"))
check("a retry: false request option is silent", c is None, c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a", new_string="const client = createClient({ retries: 3 });"))
check("a retries option passed to the code under test is silent", c is None, c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/playwright.config.ts", old_string="a", new_string="retries: 0,"))
check("retries: 0 in a config is silent", c is None, c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a",
                    new_string="test.describe.configure({ mode: 'serial', retries: 2 });"))
check("describe.configure retries in a test file nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a",
                    new_string="vi.useFakeTimers();\nconst p = new Promise((r) => setTimeout(r, 1000));\nvi.advanceTimersByTime(1000);\nawait p;"))
check("a Promise setTimeout under fake timers is silent (the exemption is built)", c is None, c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a", new_string="await new Promise<void>((r) => setTimeout(r, 500));"))
check("a Promise<void> generic sleep nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a", new_string="await new Promise((r) => { setTimeout(r, 500); });"))
check("a block body Promise sleep nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/pyproject.toml", old_string="a", new_string='addopts = "--reruns 3"'))
check("--reruns in pyproject.toml addopts nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/vite.config.ts", old_string="a", new_string="test: { retry: 2 },"))
check("a retry key in vite.config.ts nudges", bool(c), c)
rc, c, _ = run(tool("Edit", file_path="/tmp/nope/e2e/login.spec.ts", old_string="a", new_string="await page.waitForTimeout(3000);"))
check("waitForTimeout still nudges (its own name does not count as a deadline)", bool(c), c)

# --- shapes that must not be missed ---
for name, fp, txt in (
    ("a Playwright waitForTimeout next to a goto timeout",
     "/tmp/nope/e2e/login.spec.ts", "test('login for admin', async ({ page }) => {\n  await page.goto('/', { timeout: 30000 });\n  await page.waitForTimeout(3000);\n});"),
    ("a sleep under a test title holding 'for' and 'timeout'", T,
     "it(\"shows a toast for a timeout\", async () => {\n  render(<App />);\n  await sleep(500);\n});"),
    ("a fixed sleep after a for loop with timeout=5", "/tmp/nope/tests/test_q.py",
     "for job in jobs:\n    client.post(\"/jobs\", json=job, timeout=5)\ntime.sleep(2)\nassert done()"),
    ("a fixed sleep in a test with a timeout fixture", "/tmp/nope/tests/test_q.py",
     "def test_worker(client, timeout):\n    start()\n    time.sleep(2)  # wait for the worker"),
    ("a Promise sleep after a setup loop and a request timeout", T,
     "for (const r of rows) await seed(r);\nawait api.get('/x', { timeout: 5000 });\nawait new Promise((r) => setTimeout(r, 2000));"),
    ("a fixed sleep in the next test after a real poll", "/tmp/nope/tests/test_q.py",
     "def test_a():\n    deadline = time.monotonic() + 5\n    while time.monotonic() < deadline:\n        time.sleep(0.05)\n\ndef test_b():\n    time.sleep(3)"),
):
    rc, c, _ = run(tool("Edit", file_path=fp, old_string="a", new_string=txt))
    check("nudges: " + name, bool(c), c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a",
                    new_string="beforeEach(() => vi.useFakeTimers());\nafterEach(() => vi.useRealTimers());\nit('x', async () => {\n  await new Promise((r) => setTimeout(r, 2000));\n});"))
check("fake timers turned off again in the same edit do not silence a Promise sleep", bool(c), c)
with tempfile.TemporaryDirectory() as d:
    f = os.path.join(d, "b.test.ts")
    with open(f, "w") as fh:
        fh.write("beforeEach(() => vi.useFakeTimers());\n")
    rc, c, _ = run(tool("Edit", file_path=f, old_string="a",
                        new_string="it('real timers test', async () => {\n  await new Promise((r) => setTimeout(r, 2000));\n});"))
    check("fake timers elsewhere in the file do not silence a Promise sleep in a new test", bool(c), c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a",
                    new_string="test(\n  \"the checkout total updates after the coupon is applied\",\n  { retry: 3 },\n  async () => {\n    expect(1).toBe(1);\n  },\n);"))
check("a runner retry option broken over lines by Prettier nudges", bool(c) and "retry" in c, c)
rc, c, _ = run(tool("Edit", file_path=T, old_string="a",
                    new_string="test(\"x\", { timeout: 9000 }, async () => {\n  await api.get('/x', { retry: false });\n});"))
check("a test option object without retry, then retry: false in the body, is silent", c is None, c)

# --- never blocks, fails open ---
rc, c, err = run(None, raw="not json")
check("garbage stdin exits 0 silently", rc == 0 and c is None and not err, err)
rc, c, err = run(None, raw="")
check("empty stdin exits 0", rc == 0 and c is None)
rc, c, _ = run(tool("Edit", file_path=T, old_string=None, new_string=None))
check("null strings exit 0", rc == 0)

print("\n%d passed, %d failed" % (P, F))
sys.exit(1 if F else 0)
