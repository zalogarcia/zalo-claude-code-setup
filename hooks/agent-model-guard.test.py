#!/usr/bin/env python3
"""Agent model guard regressions. Fixtures stay inside this worktree."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "hooks/agent-model-guard.py"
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
        print(f"FAIL {name}\n  got: {got!r}\n  want: {want!r}")


NOW = 1791900000


def iso(offset=0):
    return datetime.fromtimestamp(NOW + offset, timezone.utc).isoformat()


with tempfile.TemporaryDirectory(prefix=".agent-model-test-", dir=ROOT) as tmp:
    home = Path(tmp)
    state = home / ".claude/state/model-limits.json"
    state.parent.mkdir(parents=True)
    transcript = home / "session.jsonl"
    settings = home / ".claude/settings.json"
    settings.write_text('{"model":"opus"}')
    original_home = os.environ.get("HOME")
    os.environ["HOME"] = str(home)

    def payload(agent="qa-agent", **extra):
        return {"tool_name": "Agent", "tool_input": {"subagent_type": agent, **extra},
                "transcript_path": str(transcript)}

    def evaluate(data=None):
        return guard.evaluate(payload() if data is None else data, now=NOW, state_path=state)

    def snapshot(blocked=True, until=3600, **extra):
        # Shape confirmed against bridge/model-limits.mjs writeModelLimits.
        value = {"updatedAt": iso(), "active": "fixture@example.com",
                 "models": {"fable": {"blocked": blocked, "until": iso(until), "percent": 100}}}
        value.update(extra)
        state.write_text(json.dumps(value))

    def result(text, offset=0, tool="Agent", is_error=False, **extra):
        inputs = {
            "Read": {"file_path": "/repo/audit-report.md"},
            "Bash": {"command": "cat /repo/audit-report.md"},
            "Grep": {"pattern": "Fable", "path": "/repo/audit-report.md"},
        }
        call = {"type": "assistant", "timestamp": iso(offset - 10), "message": {
            "content": [{"type": "tool_use", "id": "agent-1", "name": tool,
                         "input": inputs.get(tool, {"subagent_type": "qa-agent",
                                    "prompt": "Review the acceptance criteria."})}]}}
        value = {"type": "user", "timestamp": iso(offset), "message": {"content": [
            {"type": "tool_result", "tool_use_id": "agent-1", "content": text,
             "is_error": is_error}]}}
        value.update(extra)
        transcript.write_text(json.dumps(call) + "\n" + json.dumps(value) + "\n")

    check("missing state and transcript", evaluate(), "")
    snapshot()
    for agent in sorted(guard.FABLE_PINNED):
        message = evaluate(payload(agent))
        check(f"{agent} held on state wall", bool(message), True)
        check(f"{agent} offers cross-family route", "cross-family Codex" in message, True)
    for model in ("opus", "fable", "sonnet"):
        check(f"explicit {model} remains deliberate", evaluate(payload(model=model)), "")
    check("Task is guarded", bool(evaluate({**payload(), "tool_name": "Task"})), True)
    check("unrelated tool", evaluate({**payload(), "tool_name": "Bash"}), "")
    check("other pinned custom agent", evaluate(payload("live-test")), "")
    check("fork unchanged", evaluate(payload("fork")), "")
    snapshot(blocked=False)
    check("false wall", evaluate(), "")
    snapshot(until=-1)
    check("expired state", evaluate(), "")
    snapshot(active=None)
    check("unattributed state", evaluate(), "")
    for raw in ("no json", "[]", "null", '{"models":null}', '{"models":{"fable":null}}'):
        state.write_text(raw)
        check(f"malformed state {raw}", evaluate(), "")
    for text in ("You've reached your Fable limit", "Fable API error 429", "Fable rate_limit exceeded"):
        result(text)
        check(f"recent tool result: {text}", bool(evaluate()), True)
    for tool in ("Agent", "Task"):
        for is_error in (False, True):
            result("You've reached your Fable limit", tool=tool, is_error=is_error)
            check(f"{tool} refusal is_error={is_error}", bool(evaluate()), True)
    for tool in ("Read", "Bash", "Grep"):
        for is_error in (False, True):
            result("Previous incident: You've reached your Fable limit", tool=tool,
                   is_error=is_error)
            check(f"{tool} quoted log is_error={is_error}", evaluate(), "")
    result("You've reached your Fable limit")
    transcript.write_text(transcript.read_text().splitlines()[1] + "\n")
    check("unattributed result in truncated tail is not wall evidence", evaluate(), "")
    result('## EXPLORATION COMPLETE\nThe proposal addresses the earlier incident: "You have reached your Fable limit". Tests pass. No active wall was found.',
           tool="Agent", is_error=False)
    check("successful agent report quoting a historical wall is quiet", evaluate(), "")
    result("You've reached your Fable limit", -18001)
    check("older than five hours", evaluate(), "")
    result("You've reached your Fable limit", 1)
    check("future timestamp", evaluate(), "")
    result("You've reached your Fable limit", timestamp="bad")
    check("invalid timestamp", evaluate(), "")
    result("Opus usage limit 429")
    check("different model wall", evaluate(), "")
    transcript.write_text(json.dumps({"type":"assistant", "timestamp":iso(), "message":{
        "content":[{"type":"text","text":"Fable API error 429"}]}}))
    check("assistant prose is not tool evidence", evaluate(), "")
    transcript.write_text(json.dumps({"type":"user", "timestamp":iso(), "message":{
        "content":"Fable API error 429"}}))
    check("user quoting wall is not tool evidence", evaluate(), "")
    transcript.write_text("broken line\n" + json.dumps({"type":"assistant", "message":{"model":"fable"}}))
    check("original builtin policy preserved", bool(evaluate(payload("Explore"))), True)
    check("builtin explicit model preserved", evaluate(payload("Explore", model="opus")), "")
    check("custom no wall remains quiet on Fable session", evaluate(), "")
    for raw in ("broken", "[]", "null", '{"tool_name":"Agent","tool_input":7}',
                '{"tool_name":"Agent","tool_input":{"subagent_type":7}}'):
        process = subprocess.run([sys.executable, str(HOOK)], input=raw, text=True, capture_output=True)
        check(f"CLI fails open {raw}", (process.returncode, process.stderr, process.stdout), (0, "", ""))
    # CLI wall timestamps must be current rather than the deterministic unit clock.
    state.write_text(json.dumps({"active":"fixture@example.com", "models":{"fable":{
        "blocked":True, "until":"2099-01-01T00:00:00Z"}}}))
    process = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload()), text=True, capture_output=True)
    check("CLI blocks with exit 2", process.returncode, 2)
    check("CLI cross-family message", "cross-family Codex" in process.stderr, True)
    check("CLI never rewrites input", process.stdout, "")
    if original_home is None:
        os.environ.pop("HOME", None)
    else:
        os.environ["HOME"] = original_home

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
