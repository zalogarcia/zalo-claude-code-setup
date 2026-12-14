#!/usr/bin/env bash
# PostToolUse (Write|Edit|MultiEdit): format and lint-fix a Python file with Ruff.
# Silent when ruff is not installed. Never blocks.
set -uo pipefail
FILE=$(jq -r '.tool_input.file_path // empty' 2>/dev/null) || exit 0
case "$FILE" in *.py) ;; *) exit 0 ;; esac
[ -f "$FILE" ] || exit 0
command -v ruff >/dev/null 2>&1 || exit 0
ruff format "$FILE" >/dev/null 2>&1
ruff check --fix "$FILE" >/dev/null 2>&1
exit 0
