#!/bin/bash
# Tests for scratch-pg.sh. Every cluster, registry entry, log line and the initdb template
# live under one temp dir (SCRATCH_PG_ROOT / _STATE / _LOG / _CACHE), ports start at 56432,
# and the EXIT trap discards every cluster this suite started, registered or not. The real
# ~/.claude/state/scratch-pg, ~/.claude/logs/scratch-pg.log and template cache are never
# touched, and no cluster the suite did not start is ever stopped.
#
# SCRATCH_PG_TEST_HEADROOM=1 adds the kernel budget test: it compiles a probe that fills the
# SysV shmall budget for about 10 ms to measure it, so a Postgres start elsewhere on this Mac
# in that window would fail. That is why it is opt in.
S="$(cd "$(dirname "$0")" && pwd)/scratch-pg.sh"; pass=0; fail=0; skip=0
ok() { pass=$((pass + 1)); echo "ok   $1"; }; bad() { fail=$((fail + 1)); echo "FAIL $1"; }
skipped() { skip=$((skip + 1)); echo "skip $1"; }
[ -x "$S" ] || { echo "FAIL scratch-pg.sh is not executable"; echo "0 passed, 1 failed"; exit 1; }

# macOS $TMPDIR ends in "/": without the strip, T holds a "//" that postgres never shows in
# `ps`, and the cleanup below would not recognize this suite's own clusters.
tbase="${TMPDIR:-/tmp}"; T="$(mktemp -d "${tbase%/}/spg.XXXX")"
export SCRATCH_PG_ROOT="$T/root" SCRATCH_PG_STATE="$T/state" SCRATCH_PG_LOG="$T/scratch-pg.log" \
       SCRATCH_PG_CACHE="$T/cache" SCRATCH_PG_PORT_START=56432 LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8
unset BG_REPORT_DRAFT SCRATCH_PG_SHMMNI
SLEEPERS=""

cleanup() {
  set +e
  [ -f "$T/hidden.json" ] && mv "$T/hidden.json" "$T/state/hidden.json"
  "$S" stop --all >/dev/null 2>&1
  # Anything left: attempt a normal stop; never force-kill a failed test cluster.
  for pf in "$T"/root/*/data/postmaster.pid; do
    [ -f "$pf" ] || continue
    pm="$(sed -n 1p "$pf")"; id="$(sed -n 7p "$pf" | awk '{print $2}')"
    case "$(ps -o command= -p "$pm" 2>/dev/null)" in *"$T/root/"*)
      bin="$(dirname "${PSQL:-/nonexistent/psql}")"
      "$bin/pg_ctl" -D "$(dirname "$pf")" -m fast -w -t 60 stop >/dev/null 2>&1 || continue ;;
    esac
    for i in $(seq 1 50); do
      n="$(ipcs -ma | awk -v id="$id" '$1=="m" && $2==id {print $9}')"
      [ -z "$n" ] || [ "$n" = 0 ] && break
      sleep 0.1
    done
    [ -n "$id" ] && [ "$n" = 0 ] && arch -arm64 /usr/bin/ipcrm -m "$id" 2>/dev/null
    echo "cleanup: checked leftover $(dirname "$(dirname "$pf")")"
  done
  for p in $SLEEPERS; do kill "$p" 2>/dev/null; wait "$p" 2>/dev/null; done
  if find "$T/root" -name postmaster.pid -print 2>/dev/null | grep -q .; then
    echo "cleanup: retained $T because a postmaster.pid remains; inspect before removal"
  else
    rm -rf "$T"
  fi
}
trap cleanup EXIT

lstart() { TZ=UTC ps -o lstart= -p "$1" 2>/dev/null | tr -s ' ' | sed 's/^ //; s/ $//'; }
envof() { printf '%s\n' "$1" | sed -n "s/^export $2=//p" | sed "s/^'//; s/'\$//"; }
regof() { local f; for f in "$T"/state/*.json; do [ -f "$f" ] && [ "$(jq -r .port "$f")" = "$1" ] && echo "$f"; done; }
q1() { "$PSQL" -h 127.0.0.1 -p "$1" -U postgres -d postgres -Atc 'select 1' 2>/dev/null; }
segs() { ipcs -m | awk '$1=="m"{n++} END{print n+0}'; }
seg_exists() { ipcs -m | awk -v id="$1" '$1=="m" && $2==id {f=1} END{exit !f}'; }
logcount() { [ -f "$SCRATCH_PG_LOG" ] && wc -l < "$SCRATCH_PG_LOG" | tr -d ' ' || echo 0; }
start() { "$S" start "$@" 2>>"$T/stderr.log"; }
# A stand-in owner process. Wait until the child has exec'd sleep: killed before that, the
# forked bash child would still hold this suite's EXIT trap and run cleanup (bash 3.2).
new_sleeper() {
  local i
  sleep 600 & SLEEPERS="$SLEEPERS $!"; LAST_SLEEPER=$!
  for i in $(seq 1 50); do
    case "$(ps -o command= -p "$LAST_SLEEPER" 2>/dev/null)" in sleep*) return 0 ;; esac
    sleep 0.05
  done
}
# The nearest claude/codex ancestor of this test shell (empty when there is none).
agent_ancestor() {
  local p=$$ c b
  while [ -n "$p" ] && [ "$p" -gt 1 ]; do
    c="$(ps -o command= -p "$p")"; c="${c%% *}"; b="${c##*/}"
    if [ "$b" = claude ] || [ "$b" = codex ]; then echo "$p"; return; fi
    p="$(ps -o ppid= -p "$p" | tr -d ' ')"
  done
}
in_my_chain() {  # <pid>: this test shell or one of its ancestors
  local p=$$
  while [ -n "$p" ] && [ "$p" -gt 1 ]; do [ "$p" = "$1" ] && return 0; p="$(ps -o ppid= -p "$p" | tr -d ' ')"; done
  return 1
}

# 1. usage
"$S" help | grep -q 'reap \[--dry-run\]' && ok "help prints the usage" || bad "help"
"$S" nope >/dev/null 2>&1; rc=$?; [ $rc -eq 2 ] && ok "unknown command -> exit 2" || bad "unknown command rc=$rc"
"$S" start --bogus >/dev/null 2>&1; rc=$?; [ $rc -eq 2 ] && ok "unknown start flag -> exit 2" || bad "start --bogus rc=$rc"
new_sleeper; dead=$LAST_SLEEPER; kill "$dead"; wait "$dead" 2>/dev/null
"$S" start --owner-pid "$dead" >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ -z "$(ls "$T/state" 2>/dev/null)" ] && ok "--owner-pid of a dead process -> exit 2, nothing registered" || bad "dead --owner-pid rc=$rc"

# 2. a real start: psql works through the printed env, the registry holds the owner
out="$(BG_REPORT_DRAFT=/tmp/bridge/bg9-1234.draft.md start --name t1 --owner-pid $$)"; rc=$?
if [ "$rc" -ne 0 ]; then
  bad "first real cluster could not start (exit $rc); remaining integration checks cannot run"
  cat "$T/stderr.log"
  echo "$pass passed, $fail failed, remaining integration checks not run"
  exit 1
fi
P1="$(envof "$out" PGPORT)"; D1="$(envof "$out" SCRATCH_PG_DATA)"; R1="$(regof "$P1")"
PSQL="$(jq -r .pg_bin "$R1" 2>/dev/null)/psql"
nonexport="$(printf '%s\n' "$out" | grep -vc '^export ')"
got="$( (eval "$out"; "$PSQL" -Atc 'select 1') 2>&1)"
[ $rc -eq 0 ] && [ "$nonexport" = 0 ] && [ "$got" = 1 ] && [ -d "$D1" ] \
  && [ "$(envof "$out" DATABASE_URL)" = "postgresql://postgres@127.0.0.1:$P1/postgres" ] \
  && [ "$(envof "$out" PGUSER)" = postgres ] && [ "$(envof "$out" PGHOST)" = 127.0.0.1 ] \
  && ok "start: only export lines on stdout, eval + psql 'select 1' -> 1 (port $P1)" || bad "start rc=$rc got=$got out=$out"
[ -n "$R1" ] && [ "$(jq -r .owner_pid "$R1")" = "$$" ] && [ "$(jq -r .owner_start "$R1")" = "$(lstart $$)" ] \
  && [ "$(jq -r .bg_run_id "$R1")" = bg9-1234 ] && [ "$(jq -r .cwd "$R1")" = "$PWD" ] \
  && [ "$(jq -r .data_dir "$R1")" = "$D1" ] && [ -n "$(jq -r .log_file "$R1")" ] && [ -n "$(jq -r .started_at "$R1")" ] \
  && [ "$(jq -r .status "$R1")" = running ] && [ -n "$(jq -r .owner_cmd "$R1")" ] \
  && ok "registry: port, data dir, log, started_at, cwd, owner pid + start time, owner_cmd, bg_run_id" || bad "registry $(cat "$R1" 2>/dev/null)"
grep -q "unix_socket_directories = '$D1'" "$D1/postgresql.conf" && [ -S "$D1/.s.PGSQL.$P1" ] \
  && ok "socket lives in the data dir" || bad "socket dir"

# Reuse only this owner's idle cluster and create an empty, distinct database.
reuse_out="$("$S" reuse --owner-pid $$)"; reuse_rc=$?
reuse_db="$(envof "$reuse_out" PGDATABASE)"
reuse_got="$( (eval "$reuse_out"; "$PSQL" -Atc 'select current_database()') 2>&1)"
[ "$reuse_rc" = 0 ] && [ "$(envof "$reuse_out" PGPORT)" = "$P1" ] && [ "$reuse_db" != postgres ] \
  && [ "$reuse_got" = "$reuse_db" ] && ok "reuse: same owner's idle cluster, fresh database" || bad "reuse rc=$reuse_rc got=$reuse_got"

# 3. stop returns the cluster's SysV segment
shm1="$(jq -r .shm_id "$R1")"; seg_exists "$shm1"; had=$?; before="$(segs)"
"$S" stop "$P1" 2>"$T/stop1.err"; rc=$?
after="$(segs)"
[ $rc -eq 0 ] && [ $had -eq 0 ] && ! seg_exists "$shm1" && [ ! -e "$D1" ] && [ -z "$(regof "$P1")" ] && [ -z "$(q1 "$P1")" ] \
  && grep -Eq "stop id=$(basename "$(dirname "$D1")") port=$P1 .* shm=(freed|none) data=removed" "$SCRATCH_PG_LOG" \
  && ok "stop: segment $shm1 gone (segments $before -> $after), data dir and registry entry removed, logged" \
  || bad "stop rc=$rc had=$had before=$before after=$after $(cat "$T/stop1.err")"

# 3b. a root spelled with "//" and a trailing "/" (what "$TMPDIR/x" gives on macOS): pg_ctl
#     hands postgres a canonical -D, and stop must still recognize its own postmaster
outS="$(SCRATCH_PG_ROOT="$T//root//" start --name slash --owner-pid $$)"; PS2="$(envof "$outS" PGPORT)"
DS="$(envof "$outS" SCRATCH_PG_DATA)"; RS="$(regof "$PS2")"
"$S" stop "$PS2" 2>"$T/stops.err"; rc=$?
case "$DS$(jq -r .data_dir "$RS" 2>/dev/null)" in *//*) slash=yes ;; *) slash=no ;; esac
[ $rc -eq 0 ] && [ -n "$PS2" ] && [ "$slash" = no ] && [ -z "$(q1 "$PS2")" ] && [ ! -e "$DS" ] && [ -z "$(regof "$PS2")" ] \
  && ok "a root given as '$T//root//' is stored canonical and its cluster stops" \
  || bad "double slash root rc=$rc slash=$slash data=$DS $(cat "$T/stops.err")"

# 3c. the owner check does not depend on the time zone (macOS changes it by location)
outZ="$(start --name tz --owner-pid $$)"; PZ="$(envof "$outZ" PGPORT)"
TZ=Asia/Tokyo "$S" reap >"$T/reapz.out" 2>&1; rc=$?
[ $rc -eq 0 ] && [ "$(q1 "$PZ")" = 1 ] && [ -n "$(regof "$PZ")" ] \
  && ok "reap under another TZ leaves a live owner's cluster running" || bad "tz reap rc=$rc $(cat "$T/reapz.out")"
"$S" stop "$PZ" >/dev/null 2>&1

# 4. reap stops an orphan (owner killed) and leaves a live-owner cluster running
new_sleeper; SO=$LAST_SLEEPER
outO="$(start --name orphan --owner-pid "$SO")"; PO="$(envof "$outO" PGPORT)"; RO="$(regof "$PO")"
DO="$(envof "$outO" SCRATCH_PG_DATA)"; shmO="$(jq -r .shm_id "$RO")"; idO="$(jq -r .id "$RO")"
outL="$(start --name live --owner-pid $$)"; PL="$(envof "$outL" PGPORT)"
kill "$SO"; wait "$SO" 2>/dev/null
[ "$(q1 "$PO")" = 1 ] && [ "$(q1 "$PL")" = 1 ] && ok "orphan and live clusters both up before the reap" || bad "setup orphan=$PO live=$PL"
"$S" reap >"$T/reap.out" 2>&1; rc=$?
[ $rc -eq 0 ] && [ -z "$(q1 "$PO")" ] && [ ! -e "$DO" ] && [ ! -e "$RO" ] && ! seg_exists "$shmO" \
  && grep -Eq "reap reason=owner-dead id=$idO port=$PO .*pm=stopped shm=(freed|none)" "$SCRATCH_PG_LOG" \
  && ok "reap: orphan $idO stopped, segment freed, dir removed, one log line" || bad "reap orphan rc=$rc $(cat "$T/reap.out")"
[ "$(q1 "$PL")" = 1 ] && [ -n "$(regof "$PL")" ] && ok "reap: live-owner cluster on $PL still answers" || bad "live cluster was touched"

# 5. pid reuse: owner pid alive but with another start time counts as gone
outR="$(start --name reused --owner-pid $$)"; PR="$(envof "$outR" PGPORT)"; RR="$(regof "$PR")"; idR="$(jq -r .id "$RR")"
jq '.owner_start = "Thu Jan 1 00:00:00 1970"' "$RR" > "$RR.edit" && mv "$RR.edit" "$RR"
"$S" reap >"$T/reap2.out" 2>&1; rc=$?
[ $rc -eq 0 ] && [ -z "$(q1 "$PR")" ] && [ ! -e "$RR" ] && grep -q "reap reason=owner-reused id=$idR" "$SCRATCH_PG_LOG" \
  && [ "$(q1 "$PL")" = 1 ] && ok "reap: a reused owner pid (start time differs) counts as gone" || bad "pid reuse rc=$rc $(cat "$T/reap2.out")"

# 6. reap --dry-run changes nothing; reap with nothing to do exits 0
new_sleeper; SD=$LAST_SLEEPER
outD="$(start --name dry --owner-pid "$SD")"; PD="$(envof "$outD" PGPORT)"; RD="$(regof "$PD")"; idD="$(jq -r .id "$RD")"
kill "$SD"; wait "$SD" 2>/dev/null
snap() { (cd "$T/state" && ls -l && md5 -q ./*.json) 2>/dev/null; ls "$T/root"; }   # not -a: '..' is $T, which the redirects touch
s1="$(snap)"; l1="$(logcount)"
"$S" reap --dry-run >"$T/dry.out" 2>&1; rc=$?
[ $rc -eq 0 ] && grep -q "would-stop id=$idD port=$PD .*reason=owner-dead" "$T/dry.out" && [ "$(snap)" = "$s1" ] \
  && [ "$(logcount)" = "$l1" ] && [ "$(q1 "$PD")" = 1 ] \
  && ok "reap --dry-run: names the orphan, registry, dirs and log unchanged, cluster still up" || bad "dry-run rc=$rc $(cat "$T/dry.out")"
"$S" reap >/dev/null 2>&1; "$S" reap >"$T/reap3.out" 2>&1; rc=$?
[ $rc -eq 0 ] && grep -q "nothing to do" "$T/reap3.out" && [ -z "$(q1 "$PD")" ] \
  && ok "reap: the orphan goes on the real run; a second reap has nothing to do, exit 0" || bad "reap nothing rc=$rc"

# 7. stop --mine stops only the caller's owner's clusters
new_sleeper; SB=$LAST_SLEEPER
outA="$(start --name mineA --owner-pid $$)"; PA="$(envof "$outA" PGPORT)"
outB="$(start --name otherB --owner-pid "$SB")"; PB="$(envof "$outB" PGPORT)"
"$S" stop --mine --owner-pid $$ >/dev/null 2>&1; rc=$?
[ $rc -eq 0 ] && [ -z "$(q1 "$PA")" ] && [ -z "$(q1 "$PL")" ] && [ "$(q1 "$PB")" = 1 ] \
  && ok "stop --mine: the two clusters owned by this shell stopped, the other owner's one still up" || bad "stop --mine rc=$rc"
"$S" stop "$PB" >/dev/null 2>&1; [ -z "$(q1 "$PB")" ] && ok "stop <port> of another owner's cluster works" || bad "stop $PB"

# 8. the default owner is the nearest Claude Code CLI ancestor (else the calling shell's parent)
outW="$(start --name auto)"; PW="$(envof "$outW" PGPORT)"; RW="$(regof "$PW")"; ow="$(jq -r .owner_pid "$RW" 2>/dev/null)"
exp="$(agent_ancestor)"
if [ -n "$exp" ]; then
  [ "$ow" = "$exp" ] && ok "default owner = the Claude Code/Codex ancestor, pid $exp" || bad "default owner $ow != agent ancestor $exp"
else
  in_my_chain "$ow" && ok "default owner (no agent ancestor) = pid $ow in this shell's chain" || bad "default owner $ow not in this shell's chain"
fi
"$S" stop --mine >/dev/null 2>&1; [ -z "$(q1 "$PW")" ] && [ -z "$(regof "$PW")" ] && ok "stop --mine with no override finds the same owner" || bad "stop --mine default"

# 9. --keep-data: clean pg_ctl stop, dir kept, entry gone
outK="$(start --name keep --owner-pid $$)"; PK="$(envof "$outK" PGPORT)"; DK="$(envof "$outK" SCRATCH_PG_DATA)"
"$S" stop "$PK" --keep-data >/dev/null 2>&1; rc=$?
[ $rc -eq 0 ] && [ -z "$(q1 "$PK")" ] && [ -f "$DK/PG_VERSION" ] && [ ! -f "$DK/postmaster.pid" ] && [ -z "$(regof "$PK")" ] \
  && grep -q "port=$PK .*data=kept" "$SCRATCH_PG_LOG" && ok "stop --keep-data: server down, data dir kept, entry removed" || bad "keep-data rc=$rc"
rm -rf "$(dirname "$DK")"

# 10. an unregistered cluster is listed but never stopped
outU="$(start --name unreg --owner-pid $$)"; PU="$(envof "$outU" PGPORT)"; RU="$(regof "$PU")"
mv "$RU" "$T/hidden.json"
"$S" list >"$T/list.out" 2>&1
grep -q "UNREGISTERED pid=[0-9]* port=$PU " "$T/list.out" && ok "list: the hidden cluster shows as UNREGISTERED on port $PU" || bad "list: $(cat "$T/list.out")"
"$S" stop "$PU" >"$T/stopu.out" 2>&1; rcu=$?
"$S" reap >/dev/null 2>&1; "$S" stop --all >/dev/null 2>&1; "$S" stop --mine --owner-pid $$ >/dev/null 2>&1
[ $rcu -eq 1 ] && grep -q "not a cluster registered" "$T/stopu.out" && [ "$(q1 "$PU")" = 1 ] \
  && ok "stop <port>, reap, stop --all, stop --mine all leave the unregistered cluster running" || bad "unregistered touched rcu=$rcu"
mv "$T/hidden.json" "$RU"; shmU="$(jq -r .shm_id "$RU")"
"$S" stop "$PU" >/dev/null 2>&1; [ -z "$(q1 "$PU")" ] && ! seg_exists "$shmU" && ok "re-registered, it stops and frees its segment" || bad "stop re-registered"

# 10b. a live postmaster the entry does not match exactly (here: its path spelled through
#      /private) is never killed or deleted; the entry stays registered
outV="$(start --name unverified --owner-pid $$)"; PV="$(envof "$outV" PGPORT)"; RV="$(regof "$PV")"
cp "$RV" "$T/rv.orig"
jq --arg p "/private" '.data_dir = $p + .data_dir | .cluster_dir = $p + .cluster_dir | .owner_start = "gone"' "$RV" > "$RV.edit" && mv "$RV.edit" "$RV"
"$S" reap >"$T/reapv.out" 2>&1; rc=$?
[ $rc -eq 1 ] && grep -q "pm=unverified" "$T/reapv.out" && [ "$(q1 "$PV")" = 1 ] && [ -f "$RV" ] && [ -d "$(jq -r .cluster_dir "$T/rv.orig")" ] \
  && ok "reap: an unverified live postmaster is left running, its dir kept, still registered (exit 1)" || bad "unverified rc=$rc $(cat "$T/reapv.out")"
cp "$T/rv.orig" "$RV"; "$S" stop "$PV" >/dev/null 2>&1; [ -z "$(q1 "$PV")" ] && ok "with the exact entry back, it stops" || bad "stop after unverified"

# 10c. the postmaster's pid now belongs to an unrelated process (pid reuse after a crash):
#      it does not count as this cluster's postmaster, so nothing is signalled or deleted
outX="$(start --name pidreuse --owner-pid $$)"; PX="$(envof "$outX" PGPORT)"; DX="$(envof "$outX" SCRATCH_PG_DATA)"
"$(dirname "$PSQL")/pg_ctl" -D "$DX" -m fast -w -t 60 stop >/dev/null 2>&1
new_sleeper; SX=$LAST_SLEEPER
printf '%s\n%s\n' "$SX" "$DX" > "$DX/postmaster.pid"
"$S" stop "$PX" >"$T/stopx.out" 2>&1; rc=$?
[ $rc -eq 1 ] && grep -q "pm=unverified($SX)" "$T/stopx.out" && kill -0 "$SX" 2>/dev/null && [ -d "$DX" ] && [ -n "$(regof "$PX")" ] \
  && ok "a postmaster pid reused by another process is not ours: it is not signalled, the dir and entry stay (exit 1)" \
  || bad "pid reuse rc=$rc $(cat "$T/stopx.out")"
kill "$SX" 2>/dev/null; wait "$SX" 2>/dev/null
"$S" stop "$PX" >/dev/null 2>&1; rc=$?
[ $rc -eq 0 ] && [ ! -e "$DX" ] && [ -z "$(regof "$PX")" ] && ok "once that pid is gone, the stop finishes (dir and entry removed)" || bad "stop after pid reuse rc=$rc"

# 11. SysV exhaustion: exit 3 with the owner fix, nothing left behind
n_root="$(ls "$T/root" | wc -l | tr -d ' ')"
SCRATCH_PG_SHMMNI=0 "$S" start --name ex --owner-pid $$ >"$T/ex.out" 2>"$T/ex.err"; rc=$?
[ $rc -eq 3 ] && [ ! -s "$T/ex.out" ] && grep -q "exhausted" "$T/ex.err" && grep -q "sudo sysctl kern.sysv.shmall=4096" "$T/ex.err" \
  && grep -q "scratch-pg-sysv-shm.plist" "$T/ex.err" && [ -z "$(ls "$T/state")" ] && [ "$(ls "$T/root" | wc -l | tr -d ' ')" = "$n_root" ] \
  && ok "no segment slots -> exit 3 naming the owner fix, nothing started or registered" || bad "exhaustion rc=$rc $(cat "$T/ex.err")"

# 12. (opt in) the kernel budget: start + stop returns every unit of shmall
if [ "${SCRATCH_PG_TEST_HEADROOM:-0}" = 1 ] && command -v cc >/dev/null; then
  cat > "$T/probe.c" <<'EOF'
#include <stdio.h>
#include <sys/ipc.h>
#include <sys/shm.h>
int main(void) { /* bytes of SysV shm the kernel still grants; every segment removed before exit */
  size_t max = 4194304, total = 0, lo = 0, hi = max; int ids[64], n = 0;
  while (n < 64) { int id = shmget(IPC_PRIVATE, max, IPC_CREAT | 0600); if (id < 0) break; ids[n++] = id; total += max; }
  while (lo < hi) { size_t mid = (lo + hi + 1) / 2; int id = shmget(IPC_PRIVATE, mid, IPC_CREAT | 0600);
    if (id >= 0) { shmctl(id, IPC_RMID, NULL); lo = mid; } else hi = mid - 1; }
  for (int i = 0; i < n; i++) shmctl(ids[i], IPC_RMID, NULL);
  printf("%zu\n", total + lo); return 0; }
EOF
  cc -arch arm64 -o "$T/probe" "$T/probe.c" 2>/dev/null || cc -o "$T/probe" "$T/probe.c"
  res=""
  for try in 1 2 3; do   # other workers' Postgres can only make a try look worse, so any clean try passes
    h1="$("$T/probe")"; o="$(start --name budget --owner-pid $$)"; "$S" stop "$(envof "$o" PGPORT)" >/dev/null 2>&1; h2="$("$T/probe")"
    res="$res try$try:$(( (h1 - h2) / 4096 ))units"
    [ "$h2" -ge "$h1" ] && break
  done
  [ "$h2" -ge "$h1" ] && ok "kernel budget: start + stop lost 0 units of shmall ($res)" || bad "kernel budget leaked ($res)"
else
  skipped "kernel budget test (set SCRATCH_PG_TEST_HEADROOM=1; it fills the SysV budget for ~10 ms)"
fi

msg="$pass passed, $fail failed"; [ $skip -gt 0 ] && msg="$msg, $skip skipped"
echo "$msg"; [ $fail -eq 0 ]
