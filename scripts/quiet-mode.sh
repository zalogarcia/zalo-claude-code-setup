#!/bin/bash
# quiet-mode.sh on|off|status
# Keep the bridge's background workers out of the way while Zalo is on a call.
#   on:     park every queued job (nothing new starts) and drop every running
#           worker plus its child processes to the lowest CPU and disk priority
#           (renice 20 and macOS background QoS). Children spawned later inherit
#           the nice value.
#   off:    put the parked jobs back in the queue and lift the background QoS.
#           (A nice value cannot be lowered again without root; it ends with
#           the worker.)
#   status: what is parked and how many throttled processes are still alive.
# Zalo asked for this twice on 2026-10-14 ("put the bg agents on low usage").
set -u
B="$HOME/dev/claude-telegram-bridge"
Q="$B/bg-queue.json"
# Not under ~/.claude/state: social-pace-guard reserves that directory for the
# social gate and blocks inline edits that name it.
S="$HOME/.claude/quiet-mode"
PARK="$S/parked-queue.json"
PIDS="$S/pids.txt"
mkdir -p "$S"

desc() { for c in $(pgrep -P "$1"); do echo "$c"; desc "$c"; done; }
roots() { node "$B/bg.mjs" ps 2>/dev/null | awk '$1 ~ /^bg/ && $3 ~ /^[0-9]+$/ {print $3}'; }

park() {
  python3 - "$Q" "$PARK" <<'EOF'
import json, os, sys
q_path, park_path = sys.argv[1], sys.argv[2]
q = json.load(open(q_path))
old = json.load(open(park_path)) if os.path.exists(park_path) else []
json.dump(old + q, open(park_path + '.tmp', 'w')); os.replace(park_path + '.tmp', park_path)
json.dump([], open(q_path + '.tmp', 'w')); os.replace(q_path + '.tmp', q_path)
print(f"parked {len(q)} queued jobs (parked file holds {len(old) + len(q)})")
EOF
}

unpark() {
  [ -f "$PARK" ] || { echo "nothing parked"; return; }
  python3 - "$Q" "$PARK" <<'EOF'
import json, os, sys
q_path, park_path = sys.argv[1], sys.argv[2]
parked = json.load(open(park_path)); q = json.load(open(q_path))
json.dump(q + parked, open(q_path + '.tmp', 'w')); os.replace(q_path + '.tmp', q_path)
os.remove(park_path)
print(f"restored {len(parked)} jobs; queue now {len(q) + len(parked)}")
EOF
}

case "${1:-status}" in
  on)
    park
    : > "$PIDS.new"
    for r in $(roots); do echo "$r" >> "$PIDS.new"; desc "$r" >> "$PIDS.new"; done
    n=0
    for p in $(cat "$PIDS.new"); do
      renice -n 20 -p "$p" >/dev/null 2>&1
      taskpolicy -b -p "$p" 2>/dev/null && n=$((n+1))
    done
    cat "$PIDS.new" >> "$PIDS"; rm -f "$PIDS.new"
    echo "throttled $n processes under $(roots | wc -l | tr -d ' ') running workers"
    ;;
  off)
    unpark
    n=0
    if [ -f "$PIDS" ]; then
      for p in $(sort -u "$PIDS"); do
        kill -0 "$p" 2>/dev/null && taskpolicy -B -p "$p" 2>/dev/null && n=$((n+1))
      done
      rm -f "$PIDS"
    fi
    echo "lifted background priority on $n live processes"
    ;;
  status)
    if [ -f "$PARK" ]; then python3 -c "import json;print('parked jobs:', len(json.load(open('$PARK'))))"; else echo "parked jobs: 0"; fi
    alive=0; [ -f "$PIDS" ] && for p in $(sort -u "$PIDS"); do kill -0 "$p" 2>/dev/null && alive=$((alive+1)); done
    echo "throttled processes alive: $alive"
    ;;
  *) echo "usage: quiet-mode.sh on|off|status" >&2; exit 2 ;;
esac
