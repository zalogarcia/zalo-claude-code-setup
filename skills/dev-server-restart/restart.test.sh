#!/usr/bin/env bash
# Tests for the kill step of restart.sh: it kills by PORT only, never by process name,
# and only a server of this worktree.
#
# Run:  bash ~/.claude/skills/dev-server-restart/restart.test.sh
#
# Regression covered: restart.sh used to follow the port kill with a machine wide
# `pkill -f "next dev"`, `pkill -f "vite"` and `pkill -f "react-scripts start"`.
# With several sessions running on one Mac that killed other sessions' vite and
# vitest runs.
# The port kill alone stopped whatever listened on the port,
# another worker's server included. restart.sh now asks worktree-port.py --owner
# first: mine is stopped and restarted, free is started, other is refused unless
# --force-port is passed.
#
# Three layers:
#   1. Static: no executable line of restart.sh may run pkill or killall. This runs
#      FIRST and aborts before anything is executed, so running this test against
#      an old restart.sh is harmless (it never evals a machine wide kill).
#   2. Behavioural: the kill step is EXTRACTED from restart.sh at run time (from the
#      "# 2." marker to the "# 3." marker, not copied, so it cannot drift) and run
#      against a fake listener of this worktree on a free port, with fake dev runners
#      on other ports. Only the listener may die.
#   3. Whole runs of restart.sh with two throwaway git repos as two worktrees, a fake
#      `npm` first on PATH (`npm run dev` serves the port with python3 -m http.server)
#      and the real worktree-port.py (WORKTREE_PORT_PY). Nothing outside the temp
#      folder and the ports it picks is touched.

set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
TARGET="${RESTART_SH:-$SCRIPT_DIR/restart.sh}"
WTP_REAL="${WTP_REAL:-$SCRIPT_DIR/../../scripts/worktree-port.py}"

PASS=0
FAIL=0
check() {
  if [ "$2" = "1" ]; then
    PASS=$((PASS + 1)); echo "  ok   $1"
  else
    FAIL=$((FAIL + 1)); echo "  FAIL $1 ${3:-}"
  fi
}

echo "restart.sh kills by port only"

# 1. Static: any executable (non comment) line naming pkill or killall.
NAME_KILLS=$(grep -nE '^[^#]*\b(pkill|killall)\b' "$TARGET" || true)
if [ -n "$NAME_KILLS" ]; then
  echo "  FAIL no machine wide kill by process name in restart.sh"
  printf '%s\n' "$NAME_KILLS" | sed 's/^/       /'
  echo ""
  echo "$PASS passed, 1 failed (aborted before running anything)"
  exit 1
fi
check "no machine wide kill by process name (pkill/killall) in restart.sh" 1

TMPD=$(mktemp -d /tmp/dsr-test.XXXXXX)
STARTED=()
cleanup() {
  [ "${#STARTED[@]}" -gt 0 ] && kill "${STARTED[@]}" 2>/dev/null
  if [ -f "$TMPD/mark" ]; then
    while read -r pid _; do kill "$pid" 2>/dev/null; done < "$TMPD/mark"
  fi
  wait 2>/dev/null
  rm -rf "$TMPD"
}
trap cleanup EXIT

REPO_A="$TMPD/wt-a"   # the worktree restart.sh is asked to restart
REPO_B="$TMPD/wt-b"   # another worker's worktree
for r in "$REPO_A" "$REPO_B"; do
  mkdir -p "$r" && git -C "$r" init -q && printf '{"scripts":{"dev":"fake"}}\n' > "$r/package.json"
done
export WORKTREE_PORT_STATE="$TMPD/state"

free_port() { python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()'; }
alive() { kill -0 "$1" 2>/dev/null && echo 1 || echo 0; }
bound() { lsof -ti tcp:"$1" -sTCP:LISTEN >/dev/null 2>&1 && echo 1 || echo 0; }
# start_listener DIR PORT: a server on PORT whose working folder is DIR; prints its pid
start_listener() {
  (cd "$1" && exec python3 -m http.server "$2" --bind 127.0.0.1) >/dev/null 2>&1 &
  local pid=$!
  disown "$pid" 2>/dev/null
  STARTED+=("$pid")
  for _ in $(seq 1 50); do [ "$(bound "$2")" = "1" ] && break; sleep 0.1; done
  LISTENER=$pid
}

# 2. Behavioural, the extracted kill step.
BLOCK=$(awk '/^# 2\. /{f=1} /^# 3\. /{exit} f{print}' "$TARGET")
[ -n "$BLOCK" ] || { echo "FATAL: could not extract the kill step (# 2. to # 3.) from $TARGET"; exit 1; }
printf '%s\n' "$BLOCK" | grep -q 'lsof -ti tcp:"\$PORT"' || { echo "FATAL: extracted kill step does not kill by port"; exit 1; }

PORT=$(free_port)
OTHER=/tmp/dsr-test-other-project

# The listener this run owns: a server on $PORT, in this worktree, dressed as a vite dev server.
(cd "$REPO_A" && exec -a "node /tmp/dsr-test-proj/node_modules/vite/bin/vite.js --port $PORT" python3 -m http.server "$PORT" --bind 127.0.0.1) >/dev/null 2>&1 &
L_PID=$!
disown "$L_PID" 2>/dev/null
STARTED+=("$L_PID")
# Other sessions' runners, NOT on $PORT. Each one matched a pkill pattern the old script ran.
bash -c "exec -a 'node $OTHER/node_modules/vite/bin/vite.js --port 5173' sleep 25" &
V_PID=$!
bash -c "exec -a 'node $OTHER/node_modules/vitest/vitest.mjs run' sleep 25" &
T_PID=$!
bash -c "exec -a 'node $OTHER/node_modules/.bin/next dev -p 3001' sleep 25" &
N_PID=$!
bash -c "exec -a 'node $OTHER/node_modules/react-scripts/bin/react-scripts.js react-scripts start' sleep 25" &
R_PID=$!
STARTED+=("$V_PID" "$T_PID" "$N_PID" "$R_PID")
disown "$V_PID" "$T_PID" "$N_PID" "$R_PID" 2>/dev/null

# Wait up to 5 s for the listener to bind.
for _ in $(seq 1 50); do
  lsof -ti tcp:"$PORT" -sTCP:LISTEN >/dev/null 2>&1 && break
  sleep 0.1
done
check "fake listener bound :$PORT before the kill" "$(bound "$PORT")"

(CWD="$REPO_A" FORCE_PORT=0 WORKTREE_PORT_PY="$WTP_REAL"; eval "$BLOCK") > /tmp/dsr-test-out.txt 2>&1

check "kills the listener on :$PORT" "$([ "$(alive "$L_PID")" = "0" ] && echo 1 || echo 0)" "(pid $L_PID still alive)"
check "port :$PORT is free afterwards" "$([ "$(bound "$PORT")" = "0" ] && echo 1 || echo 0)"
check "leaves another session's vite alone" "$(alive "$V_PID")" "(pid $V_PID was killed)"
check "leaves another session's vitest alone" "$(alive "$T_PID")" "(pid $T_PID was killed)"
check "leaves another session's next dev alone" "$(alive "$N_PID")" "(pid $N_PID was killed)"
check "leaves another session's react-scripts start alone" "$(alive "$R_PID")" "(pid $R_PID was killed)"
check "reports what it killed" "$(grep -q "Killing PID(s) on :$PORT" /tmp/dsr-test-out.txt && echo 1 || echo 0)" "$(cat /tmp/dsr-test-out.txt)"

kill "$V_PID" "$T_PID" "$N_PID" "$R_PID" 2>/dev/null

# 3. Whole runs: whose server holds the port decides.
echo "restart.sh stops only a server of this worktree"
FAKEBIN="$TMPD/bin"
mkdir -p "$FAKEBIN"
cat > "$FAKEBIN/npm" <<'EOF'
#!/bin/bash
# fake package manager: `npm run dev` serves $PORT (as restart.sh passes it) from the folder it runs in
[ "$1 $2" = "run dev" ] || exit 64
echo "$$ $(pwd)" >> "$FAKE_DEV_MARK"
exec python3 -m http.server "$PORT" --bind 127.0.0.1
EOF
chmod +x "$FAKEBIN/npm"
cat > "$TMPD/broken-wtp.py" <<'EOF'
raise RuntimeError("worktree-port broke")
EOF
MARK="$TMPD/mark"

# run_restart PORT WTP [restart.sh args after PORT...]: sets RC, OUT, ERR
run_restart() {
  local port=$1 wtp=$2
  shift 2
  : > "$MARK"
  PATH="$FAKEBIN:$PATH" FAKE_DEV_PORT="$port" FAKE_DEV_MARK="$MARK" WORKTREE_PORT_PY="$wtp" TIMEOUT_S=10 \
    bash "$TARGET" "$@" > "$TMPD/out" 2> "$TMPD/err"
  RC=$?
  OUT=$(cat "$TMPD/out")
  ERR=$(cat "$TMPD/err")
}
started() { [ -s "$MARK" ] && echo 1 || echo 0; }
stop_started() {
  if [ -s "$MARK" ]; then
    while read -r pid _; do kill "$pid" 2>/dev/null; done < "$MARK"
    : > "$MARK"
  fi
}

# other: a server of another worktree holds the port
P=$(free_port)
start_listener "$REPO_B" "$P"
run_restart "$P" "$WTP_REAL" "$P" "$REPO_A" /
check "other: refuses (exit 3)" "$([ "$RC" = "3" ] && echo 1 || echo 0)" "(exit $RC; $OUT $ERR)"
check "other: the other worktree's server is still alive" "$(alive "$LISTENER")" "(pid $LISTENER was killed)"
check "other: no dev server was started" "$([ "$(started)" = "0" ] && echo 1 || echo 0)"
check "other: the message names the owner's pid and folder and the override" \
  "$(printf '%s' "$ERR" | grep -q "pid $LISTENER" && printf '%s' "$ERR" | grep -q "wt-b" && printf '%s' "$ERR" | grep -q -- "--force-port" && echo 1 || echo 0)" "($ERR)"
# the refusal offered --force-port with no condition, the shortest path for a
# caller whose brief needs a browser check; it now says what to do instead and when the flag is fine
refusal_ok() {
  printf '%s' "$1" | grep -q "do not stop it" \
    && printf '%s' "$1" | grep -qF 'PORT=$(python3 ~/.claude/scripts/worktree-port.py)' \
    && printf '%s' "$1" | grep -q "record the browser check as not run" \
    && printf '%s' "$1" | grep -qF -- "--force-port only when you know that server is stale and nobody else needs it" \
    && ! printf '%s' "$1" | grep -q "stop that server anyway" \
    && ! printf '%s' "$1" | grep -q "to stop it anyway"
}
check "other: the refusal says do not stop it, gives this worktree's port or a not-run record, and the flag's condition" \
  "$(refusal_ok "$ERR" && echo 1 || echo 0)" "($ERR)"
check "other: the refusal holds no em or en dash" \
  "$(printf '%s' "$ERR" | python3 -c 'import sys; s = sys.stdin.read(); print(0 if "\u2014" in s or "\u2013" in s else 1)')" "($ERR)"
stop_started

# --force-port: the same server is stopped and ours is started (the flag first)
run_restart "$P" "$WTP_REAL" --force-port "$P" "$REPO_A" /
check "--force-port: exit 0" "$([ "$RC" = "0" ] && echo 1 || echo 0)" "(exit $RC; $OUT $ERR)"
check "--force-port: the other worktree's server was stopped" "$([ "$(alive "$LISTENER")" = "0" ] && echo 1 || echo 0)"
check "--force-port: the dev server was started in this worktree" \
  "$([ "$(started)" = "1" ] && grep -q "wt-a" "$MARK" && echo 1 || echo 0)"
check "--force-port: READY" "$(printf '%s' "$OUT" | grep -q "READY in" && echo 1 || echo 0)" "($OUT)"
stop_started

# mine: a server of this worktree holds the port
P=$(free_port)
start_listener "$REPO_A" "$P"
run_restart "$P" "$WTP_REAL" "$P" "$REPO_A" /
check "mine: exit 0" "$([ "$RC" = "0" ] && echo 1 || echo 0)" "(exit $RC; $OUT $ERR)"
check "mine: the old server was stopped" "$([ "$(alive "$LISTENER")" = "0" ] && echo 1 || echo 0)"
check "mine: reports what it killed" "$(printf '%s' "$OUT" | grep -q "Killing PID(s) on :$P" && echo 1 || echo 0)" "($OUT)"
check "mine: the dev server was started again and answers" \
  "$([ "$(started)" = "1" ] && printf '%s' "$OUT" | grep -q "READY in" && echo 1 || echo 0)" "($OUT $ERR)"
stop_started

# free: nothing holds the port
P=$(free_port)
run_restart "$P" "$WTP_REAL" "$P" "$REPO_A" /
check "free: exit 0, started, READY" \
  "$([ "$RC" = "0" ] && [ "$(started)" = "1" ] && printf '%s' "$OUT" | grep -q "READY in" && echo 1 || echo 0)" "(exit $RC; $OUT $ERR)"
check "free: nothing was killed" "$(printf '%s' "$OUT" | grep -q "Killing" && echo 0 || echo 1)" "($OUT)"
stop_started

# worktree-port.py missing (an install without ~/.claude/scripts): today's behaviour, with a warning
P=$(free_port)
start_listener "$REPO_B" "$P"
run_restart "$P" "$TMPD/no-such-worktree-port.py" "$P" "$REPO_A" /
check "missing helper: warns that the owner was not checked" \
  "$(printf '%s' "$ERR" | grep -q "WARNING" && printf '%s' "$ERR" | grep -q "not checked" && echo 1 || echo 0)" "($ERR)"
check "missing helper: stops the listener as before and starts (exit 0)" \
  "$([ "$RC" = "0" ] && [ "$(alive "$LISTENER")" = "0" ] && [ "$(started)" = "1" ] && echo 1 || echo 0)" "(exit $RC; $OUT $ERR)"
stop_started

# worktree-port.py present but failing, a listener on the port: refused, nothing killed
P=$(free_port)
start_listener "$REPO_A" "$P"
run_restart "$P" "$TMPD/broken-wtp.py" "$P" "$REPO_A" /
check "failing helper, port held: refuses (exit 3), the listener lives, nothing started" \
  "$([ "$RC" = "3" ] && [ "$(alive "$LISTENER")" = "1" ] && [ "$(started)" = "0" ] && echo 1 || echo 0)" "(exit $RC; $OUT $ERR)"
check "failing helper: the message says the owner could not be checked" \
  "$(printf '%s' "$ERR" | grep -q "could not tell" && echo 1 || echo 0)" "($ERR)"
check "failing helper: the refusal says do not stop it, gives this worktree's port or a not-run record, and the flag's condition" \
  "$(refusal_ok "$ERR" && echo 1 || echo 0)" "($ERR)"
kill "$LISTENER" 2>/dev/null
stop_started

# worktree-port.py failing, nothing on the port: nothing to stop, so it starts
P=$(free_port)
run_restart "$P" "$TMPD/broken-wtp.py" "$P" "$REPO_A" /
check "failing helper, port free: starts (exit 0)" \
  "$([ "$RC" = "0" ] && [ "$(started)" = "1" ] && echo 1 || echo 0)" "(exit $RC; $OUT $ERR)"
stop_started

echo ""
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
