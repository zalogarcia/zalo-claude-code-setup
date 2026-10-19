#!/bin/bash
# scratch-pg.sh: start, stop, list and reap throwaway native Postgres clusters on this Mac.
#
#   eval "$(~/.claude/scripts/scratch-pg.sh start [--name <label>] [--owner-pid <pid>])"
#   ~/.claude/scripts/scratch-pg.sh stop <port|datadir|--mine|--all> [--keep-data] [--owner-pid <pid>]
#   ~/.claude/scripts/scratch-pg.sh list
#   ~/.claude/scripts/scratch-pg.sh reap [--dry-run]
#   eval "$(~/.claude/scripts/scratch-pg.sh reuse [--name <label>] [--owner-pid <pid>])"
#   ~/.claude/scripts/scratch-pg.sh help
#
# Why (P6 of the 2026-10-13 self-audit):
#
# 1. Scratch clusters can exhaust the small macOS SysV budget. A cached initdb template
#    avoids repeated initialization; all running clusters stop with pg_ctl -m fast.
#    Never SIGKILL a healthy postmaster as a shared-memory optimization. Reports of
#    Rosetta kernel accounting leaks have not been independently reproduced here.
# 2. A killed cluster can keep its segment, and a worker that dies
#    on a usage limit never reaches its last `pg_ctl stop`. Every cluster is registered with
#    the process that owns it (the nearest Claude Code CLI ancestor, or Codex; else the
#    parent of the calling shell), with that process's start time so a reused pid is seen
#    as gone. `reap`, which runs before every start, stops registered clusters whose
#    owner is gone. Clusters this script did not start are listed, never stopped.
# 3. `pg_ctl start` dies with "postmaster became multithreaded during startup" unless
#    LC_ALL is set, so LC_ALL and LANG are en_US.UTF-8 for every Postgres command here.
#
# start prints only `export ...` lines on stdout (PGHOST PGPORT PGUSER PGDATABASE
# DATABASE_URL SCRATCH_PG_DATA); notes go to stderr. Exit codes: 0 ok, 1 failure,
# 2 usage, 3 SysV shared memory exhausted (the message names the owner fix).
#
# Environment (all optional):
#   SCRATCH_PG_ROOT        cluster dirs              (default /tmp/scratch-pg)
#   SCRATCH_PG_STATE       registry, one JSON each   (default ~/.claude/state/scratch-pg)
#   SCRATCH_PG_LOG         one line per start/stop   (default ~/.claude/logs/scratch-pg.log)
#   SCRATCH_PG_CACHE       initdb template cache     (default ~/Library/Caches/scratch-pg)
#   SCRATCH_PG_BIN         Postgres bin dir          (default: newest Homebrew postgresql@N, arm64 first)
#   SCRATCH_PG_PORT_START  first port scanned        (default 55432)
#   SCRATCH_PG_SHMMNI      test knob: pretend kern.sysv.shmmni is this
#
# The boot-time shmall raise for the owner is config/scratch-pg-sysv-shm.plist.
# Tests: bash ~/.claude/scripts/scratch-pg.test.sh
set -euo pipefail
shopt -s nullglob

# An absolute path spelled the way pg_ctl spells -D for postgres (repeated slashes, "/./"
# and a trailing "/" removed), so a data dir read from the registry compares equal to the
# one `ps` prints. macOS $TMPDIR ends in "/", so "$TMPDIR/x" carries a "//" that pg_ctl
# drops; compared raw, no postmaster was ever recognized as ours and every stop refused.
canon() {
  local p="$1" two=// dot=/./ one=/
  case "$p" in /*) ;; *) p="$PWD/$p" ;; esac
  while :; do
    case "$p" in *//*) p="${p//$two/$one}" ;; */./*) p="${p//$dot/$one}" ;; *) break ;; esac
  done
  case "$p" in */.) p="${p%/.}" ;; esac
  [ "$p" = / ] || p="${p%/}"
  printf '%s' "${p:-/}"
}
abs() { canon "$1"; }
ROOT="$(abs "${SCRATCH_PG_ROOT:-/tmp/scratch-pg}")"
STATE="$(abs "${SCRATCH_PG_STATE:-$HOME/.claude/state/scratch-pg}")"
LOG="$(abs "${SCRATCH_PG_LOG:-$HOME/.claude/logs/scratch-pg.log}")"
CACHE="$(abs "${SCRATCH_PG_CACHE:-$HOME/Library/Caches/scratch-pg}")"
PORT_START="${SCRATCH_PG_PORT_START:-55432}"
PORT_SPAN=500
JQ="$(command -v jq 2>/dev/null || echo /usr/bin/jq)"
ME="$(id -un)"
MARKER=".scratch-pg-cluster"
export LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8

PG_BIN=""; MAJOR=""; TPL=""; TPL_LOCK=""
START_REG=""; START_CDIR=""; START_DATA=""; START_OK=0

usage() {
  cat <<'EOF'
scratch-pg.sh: throwaway native Postgres clusters that clean up after themselves.

  eval "$(scratch-pg.sh start [--name <label>] [--owner-pid <pid>])"
      Reaps orphans, checks SysV headroom, clones the cached initdb template, starts
      Postgres on a free port (from 55432) bound to 127.0.0.1 with its socket in the data
      dir, registers it, and prints export lines: PGHOST PGPORT PGUSER PGDATABASE
      DATABASE_URL SCRATCH_PG_DATA. User postgres, trust auth, fsync off.
  scratch-pg.sh stop <port|datadir|--mine|--all> [--keep-data] [--owner-pid <pid>]
      Stops registered clusters with pg_ctl -m fast, then removes their data dirs.
      --keep-data: clean `pg_ctl stop -m fast`, dir kept. --mine: clusters owned by the
      caller's owner (the nearest Claude Code CLI ancestor). Never stops unregistered ones.
  scratch-pg.sh list
      Registered clusters with postmaster and owner liveness, then any UNREGISTERED
      running postmaster (listed only).
  scratch-pg.sh reuse [--name <label>] [--owner-pid <pid>]
      Creates a fresh database in an idle running cluster owned by this caller.
      Starts a new cluster if none is available. Never borrows another owner's cluster.
  scratch-pg.sh reap [--dry-run]
      Stops every registered cluster whose owner process is gone (dead, or its pid now
      belongs to another process). One log line per stop. Exit 0 when nothing to do.

Exit codes: 0 ok, 1 failure, 2 usage, 3 SysV shared memory exhausted.
EOF
}

say() { printf 'scratch-pg: %s\n' "$*" >&2; }
die() { local code="${2:-1}"; say "$1"; exit "$code"; }
nap() { /bin/sleep "${1:-0.1}"; }
now_iso() { date '+%Y-%m-%dT%H:%M:%S%z'; }
log_line() { mkdir -p "$(dirname "$LOG")"; printf '%s %s\n' "$(now_iso)" "$*" >> "$LOG"; }

# --- processes ---------------------------------------------------------------------------
proc_cmd()   { ps -ww -o command= -p "$1" 2>/dev/null || true; }
proc_ppid()  { ps -o ppid= -p "$1" 2>/dev/null | tr -d ' ' || true; }
# In UTC: lstart is printed in local time, so a time zone change (macOS sets it by
# location) would read every live owner as "reused" and reap its clusters.
proc_start() { TZ=UTC ps -o lstart= -p "$1" 2>/dev/null | tr -s ' ' | sed 's/^ //; s/ $//' || true; }
proc_stat()  { ps -o stat= -p "$1" 2>/dev/null | tr -d ' ' || true; }
first_word_base() { local w="${1%% *}"; printf '%s' "${w##*/}"; }

is_agent_cli() { local b; b="$(first_word_base "$1")"; [ "$b" = claude ] || [ "$b" = codex ]; }

# The owner: the nearest ancestor that is the Claude Code CLI (or Codex); else the parent
# of the calling shell. A per-call shell dies when the tool call ends, so it is no owner.
# A forked subshell (the one `eval "$(... start)"` runs in) has the same command line as
# its shell, so those are skipped first: start and a later `stop --mine` agree.
find_owner() {
  local p="$PPID" hops=0 cmd sh up
  while [ -n "$p" ] && [ "$p" -gt 1 ] 2>/dev/null && [ "$hops" -lt 40 ]; do
    cmd="$(proc_cmd "$p")"
    if is_agent_cli "$cmd"; then printf '%s\n' "$p"; return 0; fi
    p="$(proc_ppid "$p")"; hops=$((hops + 1))
  done
  sh="$PPID"; hops=0
  while [ "$hops" -lt 10 ]; do
    up="$(proc_ppid "$sh")"
    [ -n "$up" ] && [ "$up" -gt 1 ] 2>/dev/null && [ "$(proc_cmd "$up")" = "$(proc_cmd "$sh")" ] || break
    sh="$up"; hops=$((hops + 1))
  done
  p="$(proc_ppid "$sh")"
  if [ -n "$p" ] && [ "$p" -gt 1 ] 2>/dev/null; then printf '%s\n' "$p"; else printf '%s\n' "$sh"; fi
}

owner_state() {  # <pid> <recorded lstart> -> alive | dead | reused
  local now st
  [ -n "$1" ] || { echo dead; return 0; }
  now="$(proc_start "$1")"
  [ -n "$now" ] || { echo dead; return 0; }
  st="$(proc_stat "$1")"
  case "$st" in Z*) echo dead; return 0 ;; esac
  if [ "$now" = "$2" ]; then echo alive; else echo reused; fi
}

pid_alive() { [ -n "$1" ] && kill -0 "$1" 2>/dev/null; }

# --- registry ----------------------------------------------------------------------------
jget() { "$JQ" -r --arg k "$2" '.[$k] // empty | tostring' "$1" 2>/dev/null || true; }

write_reg() {  # <file> <status> <postmaster pid> <shm key> <shm id>
  local tmp="$1.tmp.$$"
  "$JQ" -n \
    --arg id "$ID" --arg name "$NAME" --argjson port "$PORT" \
    --arg data_dir "$DATA" --arg cluster_dir "$CDIR" --arg log_file "$LOGF" \
    --arg started_at "$STARTED_AT" --arg cwd "$PWD" \
    --argjson owner_pid "$OWNER" --arg owner_start "$OWNER_START" --arg owner_cmd "$OWNER_CMD" \
    --arg bg_run_id "$BG_RUN_ID" --arg status "$2" --arg postmaster_pid "$3" \
    --arg shm_key "$4" --arg shm_id "$5" --arg pg_bin "$PG_BIN" \
    '{id:$id, name:$name, port:$port, data_dir:$data_dir, cluster_dir:$cluster_dir,
      log_file:$log_file, started_at:$started_at, cwd:$cwd, owner_pid:$owner_pid,
      owner_start:$owner_start, owner_cmd:$owner_cmd, bg_run_id:$bg_run_id, status:$status,
      postmaster_pid:$postmaster_pid, shm_key:$shm_key, shm_id:$shm_id, pg_bin:$pg_bin}' > "$tmp"
  mv "$tmp" "$1"
}

# Take a registry entry for stopping by renaming it (atomic; a second taker fails).
claim() {
  local base="${1%%.stopping.*}"
  mv "$1" "$base.stopping.$$" 2>/dev/null && printf '%s\n' "$base.stopping.$$"
}

# --- Postgres data dir and SysV segment --------------------------------------------------
pidfile_line() { if [ -f "$1/postmaster.pid" ]; then sed -n "${2}p" "$1/postmaster.pid" 2>/dev/null || true; fi; }

pm_alive() {  # <pid> <data dir>: that pid is a postmaster running on exactly this data dir
  local cmd want
  [ -n "$1" ] && [ -n "$2" ] || return 1
  want="$(canon "$2")"
  cmd="$(proc_cmd "$1")"
  case "$cmd" in
    */postgres\ -D\ "$want" | */postgres\ -D\ "$want"\ * | postgres\ -D\ "$want" | postgres\ -D\ "$want"\ *) return 0 ;;
  esac
  return 1
}

seg_row()   { ipcs -ma 2>/dev/null | awk -v id="$1" '$1=="m" && $2==id {print $3, $5, $9; exit}' || true; }
seg_count() { ipcs -m 2>/dev/null | awk '$1=="m"{n++} END{print n+0}' || echo 0; }

# Prefer the native system utility when reclaiming an idle orphan segment.
ipcrm_native() {
  if [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = 1 ]; then
    arch -arm64 /usr/bin/ipcrm "$@"
  else
    /usr/bin/ipcrm "$@"
  fi
}

free_segment() {  # <shm id> <decimal key>: removed only if still this cluster's, ours, and idle
  local id="$1" key="$2" row="" rkey="" rowner="" rnatt="" i
  if [ -z "$id" ] || [ -z "$key" ]; then echo none; return 0; fi
  for i in $(seq 1 30); do   # the children may still be detaching
    row="$(seg_row "$id")"
    [ -n "$row" ] || { echo none; return 0; }
    read -r rkey rowner rnatt <<<"$row"
    [ "$rnatt" = 0 ] && break
    nap 0.1
  done
  [ "$rkey" = "$(printf '0x%08x' "$key")" ] || { echo "none(id-reused)"; return 0; }
  [ "$rowner" = "$ME" ] || { echo "kept(owner=$rowner)"; return 0; }
  [ "$rnatt" = 0 ] || { echo "kept(nattch=$rnatt)"; return 0; }
  if ipcrm_native -m "$id" 2>/dev/null; then echo freed; else echo "kept(ipcrm-failed)"; fi
}

remove_dir() {  # <cluster dir> <data dir>: only a dir this script made, holding that data dir
  local cdir="$1" data="$2"
  [ -n "$cdir" ] && [ -d "$cdir" ] || return 0
  [ -f "$cdir/$MARKER" ] || { say "not deleting $cdir (no $MARKER marker)"; return 0; }
  case "$data" in "$cdir"/*) ;; *) say "not deleting $cdir (data dir $data is not inside it)"; return 0 ;; esac
  rm -rf "$cdir"
}

# Stop a cluster normally. A failed or unverified stop keeps its directory and registry.
discard_cluster() {  # <data dir> <cluster dir> <registry shm id> <registry shm key>
  local data="$1" cdir="$2" id="$3" key="$4" pm line7 pmstate=none shm bin
  pm="$(pidfile_line "$data" 1)"
  line7="$(pidfile_line "$data" 7)"
  if [ -n "$line7" ]; then
    key="$(printf '%s\n' "$line7" | awk '{print $1}')"
    id="$(printf '%s\n' "$line7" | awk '{print $2}')"
  fi
  if [ -n "$pm" ] && pm_alive "$pm" "$data"; then
    bin="${PG_BIN:-}"
    [ -x "$bin/pg_ctl" ] || { find_pg_bin; bin="$PG_BIN"; }
    if ! "$bin/pg_ctl" -D "$data" -m fast -w -t 60 stop </dev/null >/dev/null 2>&1; then
      echo "pm=pg_ctl-stop-failed shm=kept data=kept"
      return 2
    fi
    pmstate=stopped
  elif [ -n "$pm" ] && pid_alive "$pm"; then
    # A live postgres holds the pid file's pid but not with this exact -D: never delete under it.
    echo "pm=unverified($pm) shm=kept data=kept"
    return 2
  elif [ -n "$pm" ]; then
    pmstate=dead
  fi
  shm="$(free_segment "$id" "$key")"
  case "$shm" in kept*) echo "pm=$pmstate shm=$shm data=kept"; return 2 ;; esac
  remove_dir "$cdir" "$data"
  echo "pm=$pmstate shm=$shm"
}

# Stop one registered cluster and log it. <registry file> <log label> <keep data 0|1>
stop_entry() {
  local f="$1" label="$2" keep="$3" c id port data cdir bin res pm opid bg
  c="$(claim "$f")" || { say "$(basename "$f") is already being stopped by another process"; return 0; }
  id="$(jget "$c" id)"; port="$(jget "$c" port)"; data="$(jget "$c" data_dir)"; cdir="$(jget "$c" cluster_dir)"
  opid="$(jget "$c" owner_pid)"; bg="$(jget "$c" bg_run_id)"
  if [ "$keep" = 1 ]; then
    bin="$(jget "$c" pg_bin)"; [ -x "$bin/pg_ctl" ] || { find_pg_bin; bin="$PG_BIN"; }
    pm="$(pidfile_line "$data" 1)"
    if [ -n "$pm" ] && pm_alive "$pm" "$data"; then
      if "$bin/pg_ctl" -D "$data" -m fast -w -t 60 stop </dev/null >/dev/null 2>&1; then
        res="pm=stopped(pg_ctl) shm=returned-by-postgres data=kept"
      else
        mv "$c" "${c%%.stopping.*}"   # still running: keep it registered
        log_line "$label id=$id port=$port owner_pid=$opid pm=pg_ctl-stop-failed (still registered)"
        say "pg_ctl stop failed for $id (port $port); it stays registered"; return 1
      fi
    elif [ -n "$pm" ] && pid_alive "$pm"; then
      mv "$c" "${c%%.stopping.*}"
      say "not stopping $id: live pid $pm could not be verified; it stays registered"
      return 1
    else
      res="pm=none data=kept"
    fi
  else
    if ! res="$(discard_cluster "$data" "$cdir" "$(jget "$c" shm_id)" "$(jget "$c" shm_key)")"; then
      mv "$c" "${c%%.stopping.*}"     # an unrecognized live postmaster: touch nothing
      log_line "$label id=$id port=$port owner_pid=$opid $res (still registered)"
      say "not stopping $id (port $port): $res; it stays registered"; return 1
    fi
    res="$res data=removed"
  fi
  rm -f "$c"
  log_line "$label id=$id port=$port owner_pid=$opid bg_run_id=${bg:-none} $res"
  say "stopped $id (port $port): $res"
}

# --- SysV headroom -----------------------------------------------------------------------
exhausted() {  # <what failed>
  local mni all idle
  mni="${SCRATCH_PG_SHMMNI:-$(sysctl -n kern.sysv.shmmni 2>/dev/null || echo '?')}"
  all="$(sysctl -n kern.sysv.shmall 2>/dev/null || echo '?')"
  idle="$(ipcs -ma 2>/dev/null | awk -v me="$ME" '$1=="m" && $5==me && $9==0 {printf "%s ", $2}' || true)"
  cat >&2 <<EOF
scratch-pg: macOS SysV shared memory is exhausted: $1.
  Segments in use: $(seg_count) of kern.sysv.shmmni=$mni. kern.sysv.shmall=$all units of 4 KB.
  The reaper already ran. Check both segment slots and total shared-memory headroom.
  Idle segments of yours (0 attached, not removed automatically): ${idle:-none}.
  If one is a dead cluster's, \`arch -arm64 /usr/bin/ipcrm -m <id>\` gives its budget back.
  Owner fix (Zalo's password): restart the Mac, or \`sudo sysctl kern.sysv.shmall=4096\`
  (lasts until restart). Permanent: install ~/.claude/config/scratch-pg-sysv-shm.plist
  (the one command is in its header). Do not retry in a loop; say the proof is owed.
EOF
  exit 3
}

check_headroom() {
  local n mni
  n="$(seg_count)"
  mni="${SCRATCH_PG_SHMMNI:-$(sysctl -n kern.sysv.shmmni 2>/dev/null || echo 32)}"
  if [ "$n" -ge "$mni" ]; then exhausted "$n of kern.sysv.shmmni=$mni segment slots are in use"; fi
}

# --- Postgres binaries and the template --------------------------------------------------
find_pg_bin() {
  local d best="" bestv=0 v
  if [ -n "${SCRATCH_PG_BIN:-}" ]; then
    [ -x "$SCRATCH_PG_BIN/pg_ctl" ] && [ -x "$SCRATCH_PG_BIN/initdb" ] || die "SCRATCH_PG_BIN=$SCRATCH_PG_BIN has no pg_ctl/initdb" 2
    best="$SCRATCH_PG_BIN"
    bestv="$("$best/postgres" --version 2>/dev/null | awk '{print $3}' | cut -d. -f1 || true)"
  else
    # arm64 Homebrew first: on equal versions the first one found wins.
    for d in /opt/homebrew/opt/postgresql@*/bin /usr/local/opt/postgresql@*/bin \
             /opt/homebrew/opt/postgresql/bin /usr/local/opt/postgresql/bin; do
      [ -x "$d/initdb" ] && [ -x "$d/pg_ctl" ] && [ -x "$d/postgres" ] || continue
      v="$("$d/postgres" --version 2>/dev/null | awk '{print $3}' | cut -d. -f1 || true)"
      case "$v" in '' | *[!0-9]*) continue ;; esac
      if [ "$v" -gt "$bestv" ]; then best="$d"; bestv="$v"; fi
    done
    if [ -z "$best" ]; then
      d="$(dirname "$(command -v pg_ctl 2>/dev/null || echo /nonexistent/pg_ctl)")"
      if [ -x "$d/initdb" ] && [ -x "$d/postgres" ]; then
        best="$d"; bestv="$("$d/postgres" --version 2>/dev/null | awk '{print $3}' | cut -d. -f1 || true)"
      fi
    fi
  fi
  [ -n "$best" ] || die "no native Postgres found (looked for Homebrew postgresql@N in /opt/homebrew and /usr/local, then PATH); set SCRATCH_PG_BIN"
  PG_BIN="$best"; MAJOR="${bestv:-x}"
}

ensure_template() {
  local lock b waited=0 age
  TPL="$CACHE/pg$MAJOR-template"
  [ -f "$TPL/PG_VERSION" ] && return 0
  mkdir -p "$CACHE"
  lock="$CACHE/.lock-pg$MAJOR"
  until mkdir "$lock" 2>/dev/null; do
    [ -f "$TPL/PG_VERSION" ] && return 0
    age=$(( $(date +%s) - $(stat -f %m "$lock" 2>/dev/null || date +%s) ))
    if [ "$age" -gt 300 ]; then rmdir "$lock" 2>/dev/null || true; continue; fi
    waited=$((waited + 1))
    [ "$waited" -lt 1200 ] || die "timed out waiting for $lock (another start is building the template)"
    nap 0.1
  done
  TPL_LOCK="$lock"
  if [ ! -f "$TPL/PG_VERSION" ]; then
    b="$CACHE/.build-$$"; rm -rf "$b"; mkdir -p "$b"
    say "building the pg$MAJOR template once (initdb) at $TPL"
    if ! "$PG_BIN/initdb" -D "$b/data" -U postgres -A trust -E UTF8 --locale=en_US.UTF-8 --no-sync \
        </dev/null >"$b/initdb.log" 2>&1; then
      if grep -qE 'shmget|shared memory segment' "$b/initdb.log"; then
        rm -rf "$b"; exhausted "initdb could not create its shared memory segment (shmget)"
      fi
      tail -20 "$b/initdb.log" >&2 || true
      rm -rf "$b"; die "initdb failed (output above)"
    fi
    mv "$b/data" "$TPL"
    rm -rf "$b"
  fi
  rmdir "$lock" 2>/dev/null || true
  TPL_LOCK=""
}

# --- ports -------------------------------------------------------------------------------
registered_ports() { local f; for f in "$STATE"/*.json "$STATE"/*.json.stopping.*; do jget "$f" port; done; }

port_free() {
  lsof -nP -iTCP:"$1" -sTCP:LISTEN -t >/dev/null 2>&1 && return 1
  perl -MSocket -e 'socket(S, PF_INET, SOCK_STREAM, getprotobyname("tcp")) or exit 2;
                    bind(S, sockaddr_in($ARGV[0], INADDR_LOOPBACK)) or exit 1; exit 0' "$1"
}

pick_port() {  # <first port to try>
  local p="$1" used
  used=" $(registered_ports | tr '\n' ' ') "
  while [ "$p" -le $((PORT_START + PORT_SPAN)) ]; do
    case "$used" in *" $p "*) p=$((p + 1)); continue ;; esac
    if port_free "$p"; then printf '%s\n' "$p"; return 0; fi
    p=$((p + 1))
  done
  return 1
}

# --- commands ----------------------------------------------------------------------------
on_exit() {
  local rc=$?
  set +e
  [ -n "$TPL_LOCK" ] && rmdir "$TPL_LOCK" 2>/dev/null
  if [ -n "$START_REG" ] && [ "$START_OK" != 1 ]; then
    if discard_cluster "$START_DATA" "$START_CDIR" "" "" >/dev/null 2>&1; then
      rm -f "$START_REG"
    else
      say "failed start cleanup retained $START_REG for inspection"
    fi
  fi
  exit "$rc"
}
trap on_exit EXIT
trap 'exit 130' INT TERM HUP

shq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

cmd_start() {
  local opid="" attempt started=0 out pm line7 port0
  NAME="pg"
  while [ $# -gt 0 ]; do
    case "$1" in
      --name) [ $# -ge 2 ] || die "--name needs a value" 2; NAME="$2"; shift ;;
      --owner-pid) [ $# -ge 2 ] || die "--owner-pid needs a pid" 2; opid="$2"; shift ;;
      *) die "start: unknown argument $1 (see: scratch-pg.sh help)" 2 ;;
    esac
    shift
  done
  NAME="$(printf '%s' "$NAME" | tr -c 'A-Za-z0-9._-' '-' | cut -c1-40)"; [ -n "$NAME" ] || NAME=pg
  if [ -n "$opid" ]; then
    case "$opid" in '' | *[!0-9]*) die "--owner-pid must be a number" 2 ;; esac
    [ -n "$(proc_start "$opid")" ] || die "--owner-pid $opid is not a running process" 2
    OWNER="$opid"
  else
    OWNER="$(find_owner)"
  fi
  OWNER_START="$(proc_start "$OWNER")"
  OWNER_CMD="$(proc_cmd "$OWNER" | cut -c1-160)"
  BG_RUN_ID="${BG_RUN_ID:-}"
  if [ -z "$BG_RUN_ID" ] && [ -n "${BG_REPORT_DRAFT:-}" ]; then BG_RUN_ID="$(basename "$BG_REPORT_DRAFT")"; BG_RUN_ID="${BG_RUN_ID%.draft.md}"; fi

  # pg_ctl also resolves "..", which canon does not: such a data dir would never be recognized.
  case "$ROOT" in */.. | */../*) die "SCRATCH_PG_ROOT must not contain a '..' segment: $ROOT" 2 ;; esac
  find_pg_bin
  mkdir -p "$ROOT" "$STATE"
  chmod 700 "$STATE" 2>/dev/null || true

  cmd_reap >&2 || say "reap failed; starting anyway"   # opportunistic cleanup first
  check_headroom
  ensure_template

  port0="$PORT_START"
  for attempt in 1 2 3 4 5; do
    PORT="$(pick_port "$port0")" || die "no free TCP port in $PORT_START..$((PORT_START + PORT_SPAN))"
    CDIR="$(mktemp -d "$ROOT/$NAME-XXXXXX")"
    touch "$CDIR/$MARKER"
    ID="$(basename "$CDIR")"; DATA="$CDIR/data"; LOGF="$CDIR/server.log"; STARTED_AT="$(now_iso)"
    START_REG="$STATE/$ID.json"; START_CDIR="$CDIR"; START_DATA="$DATA"
    [ $(( ${#DATA} + ${#PORT} + 11 )) -lt 104 ] || die "socket path $DATA/.s.PGSQL.$PORT is too long for macOS (104 bytes); use a shorter SCRATCH_PG_ROOT"
    write_reg "$START_REG" starting "" "" ""
    if ! /bin/cp -cR "$TPL" "$DATA" 2>/dev/null; then rm -rf "$DATA"; /bin/cp -R "$TPL" "$DATA"; fi
    chmod 700 "$DATA"
    {
      printf '\n# scratch-pg.sh\n'
      printf 'port = %s\n' "$PORT"
      printf "listen_addresses = '127.0.0.1'\n"
      printf "unix_socket_directories = '%s'\n" "$(printf '%s' "$DATA" | sed "s/'/''/g")"
      printf 'fsync = off\nsynchronous_commit = off\nfull_page_writes = off\n'
    } >> "$DATA/postgresql.conf"
    if "$PG_BIN/pg_ctl" -D "$DATA" -l "$LOGF" -w -t 60 start </dev/null >"$CDIR/pg_ctl.out" 2>&1; then
      started=1; break
    fi
    out="$(cat "$CDIR/pg_ctl.out" "$LOGF" 2>/dev/null || true)"
    if printf '%s' "$out" | grep -qE 'shmget|could not create shared memory segment'; then
      exhausted "Postgres could not create its shared memory segment (shmget)"
    fi
    if printf '%s' "$out" | grep -qE 'could not bind|Address already in use|could not create any TCP/IP sockets'; then
      say "port $PORT was taken while starting; trying the next one"
      discard_cluster "$DATA" "$CDIR" "" "" >/dev/null 2>&1 || true
      rm -f "$START_REG"; START_REG=""; START_CDIR=""; START_DATA=""
      port0=$((PORT + 1))
      continue
    fi
    printf '%s\n' "$out" | tail -20 >&2
    die "pg_ctl start failed (log above)"
  done
  [ "$started" = 1 ] || die "could not start after 5 port collisions"

  pm="$(pidfile_line "$DATA" 1)"; line7="$(pidfile_line "$DATA" 7)"
  write_reg "$START_REG" running "$pm" "$(printf '%s\n' "$line7" | awk '{print $1}')" "$(printf '%s\n' "$line7" | awk '{print $2}')"
  START_OK=1
  log_line "start id=$ID port=$PORT owner_pid=$OWNER bg_run_id=${BG_RUN_ID:-none} data=$DATA"
  say "started '$NAME' as $ID on port $PORT (owner pid $OWNER, $(first_word_base "$OWNER_CMD")); stop: scratch-pg.sh stop $PORT"
  printf 'export PGHOST=127.0.0.1\n'
  printf 'export PGPORT=%s\n' "$PORT"
  printf 'export PGUSER=postgres\n'
  printf 'export PGDATABASE=postgres\n'
  printf 'export DATABASE_URL=postgresql://postgres@127.0.0.1:%s/postgres\n' "$PORT"
  printf 'export SCRATCH_PG_DATA=%s\n' "$(shq "$DATA")"
}

norm_dir() { if [ -d "$1" ]; then (cd "$1" && pwd -P); else printf '%s' "${1%/}"; fi; }

cmd_reuse() {
  local opid="" args=("$@") f owner start data pm port bin busy db
  while [ $# -gt 0 ]; do
    case "$1" in
      --owner-pid) [ $# -ge 2 ] || die "--owner-pid needs a pid" 2; opid="$2"; shift ;;
      --name) [ $# -ge 2 ] || die "--name needs a value" 2; shift ;;
      *) die "reuse: unknown argument $1" 2 ;;
    esac
    shift
  done
  owner="${opid:-$(find_owner)}"
  case "$owner" in '' | *[!0-9]*) die "--owner-pid must be a number" 2 ;; esac
  start="$(proc_start "$owner")"
  [ -n "$start" ] || die "--owner-pid $owner is not a running process" 2
  for f in "$STATE"/*.json; do
    [ "$(jget "$f" owner_pid)" = "$owner" ] && [ "$(jget "$f" owner_start)" = "$start" ] || continue
    [ "$(jget "$f" status)" = running ] || continue
    data="$(jget "$f" data_dir)"; pm="$(pidfile_line "$data" 1)"
    pm_alive "$pm" "$data" || continue
    port="$(jget "$f" port)"; bin="$(jget "$f" pg_bin)"
    busy="$("$bin/psql" -h 127.0.0.1 -p "$port" -U postgres -d postgres -Atc \
      "SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend' AND pid <> pg_backend_pid()" 2>/dev/null)" || continue
    [ "$busy" = 0 ] || continue
    db="scratch_$$_$(date +%s)"
    "$bin/createdb" -h 127.0.0.1 -p "$port" -U postgres "$db" >/dev/null 2>&1 || continue
    log_line "reuse id=$(jget "$f" id) port=$port owner_pid=$owner database=$db"
    printf 'export PGHOST=127.0.0.1\nexport PGPORT=%s\nexport PGUSER=postgres\nexport PGDATABASE=%s\n' "$port" "$db"
    printf 'export DATABASE_URL=postgresql://postgres@127.0.0.1:%s/%s\n' "$port" "$db"
    printf 'export SCRATCH_PG_DATA=%s\n' "$(shq "$data")"
    return 0
  done
  cmd_start "${args[@]}"
}

cmd_stop() {
  local target="" keep=0 opid="" f list="" me="" me_start="" t d c
  while [ $# -gt 0 ]; do
    case "$1" in
      --keep-data) keep=1 ;;
      --owner-pid) [ $# -ge 2 ] || die "--owner-pid needs a pid" 2; opid="$2"; shift ;;
      --mine | --all) target="$1" ;;
      -*) die "stop: unknown flag $1 (see: scratch-pg.sh help)" 2 ;;
      *) target="$1" ;;
    esac
    shift
  done
  [ -n "$target" ] || die "stop needs <port|datadir|--mine|--all>" 2
  if [ "$target" = --mine ]; then
    me="${opid:-$(find_owner)}"; me_start="$(proc_start "$me")"
  fi
  t=""; case "$target" in --mine | --all) ;; *[!0-9]*) t="$(norm_dir "$target")" ;; esac
  for f in "$STATE"/*.json; do
    case "$target" in
      --all) list="$list$f"$'\n' ;;
      --mine) [ "$(jget "$f" owner_pid)" = "$me" ] && [ "$(jget "$f" owner_start)" = "$me_start" ] && list="$list$f"$'\n' ;;
      *[!0-9]*)
        d="$(norm_dir "$(jget "$f" data_dir)")"; c="$(norm_dir "$(jget "$f" cluster_dir)")"
        if [ "$t" = "$d" ] || [ "$t" = "$c" ]; then list="$list$f"$'\n'; fi ;;
      *) [ "$(jget "$f" port)" = "$target" ] && list="$list$f"$'\n' ;;
    esac
  done
  if [ -z "$list" ]; then
    case "$target" in
      --mine | --all) say "nothing to stop"; return 0 ;;
      *) die "$target is not a cluster registered by scratch-pg.sh; it did not start it, so it will not stop it (see: scratch-pg.sh list)" ;;
    esac
  fi
  local failed=0
  while IFS= read -r f <&3; do
    [ -n "$f" ] || continue
    stop_entry "$f" stop "$keep" || failed=1
  done 3<<<"$list"
  return "$failed"
}

cmd_reap() {
  local dry=0 f n=0 opid ostart ostate claimer why failed=0
  while [ $# -gt 0 ]; do
    case "$1" in --dry-run) dry=1 ;; *) die "reap: unknown argument $1" 2 ;; esac
    shift
  done
  [ -d "$STATE" ] || { say "reap: nothing to do"; return 0; }
  for f in "$STATE"/*.json "$STATE"/*.json.stopping.*; do
    [ -e "$f" ] || continue
    case "$f" in
      *.stopping.*)
        claimer="${f##*.stopping.}"
        pid_alive "$claimer" && continue          # another process is stopping it right now
        why="unfinished-stop" ;;
      *)
        opid="$(jget "$f" owner_pid)"; ostart="$(jget "$f" owner_start)"
        ostate="$(owner_state "$opid" "$ostart")"
        [ "$ostate" = alive ] && continue
        why="owner-$ostate" ;;
    esac
    n=$((n + 1))
    if [ "$dry" = 1 ]; then
      printf 'would-stop id=%s port=%s owner_pid=%s reason=%s data=%s\n' \
        "$(jget "$f" id)" "$(jget "$f" port)" "$(jget "$f" owner_pid)" "$why" "$(jget "$f" data_dir)"
      continue
    fi
    stop_entry "$f" "reap reason=$why" 0 || failed=1
  done
  [ "$n" -gt 0 ] || say "reap: nothing to do"
  return "$failed"
}

cmd_list() {
  local f any=0 regdata=" " id port data pm pmstate ostate owner bg started st line pid rest d p n mni
  [ $# -eq 0 ] || die "list takes no arguments" 2
  printf '%-24s %-6s %-11s %-40s %-25s %s\n' ID PORT POSTMASTER OWNER STARTED DATA
  for f in "$STATE"/*.json "$STATE"/*.json.stopping.*; do
    [ -e "$f" ] || continue
    any=1
    id="$(jget "$f" id)"; port="$(jget "$f" port)"; data="$(jget "$f" data_dir)"
    started="$(jget "$f" started_at)"; st="$(jget "$f" status)"; bg="$(jget "$f" bg_run_id)"
    pm="$(pidfile_line "$data" 1)"
    if [ -n "$pm" ] && pm_alive "$pm" "$data"; then pmstate="running"; elif [ "$st" = starting ]; then pmstate="starting"; else pmstate="DEAD"; fi
    case "$f" in *.stopping.*) pmstate="$pmstate,stopping" ;; esac
    ostate="$(owner_state "$(jget "$f" owner_pid)" "$(jget "$f" owner_start)")"
    owner="$(jget "$f" owner_pid) $ostate ($(first_word_base "$(jget "$f" owner_cmd)"))"
    [ -n "$bg" ] && owner="$owner bg=$bg"
    printf '%-24s %-6s %-11s %-40s %-25s %s\n' "$id" "$port" "$pmstate" "$owner" "$started" "$data"
    regdata="$regdata$data "
  done
  [ "$any" = 1 ] || echo "(no registered clusters)"
  echo
  echo "UNREGISTERED postmasters (not started by scratch-pg.sh; listed only, never stopped):"
  n=0
  while read -r pid rest; do
    [ -n "$pid" ] || continue
    d="$(printf '%s\n' "$rest" | sed -n 's/.* -D \([^ ]*\).*/\1/p')"
    case "$regdata" in *" ${d:-/nonexistent} "*) continue ;; esac
    p="$(lsof -nP -a -p "$pid" -iTCP -sTCP:LISTEN -Fn 2>/dev/null | sed -n 's/^n.*:\([0-9][0-9]*\)$/\1/p' | head -1 || true)"
    [ -n "$p" ] || p="$(pidfile_line "${d:-/nonexistent}" 4)"
    printf '  UNREGISTERED pid=%s port=%s data=%s\n' "$pid" "${p:-?}" "${d:-?}"
    n=$((n + 1))
  done < <(ps -axo pid=,command= | awk '{c=$2; m=split(c, a, "/"); if (a[m]=="postgres" || a[m]=="postmaster") print}')
  [ "$n" -gt 0 ] || echo "  (none)"
  mni="${SCRATCH_PG_SHMMNI:-$(sysctl -n kern.sysv.shmmni 2>/dev/null || echo '?')}"
  echo
  echo "SysV segments in use: $(seg_count) of kern.sysv.shmmni=$mni (shmall=$(sysctl -n kern.sysv.shmall 2>/dev/null || echo '?'))"
}

cmd="${1:-help}"
[ $# -gt 0 ] && shift
case "$cmd" in
  start) cmd_start "$@" ;;
  reuse) cmd_reuse "$@" ;;
  stop) cmd_stop "$@" ;;
  list) cmd_list "$@" ;;
  reap) cmd_reap "$@" ;;
  help | -h | --help) usage ;;
  *) usage >&2; exit 2 ;;
esac
