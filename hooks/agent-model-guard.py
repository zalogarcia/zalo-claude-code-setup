#!/usr/bin/env python3
"""PreToolUse guard for Agent/Task dispatches.

Mechanizes the CLAUDE.md subagent model-split policy that the 2026-07-19
weekly audit showed being skipped under momentum (12 usage-limit friction
instances across 11 sessions; Fable-bound fan-outs killed mid-wave): built-in
agent types have no definition file, so a model-less dispatch inherits the
session model — on a Fable session that silently lands the work on Fable.
Policy: built-in dispatches pass model:"opus" explicitly.

Blocks ONLY when ALL hold:
  - tool is Agent/Task and tool_input has no `model`
  - subagent_type is a built-in that inherits the session model
    (general-purpose, Explore, Plan, claude, claude-code-guide, or omitted)
  - the session model resolves to Fable (last assistant model in the
    transcript, falling back to settings.json "model"; unresolvable -> allow)

Fable-pinned custom agents without an override are held on a known Fable wall.
The wall comes from the bridge's active-account snapshot or a recent Fable
tool error in this session. No model is silently substituted. "fork" passes (inherits
by design; model overrides are ignored for forks anyway). An explicit model
param always passes — including a deliberate model:"fable".

Exit 0 = allow. Exit 2 = block (stderr is shown to Claude).
"""

import json
import os
import re
import sys
from datetime import datetime, timezone

BUILTIN_INHERITING = {
    "general-purpose",
    "explore",
    "plan",
    "claude",
    "claude-code-guide",
    "",
}
PASS_TYPES = {"fork"}
FABLE_PINNED = {"qa-agent", "brainstorm", "safe-planner", "bug-fix"}

TRANSCRIPT_TAIL_BYTES = 200_000


def timestamp(value):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.timestamp() if dt.tzinfo else None
    except (AttributeError, TypeError, ValueError):
        return None


def transcript_entries(path):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - TRANSCRIPT_TAIL_BYTES))
            lines = f.read().decode("utf-8", "replace").splitlines()
        entries = []
        for line in lines:
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    entries.append(item)
            except ValueError:
                pass
        return entries
    except (OSError, TypeError):
        return []


def fable_wall(data, now=None, state_path=None):
    """Read only the credential-free active-account wall snapshot and this tail."""
    now = datetime.now(timezone.utc).timestamp() if now is None else now
    state_path = state_path or os.path.expanduser("~/.claude/state/model-limits.json")
    try:
        with open(state_path) as f:
            state = json.load(f)
        wall = state["models"]["fable"]
        until = timestamp(wall.get("until"))
        if state.get("active") and wall.get("blocked") is True and until and until > now:
            return "the bridge active-account wall snapshot"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    calls = {}
    for item in transcript_entries(data.get("transcript_path")):
        at = timestamp(item.get("timestamp"))
        message = item.get("message") or {}
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if item.get("type") == "assistant" and block.get("type") == "tool_use":
                if isinstance(block.get("id"), str):
                    calls[block["id"]] = block.get("name")
                continue
            if at is None or not 0 <= now - at <= 5 * 3600:
                continue
            if block.get("type") != "tool_result":
                continue
            # Read/Bash output can quote a limit incident from a report or log.
            # Only a result tied to an actual agent dispatch proves this wall.
            # Agent refusals can arrive with is_error false, so origin matters.
            if calls.get(block.get("tool_use_id")) not in ("Agent", "Task"):
                continue
            body = block.get("content", "")
            if isinstance(body, list):
                text = "\n".join(b.get("text", "") for b in body
                                 if isinstance(b, dict) and isinstance(b.get("text"), str))
            else:
                text = body if isinstance(body, str) else ""
            # Successful agent reports can quote historical incidents too.
            # A non-error refusal must begin with the runtime's refusal text.
            if not block.get("is_error") and not re.match(
                r"\s*(?:error:\s*)?(?:you(?:'ve| have|’ve) (?:reached|hit) your fable limit|"
                r"fable (?:api )?(?:error|usage limit|rate.?limit)|429\b)", text, re.I,
            ):
                continue
            if re.search(r"fable", text, re.I) and re.search(
                r"429|reached your fable limit|hit your fable limit|usage limit|rate.?limit|out of usage",
                text, re.I,
            ):
                return "a Fable limit tool result in this session within five hours"
    return ""


def evaluate(data, now=None, state_path=None):
    if not isinstance(data, dict) or data.get("tool_name") not in ("Agent", "Task"):
        return ""
    tool_input = data.get("tool_input") or {}
    if not isinstance(tool_input, dict) or tool_input.get("model"):
        return ""
    subagent = (tool_input.get("subagent_type") or "").strip().lower()
    if subagent in FABLE_PINNED:
        wall = fable_wall(data, now=now, state_path=state_path)
        if wall:
            return (
                "BLOCKED (agent-model-guard): Fable is walled, according to " + wall + ". "
                "For a verifier of Opus-authored work use the cross-family Codex skill "
                "in review or ask mode. An Opus verifier may run second, never alone. "
                "For other work choose and pass a model explicitly. No model was substituted."
            )
        return ""
    if subagent in PASS_TYPES or subagent not in BUILTIN_INHERITING:
        return ""
    if "fable" not in session_model(data).lower():
        return ""
    return (
        "BLOCKED (agent-model-guard): model-less dispatch of built-in agent type "
        f"'{subagent or 'general-purpose'}' on a Fable session would inherit Fable. "
        "CLAUDE.md split policy: built-in/high-volume dispatches pass model:'opus' "
        "explicitly (half-price tokens, protects the Fable session limit). "
        "Re-dispatch with model:'opus', or model:'fable' explicitly if this single "
        "dispatch's verdict quality warrants it."
    )


def session_model(data) -> str:
    """Best-effort session-model resolution; empty string means unknown."""
    tp = data.get("transcript_path") or ""
    try:
        if tp and os.path.isfile(tp):
            with open(tp, "rb") as f:
                f.seek(0, 2)
                size = f.tell()
                f.seek(max(0, size - TRANSCRIPT_TAIL_BYTES))
                tail = f.read().decode("utf-8", "replace")
            model = ""
            for line in tail.splitlines():
                if '"model"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if obj.get("type") != "assistant":
                    continue
                m = (obj.get("message") or {}).get("model")
                if m:
                    model = m  # keep the LAST one seen
            if model:
                return model
    except Exception:
        pass
    try:
        with open(os.path.expanduser("~/.claude/settings.json")) as f:
            return json.load(f).get("model") or ""
    except Exception:
        return ""


def main() -> None:
    try:
        data = json.load(sys.stdin)
        message = evaluate(data)
    except Exception:
        return  # A broken guard must never hold every dispatch.
    if message:
        print(message, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
