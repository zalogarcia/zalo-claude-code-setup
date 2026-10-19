#!/bin/bash
# worker-priority.sh low | normal | status
#
# Puts the Telegram bridge's background workers (and every process they start)
# into macOS background mode, on Zalo's request, so his own apps stay fast while
# he uses the Mac. Background mode runs them on the efficiency cores with
# throttled disk; nothing is killed, the workers only run slower.
#
#   low     turn it on for every running worker, and keep applying it every 20 s
#           (so workers and child processes started later are covered too) until
#           `normal`, or until Zalo is away: no keyboard or mouse for 15 min AND
#           no app other than caffeinate keeping the display awake (a Zoom call or
#           a playing video counts as using the Mac). The away rule is skipped for
#           the first 2 h after each `low`: he asks from his phone while the Mac
#           already sits idle, and on 2026-10-16 two requests were undone after
#           2 min and after 8 s.
#   normal  take every worker process out of background mode, stop the watcher.
#   status  print the mode, idle seconds, display-awake holders and worker count.
#
# Uses only `taskpolicy -b` / `-B`, which a normal user can switch both ways
# (`renice` back to 0 needs root, so this script never renices).
set -u

BRIDGE="$HOME/dev/claude-telegram-bridge"
STATE_DIR="$HOME/.claude/state"
FLAG="$STATE_DIR/workers-low"
PIDFILE="$STATE_DIR/workers-low.watcher.pid"
LOG="$HOME/.claude/logs/worker-priority.log"
IDLE_LIMIT="${WORKER_PRIORITY_IDLE_LIMIT:-900}"
MIN_HOLD="${WORKER_PRIORITY_MIN_HOLD:-7200}"
INTERVAL=20

log() { echo "$(date '+%F %T') $*" >> "$LOG"; }

worker_pids() {
  node "$BRIDGE/bg.mjs" ps 2>/dev/null | awk 'NR>1 && $3 ~ /^[0-9]+$/ {print $3}'
}

descendants() {
  local c
  for c in $(pgrep -P "$1"); do
    echo "$c"
    descendants "$c"
  done
}

all_pids() {
  local p
  for p in $(worker_pids); do
    echo "$p"
    descendants "$p"
  done
}

# $1 is -b (background on) or -B (background off); prints how many processes took it.
apply() {
  local n=0 p
  for p in $(all_pids); do
    taskpolicy "$1" -p "$p" >/dev/null 2>&1 && n=$((n + 1))
  done
  echo "$n"
}

idle_seconds() {
  ioreg -c IOHIDSystem | awk '/HIDIdleTime/ {print int($NF / 1000000000); exit}'
}

# Apps other than caffeinate holding the display awake (Zoom in a meeting, video).
display_holders() {
  pmset -g assertions 2>/dev/null \
    | /usr/bin/grep -E 'pid [0-9]+\([^)]*\):.*PreventUserIdleDisplaySleep' \
    | /usr/bin/grep -v -E '\((caffeinate|powerd)\)' \
    | sed -E 's/^ *pid [0-9]+\(([^)]*)\).*/\1/' | sort -u | tr '\n' ' '
}

# The flag holds the epoch second before which the away rule is not checked.
hold_until() {
  local t
  t=$(cat "$FLAG" 2>/dev/null)
  case "$t" in '' | *[!0-9]*) t=0 ;; esac
  echo "$t"
}

watcher_alive() {
  [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null
}

watch_loop() {
  echo $$ > "$PIDFILE"
  while [ -f "$FLAG" ]; do
    local idle holders
    if [ "$(date +%s)" -ge "$(hold_until)" ]; then
      idle=$(idle_seconds)
      holders=$(display_holders)
      if [ -n "$idle" ] && [ "$idle" -ge "$IDLE_LIMIT" ] && [ -z "$holders" ]; then
        rm -f "$FLAG"
        log "auto normal: idle ${idle}s, no display holders, $(apply -B) processes back to full speed"
        break
      fi
    fi
    apply -b >/dev/null
    sleep "$INTERVAL"
  done
  rm -f "$PIDFILE"
}

mkdir -p "$STATE_DIR" "$(dirname "$LOG")"

case "${1:-status}" in
  low)
    echo $(($(date +%s) + MIN_HOLD)) > "$FLAG"
    n=$(apply -b)
    if ! watcher_alive; then
      # New session so a bridge turn ending never takes the watcher with it.
      perl -MPOSIX -e 'POSIX::setsid(); exec @ARGV' -- "$0" _watch >/dev/null 2>&1 < /dev/null &
    fi
    log "low: $n processes, held until $(date -r "$(hold_until)" '+%H:%M')"
    echo "low: $n worker processes in background mode until 'normal'; from $(date -r "$(hold_until)" '+%H:%M') also back to full speed when you are away ${IDLE_LIMIT}s with no call or video"
    ;;
  normal)
    rm -f "$FLAG"
    if watcher_alive; then kill "$(cat "$PIDFILE")" 2>/dev/null; fi
    rm -f "$PIDFILE"
    n=$(apply -B)
    log "normal: $n processes"
    echo "normal: $n worker processes at full speed"
    ;;
  status)
    mode=normal
    [ -f "$FLAG" ] && mode="low (held until $(date -r "$(hold_until)" '+%H:%M'))"
    w=$(worker_pids | wc -l | tr -d ' ')
    p=$(all_pids | wc -l | tr -d ' ')
    wa=no
    watcher_alive && wa="yes (pid $(cat "$PIDFILE"))"
    echo "mode: $mode · watcher: $wa · idle: $(idle_seconds)s · display held by: $(display_holders)· workers: $w · processes: $p"
    ;;
  _watch)
    watch_loop
    ;;
  *)
    echo "usage: $0 low | normal | status" >&2
    exit 2
    ;;
esac
