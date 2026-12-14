#!/usr/bin/env bash
# dev-server-restart — kill any stale dev server on a port, restart in nohup,
# poll for readiness, smoke-test a route, exit with bounded output.
#
# Usage:
#   restart.sh [--force-port] [PORT] [CWD] [PROBE_PATH]
#   PORT=3000 CWD=. PROBE=/admin restart.sh
#
# Defaults: PORT=3000, CWD=$(pwd), PROBE=/
# A server on PORT is stopped only when it runs in this worktree (worktree-port.py
# --owner says "mine"); another worktree's server is refused (exit 3) unless
# --force-port is passed.
# Returns exit 0 on success, 1 on failure to start, 2 on probe error (5xx),
# 3 when PORT is held by a server this worktree does not own.
# Log lives at /tmp/dev-server-<PORT>.log

set -uo pipefail

FORCE_PORT=0
ARGS=()
for a in "$@"; do
  case "$a" in
    --force-port) FORCE_PORT=1 ;;
    *) ARGS+=("$a") ;;
  esac
done
set -- ${ARGS[@]+"${ARGS[@]}"}

PORT="${1:-${PORT:-3000}}"
CWD="${2:-${CWD:-$(pwd)}}"
PROBE="${3:-${PROBE:-/}}"
LOG="/tmp/dev-server-${PORT}.log"
TIMEOUT_S="${TIMEOUT_S:-30}"

# 1. Detect package manager
cd "$CWD" || { echo "ERROR: cannot cd to $CWD" >&2; exit 1; }
CWD=$(pwd)
PM="npm"
[ -f pnpm-lock.yaml ] && PM="pnpm"
[ -f yarn.lock ] && PM="yarn"
[ -f bun.lockb ] && PM="bun"

# 2. Stop what listens on the port, ONLY by port, and only when it is ours.
# Never kill by process name (pkill/killall): several sessions run at once on this
# Mac, and a name match kills their vite, vitest and next runs on other ports.
# restart.test.sh fails if a name-based kill comes back.
# Whose server holds the port: worktree-port.py --owner answers mine (exit 0, every
# listener runs in this worktree), other (exit 1) or free (exit 2). Another worker's
# server is refused
# unless --force-port. If the helper is MISSING (a copy of this skill without
# ~/.claude/scripts/worktree-port.py), the old behaviour stays, with a warning: refusing there would
# break the skill on every such install, which has no worktree claims to protect.
# If the helper is present but FAILS, a listener is refused (it may be another
# worker's, and --force-port is one flag away) and a free port is just started.
WTP="${WORKTREE_PORT_PY:-$HOME/.claude/scripts/worktree-port.py}"
OWNER=forced
if [ "${FORCE_PORT:-0}" != "1" ]; then
  if [ ! -f "$WTP" ]; then
    OWNER=unchecked
    echo "WARNING: $WTP is missing, so whose server holds :$PORT was not checked; stopping it as before" >&2
  else
    OWNER_OUT=$(python3 "$WTP" --owner "$PORT" --dir "$CWD" 2>/dev/null)
    OWNER_RC=$?
    case "$OWNER_RC:${OWNER_OUT%%:*}" in
      0:mine) OWNER=mine ;;
      1:other) OWNER=other ;;
      2:free) OWNER=free ;;
      *) OWNER=error ;;
    esac
  fi
fi
# What a refused caller does instead (the refusal used to offer --force-port
# with no condition, the shortest path for an agent whose brief needs a browser check).
refuse_next_steps() {
  echo "Nothing was stopped. Another worktree's server may hold this port, so do not stop it. Run this worktree's own server on its own port: PORT=\$(python3 ~/.claude/scripts/worktree-port.py), or record the browser check as not run." >&2
  echo "Pass --force-port only when you know that server is stale and nobody else needs it." >&2
}
if [ "$OWNER" = "other" ]; then
  echo "REFUSED: :$PORT is held by a server this worktree ($CWD) does not own (another worktree's or another program's):" >&2
  printf '%s\n' "$OWNER_OUT" | sed 's/^/  /' >&2
  refuse_next_steps
  exit 3
fi
EXISTING=""
[ "$OWNER" != "free" ] && EXISTING=$(lsof -ti tcp:"$PORT" -sTCP:LISTEN 2>/dev/null || true)
if [ "$OWNER" = "error" ] && [ -n "$EXISTING" ]; then
  echo "REFUSED: could not tell whose server holds :$PORT ($WTP failed)." >&2
  refuse_next_steps
  exit 3
fi
if [ -n "$EXISTING" ]; then
  echo "Killing PID(s) on :$PORT — $EXISTING"
  kill $EXISTING 2>/dev/null || true
  sleep 1
  STILL=$(lsof -ti tcp:"$PORT" -sTCP:LISTEN 2>/dev/null || true)
  [ -n "$STILL" ] && kill -9 $STILL 2>/dev/null || true
fi

# 3. Start fresh, detached, log to /tmp
echo "Starting '$PM run dev' in $CWD"
( cd "$CWD" && PORT="$PORT" nohup $PM run dev > "$LOG" 2>&1 & )
sleep 0.2

# 4. Poll for readiness (up to TIMEOUT_S, in 0.5s ticks)
START_TS=$(date +%s)
READY=0
for i in $(seq 1 $((TIMEOUT_S * 2))); do
  if curl -s -o /dev/null -w '%{http_code}' "http://localhost:$PORT/" 2>/dev/null | grep -qE '^[2345]'; then
    READY=1
    break
  fi
  sleep 0.5
done
ELAPSED=$(( $(date +%s) - START_TS ))

if [ "$READY" -ne 1 ]; then
  echo "DEV SERVER FAILED to start in ${ELAPSED}s. Last 30 log lines:" >&2
  tail -30 "$LOG" >&2
  exit 1
fi

# 5. Smoke-test the requested probe path
STATUS=$(curl -s -o /tmp/probe.html -w '%{http_code}' "http://localhost:$PORT$PROBE")
SIZE=$(wc -c < /tmp/probe.html | tr -d ' ')
echo "READY in ${ELAPSED}s | :$PORT$PROBE → HTTP $STATUS (${SIZE} bytes) | log=$LOG"

# Surface error region from log on 5xx
if echo "$STATUS" | grep -qE '^5'; then
  echo "--- log error region ---" >&2
  grep -nE "error|Error|ERROR|failed|Failed" "$LOG" | head -10 >&2
  exit 2
fi

exit 0
