#!/usr/bin/env python3
"""Test suite for npm-install-guard.py.

Run: python3 ~/.claude/hooks/npm-install-guard.test.py

If you change the guard, this must stay green. The guard is deny-by-default on
a security boundary, so both directions matter: a false allow silently reopens
the hole, a false block strands every agent that legitimately runs `npm ci`.

No network: `age_days` is stubbed per-case.
"""

import importlib.util
import io
import json
import os
import sys
import tempfile

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "npm-install-guard.py")
spec = importlib.util.spec_from_file_location("npm_install_guard", HOOK)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

PASS, FAIL = 0, 0
FAILURES = []


def run(command, cwd=".", tool="Bash", age=(400.0, "1.0.0"), raw=None):
    """Invoke the guard's main() with a synthetic payload. Returns exit code."""
    payload = raw if raw is not None else json.dumps(
        {"tool_name": tool, "tool_input": {"command": command}, "cwd": cwd}
    )
    old_stdin, old_stderr, old_age = sys.stdin, sys.stderr, guard.age_days
    sys.stdin = io.StringIO(payload)
    sys.stderr = io.StringIO()
    guard.age_days = lambda name, version: age
    try:
        return guard.main()
    finally:
        sys.stdin, sys.stderr, guard.age_days = old_stdin, old_stderr, old_age


def check(label, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
    else:
        FAIL += 1
        verb = {0: "ALLOW", 2: "BLOCK"}
        FAILURES.append(f"  {label}\n    wanted {verb.get(want)}, got {verb.get(got)}")


# --- fixtures ---------------------------------------------------------------
tmp = tempfile.mkdtemp(prefix="npm-guard-test-")

# repo WITH a lockfile and one declared dep
locked = os.path.join(tmp, "locked")
os.makedirs(locked)
with open(os.path.join(locked, "package.json"), "w") as fh:
    json.dump({"dependencies": {"zod": "^3.0.0"}, "devDependencies": {"vitest": "^1"}}, fh)
open(os.path.join(locked, "package-lock.json"), "w").write("{}")

# repo WITHOUT a lockfile
fresh = os.path.join(tmp, "fresh")
os.makedirs(fresh)
with open(os.path.join(fresh, "package.json"), "w") as fh:
    json.dump({"dependencies": {"zod": "^3.0.0"}}, fh)

# a directory with no package.json at all
bare = os.path.join(tmp, "bare")
os.makedirs(bare)

OLD = (400.0, "3.22.4")  # comfortably past the cooldown
NEW = (0.4, "6.0.0")  # the keyv-6.0.0 shape: hours old

# --- allow: non-install commands --------------------------------------------
check("npm ci", run("npm ci", locked), 0)
check("npm ci --omit=dev", run("npm ci --omit=dev", locked), 0)
check("npm run build", run("npm run build", locked), 0)
check("npm test", run("npm test", locked), 0)
check("npm rebuild sharp", run("npm rebuild sharp", locked), 0)
check("npm ls keyv", run("npm ls keyv", locked), 0)
check("npm view keyv time", run("npm view keyv time", locked), 0)
check("npm uninstall zod", run("npm uninstall zod", locked), 0)
check("npx tsx (documented gap)", run("npx tsx script.ts", locked), 0)
check("unrelated command", run("git status", locked), 0)

# --- allow: safe installs ---------------------------------------------------
check("bare install, no lockfile", run("npm install", fresh), 0)
check("bare install, no package.json", run("npm install", bare), 0)
check("existing dep, past cooldown", run("npm install zod", locked, age=OLD), 0)
check("existing devDep, past cooldown", run("npm install vitest", locked, age=OLD), 0)
check("raise the cooldown floor", run("npm config set min-release-age 14", locked), 0)

# --- block: lockfile discipline ---------------------------------------------
check("bare install WITH lockfile", run("npm install", locked), 2)
check("bare `npm i` WITH lockfile", run("npm i", locked), 2)

# --- block: new dependency --------------------------------------------------
check("new dep", run("npm install left-pad", locked, age=OLD), 2)
check("new scoped dep", run("npm install @scope/thing", locked, age=OLD), 2)
check("new dep, no package.json", run("npm install left-pad", bare, age=OLD), 2)

# --- block: cooldown --------------------------------------------------------
check("existing dep, TOO FRESH", run("npm install zod", locked, age=NEW), 2)
check("existing dep, pinned fresh version", run("npm install zod@3.99.0", locked, age=NEW), 2)
check("registry lookup failed -> fail closed", run("npm install zod", locked, age=(None, None)), 2)

# --- block: privilege / weakening -------------------------------------------
check("global install", run("npm install -g npm@latest", locked), 2)
check("global install --global", run("npm install --global foo", locked), 2)
check("--ignore-scripts=false", run("npm install zod --ignore-scripts=false", locked, age=OLD), 2)
check("--min-release-age=0", run("npm install zod --min-release-age=0", locked, age=OLD), 2)
check("lower the cooldown floor", run("npm config set min-release-age 0", locked), 2)

# --- block: evasion shapes --------------------------------------------------
check("chained with &&", run("cd /tmp && npm install left-pad", locked, age=OLD), 2)
check("chained with ;", run("echo hi ; npm install left-pad", locked, age=OLD), 2)
check("bash -c wrapper", run('bash -c "npm install left-pad"', locked, age=OLD), 2)
check("sh -c wrapper", run("sh -c 'npm install left-pad'", locked, age=OLD), 2)
check("env-var prefix", run("CI=1 npm install left-pad", locked, age=OLD), 2)

# --- block: other package managers ------------------------------------------
check("yarn add", run("yarn add left-pad", locked, age=OLD), 2)
check("pnpm add", run("pnpm add left-pad", locked, age=OLD), 2)
check("bun add", run("bun add left-pad", locked, age=OLD), 2)

# --- allow: never block on junk ---------------------------------------------
check("non-Bash tool", run("npm install left-pad", locked, tool="Edit"), 0)
check("malformed payload", run(None, raw="not json at all"), 0)
check("empty command", run("", locked), 0)
check("unbalanced quotes", run('npm install "unclosed', locked, age=OLD), 2)

# --- regression: MENTIONING an install is not PERFORMING one -----------------
# False positives seen in real use. The first one:
    # the raw-text splitter cut inside the quoted grep
# pattern and read the fragment `npm i " $wf` as installing a package named `"`.
# A guard that cries wolf trains agents to route around it, so these are as
# load-bearing as the blocks below.
check(
    "grep pattern containing an install command",
    run(r'grep -h "npm install\|npm i " file.yml', locked, age=OLD),
    0,
)
check("grep -rn for npm install", run('grep -rn "npm install" .', locked, age=OLD), 0)
check("echo mentioning npm install", run('echo "run npm install first"', locked, age=OLD), 0)
check(
    "heredoc body mentioning npm install",
    run("cat > /tmp/brief.md <<'EOF'\nnpm install left-pad\nEOF", locked, age=OLD),
    0,
)
check(
    "heredoc body, real install after terminator",
    run(
        "cat > /tmp/brief.md <<'EOF'\nsome docs\nEOF\nnpm install left-pad",
        locked,
        age=OLD,
    ),
    2,
)

# --- regression: separators that must still split ----------------------------
# shlex treats "\n" as ordinary whitespace, so a multi-line script would
# otherwise collapse into one segment beginning `echo` and sail straight past.
check("newline-separated install", run("echo hi\nnpm install left-pad", locked, age=OLD), 2)
check("semicolon, no spaces", run("echo hi;npm install left-pad", locked, age=OLD), 2)
check("&& with no spaces", run("cd /tmp&&npm install left-pad", locked, age=OLD), 2)
check(
    "install on a later line of a script",
    run("set -e\ncd /tmp\nnpm install left-pad\necho done", locked, age=OLD),
    2,
)

# --- regression: cd, option values, assignment forms (public review, 2026-12-14) ---
sub = os.path.join(fresh, "web")
os.makedirs(sub, exist_ok=True)
with open(os.path.join(sub, "package.json"), "w") as fh:
    json.dump({"dependencies": {"zod": "^3.0.0"}}, fh)
open(os.path.join(sub, "package-lock.json"), "w").write("{}")
check("cd into a locked subproject, bare install", run("cd web && npm install", fresh), 2)
check("cd into a locked subproject, npm ci", run("cd web && npm ci", fresh), 0)
check("--prefix value is not the verb", run("npm --prefix web install left-pad", fresh, age=OLD), 2)
check("--prefix bare install in locked dir", run("npm --prefix web install", fresh), 2)
check("pnpm -C value is not the verb", run("pnpm -C web add left-pad", fresh, age=OLD), 2)
check("config set key=value lowers floor", run("npm config set min-release-age=1", locked), 2)
check("config set key=value raises floor", run("npm config set min-release-age=14", locked), 0)
check("config set ignore-scripts false", run("npm config set ignore-scripts false", locked), 2)
check("npm ci --ignore-scripts=false", run("npm ci --ignore-scripts=false", locked), 2)
check("--ignore-scripts false (space)", run("npm install zod --ignore-scripts false", locked, age=OLD), 2)
check("--ignore-scripts then package", run("npm install --ignore-scripts zod", locked, age=OLD), 0)
check("--location=global", run("npm install --location=global foo", locked, age=OLD), 2)

# --- regression: round 2 of the public review (2026-12-14) ---
check("cd -P into the same locked dir", run("cd -P . && npm install", locked), 2)
check("cd .. then cd - back into the locked dir", run("cd .. && cd - && npm install", locked), 2)
check("pushd web, popd, bare install in unlocked root", run("pushd web && npm ci && popd && npm install", fresh), 0)
check("pushd web, bare install there is blocked", run("pushd web && npm install", fresh), 2)
check("--no-ignore-scripts", run("npm install --no-ignore-scripts zod", locked, age=OLD), 2)
check("npm set alias lowers floor", run("npm set min-release-age 1", locked), 2)
check("npm config delete min-release-age", run("npm config delete min-release-age", locked), 2)
check("npm config delete something else", run("npm config delete color", locked), 0)
check("npm_config_ignore_scripts=false prefix", run("npm_config_ignore_scripts=false npm ci", locked), 2)
check("npm_config_min_release_age=0 prefix", run("npm_config_min_release_age=0 npm install zod", locked, age=OLD), 2)
check("unrelated env prefix still fine", run("CI=1 npm ci", locked), 0)

# --- regression: round 3 of the public review (2026-12-14) ---
check("bash -c install runs before a later cd", run('bash -c "npm install" && cd web', locked), 2)
check("a safe env value does not mask a weak flag", run("npm_config_min_release_age=30 npm install zod --min-release-age=0", locked, age=OLD), 2)
check("--ignore-scripts= (empty)", run("npm ci --ignore-scripts=", locked), 2)
check("config set ignore-scripts= (empty)", run("npm config set ignore-scripts=", locked), 2)
_real_age = guard.age_days
import subprocess as _sp
_meta = {"dist-tags": {"latest": "1.0.0", "beta": "2.0.0-beta.1"},
         "time": {"1.0.0": "2020-01-01T00:00:00Z", "2.0.0-beta.1": "2999-01-01T00:00:00Z"}}
class _P:
    returncode, stdout = 0, json.dumps(_meta).encode()
_old_run = _sp.run
_sp.run = lambda *a, **k: _P()
try:
    check("a dist-tag resolves to its own version", _real_age("zod", "beta")[1] == "2.0.0-beta.1", True)
    check("a range is not verified (fails closed)", _real_age("zod", "^1")[0] is None, True)
    check("no version means latest", _real_age("zod", None)[1] == "1.0.0", True)
finally:
    _sp.run = _old_run

check("a cd inside bash -c does not move the outer shell", run('bash -c "cd web" && npm install', locked), 2)
check("an install inside bash -c after its own cd", run('bash -c "cd web && npm install"', fresh), 2)

# --- report -----------------------------------------------------------------
total = PASS + FAIL
print(f"npm-install-guard: {PASS}/{total} passed")
if FAILURES:
    print("\nFAILURES:")
    print("\n".join(FAILURES))
sys.exit(1 if FAIL else 0)
