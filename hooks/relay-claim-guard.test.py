#!/usr/bin/env python3
"""Run: python3 hooks/relay-claim-guard.test.py. No live writes."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PATH = Path(__file__).with_name("relay-claim-guard.py")
spec = importlib.util.spec_from_file_location("guard", PATH)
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


def msg(kind, content):
    return {"type": kind, "message": {"content": content}}


REPORT = msg("user", "[Report from your own background worker bg2] shipped and verified")


def call(name, inp, error=False, content="ok"):
    return [msg("assistant", [{"type": "tool_use", "id": "t1", "name": name, "input": inp}]),
            msg("user", [{"type": "tool_result", "tool_use_id": "t1", "is_error": error, "content": content}])]


def evaluate(final="Shipped and live.", reads=None, report=REPORT):
    return bool(guard.evaluate([report] + (reads or []) + [msg("assistant", final)]))


for claim in ("Shipped.", "It is live.", "Deployed.", "Verified.", "Fixed.", "Proven.",
              "The card is filed: 8 touches.", "Xavier can buy one now.", "It is on by default.", "It is not blocked.", "112 tests passed."):
    check("claim " + claim, evaluate(claim), True)
for text in ("The worker reports it shipped.", "According to the worker, 112 tests passed.",
             "It is not verified.", "It was never deployed.", "I will check it before it is live.", "I am checking the report."):
    check("quiet " + text, evaluate(text), False)
check("label only covers its sentence", evaluate("The worker reports it shipped. It is live."), True)
check("no report and ordinary answer", evaluate(report=msg("user", "status?")), False)
check("worker named but no report in this turn", evaluate("The worker finished. It is live.", report=msg("user", "status?")), False)
for text in ("Handed to a background worker (bg4). 3 tests to fix, I will report back.",
             "Done: a worker is on it.\n40 files in scope.", "## Shipped and verified today, after 2 PM"):
    check("no report in turn, quiet: " + text.splitlines()[0], evaluate(text, report=msg("user", "status?")), False)
for text in ("The proof uses at most 2 test calls on zalo-test.", "I counted the 5 rows in the sent log myself.",
             "3 tests to fix, then I report back.", "40 files in scope."):
    check("bare count after a report, quiet: " + text, evaluate(text), False)
for text in ("48 tests passed.", "5 of 5 checks passed.", "12 rows updated.", "3 files were changed."):
    check("count with a result verb after a report: " + text, evaluate(text), True)
for command in ("curl -fsS https://example.com/health", "gh pr view 12 --json state", "aws ecs describe-services --cluster dev", "git -C /repo log -1", "cat /repo/dist/manifest.json", "psql -c 'SELECT count(*) FROM tenants'"):
    check("successful read " + command, evaluate(reads=call("Bash", {"command": command})), False)
for name, inp in (("mcp__supabase__execute_sql", {"query": "SELECT id FROM tenants"}),
                  ("mcp__supabase__query_logs", {}), ("Read", {"file_path": "/repo/dist/manifest.json"})):
    check("read " + name, evaluate(reads=call(name, inp)), False)
for command in ("echo 'curl https://example.com'", "cat /repo/worker.draft.md", "cat /repo/report.md", "gh pr merge 12", "git push origin dev", "aws ecs update-service --cluster dev", "npm test", "curl -X POST https://example.com", "psql -c 'DELETE FROM tenants'"):
    check("not read " + command, evaluate(reads=call("Bash", {"command": command})), True)
for command in ("cat > /repo/probe.sh <<'EOF'\ncurl https://example.com\nEOF",
                "python3 - <<'PY'\nprint('curl https://example.com')\nPY",
                "cat /dev/null", "cat /dev/../dev/null", "cat - > /repo/artifact.json",
                "cat > /repo/artifact.json", "curl --data=x https://example.com",
                "curl --data-binary=@file https://example.com", "curl -dfoo https://example.com",
                "curl -fsSdfoo https://example.com", "curl -Ffile=@file https://example.com",
                "curl -Tfile https://example.com", "curl --request=POST https://example.com",
                "curl -XDELETE https://example.com", "curl --json='{}' https://example.com",
                "curl -Ksettings https://example.com"):
    check("write or empty read " + command, evaluate(reads=call("Bash", {"command": command})), True)
for command in ("curl --request=GET https://example.com", "curl -XGET https://example.com", "curl -I https://example.com"):
    check("explicit safe method " + command, evaluate(reads=call("Bash", {"command": command})), False)
check("Read null device", evaluate(reads=call("Read", {"file_path": "/dev/null"})), True)
check("failed tool read", evaluate(reads=call("Bash", {"command": "curl https://example.com"}, True)), True)
check("failed shell exit", evaluate(reads=call("Bash", {"command": "curl https://example.com"}, content="Exit code: 7")), True)
check("no result yet", evaluate(reads=call("Read", {"file_path": "/repo/dist/a.json"})[:1]), True)
check("old read before report", bool(guard.evaluate(call("Read", {"file_path": "/repo/dist/a.json"}) + [REPORT, msg("assistant", "It is live.")])), True)
check("tool report resets reads", evaluate(reads=call("Read", {"file_path": "/repo/dist/a.json"}) + [msg("user", [{"type": "tool_result", "content": "[Report from your own background worker bg3] done"}])]), True)
for query in ("-- schema-repo: delta-agents\nSELECT count(*) FROM tenants", "/* check */ select 1", "  -- a\n-- b\nWITH x AS (select 1) select * from x"):
    check("commented SQL read counts: " + query.splitlines()[0][:24], evaluate(reads=call("mcp__supabase__execute_sql", {"query": query})), False)
check("commented SQL write is no read", evaluate(reads=call("mcp__supabase__execute_sql", {"query": "-- fix\nUPDATE tenants SET x = 1"})), True)
check("psql commented read counts", evaluate(reads=call("Bash", {"command": "psql \"$DB\" -c '-- hint\nSELECT 1'"})), False)
check("bg.mjs ps counts as a read", evaluate(reads=call("Bash", {"command": "node ~/dev/claude-telegram-bridge/bg.mjs ps"})), False)
check("bg.mjs dispatch is no read", evaluate(reads=call("Bash", {"command": "node ~/dev/claude-telegram-bridge/bg.mjs --file /tmp/b.md"})), True)
check("the worker is live (process) stays quiet", evaluate("I checked that the worker is live."), False)
check("the worker's fix is live is still a claim", evaluate("The worker's fix is live."), True)
check("new user turn resets reads", bool(guard.evaluate([REPORT] + call("Read", {"file_path": "/repo/dist/a.json"}) + [msg("user", "[Report from your own background worker bg4] done"), msg("assistant", "The worker finished. It is live.")])), True)

with tempfile.TemporaryDirectory(dir=Path(__file__).parent.parent) as tmp:
    transcript = Path(tmp) / "transcript.jsonl"
    transcript.write_text("\n".join(json.dumps(e) for e in [REPORT, msg("assistant", "Shipped.")]))
    payload = {"transcript_path": str(transcript)}
    for name, lane, data, code in (("chat nudge", "chat", payload, 2), ("bg quiet", "bg", payload, 0),
                                   ("unscoped quiet", "", payload, 0), ("once per stop", "chat", {**payload, "stop_hook_active": True}, 0),
                                   ("bad payload", "chat", [], 0), ("missing path", "chat", {}, 0),
                                   ("unreadable transcript", "chat", {"transcript_path": str(Path(tmp) / "missing")}, 0)):
        proc = subprocess.run([sys.executable, str(PATH)], input=json.dumps(data), text=True, capture_output=True,
                              env={**os.environ, "LEASH_LANE": lane})
        check(name, proc.returncode, code)
    proc = subprocess.run([sys.executable, str(PATH)], input="{", text=True, capture_output=True,
                          env={**os.environ, "LEASH_LANE": "chat"})
    check("malformed JSON fails open", proc.returncode, 0)

print(f"{PASS} passed, {FAIL} failed")
sys.exit(bool(FAIL))
