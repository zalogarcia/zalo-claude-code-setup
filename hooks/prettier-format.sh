#!/usr/bin/env bash
# PostToolUse formatter (Edit|Write|MultiEdit), replaces the inline prettier one-liner.
# An unconditional `prettier --write` invalidates an edit sequence that is in flight, so:
#   - md/html excluded (plan files, memory notes, generated reports were the victims)
#   - no-op aware: --check first, --write only when the file would actually change
#   - on a real rewrite: exit 2 + stderr notice so the next edit re-reads, not retries blind
#   - a tracked file whose HEAD version fails `prettier --check` is left alone, so an edit never
#     drags in unrelated lines; a new file, or one outside git, is formatted
set -uo pipefail

FILE=$(cat | jq -r '.tool_input.file_path // empty' 2>/dev/null) || exit 0
[ -n "$FILE" ] || exit 0
[ -f "$FILE" ] || exit 0

case "$FILE" in
  *.ts | *.tsx | *.js | *.jsx | *.css | *.json) ;;
  *) exit 0 ;;
esac

command -v prettier >/dev/null 2>&1 || exit 0

# Already formatted (or unparseable: --write would fail on those too): nothing to do.
if prettier --check "$FILE" >/dev/null 2>&1; then
  exit 0
fi

# Never formatted at HEAD: formatting now would rewrite lines this edit did not touch.
DIR=$(dirname "$FILE")
BASE=$(basename "$FILE")
if git -C "$DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 &&
  git -C "$DIR" cat-file -e "HEAD:./$BASE" 2>/dev/null; then
  if ! git -C "$DIR" show "HEAD:./$BASE" 2>/dev/null |
    prettier --check --stdin-filepath "$FILE" >/dev/null 2>&1; then
    exit 0
  fi
fi

if prettier --write "$FILE" >/dev/null 2>&1; then
  echo "prettier-format: formatted $FILE: re-Read before the next exact edit (the file on disk now differs from your last Edit/Write)." >&2
  exit 2
fi

exit 0
