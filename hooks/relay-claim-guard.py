#!/usr/bin/env python3
"""Stop nudge for unverified worker relays in the bridge chat lane only.

A successful read is evidence of a check, not proof that the check supports the
claim. The hook deliberately nudges once per stop cycle, and fails open.
Only a turn in which a worker report arrived is checked, and a number counts as a
claim only beside a result verb ("48 tests passed", "12 rows updated"): a dispatch
reply ("3 tests to fix") or a status summary in a turn with no report stays quiet.
"""
import json
import os
import re
import shlex
import sys
from pathlib import Path

REPORT = re.compile(r"\[Report from (?:your own )?background worker\b", re.I)
CLAIM = re.compile(
    r"\b(?:shipped|deployed|verified|fixed|proven|filed|is live|now live|can buy|"
    r"on by default|not blocked)\b|"
    r"\b\d+\s+(?:of\s+\d+\s+)?(?:(?:tests?|checks?|suites?|files?|rows?|touches|clients?|customers?)\s+)?"
    r"(?:(?:were|are|have been)\s+)?(?:passed|green|updated|changed|written|sent|migrated|deleted|"
    r"inserted|delivered|touched)\b", re.I)
LABEL = re.compile(r"\b(?:the |a |my )?(?:worker|agent|report)\s+"
                   r"(?:reports?|says?|claims?|states?|lists?)\b|"
                   r"\baccording to (?:the )?(?:worker|agent|report)\b", re.I)
NEGATIVE = re.compile(r"\b(?:not|never|isn't|wasn't|unverified|unproven|cannot|can't|"
                      r"will|would|could|should|if|until|before)\b", re.I)
REPORT_PATH = re.compile(r"(?:draft|report|brief|memory|handoff|bg-results|bg-queue)", re.I)


def blocks(entry):
    msg = entry.get("message", {})
    if not isinstance(msg, dict):
        return []
    content = msg.get("content", [])
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def text_of(entry):
    return "\n".join(b.get("text", "") for b in blocks(entry)
                     if b.get("type") == "text" and isinstance(b.get("text"), str))


def sql_read(query):
    """A read-only statement, after any leading -- or /* */ comments (sql-guard asks for a
    `-- schema-repo:` hint line, so a commented SELECT is still a read)."""
    if not isinstance(query, str):
        return False
    q = query
    while True:
        q = q.lstrip()
        if q.startswith("--"):
            q = q.split("\n", 1)[1] if "\n" in q else ""
        elif q.startswith("/*"):
            end = q.find("*/")
            q = q[end + 2:] if end >= 0 else ""
        else:
            break
    return bool(re.match(r"(?:select|with|show|explain)\b", q, re.I))


def artifact(path):
    return (isinstance(path, str) and bool(path) and path != "-"
            and not Path(path).as_posix().startswith(("/dev/", "/proc/", "/sys/"))
            and not REPORT_PATH.search(path))


def curl_read(args):
    """Only count a plain GET/HEAD, never uploads, POST data or config files."""
    if not any(a.startswith(("http://", "https://")) for a in args):
        return False
    for i, arg in enumerate(args):
        if arg.startswith("--"):
            flag, _, value = arg.partition("=")
            if flag in ("--data", "--data-ascii", "--data-binary", "--data-raw", "--data-urlencode",
                        "--json", "--form", "--form-string", "--upload-file", "--config"):
                return False
            if flag == "--request":
                method = value or (args[i + 1] if i + 1 < len(args) else "")
                if method.upper() not in ("GET", "HEAD"):
                    return False
        elif arg.startswith("-"):
            # Short flags may be attached or clustered: -dfoo, -fsSdfoo, -XPOST.
            flags = arg[1:]
            if "X" in flags:
                method = flags.split("X", 1)[1] or (args[i + 1] if i + 1 < len(args) else "")
                if method.upper() not in ("GET", "HEAD"):
                    return False
                flags = flags.split("X", 1)[0]
            if any(flag in flags for flag in "dFTK"):
                return False
    return True


def bash_read(command):
    if not isinstance(command, str):
        return False
    # Here-doc bodies are data, not executed shell commands. Do not infer a
    # verifying read from arbitrary shell source containing a here-doc/here-string.
    if "<<" in command:
        return False
    try:
        # Quoted strings stay one token: echo 'curl ...' is not a read.
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n")
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        parts, part = [], []
        for word in lexer:
            if word and all(c in ";&|()\n" for c in word):
                parts.append(part); part = []
            else:
                part.append(word)
        parts.append(part)
        for words in parts:
            while words and re.match(r"^[A-Za-z_][A-Za-z_0-9]*=", words[0]):
                words.pop(0)
            if not words:
                continue
            cmd, args = Path(words[0]).name, words[1:]
            if cmd == "curl" and curl_read(args):
                return True
            if cmd == "gh" and any(a in ("view", "list", "status", "diff") for a in args):
                return True
            if cmd == "aws" and any(re.match(r"^(?:describe|list|get|head)-", a) for a in args):
                return True
            if cmd == "git" and any(a in ("status", "show", "log", "diff", "rev-parse", "ls-files") for a in args):
                return True
            if cmd == "psql" and any(sql_read(a) for a in args):
                return True
            # `bg.mjs ps` is the read that shows whether a worker or job is live.
            if cmd == "node" and any(Path(a).name == "bg.mjs" for a in args) and "ps" in args:
                return True
            if cmd in ("cat", "head", "tail") and not any(">" in a for a in args) and any(artifact(a) and not a.startswith("-") and not a.isdigit() for a in args):
                return True
    except ValueError:
        pass
    return False


def verifying_call(block):
    name, inp = block.get("name", ""), block.get("input", {})
    if not isinstance(inp, dict):
        return False
    if name == "Bash":
        return bash_read(inp.get("command"))
    if name == "Read":
        return artifact(inp.get("file_path"))
    if name.endswith("execute_sql"):
        return sql_read(inp.get("query", ""))
    return name.startswith("mcp__") and bool(re.search(r"__(?:get_|read_|list_|query_|fetch_)", name))


def evaluate(entries):
    start, report_seen = 0, False
    for i, entry in enumerate(entries):
        if entry.get("type") == "user" and not any(b.get("type") == "tool_result" for b in blocks(entry)):
            start = i
            report_seen = bool(REPORT.search(text_of(entry)))
        # A report can also arrive in an injected tool result mid-turn.
        if any(REPORT.search(str(b.get("content", ""))) for b in blocks(entry) if b.get("type") == "tool_result"):
            start, report_seen = i, True
    turn = entries[start:]
    final = next((text_of(e) for e in reversed(turn) if e.get("type") == "assistant" and text_of(e)), "")
    if not report_seen:
        return ""
    claim = ""
    for sentence in re.split(r"[.!?\n]+", final):
        match = CLAIM.search(sentence)
        if match and match.group(0).lower().endswith("live") and re.search(
                r"\b(?:worker|job|bg\d+)\s*$", sentence[:match.start()], re.I):
            continue  # "the worker is live" is about the worker process, not the delivery
        if match and not LABEL.search(sentence) and not NEGATIVE.search(sentence[:match.start()]):
            claim = match.group(0)
            break
    if not claim:
        return ""
    pending = set()
    for entry in turn:
        for block in blocks(entry):
            if block.get("type") == "tool_use" and verifying_call(block) and block.get("id"):
                pending.add(block["id"])
            if block.get("type") == "tool_result" and block.get("tool_use_id") in pending:
                if not block.get("is_error"):
                    content = str(block.get("content", ""))
                    if not re.search(r"(?:exit (?:code|status)[: ]+[1-9]|permission denied|operation not permitted|command not found)", content, re.I):
                        return ""
    return claim


def main():
    try:
        if os.environ.get("LEASH_LANE") != "chat":
            return 0
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict) or payload.get("stop_hook_active"):
            return 0
        path = payload.get("transcript_path")
        if not isinstance(path, str):
            return 0
        entries = []
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                    if isinstance(entry, dict):
                        entries.append(entry)
                except ValueError:
                    continue
        claim = evaluate(entries)
        if claim:
            sys.stderr.write(f"Worker relay claim {claim!r} has no successful verifying read since the report arrived in this turn. Label it as the worker's claim, or check it now.\n")
            return 2
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
