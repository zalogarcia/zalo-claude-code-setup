#!/usr/bin/env python3
"""House-pattern table tests for the heavy gate hook; no actual gates run."""
import importlib.util
import json
from pathlib import Path
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True
HOOK = Path(__file__).with_name("heavy-gate-guard.py")
spec = importlib.util.spec_from_file_location("guard", HOOK)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
PASS = FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


for command in (
    "bash scripts/check.sh", "./scripts/check.sh gateway", "npm test", "npm run build",
    "npm run test:run", "npm run test:integration", "npm run check", "npm run gates",
    "pnpm --dir apps/dashboard test", "npm --prefix apps/dashboard run build",
    "cd ~/dev/90-day-cmaa-game-app && npm run test:run", "npx vitest run",
    "npx vitest run --config vitest.integration.config.ts", "npx jest --ci",
    "pytest", "yarn build", "bun run build", "npx turbo build", "vite build",
    "CI=1 npm test", "env CI=1 npm test", "bash -lc 'npm run build'",
    "echo $(npm run build)", "bash <<'EOF'\nnpm test\nEOF",
    "npm run build > build.log 2>&1", "npm run lint && npm run build",
    "npx vitest run --maxWorkers 2", "npm run test:run -- --testTimeout 30000",
    "npx vitest run --coverage.provider v8", "npx vitest run --project unit",
    "npx vitest run --future-runner-option unit", "npm run test:run -- --project unit",
):
    check(command, guard.detect(command), True)

for command in (
    "git status", "gh pr checks 123", "curl https://example.com", "node scripts/check.mjs",
    "psql -c 'select 1'", "npm run lint", "npx tsc --noEmit", "npm run typecheck",
    "npm test -- src/foo.test.ts", "npm run test:run -- src/foo.test.tsx",
    "npx vitest run src/foo.test.ts", "npx vitest run -t example", "pytest tests/test_one.py",
    "npx jest --testNamePattern=one", "npx jest --runTestsByPath src/test.js",
    "echo 'npm run build'", "rg 'npm test' package.json",
    "cat > brief.md <<'EOF'\nnpm test\nEOF", "node -e 'console.log(\"npm test\")'",
    "npm install", "npm run test:phase2", "bash scripts/scratch-pg.test.sh",
    "python3 " + shlex.quote(guard.HELPER) + " -- /bin/zsh -c 'npm test'",
):
    check(command, guard.detect(command), False)

check("wrapper covers only its own segment", guard.detect("python3 " + shlex.quote(guard.HELPER) + " -- true; npm test"), True)
payload = {"tool_name": "Bash", "tool_input": {"command": "npm test -- --reporter=\"don't expand $X\""}}
result = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), text=True, capture_output=True)
check("real hook blocks", result.returncode, 2)
wrapped = result.stderr.splitlines()[-1]
check("suggestion retains literal shell input", shlex.split(wrapped)[-1], payload["tool_input"]["command"])
check("suggestion accepted", guard.detect(wrapped), False)
for child in ("--root /tmp/private -- npm test", "-- /bin/zsh -c 'npm test & npm test & npm test'",
              "-- /bin/zsh -c 'npm test | npm run build'"):
    data = {"tool_name": "Bash", "tool_input": {"command": "python3 " + shlex.quote(guard.HELPER) + " " + child}}
    result = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(data), text=True, capture_output=True)
    check("unsafe wrapper " + child, result.returncode, 2)
for payload in ("not JSON", "[]", "null", '{"tool_name":"Bash","tool_input":null}',
                '{"tool_name":"Bash","tool_input":{"command":7}}',
                '{"tool_name":"Read","tool_input":{"command":"npm test"}}'):
    result = subprocess.run([sys.executable, str(HOOK)], input=payload, text=True, capture_output=True)
    check("malformed/other tool fails open " + payload, result.returncode, 0)
print(f"{PASS} passed, {FAIL} failed")
sys.exit(bool(FAIL))
