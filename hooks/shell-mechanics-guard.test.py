#!/usr/bin/env python3
"""Behaviour suite for shell-mechanics-guard.

Run: python3 ~/.claude/hooks/shell-mechanics-guard.test.py
Must be green before the hook is wired into ~/.claude/settings.json: this is a
PreToolUse Bash hook, and a broken one blocks every Bash call on the machine.

The suite tests the hook that sits NEXT TO it (so a worktree copy is tested in
the worktree, and the installed copy in ~/.claude/hooks), never a fixed path.
"""

import importlib.util
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "shell-mechanics-guard.py")
WARN, QUIET, BLOCK = "warn", "quiet", "block"

# The hook's internal-error log goes to a scratch file, never the real one.
LOG_FILE = os.path.join(tempfile.mkdtemp(prefix="shellmech-log-"), "guard.log")
os.environ["SHELL_MECH_LOG"] = LOG_FILE
os.environ["SHELL_MECHANICS_GUARD"] = "on"  # test it whatever $SHELL is

_spec = importlib.util.spec_from_file_location("shell_mechanics_guard", HOOK)
smg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smg)

# A headless session's command line (ps -o command=) and an
# interactive session's. The pkill rule 2 reads the nearest `claude` ancestor.
WORKER_LINE = (
    "/Users/alex/.local/bin/claude -p --model opus --add-dir "
    "/Users/alex/.claude/projects/-Users-alex/memory"
)
INTERACTIVE_LINE = "/Users/alex/.local/bin/claude --model opus"

# End to end, the hook runs under a FAKE claude parent: /bin/bash started with
# argv[0] `claude` and the worker's arguments, so its `ps` command line reads
# like a headless session's. The nearest claude ancestor is then this one, whatever
# session runs the suite. `; exit $?` keeps bash from exec'ing python away.
_FAKE_WORKER_ARGV = ["claude", "-c", 'python3 "$SMG_HOOK"; exit $?'] + WORKER_LINE.split()[1:]


def run_raw(command, state_dir, session="s1", payload=None, raw=None):
    """Run the hook as Claude Code does. Returns (returncode, context, stderr)."""
    if raw is None:
        pl = payload if payload is not None else {
            "session_id": session,
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": command},
            "cwd": "/tmp",
        }
        raw = json.dumps(pl)
    p = subprocess.run(
        _FAKE_WORKER_ARGV,
        executable="/bin/bash",
        input=raw,
        capture_output=True,
        text=True,
        env=dict(os.environ, SHELL_MECH_STATE_DIR=state_dir, SMG_HOOK=HOOK),
    )
    ctx = None
    if p.stdout.strip():
        ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
    return p.returncode, ctx, p.stderr


def run(command, state_dir, session="s1", payload=None, raw=None):
    """Warn-path helper: the command must be allowed (exit 0)."""
    rc, ctx, err = run_raw(command, state_dir, session, payload, raw)
    assert rc == 0, f"hook must exit 0 here, got {rc}: {err}"
    return ctx


# (label, command, expect, marker-substring or None)
# End to end through the real hook process: exit code, stderr, stdout.
CASES = [
    # --- WARN: lost exit code -------------------------------------------------
    ("$? read after | tail",
     "npm run build 2>&1 | tail -40; echo EXIT=$?", WARN, "PIPESTATUS"),
    ("$? read after | grep in an && chain",
     "cargo test | grep -c FAILED && echo done; EXIT=$?", WARN, "PIPESTATUS"),
    # --- WARN: relative cd ----------------------------------------------------
    ("leading relative cd",
     "cd shop-app && npm test", WARN, "relative"),
    ("leading cd ..",
     "cd ../packages && ls", WARN, "relative"),
    # --- BLOCK: PIPESTATUS moved from warn to block (always empty under zsh) --
    ("PIPESTATUS after an && chain is now a BLOCK",
     'npm run typecheck && npm run build; echo "EXIT=${PIPESTATUS[0]}"', BLOCK, "pipestatus"),
    ("PIPESTATUS with no && before it is now a BLOCK (empty under zsh either way)",
     "npm run build 2>&1 | tail -5; echo ${PIPESTATUS[0]}", BLOCK, "pipestatus"),
    # --- BLOCK: one end to end case per shape ---------------------------------
    ("echo == (two) still blocks: not a rewrite shape", "echo ==; ls /tmp", BLOCK, "'==='"),
    ("GNU timeout", "timeout 300 npm test", BLOCK, "run-timeout.py"),
    ("unquoted glob beside a second shape still blocks",
     "grep -rn foo --include=*.tsx /tmp; timeout 5 x", BLOCK, "--include='*.tsx'"),
    ("for over a scalar", 'F="a b"; for x in $F; do echo $x; done', BLOCK, "${=F}"),
    # --- BSD userland ----------------------------
    ("BSD sed with a GNU word boundary", "sed -i '' 's/\\bOldName\\b/NewName/g' a.ts", BLOCK, "[[:<:]]"),
    ("head -n with a computed count", "N=$(grep -c x f); head -n $N f", WARN, "illegal line count"),
    ("head -n with an arithmetic count", 'head -n "$((LINES-1))" f', WARN, "illegal line count"),
    ("a spaced value passed unquoted", 'FILES="a.ts b.ts"; rm $FILES', WARN, "ONE argument"),
    ("sed with BSD word boundaries is fine", "sed -i '' 's/[[:<:]]Old[[:>:]]/New/g' a.ts", QUIET, None),
    ("sed with \\< in a pattern warns with both readings", "sed -E 's/\\<div\\>/section/' p.html", WARN, "literal"),
    ("head -n with a literal count is fine", "head -n 5 f", QUIET, None),
    ("a spaced value passed quoted is fine", 'F="a b"; ls "$F"', QUIET, None),
    ("a spaced value echoed is fine", 'MSG="all done"; echo $MSG', QUIET, None),
    # --- QUIET: correct shapes ------------------------------------------------
    ("canonical capture shape",
     "npm run build > /tmp/b.log 2>&1; echo EXIT=$?; tail -40 /tmp/b.log", QUIET, None),
    ("absolute cd",
     "cd /Users/alex/code/shop-app && npm test", QUIET, None),
    ("tilde cd",
     "cd ~/code/my-app && ls", QUIET, None),
    ("variable cd",
     "cd $HOME/dev && ls", QUIET, None),
    ("command substitution cd",
     'cd "$(git rev-parse --show-toplevel)" && ls', QUIET, None),
    ("plain command",
     "ls -la /tmp", QUIET, None),
    ("$? straight after a non-piped command",
     "npm run build; echo EXIT=$?", QUIET, None),
    ("git -C absolute (the recommended alternative)",
     "git -C /Users/alex/code/my-app status", QUIET, None),
    ("$pipestatus (zsh) is the working form",
     "npm run build 2>&1 | tail -5; echo ${pipestatus[1]}", QUIET, None),
    # --- EXEMPTIONS -----------------------------------------------------------
    ("pipefail makes $?-after-pipe meaningful",
     "set -o pipefail; npm run build 2>&1 | tail -40; echo EXIT=$?", QUIET, None),
    ("$? inside a quoted string is not shell mechanics",
     "grep -n 'echo EXIT=$?' ~/.claude/QUIRKS.md", QUIET, None),
    ("a pipe inside a quoted pattern is not a pipeline",
     'rg "a \\| tail" /tmp/x.txt; echo hi', QUIET, None),
    ("cd - (return to previous dir) is not a relative path guess",
     "cd -", QUIET, None),
    # --- pkill / pgrep ---
    # The hook runs under a fake headless parent (see _FAKE_WORKER_ARGV).
    ("flags after the pattern",
     'kill 30596 30526 30524 2>/dev/null; sleep 2; pkill -f "my-server.py" -U $(id -u) 2>/dev/null; echo done',
     BLOCK, "kill_flag_after_pattern"),
    ('pkill -f "x" -U $(id -u): -U after the pattern',
     'pkill -f "x" -U $(id -u)', BLOCK, "kill_flag_after_pattern"),
    ("pkill -f x -u alex: -u after the pattern",
     "pkill -f x -u alex", BLOCK, "kill_flag_after_pattern"),
    ("pkill -f claude: the pattern matches every worker's command line",
     "pkill -f claude", BLOCK, "kill_pattern_matches_self"),
    ("pkill -f opus matches the worker line too",
     "pkill -f opus", BLOCK, "kill_pattern_matches_self"),
    ("pkill -U 501 with no pattern signals every process of the user",
     "pkill -U 501", BLOCK, "kill_matches_everything"),
    ("brief's flags-first rewrite with the placeholder 'x': x matches alex, so rule 2 blocks",
     "pkill -U \"$(id -u)\" -f 'x'", BLOCK, "kill_pattern_matches_self"),
    ("flags first with a real pattern is allowed",
     "pkill -U \"$(id -u)\" -f 'my-server.py'", QUIET, None),
    ("pkill -f 'next dev'", "pkill -f 'next dev'", QUIET, None),
    ("pkill -f 'my-server.py'", "pkill -f 'my-server.py'", QUIET, None),
    ("pkill -f vitest (vitest is not in a worker command line)", "pkill -f vitest", QUIET, None),
    ("pkill -P $SRV (kill your own children)", "pkill -P $SRV", QUIET, None),
    ("kill $PID", "kill $PID", QUIET, None),
    ("pgrep with a flag after the pattern only warns",
     "pgrep -lf x -U 501", WARN, "pgrep"),
    ("pkill text inside a quoted heredoc body is not a command",
     "cat > /tmp/n.md <<'EOF'\npkill -f \"x\" -U $(id -u)\npkill -f claude\nEOF\necho ok", QUIET, None),
    ("pkill text in a git commit -m message is not a command",
     'git commit -m "guard: block pkill -f x -U 501 and pkill -f claude"', QUIET, None),
    ("a runaway regex pattern fails open inside the 1.5 s budget",
     'pkill -f "(.|.)*Q"', QUIET, None),
    ("pkill text in a commit heredoc inside $(...) is not a command",
     "git commit -m \"$(cat <<'EOF'\nguard: pkill -f claude -U 501 and kill $(pgrep -f x -U 501)\nEOF\n)\"", QUIET, None),
]

R1, R2, R3 = "kill_flag_after_pattern", "kill_pattern_matches_self", "kill_matches_everything"
W, I, N = WORKER_LINE, INTERACTIVE_LINE, None  # N: the parent command line could not be read
WIDE_KILL = 'kill 30596 30526 30524 2>/dev/null; sleep 2; pkill -f "my-server.py" -U $(id -u) 2>/dev/null; echo done'

# (label, command, parent command line, expected BLOCK shapes in order, pgrep warn)
PKILL_CASES = [
    # --- rule 1: a flag after the first pattern is one more pattern -------------------
    ("wide kill, worker parent: rule 1, and -U matches -Users", WIDE_KILL, W, (R1, R2), None),
    ("wide kill, parent unreadable: rule 1 alone", WIDE_KILL, N, (R1,), None),
    ('pkill -f "x" -U $(id -u)', 'pkill -f "x" -U $(id -u)', N, (R1,), None),
    ("pkill -f x -u alex", "pkill -f x -u alex", N, (R1,), None),
    ("combined -lf then -U", "pkill -lf 'next dev' -U 501", N, (R1,), None),
    ("signal first, -P after the pattern", "pkill -9 -f 'next dev' -P 123", N, (R1,), None),
    ("sudo pkill", "sudo pkill -f srv.py -U 501", N, (R1,), None),
    ("/usr/bin/pkill full path", "/usr/bin/pkill -f srv.py -t ttys001", N, (R1,), None),
    ("command pkill (skips the shell function)", "command pkill -f srv.py -U 501", N, (R1,), None),
    ("inside a subshell", "(cd /tmp && pkill -f srv.py -U 501)", N, (R1,), None),
    ("inside $(...)", 'echo "$(pkill -f srv.py -U 501)"', N, (R1,), None),
    ("-- does not turn later words into flags", "pkill -f -- srv.py -U 501", N, (R1,), None),
    ("bash -c single quoted", "bash -c 'pkill -f srv.py -U 501'", N, (R1,), None),
    ("sh -c double quoted after a sleep", 'sh -c "sleep 1; pkill -f srv.py -u alex"', N, (R1,), None),
    ("zsh -lc", "zsh -lc 'pkill -f srv.py -U 501'", N, (R1,), None),
    ("pgrep list fed to kill $(...)", "kill $(pgrep -f srv.py -U 501)", N, (R1,), None),
    ("pgrep list piped to xargs kill", "pgrep -f srv.py -U 501 | xargs kill -9", N, (R1,), None),
    ("pgrep list read by a loop that kills", "pgrep -f srv.py -U 501 | while read p; do kill $p; done", N, (R1,), None),
    ("on a later line", "cd /tmp && npm test\npkill -f vitest -U 501", N, (R1,), None),
    # --- rule 2: the pattern matches this session's own claude command line -----------
    ("pkill -f claude", "pkill -f claude", W, (R2,), None),
    ("pkill -f opus", "pkill -f opus", W, (R2,), None),
    ("pkill -f Users", "pkill -f Users", W, (R2,), None),
    ("pkill -f projects", "pkill -f projects", W, (R2,), None),
    ("signal first: pkill -9 -f claude", "pkill -9 -f claude", W, (R2,), None),
    ("-i: CLAUDE case-insensitive", "pkill -if CLAUDE", W, (R2,), None),
    ("alternation: vitest|opus", "pkill -f 'vitest|opus'", W, (R2,), None),
    ("one letter x matches alex", "pkill -f x", W, (R2,), None),
    ("brief's flags-first placeholder 'x' still matches alex", "pkill -U \"$(id -u)\" -f 'x'", W, (R2,), None),
    ("a pattern after -- that matches -Users", "pkill -f -- -U", W, (R2,), None),
    ("a second pattern matches", "pkill -f 'next dev' opus", W, (R2,), None),
    ("no -f: the process name claude", "pkill claude", W, (R2,), None),
    ("no -f, -x exact name claude", "pkill -x claude", W, (R2,), None),
    ("interactive parent: pkill -f opus", "pkill -f opus", I, (R2,), None),
    ("pgrep -f claude fed to kill", "kill $(pgrep -f claude)", W, (R2,), None),
    ("pgrep -f opus piped to xargs kill", "pgrep -f opus | xargs kill", W, (R2,), None),
    ("bash -c 'pkill -f claude'", "bash -c 'pkill -f claude'", W, (R2,), None),
    # --- rule 3: no pattern, or -v: matches (nearly) every process -------------------
    ("no pattern, -U only", "pkill -U 501", N, (R3,), None),
    ("no pattern, -u $(whoami)", "pkill -u $(whoami)", N, (R3,), None),
    ("-v signals everything that does NOT match", "pkill -v -f 'next dev'", N, (R3,), None),
    ("-t - (every process with no terminal)", "pkill -t -", N, (R3,), None),
    ("kill $(pgrep -U 501)", "kill $(pgrep -U 501)", N, (R3,), None),
    # --- allowed -----------------------------------------------------------------------
    ("pkill -f 'next dev'", "pkill -f 'next dev'", W, (), False),
    ("pkill -f 'my-server.py'", "pkill -f 'my-server.py'", W, (), False),
    ("pkill -f vitest", "pkill -f vitest", W, (), False),
    ("flags first, real pattern", "pkill -U \"$(id -u)\" -f 'my-server.py'", W, (), False),
    ("pkill -P $SRV", "pkill -P $SRV", W, (), False),
    ("-P narrows to one parent", "pkill -P 12345 -f claude", W, (), False),
    ("-F pidfile", "pkill -F /tmp/srv.pid", W, (), False),
    ("kill $PID", "kill $PID", W, (), False),
    ("-x -f claude must equal the whole line", "pkill -x -f claude", W, (), False),
    ("pkill node (the worker's name is claude)", "pkill node", W, (), False),
    ("an expansion pattern is not evaluated", 'pkill -f "$PAT"', W, (), False),
    ("pgrep -f claude only lists", "pgrep -f claude", W, (), False),
    ("pgrep -lf claude | head", "pgrep -lf claude | head -5", W, (), False),
    ("kill plus a flags-first pgrep", "kill $SRV; pgrep -lf -U 501 'next dev'", W, (), False),
    ("pkill -9 -f 'next dev'", "pkill -9 -f 'next dev'", W, (), False),
    ("pkill -TERM -f vitest", "pkill -TERM -f vitest", W, (), False),
    ("pkill -ABRT (a signal ending in a value letter)", "pkill -ABRT -f vitest", W, (), False),
    ("pkill -lf srv.py", "pkill -lf srv.py", W, (), False),
    ("pkill alone (usage error)", "pkill", W, (), False),
    ("pkill -f alone (usage error)", "pkill -f", W, (), False),
    ("combined value flag -fU 501", "pkill -fU 501 srv.py", W, (), False),
    ("attached value -U501", "pkill -U501 -f srv.py", W, (), False),
    ("sh -c flags first", "sh -c 'pkill -U 501 -f srv.py'", W, (), False),
    ("bash -c with an expansion is not read", 'bash -c "$CMD"', W, (), False),
    ("parent unreadable: pkill -f claude fails open", "pkill -f claude", N, (), False),
    ("parent unreadable: placeholder x", "pkill -U \"$(id -u)\" -f 'x'", N, (), False),
    # --- text that only mentions pkill ------------------------------------------------
    ("quoted heredoc body", "cat > /tmp/n.md <<'EOF'\npkill -f \"x\" -U $(id -u)\npkill -f claude\nEOF\necho ok", W, (), False),
    ("unquoted heredoc body", "cat <<EOF\npkill -f claude -U 501\nEOF", W, (), False),
    ("git commit -m message", 'git commit -m "guard: block pkill -f x -U 501 and pkill -f claude"', W, (), False),
    ("commit heredoc inside $(...)",
     "git commit -m \"$(cat <<'EOF'\nguard: pkill -f claude -U 501, pgrep -f x -U 501 | xargs kill\nEOF\n)\"", W, (), False),
    ("echo of the text", "echo 'pkill -f claude -U 501'", W, (), False),
    ("grep for the text", 'grep -rn "pkill -f" ~/.claude/hooks', W, (), False),
    ("comment", "ls # pkill -f claude -U 501", W, (), False),
    ("man / type / which", "man pkill; type pkill; which pgrep", W, (), False),
    # --- where a pgrep list goes ----------------
    ("bash -c pgrep piped to xargs kill", "bash -c 'pgrep -f srv.py -U 501' | xargs kill", N, (R1,), None),
    ("kill $(bash -c pgrep)", "kill $(bash -c 'pgrep -f srv.py -U 501')", N, (R1,), None),
    ("pgrep piped to a sh -c that kills", "pgrep -f srv.py -U 501 | sh -c 'xargs kill'", N, (R1,), None),
    # variables, for loops and subshells are NOT followed (why:
    # name based tracking associated unrelated kills); the bad pgrep still warns
    ("documented limit: a variable a kill reads only warns", "PIDS=$(pgrep -f srv.py -U 501); kill $PIDS", N, (), True),
    ("documented limit: for over pgrep only warns", "for p in $(pgrep -f srv.py -U 501); do kill $p; done", N, (), True),
    ("documented limit: export of pgrep -f claude is not followed", 'export P=$(pgrep -f claude); kill -9 "$P"', W, (), False),
    ("nested in a substitution inside kill", 'echo "$(kill $(pgrep -f srv.py -U 501))"', N, (R1,), None),
    ("documented limit: a subshell piped to xargs kill only warns", "(cd /tmp; pgrep -f srv.py -U 501) | xargs kill", N, (), True),
    ("documented limit: (pgrep -f claude; echo ok) | xargs kill", "(pgrep -f claude; echo ok) | xargs kill", W, (), False),
    ("a kill BEFORE the assignment is not a consumer", "kill $P; P=$(pgrep -f claude)", W, (), False),
    ("a reassigned variable is not a consumer", "P=$(pgrep -f claude); P=123; kill $P", W, (), False),
    ("a loop whose kill reads another variable", "pgrep -lf claude | while read p; do echo $p; kill $SRV; done", W, (), False),
    ("a loop whose kill reads the loop variable", "pgrep -f claude | while read p; do kill $p; done", W, (R2,), None),
    ("IFS= read -r pid, kill -9 \"$pid\"", 'pgrep -f srv.py -U 501 | while IFS= read -r pid; do kill -9 "$pid"; done', N, (R1,), None),
    ("a nested loop inside the read loop", "pgrep -f srv.py -U 501 | while read p; do for i in 1 2; do echo $i; done; kill $p; done", N, (R1,), None),
    ("through a grep filter to xargs kill", "pgrep -f claude | grep -v $$ | xargs kill", W, (R2,), None),
    ("through head to xargs kill -9", "pgrep -f claude | head -1 | xargs kill -9", W, (R2,), None),
    ("pgrep -f claude sorted into a file", "pgrep -f claude | sort > /tmp/pids", W, (), False),
    ("bash -euo pipefail -c", "bash -euo pipefail -c 'pkill -f srv.py -U 501'", N, (R1,), None),
    ("bash -o pipefail -c 'pkill -f claude'", "bash -o pipefail -c 'pkill -f claude'", W, (R2,), None),
    ("backticks inside kill", "kill `pgrep -f srv.py -U 501`", N, (R1,), None),
    ("an unrelated kill before a bad pgrep only warns", "kill $PID; pgrep -f srv.py -U 501", N, (), True),
    ("bad pgrep piped to head, then an unrelated kill", "pgrep -f srv.py -U 501 | head; kill $PID", N, (), True),
    ("pgrep saved to a variable no kill reads", "PIDS=$(pgrep -f srv.py -U 501); echo $PIDS", N, (), True),
    ("a loop that ends before the kill", "pgrep -f srv.py -U 501 | while read p; do echo $p; done; kill $SRV", N, (), True),
    ("bash -c with a lone bad pgrep warns", "bash -c 'pgrep -f srv.py -U 501'", N, (), True),
    ("unrelated kill and pgrep -f claude", "kill $SRV; pgrep -lf claude", W, (), False),
    ("pgrep -f claude saved, a different variable killed", "P=$(pgrep -f claude); kill $SRV", W, (), False),
    # more kill shapes
    ("kill -0 over a pgrep list sends nothing", "kill -0 $(pgrep -f claude) 2>/dev/null && echo alive", W, (), False),
    ("a read loop of kill -0", 'pgrep -f claude | while read p; do kill -0 "$p"; done', W, (), False),
    ("kill -s 0 via xargs -I{}", "pgrep -f claude | xargs -I{} kill -s 0 {}", W, (), False),
    ("kill -l is not a kill", "kill -l $(pgrep -f claude)", W, (), False),
    ("kill -9 over a pgrep list still blocks", "kill -9 $(pgrep -f claude)", W, (R2,), None),
    ("xargs -I % kill %", "pgrep -f claude | xargs -I % kill %", W, (R2,), None),
    ("xargs -J % kill %", "pgrep -f claude | xargs -J % kill %", W, (R2,), None),
    ("/usr/bin/xargs kill", "pgrep -f claude | /usr/bin/xargs kill", W, (R2,), None),
    ("sudo -u root pkill -f claude", "sudo -u root pkill -f claude", W, (R2,), None),
    ("command -v pkill only asks", "command -v pkill pgrep", W, (), False),
    # --- pgrep: listing only, so a WARN ---------------------------------------------
    ("pgrep with a flag after the pattern warns", "pgrep -lf x -U 501", N, (), True),
    ("pgrep piped to head still warns", "pgrep -f srv.py -u alex | head", N, (), True),
    ("pgrep flags first: no warn", "pgrep -lf -U 501 x", N, (), False),
]

# (label, command, expected shape or None). Pure function, no process.
BLOCK_CASES = [
    # --- 1. equals expansion ---------------------------------------------------
    ("echo ===", "echo ===", "equals"),
    ('echo "x" ==== y', 'echo "x" ==== y', "equals"),
    ("separator between commands", 'ls /tmp; echo ""; echo ==; ls /', "equals"),
    ("[ a == b ] (zsh: = not found)", '[ "$a" == "$b" ] && echo same', "equals"),
    ("test a == b", 'test "$x" == y && echo t', "equals"),
    ("inside a command substitution", 'echo "$(echo ===)"', "equals"),
    ("word starting with == and text", "echo ==foo", "equals"),
    ("=~ outside [[ ]]", '[ "$x" =~ y ]', "equals"),
    ("equals after a separator line in a loop", "for f in a b; do echo =====; echo $f; done", "equals"),
    ("assignment value starting with ==", "SEP===; echo $SEP", "equals"),
    ("expr 1 == 1", "expr 1 == 1", "equals"),
    # --- 2. timeout ---------------------------------------------------------------
    ("timeout at start", "timeout 5 curl -s https://x", "timeout"),
    ("after &&", "cd /tmp && timeout 300 npm test", "timeout"),
    ("after ;", "ls; timeout 5 x", "timeout"),
    ("after ||", "x || timeout 5 y", "timeout"),
    ("after |", "echo a | timeout 5 cat", "timeout"),
    ("after (", "(timeout 5 x)", "timeout"),
    ("after $(", 'echo "$(timeout 5 x)"', "timeout"),
    ("after backtick", "echo `timeout 5 x`", "timeout"),
    ("after then", "if true; then timeout 5 x; fi", "timeout"),
    ("after if", "if timeout 5 x; then echo ok; fi", "timeout"),
    ("after do", "for i in 1 2; do timeout 5 x; done", "timeout"),
    ("after else", "if false; then :; else timeout 5 x; fi", "timeout"),
    ("after xargs with options", "ls | xargs -n 1 timeout 5 echo", "timeout"),
    ("after exec", "exec timeout 5 x", "timeout"),
    ("after env with an assignment", "env FOO=1 timeout 5 x", "timeout"),
    ("after nohup", "nohup timeout 60 x > /tmp/o.log 2>&1 &", "timeout"),
    ("after sudo", "sudo timeout 5 x", "timeout"),
    ("after time", "time timeout 5 x", "timeout"),
    ("after command", "command timeout 5 x", "timeout"),
    ("after an env prefix assignment", "FOO=1 timeout 5 x", "timeout"),
    ("gtimeout is absent too", "gtimeout 5 x", "timeout"),
    ("inside a function body", "f() { timeout 5 x; }; f", "timeout"),
    ("after a newline", "echo start\ntimeout 5 x", "timeout"),
    # --- 9. sed with a GNU word boundary ----------------------------
    ("sed \\b single quoted", "sed 's/\\bx/y/' f", "sed_gnu_word"),
    ("sed address with \\b", "sed '/\\bstart/,$d' f", "sed_gnu_word"),
    ("sed -e with another delimiter", "sed -i '' -e 's|\\bx|y|' f", "sed_gnu_word"),
    ("sed -e double quoted", 'sed -e "s/x\\\\b/y/" f', "sed_gnu_word"),
    ("sed behind xargs", "ls | xargs sed -i '' 's/\\bx/y/'", "sed_gnu_word"),
    ("sed by path", "/usr/bin/sed -n '/\\bx/p' f", "sed_gnu_word"),
    # an s command right after an address, and -l (no value)
    ("s after an address", "sed '/foo/s/\\bbar\\b/baz/' f", "sed_gnu_word"),
    ("s after an anchored address, in place", "sed -i '' '/^import/s/\\bOld\\b/New/g' a.ts", "sed_gnu_word"),
    ("s after a range", "sed '/a/,/b/s/\\bx/y/' f", "sed_gnu_word"),
    ("s with | after an address via -e", "sed -e '/x/s|\\bfoo|bar|' f", "sed_gnu_word"),
    ("s after an address behind xargs", "git ls-files | xargs sed -i '' '/import/s/\\bA\\b/B/g'", "sed_gnu_word"),
    ("-l takes no value", "sed -l 's/\\bx/y/' f", "sed_gnu_word"),
    ("an address with a custom delimiter", "sed '\\#a#s/\\bq/r/' f", "sed_gnu_word"),
    ("an s after a y command", "sed 'y/abc/xyz/;s/\\bk/l/g' f", "sed_gnu_word"),
    ("a \\b after 60k commands on one line is still read", "sed '" + "s/a/b/;" * 60000 + "s/\\bz/w/' f", "sed_gnu_word"),
    ("an address holding [/]", "sed '/[/]/s/\\bx/y/' f", "sed_gnu_word"),
    ("a pattern holding [/]", "sed 's/[/]\\bfoo/x/' f", "sed_gnu_word"),
    ("a pattern holding [^/]", "sed 's/[^/]*\\b/x/' f", "sed_gnu_word"),
    ("\\b right after a closing bracket", "sed 's/[a]\\b/x/' f", "sed_gnu_word"),
    # --- 3. unquoted glob in --option=value ---------------------------------------
    ("--include=*.tsx", "grep -rn foo --include=*.tsx .", "glob_opt"),
    ("--exclude-dir=node_*", "grep -r x --exclude-dir=node_* .", "glob_opt"),
    ("--url=https://a?b", "curl -s --url=https://a?b", "glob_opt"),
    ("second of two --include", "grep -rn x --include='*.ts' --include=*.tsx src", "glob_opt"),
    ("inside $(...)", 'echo "$(grep -rl x --include=*.py .)"', "glob_opt"),
    # --- 4. PIPESTATUS -------------------------------------------------------------
    ("${PIPESTATUS[0]} unquoted", "npm run build | tail -5; echo ${PIPESTATUS[0]}", "pipestatus"),
    ("${PIPESTATUS[0]} in double quotes", 'x | y; echo "EXIT=${PIPESTATUS[0]}"', "pipestatus"),
    ("$PIPESTATUS bare", "x | y; echo $PIPESTATUS", "pipestatus"),
    ('bash -c "..." still expands it in zsh first', 'bash -c "x | y; echo ${PIPESTATUS[0]}"', "pipestatus"),
    (":-$? fallback still reads the FILTER's status", 'x | tail -5; echo "EXIT=${PIPESTATUS[0]:-$?}"', "pipestatus"),
    # --- 5. for over a scalar --------------------------------------------------------
    ("literal multi-word scalar", 'FILES="a.txt b.txt"; for f in $FILES; do echo $f; done', "for_scalar"),
    ("command substitution scalar", 'F=$(ls /tmp); for f in $F; do echo "$f"; done', "for_scalar"),
    ("export of a multi-word scalar", 'export L="x y"; for i in $L; do :; done', "for_scalar"),
    ("${VAR} braces, newline separated", "V='a b'\nfor x in ${V}; do echo $x; done", "for_scalar"),
    ("backtick scalar", "A=`ls`; for f in $A; do echo $f; done", "for_scalar"),
]

ALLOW_CASES = [
    # --- 1. equals near misses ---------------------------------------------------------
    ("single quoted ===", "echo '==='"),
    ("double quoted ===", 'echo "===" ; echo "== done =="'),
    ("escaped ===", "echo \\==="),
    ("[[ a == b ]]", '[[ "$a" == "$b" ]] && echo same'),
    ("[[ ]] with && inside", '[[ $a == b && $c == d ]] && echo both'),
    ("(( a == b ))", "(( 1 == 1 )) && echo arith"),
    ("$(( a == b ))", "echo $(( 1 == 1 ))"),
    ("pip pin", "pip install foo==1.2"),
    ("awk in quotes", "awk '$1 == 2' /tmp/x"),
    ("a==b mid word", "echo a==b"),
    ("cut -d=", "cut -d= -f2 /tmp/x"),
    ("bare = word", "tr = : < /tmp/x"),
    ("heredoc body", "cat <<EOF\n===\nEOF"),
    ("quoted heredoc body", "cat > /tmp/x.md <<'EOF'\n=== heading ===\nEOF\necho ok"),
    ("bash -c single quoted", "bash -c 'echo ==='"),
    ("comment", "ls # === separator ==="),
    ("zsh =(...) process substitution", "diff =(ls /tmp) =(ls /)"),
    ("=cmd that exists", "echo =ls"),
    ("jq filter", "jq '.a == 1' /tmp/x.json"),
    ("python -c in double quotes", 'python3 -c "print(1 == 1)"'),
    ("printf format in quotes", "printf '%s\\n' '=== x ==='"),
    ("assignment of a single =", "SEP==; echo $SEP"),
    ("while [[ == ]]", 'while [[ "$s" == run ]]; do s=done; done'),
    ("! [[ == ]]", '! [[ "$a" == b ]] && echo differ'),
    ("after && then [[ == ]]", 'ls && [[ "$a" == b ]]&&echo same'),
    ("commit message heredoc inside $(...)",
     'git commit -m "$(cat <<\'EOF\'\nfix: echo === and timeout 5 x and ${PIPESTATUS[0]}\nEOF\n)"'),
    ("[[ == ]] inside a function body (replay FP)",
     'RC() { if [[ "$RURL" == rediss://* ]]; then echo tls; fi; }; RC'),
    ("zsh (..) pattern word after an argument (replay FP)",
     "grep -n \\\"if (low === 'on' || low === 'off')\\\" /tmp/x"),
    # --- 2. timeout near misses ------------------------------------------------------
    ("--timeout", "curl --timeout 5 https://x"),
    ("timeout= env prefix", "timeout=5 python3 x.py"),
    ("timeout as an argument", "grep -rn timeout src/"),
    ("timeout inside double quotes", 'echo "timeout 5 x"'),
    ("timeout inside single quotes", "echo 'timeout 5 x'"),
    ("bash -c single quoted", "bash -c 'timeout 5 x'"),
    ("timeout function defined", "timeout() { perl -e 'alarm shift; exec @ARGV' \"$@\"; }; timeout 5 x"),
    ("function keyword form", "function timeout { perl -e 'alarm shift; exec @ARGV' \"$@\"; }; timeout 5 x"),
    ("heredoc body", "cat <<EOF\ntimeout 5 x\nEOF"),
    ("comment", "ls # timeout 5 x"),
    ("--timeout=5", "node x.js --timeout=5"),
    ("commit message", 'git commit -m "add timeout handling"'),
    ("case pattern", "case $e in timeout) echo t;; esac"),
    ("perl alarm rewrite", "perl -e 'alarm shift; exec @ARGV' 300 npm test"),
    ("existence probe first (replay)",
     "(command -v gtimeout >/dev/null && gtimeout 280 node run.cjs || node run.cjs)"),
    ("perl fallback already present (replay)",
     "(gtimeout 420 gh pr checks 277 --watch || perl -e 'alarm 420; exec @ARGV' gh pr checks 277 --watch)"),
    ("command -v timeout is only a question", "command -v timeout gtimeout gsed"),
    ("variable named timeout", "echo $timeout ${timeout}"),
    # --- 9. sed near misses ------------------------------------------------
    ("perl has \\b", "perl -pi -e 's/\\bx\\b/y/g' f"),
    ("grep -E \\b is supported by BSD grep", "grep -E '\\bx\\b' f"),
    ("an escaped backslash then b", "sed 's/\\\\\\\\b/x/' f"),
    ("BSD word boundaries", "sed 's/[[:<:]]x[[:>:]]/y/' f"),
    ("sed named in an echo", "echo 'sed s/\\bx/y/'"),
    ("gsed is GNU", "gsed 's/\\bx/y/' f"),
    ("a file operand holding \\b", "sed -n p '/tmp/report\\backup'"),
    ("\\b in the replacement is no pattern", "sed 's/x/a\\bb/' f"),
    ("\\< and \\> are literal brackets in BSD sed", "sed 's/List/Array\\<String\\>/' f"),
    ("an s command's replacement is skipped, never read as a command", "sed 's/foo/\\/s|\\b|/' f"),
    ("a y command's fields are skipped", "sed 'y/\\b/x/' f"),
    ("text of an i command is no pattern", "sed '1i\\\nnote s/\\bx/y/' f"),
    ("\\b inside a bracket is a literal backslash and b", "sed 's/[/\\b]/X/g' f"),
    ("\\b alone in a bracket", "sed 's/[\\b]/x/' f"),
    # --- 3. glob near misses -----------------------------------------------------------
    ("single quoted --include", "grep -rn foo --include='*.tsx' ."),
    ("double quoted --include", 'grep -rn foo --include="*.tsx" .'),
    ("escaped star", "grep -rn foo --include=\\*.tsx ."),
    ("noglob wrapper", "noglob grep -rn foo --include=*.py ."),
    ("setopt nonomatch", "setopt nonomatch; grep -rn foo --include=*.py ."),
    ("curl single quoted URL", "curl 'https://a?b'"),
    ("curl double quoted URL", 'curl "https://a?b"'),
    ("bash -c single quoted", "bash -c 'grep -r x --include=*.py .'"),
    ("heredoc body", "cat <<'EOF'\ngrep --include=*.py x\nEOF"),
    ("case pattern", 'case "$1" in --include=*) echo inc;; esac'),
    ("[[ ]] pattern", '[[ $x == --include=* ]] && echo m'),
    ("$? in an option value", "echo --status=$?"),
    ("${#arr[*]} in an option value", "echo --n=${#arr[*]}"),
    ("no glob in the value", "git log --since=2.weeks --format=%h"),
    # --- 4. PIPESTATUS near misses -----------------------------------------------------
    ("single quoted", "echo '${PIPESTATUS[0]}'"),
    ("grep for the word", "grep -rn PIPESTATUS ."),
    ("grep for the expansion, single quoted", "grep -n '\\$PIPESTATUS' /tmp/x"),
    ("bash -c single quoted", "bash -c 'x | y; echo ${PIPESTATUS[0]}'"),
    ("script written through a quoted heredoc", "cat > /tmp/x.sh <<'EOF'\nx | y\necho ${PIPESTATUS[0]}\nEOF"),
    ("unquoted heredoc body", "cat <<EOF\n$PIPESTATUS\nEOF"),
    ("<<- heredoc body", "cat <<-EOF\n\techo ${PIPESTATUS[0]}\n\tEOF\necho done"),
    ("$pipestatus lowercase", "x | y; echo $pipestatus"),
    ("comment", "ls # echo ${PIPESTATUS[0]}"),
    ("escaped in double quotes", 'echo "echo \\${PIPESTATUS[0]}" >> /tmp/s.sh'),
    ("$'...' string", "echo $'${PIPESTATUS[0]}'"),
    ("portable fallback to $pipestatus (replay)",
     'x | y; echo "rc=${PIPESTATUS[0]:-${pipestatus[1]}}"'),
    # --- 5. for near misses ------------------------------------------------------------
    ("array", "VAR=(a b); for x in $VAR; do echo $x; done"),
    ("${=VAR}", 'VAR="a b"; for x in ${=VAR}; do echo $x; done'),
    ("loop over $(...) directly", "for x in $(ls /tmp); do echo $x; done"),
    ("quoted $VAR is deliberate", 'VAR="a b"; for x in "$VAR"; do echo $x; done'),
    ("single word scalar", "F=/tmp/x.log; for f in $F; do echo $f; done"),
    ("not assigned in this command", "for x in $UNSET_HERE; do echo $x; done"),
    ("setopt shwordsplit", 'setopt shwordsplit; V="a b"; for x in $V; do echo $x; done'),
    ("bash -c single quoted", "bash -c 'V=\"a b\"; for x in $V; do echo $x; done'"),
    ("heredoc body", "cat <<'EOF'\nV=\"a b\"; for x in $V; do echo; done\nEOF"),
    ("VAR=value assignment alone", 'VAR="a b c"; echo "$VAR"'),
    ("env prefix, not a shell variable", 'VAR="a b" env; for x in $VAR; do echo; done'),
    ("reassigned to an array before the loop", 'V="a b"; V=(a b); for x in $V; do echo; done'),
    ("one-line substitution (| head -1)", "F=$(ls -t /tmp/*.log | head -1); for f in $F; do echo $f; done"),
    # false blocks found in the replay
    ("several single-value vars in one list (replay FP)",
     "IPH=$(cat /tmp/a.id); IPD=$(cat /tmp/b.id); for S in $IPH $IPD; do echo $S; done"),
    ("one-word substitution: date", "START=$(date +%s); for t in $START; do echo $t; done"),
    ("one-word substitution: git rev-parse", "SHA=$(git rev-parse HEAD); for s in $SHA; do git show --stat $s; done"),
    ("one-word substitution: cat of an .id file", "ID=$(cat /tmp/sim.id); for d in $ID; do echo $d; done"),
    ("one-word substitution: basename", 'B=$(basename "$f"); for x in $B; do echo $x; done'),
    ("=[ is literal in zsh", "echo =["),
    # --- 6. sed N,+M: BSD sed on this Mac ACCEPTS it ---------------
    ("sed -n N,+Mp works on macOS 26 sed", "sed -n '10,+5p' /tmp/x"),
    ("sed -n with a computed start", "sed -n \"$(grep -n foo /tmp/x | head -1 | cut -d: -f1),+30p\" /tmp/x"),
    # --- parse failures fail open ------------------------------------------------------
    ("unterminated double quote", 'echo === "unterminated'),
    ("unterminated single quote", "timeout 5 x 'unterminated"),
    ("unterminated substitution", "echo $(timeout 5 x"),
    ("empty", ""),
    ("whitespace", "   \n  "),
]


def _check_pure(passed, failed):
    for label, cmd, shape in BLOCK_CASES:
        got = smg.find_block(cmd)
        got_shape = got[0] if got else None
        if got_shape == shape:
            passed += 1
            print(f"PASS | block {shape}: {label}")
        else:
            failed += 1
            print(f"FAIL | block {shape}: {label} (got {got_shape!r}) :: {cmd!r}")
    for label, cmd in ALLOW_CASES:
        got = smg.find_block(cmd)
        if got is None:
            passed += 1
            print(f"PASS | allow: {label}")
        else:
            failed += 1
            print(f"FAIL | allow: {label} (got {got!r}) :: {cmd!r}")
    return passed, failed


def _blocks(cmd, line):
    """find_blocks with an injected parent command line; ("ERR", repr) when
    the hook does not support it (the red run before the pkill rules)."""
    try:
        return [s for s, _ in smg.find_blocks(cmd, self_cmdline=line)]
    except Exception as e:  # noqa: BLE001
        return ["ERR", repr(e)]


def _warns(cmd):
    try:
        return smg.find_warns(cmd)
    except Exception as e:  # noqa: BLE001
        return {"ERR " + repr(e)}


def _check_pkill(passed, failed):
    for label, cmd, line, shapes, warn in PKILL_CASES:
        got = _blocks(cmd, line)
        ok = tuple(got) == tuple(shapes)
        wgot = None
        if ok and not shapes and warn is not None:
            wgot = "pgrep_flag_after_pattern" in _warns(cmd)
            ok = wgot == warn
        if ok:
            passed += 1
            print(f"PASS | pkill: {label}")
        else:
            failed += 1
            print(f"FAIL | pkill: {label} (want {shapes} warn={warn}, got {got} warn={wgot}) :: {cmd!r}")
    return passed, failed


def _check_pkill_failopen(passed, failed):
    """An internal error in the pkill code allows (fail open) and logs ONE line;
    the other shapes still block."""
    label = "pkill code raising: allow, one log line, other shapes still block"
    try:
        real = smg._pk_parse
    except AttributeError:
        failed += 1
        print(f"FAIL | {label} (no _pk_parse)")
        return passed, failed
    open(LOG_FILE, "w").close()

    def boom(*a, **k):
        raise RuntimeError("forced")

    smg._pk_parse = boom
    try:
        a = smg.find_blocks('pkill -f "x" -U $(id -u)', self_cmdline=WORKER_LINE)
        b = smg.find_blocks("echo ===; pkill -f x -U 1", self_cmdline=WORKER_LINE)
    finally:
        smg._pk_parse = real
    with open(LOG_FILE) as f:
        lines = f.read().splitlines()
    ok = a == [] and [s for s, _ in b] == ["equals"] and len(lines) == 2 and "forced" in lines[0]
    if ok:
        passed += 1
        print(f"PASS | {label}")
    else:
        failed += 1
        print(f"FAIL | {label} (a={a!r} b={b!r} log={lines!r})")
    return passed, failed


def _check_ps_lazy(passed, failed):
    """The parent command line is read only for a pkill/pgrep that needs it,
    and at most once per check: every other Bash call costs no subprocess."""
    label = "ps runs only for a pattern pkill, once"
    try:
        real = smg._self_claude_cmdline
    except AttributeError:
        failed += 1
        print(f"FAIL | {label} (no _self_claude_cmdline)")
        return passed, failed
    calls = []

    def fake():
        calls.append(1)
        return WORKER_LINE

    smg._self_claude_cmdline = fake
    try:
        for cmd in ("ls -la", "echo ===", "grep -rn pkill .", "pkill -U 501 -f srv.py",
                    "pgrep -lf claude", "kill $PID"):
            smg.find_blocks(cmd)
        before = len(calls)
        hit = smg.find_blocks("pkill -f opus; pkill -f claude")
    finally:
        smg._self_claude_cmdline = real
    ok = before == 1 and len(calls) == 2 and [s for s, _ in hit] == [R2]
    # "pkill -U 501 -f srv.py" is the one pattern pkill above: 1 read; then 1 more
    if ok:
        passed += 1
        print(f"PASS | {label}")
    else:
        failed += 1
        print(f"FAIL | {label} (before={before} total={len(calls)} hit={hit!r})")
    return passed, failed


def _check_budget(passed, failed):
    """`(.|.)*Q` against a worker line ran for minutes, past the
    hook's 10 s timeout. The pkill check now has a 1.5 s budget, fails open
    and logs one line."""
    import time
    label = "runaway regex: allow inside the budget, one log line"
    open(LOG_FILE, "w").close()
    t = time.perf_counter()
    got = smg.find_blocks('pkill -f "(.|.)*Q"', self_cmdline=WORKER_LINE)
    dt = time.perf_counter() - t
    with open(LOG_FILE) as f:
        lines = f.read().splitlines()
    ok = got == [] and dt < 3.0 and len(lines) == 1 and "budget" in lines[0]
    # the budget restores the previous SIGALRM handler and leaves no timer
    import signal
    ok = ok and signal.getsignal(signal.SIGALRM) in (signal.SIG_DFL, None) and signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)
    if ok:
        passed += 1
        print(f"PASS | {label} ({dt:.2f}s)")
    else:
        failed += 1
        print(f"FAIL | {label} (got={got!r} dt={dt:.2f} log={lines!r})")

    # a slow step must never cost a rule 1 hit
    real = smg._self_claude_cmdline

    def slow():
        time.sleep(3)
        return WORKER_LINE

    smg._self_claude_cmdline = slow
    try:
        t = time.perf_counter()
        got = [x for x, _ in smg.find_blocks(WIDE_KILL)]
        dt = time.perf_counter() - t
    finally:
        smg._self_claude_cmdline = real
    checks = [("a slow ps read keeps the rule 1 hit", got == [R1] and dt < 3.0, (got, dt))]
    for label2, cmd, want in (
            ("a runaway regex first: the later pkill keeps rule 1", 'pkill -f "(.|.)*Q"; pkill -f srv -U 501', [R1]),
            ("a runaway regex last: earlier hits are kept", 'pkill -f srv -U 501; pkill -f "(.|.)*Q"', [R1, R2])):
        t = time.perf_counter()
        got = [x for x, _ in smg.find_blocks(cmd, self_cmdline=WORKER_LINE)]
        checks.append((label2, got == want and time.perf_counter() - t < 3.0, (got, time.perf_counter() - t)))
    for label2, cond, info in checks:
        if cond:
            passed += 1
            print(f"PASS | {label2}")
        else:
            failed += 1
            print(f"FAIL | {label2} ({info!r})")
    clean = signal.getsignal(signal.SIGALRM) in (signal.SIG_DFL, None) and signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)
    if clean:
        passed += 1
        print("PASS | no SIGALRM handler or timer left behind")
    else:
        failed += 1
        print("FAIL | a SIGALRM handler or timer was left behind")
    return passed, failed


def _check_messages(passed, failed):
    """Every block message names the rewrite that works here."""
    need = {
        "equals": ["'==='", "[[ ]]"],
        "timeout": ["run-timeout.py 300", "124", "coreutils"],
        "glob_opt": ["--include='*.tsx'", "no matches found"],
        "pipestatus": ["$pipestatus", "echo EXIT=$?"],
        "for_scalar": ["${=", "array"],
        R1: ["pkill -U \"$(id -u)\" -f 'my-server.py'", "$!", "pkill -P", "first pattern"],
        R2: ["$!", "pkill -P", "share one command line"],
        R3: ["$!", "pkill -P", "every process"],
    }
    samples = {
        "equals": "echo ===",
        "timeout": "timeout 5 x",
        "glob_opt": "grep -rn foo --include=*.tsx .",
        "pipestatus": "x | y; echo ${PIPESTATUS[0]}",
        "for_scalar": 'F="a b"; for x in $F; do echo; done',
        R1: "pkill -f srv.py -U 501",
        R2: "pkill -f claude",
        R3: "pkill -U 501",
    }
    for shape, cmd in samples.items():
        try:
            got = smg.find_block(cmd, self_cmdline=WORKER_LINE)
        except TypeError:
            got = None
        if got and got[0] != shape:
            got = None
        msg = smg.block_message(got) if got else ""
        missing = [n for n in need[shape] if n not in msg]
        bad_dash = any(ch in msg for ch in ("\u2014", "\u2013"))
        if got and not missing and not bad_dash:
            passed += 1
            print(f"PASS | message for {shape} names its rewrite")
        else:
            failed += 1
            print(f"FAIL | message for {shape}: missing {missing}, dash={bad_dash}")
    return passed, failed


def _check_perf(passed, failed):
    """20,000 `setopt` words took 63 s (a lazy regex
    scanned to the end of the line from every one). Bounded now."""
    import time
    for label, cmd in (("20k setopt words then a glob option", "setopt " * 20000 + " --x=*"),
                       ("20k set -o words", "set -o " * 20000 + " --x=*"),
                       ("20k unsetopt words then ==", "unsetopt " * 20000 + " echo =="),
                       ("20k for-in words", "for x in " * 20000 + "$y"),
                       ("25k --a= with no space", "echo " + "--a=" * 25000),
                       ("25k --a= then a glob", "echo " + "--a=" * 25000 + "*"),
                       ("20k distinct pkill patterns", "pkill -f " + " ".join("p%d" % i for i in range(20000))),
                       ("20k flags after a pkill pattern", "pkill -f srv " + "-U 1 " * 20000),
                       # unclosed brackets were quadratic
                       ("20k unclosed [ in a sed pattern", "sed 's/" + "[" * 20000 + "\\b/x/' f"),
                       # a field re-scanned its line
                       ("20k substitutions on one line, then a \\b", "sed '" + "s/a/b/;" * 20000 + "s/\\bz/w/' f"),
                       # bracketed fields reused the line end, not a search per field
                       ("60k bracketed substitutions on one line, then a \\b", "sed '" + "s/[a]x/y/;" * 60000 + "s/\\bz/w/' f"),
                       # 5k substitutions = 30k words, the size of the rows above
                       ("5k kill $(pgrep ..) substitutions", "; ".join(["kill $(pgrep -f a -U 1)"] * 5000)),
                       ("5k echo $(pgrep ..) substitutions (warn path)", "; ".join(["echo $(pgrep -f a -U 1)"] * 5000))):
        # CPU time, not wall time: the bug this guards was a regex that burned
        # CPU for a minute, and on a loaded machine
        # wall time is many times the CPU time, so a wall clock bound failed a fast
        # guard. A quadratic regression still costs CPU.
        t = time.process_time()
        smg.find_blocks(cmd)
        dt = time.process_time() - t
        if dt < 2.0:
            passed += 1
            print(f"PASS | perf: {label} in {dt:.2f}s")
        else:
            failed += 1
            print(f"FAIL | perf: {label} took {dt:.2f}s")
    return passed, failed


def _check_fuzz(passed, failed):
    """find_block never raises, whatever it is fed."""
    rnd = random.Random(1234)
    alphabet = list("ab =;&|()$`'\"\\\n#<>{}[]*?-~+") + [
        "timeout", "PIPESTATUS", "for x in ", "<<EOF", "$(", "${", "===",
        "pkill ", "pgrep ", " -f ", " -U ", " -P ", "kill ", "bash -c ", " -- ", "-9 ", "(.*)+", "[[:alpha:]]"]
    errors = 0
    for _ in range(3000):
        s = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 40)))
        try:
            smg.find_block(s, self_cmdline=WORKER_LINE)
        except Exception as e:  # noqa: BLE001
            errors += 1
            if errors <= 3:
                print(f"     raised {e!r} on {s!r}")
    if errors == 0:
        passed += 1
        print("PASS | find_block never raises on 3000 random inputs")
    else:
        failed += 1
        print(f"FAIL | find_block raised on {errors} random inputs")
    return passed, failed


# (label, command, the command the hook must run instead). End to end.
REWRITE_CASES = [
    ("echo === separator", "echo ===; ls /tmp", "echo '==='; ls /tmp"),
    ("unquoted glob in --include=", "grep -rn foo --include=*.tsx /tmp",
     "grep -rn foo --include='*.tsx' /tmp"),
    ("both shapes, every instance", "echo ====== done; grep -rn x --include=*.ts --include=*.tsx src",
     "echo '======' done; grep -rn x --include='*.ts' --include='*.tsx' src"),
    ("inside $(...) in double quotes", 'echo "$(grep -rl x --include=*.py .)"',
     "echo \"$(grep -rl x --include='*.py' .)\""),
    ("in a loop body", "for f in a b; do echo =====; echo $f; done",
     "for f in a b; do echo '====='; echo $f; done"),
    ("heredoc body left alone", "echo ===\ncat <<'EOF'\necho ===\nEOF",
     "echo '==='\ncat <<'EOF'\necho ===\nEOF"),
    ("--url with ?", "curl -s --url=https://a?b", "curl -s --url='https://a?b'"),
    ("a word that starts with ===", "echo ===START===", "echo '===START==='"),
    ("next to a quoted twin", "grep -rn x --include='*.ts' --include=*.tsx src",
     "grep -rn x --include='*.ts' --include='*.tsx' src"),
    ("bracket class", "grep -r x --include=*.[jt]s .", "grep -r x --include='*.[jt]s' ."),
]

# Commands with a rewrite shape that safe_rewrite must leave to the block.
NO_REWRITE = [
    ("two = only", "echo =="),
    ("[ a == b ]", '[ "$a" == "$b" ] && echo same'),
    ("assignment value", "SEP===; echo $SEP"),
    ("expansion in the glob value", "grep -r x --include=$D/*.ts ."),
    ("brace expansion in the glob value", "grep -r x --include=*.{ts,tsx} ."),
    ("tilde in the glob value", "grep -r x --include=~/*.ts ."),
    ("escaped part of the word", "echo =\\==="),
    ("a second, non rewrite shape", "echo ===; echo ${PIPESTATUS[0]}"),
    ("timeout with an option", "timeout -k 5 10 curl -s https://x"),
    ("timeout with a computed duration", "timeout $T curl -s https://x"),
    ("timeout with no command", "timeout 30"),
    ("one timeout of two cannot rewrite", "timeout 5 x; timeout --preserve-status 5 y"),
    ("a pkill shape beside it", "echo ===; pkill -f srv.py -U 501"),
    ("nothing to rewrite", "ls /tmp"),
    ("unparseable", 'echo === "unterminated'),
    ("not a string", None),
]


# `timeout N cmd` is rewritten to the perl alarm form (label, command, want).
_ALARM = "python3 " + os.path.join(os.path.expanduser("~"), ".claude", "scripts", "run-timeout.py")
TIMEOUT_REWRITE_CASES = [
    ("seconds", "timeout 30 curl -s https://x", _ALARM + " 30 curl -s https://x"),
    ("a minutes suffix", "timeout 5m npm run lint", _ALARM + " 5m npm run lint"),
    ("a fraction is kept", "timeout 0.5 ls", _ALARM + " 0.5 ls"),
    ("0 (no limit) is kept", "timeout 0 make", _ALARM + " 0 make"),
    ("after &&, with ===", "cd /tmp && timeout 10s ls; echo ===", "cd /tmp && " + _ALARM + " 10s ls; echo '==='"),
    ("gtimeout", "gtimeout 1h make", _ALARM + " 1h make"),
]


def run_json(command, state_dir, mode="bypassPermissions", extra=None, claudecode="1"):
    """(returncode, parsed stdout or None, stderr) for a Bash payload."""
    tool_input = {"command": command}
    tool_input.update(extra or {})
    pl = {"session_id": "rw", "hook_event_name": "PreToolUse", "tool_name": "Bash",
          "tool_input": tool_input, "cwd": "/tmp", "permission_mode": mode}
    p = subprocess.run(_FAKE_WORKER_ARGV, executable="/bin/bash", input=json.dumps(pl),
                       capture_output=True, text=True,
                       env=dict({k: v for k, v in os.environ.items() if k != "CLAUDECODE"},
                                SHELL_MECH_STATE_DIR=state_dir, SMG_HOOK=HOOK,
                                **({"CLAUDECODE": claudecode} if claudecode else {})))
    return p.returncode, (json.loads(p.stdout) if p.stdout.strip() else None), p.stderr


def _check_rewrites(passed, failed, dirs):
    def ok(label, cond, detail=""):
        nonlocal passed, failed
        if cond:
            passed += 1
            print(f"PASS | rewrite: {label}")
        else:
            failed += 1
            print(f"FAIL | rewrite: {label} {detail}")

    d = tempfile.mkdtemp(prefix="shellmech-rw-")
    dirs.append(d)
    for label, cmd, want in TIMEOUT_REWRITE_CASES:
        rc, out, err = run_json(cmd, d)
        hso = (out or {}).get("hookSpecificOutput", {})
        got = hso.get("updatedInput", {}).get("command")
        ok("timeout: " + label, rc == 0 and got == want and "rewrote" in hso.get("additionalContext", "")
           and "124" in hso.get("additionalContext", ""), f"(rc={rc} got={got!r} err={err!r})")
    # the rewritten form (pointed at this checkout's helper) ends the group with GNU's 124
    here = "python3 " + os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(HOOK))), "scripts", "run-timeout.py")
    new = smg.safe_rewrite("timeout 1 sh -c 'sleep 30 & sleep 30'; echo EXIT=$?")[0].replace(_ALARM, here)
    t0 = time.monotonic()
    timed = subprocess.run(["/bin/zsh", "-c", new], capture_output=True, text=True, timeout=60)
    ok("timeout: the rewrite ends a slow command group with 124", timed.stdout.strip() == "EXIT=124"
       and time.monotonic() - t0 < 15, repr(timed.stdout))
    for label, cmd, want in REWRITE_CASES:
        rc, out, err = run_json(cmd, d)
        hso = (out or {}).get("hookSpecificOutput", {})
        got = hso.get("updatedInput", {}).get("command")
        ok(label, rc == 0 and got == want and hso.get("permissionDecision") == "allow"
           and "quoted" in hso.get("additionalContext", "") and not err.strip(),
           f"(rc={rc} got={got!r} err={err!r})")
        ok(label + ": the pure function agrees", (smg.safe_rewrite(cmd) or (None,))[0] == want)
    for label, cmd in NO_REWRITE:
        ok("left to the block: " + label, smg.safe_rewrite(cmd) is None, repr(smg.safe_rewrite(cmd)))
    rc, out, err = run_json("echo ==; ls", d)
    ok("a non rewrite shape still exits 2 with no JSON", rc == 2 and out is None and "equals" in err)
    rc, out, err = run_json("echo ===", d, claudecode=None)
    ok("bypassPermissions outside Claude Code blocks as before",
       rc == 2 and out is None and "equals" in err, f"(rc={rc} out={out!r})")
    for mode in ("default", None):
        rc, out, err = run_json("echo ===", d, mode=mode)
        ok("outside bypassPermissions (or with no mode) it blocks as before: %s" % mode,
           rc == 2 and out is None and "equals" in err, f"(rc={rc} out={out!r})")
    rc, out, _ = run_json("echo ===", d, extra={"description": "sep", "timeout": 5000})
    ui = out["hookSpecificOutput"]["updatedInput"]
    ok("updatedInput keeps the other tool fields",
       ui == {"command": "echo '==='", "description": "sep", "timeout": 5000}, repr(ui))
    msg = out["hookSpecificOutput"]["additionalContext"]
    ok("the notice has no em or en dash", not any(ch in msg for ch in ("\u2014", "\u2013")))
    # real zsh runs the rewritten text the way bash runs the original
    for cmd in ("echo ===; echo ======== done", "printf '%s\\n' --include=*.tsx --url=https://a?b"):
        new = smg.safe_rewrite(cmd)[0]
        z = subprocess.run(["/bin/zsh", "-c", new], capture_output=True, text=True, cwd=d)
        b = subprocess.run(["/bin/bash", "-c", cmd], capture_output=True, text=True, cwd=d)
        ok("zsh output of the rewrite equals bash output of the original: " + cmd,
           z.returncode == 0 and z.stdout == b.stdout and b.stdout.strip(), f"(zsh={z.stdout!r} {z.stderr!r} bash={b.stdout!r})")
    # NOMATCH as zsh ships it: Claude Code shells set NO_NOMATCH in ~/.zshenv
    # (behind CLAUDECODE), so the control runs without it
    raw = subprocess.run(["/bin/zsh", "-c", "echo ==="], capture_output=True, text=True,
                         env={k: v for k, v in os.environ.items() if k != "CLAUDECODE"})
    ok("control: the original fails in zsh", raw.returncode != 0)
    rnd = random.Random(99)
    alphabet = list("ab =;&|()$`'\"\\\n#<>{}[]*?-~+") + ["===", "--include=", "*.ts", "<<EOF", "$(",
                                                          "timeout ", "5 ", "0.5s ", "-k ", "sed ", "'s/\\b/x/' "]
    errors = 0
    for _ in range(2000):
        s = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 30)))
        try:
            r = smg.safe_rewrite(s)
            if r is not None and smg.find_blocks(r[0]):
                errors += 1
        except Exception:  # noqa: BLE001
            errors += 1
    ok("safe_rewrite never raises and never returns a command that still blocks (2000 random)", errors == 0,
       f"({errors} bad)")
    return passed, failed


def main():
    passed = failed = 0
    dirs = []

    try:  # a sandbox may refuse to run ps at all (PermissionError), not just fail it
        ps_ok = subprocess.run(["/bin/ps", "-o", "pid=", "-p", str(os.getpid())],
                               capture_output=True, text=True).returncode == 0
    except OSError:
        ps_ok = False
    skipped = 0
    for label, cmd, expect, marker in CASES:
        if marker == "kill_pattern_matches_self" and not ps_ok:
            skipped += 1
            print(f"SKIP | {label} (ps is denied here, so the hook cannot read its parent)")
            continue
        d = tempfile.mkdtemp(prefix="shellmech-")
        dirs.append(d)
        rc, ctx, err = run_raw(cmd, d)
        if expect == BLOCK:
            ok = rc == 2 and ctx is None and marker in err
        elif expect == WARN:
            ok = rc == 0 and ctx is not None and (marker is None or marker in ctx)
        else:
            ok = rc == 0 and ctx is None and not err.strip()
        if ok:
            passed += 1
            print(f"PASS | {label}")
        else:
            failed += 1
            print(f"FAIL | {label} (expected {expect}, got rc={rc} ctx={ctx!r} err={err!r})")

    # once per class per session
    d = tempfile.mkdtemp(prefix="shellmech-"); dirs.append(d)
    first = run("cd shop-app && npm test", d)
    second = run("cd other-repo && npm test", d)
    third = run("npm run build 2>&1 | tail -5; echo EXIT=$?", d)
    for label, cond in (
        ("first relative cd warns", first is not None),
        ("second relative cd is silent (once per session)", second is None),
        ("a DIFFERENT class still warns in the same session", third is not None),
    ):
        if cond:
            passed += 1
            print(f"PASS | {label}")
        else:
            failed += 1
            print(f"FAIL | {label}")

    # a different session gets its own budget
    d2 = tempfile.mkdtemp(prefix="shellmech-"); dirs.append(d2)
    run("cd shop-app && npm test", d2, session="s1")
    other = run("cd shop-app && npm test", d2, session="s2")
    if other is not None:
        passed += 1
        print("PASS | a different session warns independently")
    else:
        failed += 1
        print("FAIL | a different session warns independently")

    # block and warn never both fire, and a block does not spend the warn budget
    d4 = tempfile.mkdtemp(prefix="shellmech-"); dirs.append(d4)
    rc, ctx, err = run_raw("cd rel && timeout 5 npm test", d4)
    ok_block = rc == 2 and ctx is None and "timeout" in err
    later = run("cd rel && npm test", d4)
    for label, cond in (
        ("block + warn-worthy command: exit 2, stderr only, no warn JSON", ok_block),
        ("the blocked command did not spend the relative-cd warn", later is not None),
    ):
        if cond:
            passed += 1
            print(f"PASS | {label}")
        else:
            failed += 1
            print(f"FAIL | {label} (rc={rc} ctx={ctx!r} err={err!r} later={later!r})")

    # blocks are not rate limited: the same shape blocks every time
    d5 = tempfile.mkdtemp(prefix="shellmech-"); dirs.append(d5)
    rcs = [run_raw("echo ==", d5)[0] for _ in range(2)]
    if rcs == [2, 2]:
        passed += 1
        print("PASS | a block fires on every call, not once per session")
    else:
        failed += 1
        print(f"FAIL | a block fires on every call (got {rcs})")

    passed, failed = _check_pure(passed, failed)
    passed, failed = _check_rewrites(passed, failed, dirs)
    passed, failed = _check_pkill(passed, failed)
    passed, failed = _check_pkill_failopen(passed, failed)
    passed, failed = _check_ps_lazy(passed, failed)
    passed, failed = _check_budget(passed, failed)
    passed, failed = _check_messages(passed, failed)
    passed, failed = _check_perf(passed, failed)
    passed, failed = _check_fuzz(passed, failed)

    # --- MALFORMED input: must exit 0 and stay silent -------------------------
    d3 = tempfile.mkdtemp(prefix="shellmech-"); dirs.append(d3)
    malformed = [
        ("unparseable JSON", None, '{"broken":'),
        ("empty stdin", None, ""),
        ("missing tool_input", {"tool_name": "Bash", "session_id": "s"}, None),
        ("tool_input is null", {"tool_name": "Bash", "tool_input": None}, None),
        ("command is a dict", {"tool_name": "Bash", "tool_input": {"command": {"a": 1}}}, None),
        ("command is a list", {"tool_name": "Bash", "tool_input": {"command": ["cd x"]}}, None),
        ("no tool_name", {"tool_input": {"command": "cd x && ls"}}, None),
        ("wrong tool", {"tool_name": "Read", "tool_input": {"file_path": "/x"}}, None),
        ("top-level list", None, "[1,2,3]"),
        ("session_id is a dict", {"session_id": {"a": 1}, "tool_name": "Bash",
                                  "tool_input": {"command": "cd rel && ls"}}, None),
        ("blockable command under the wrong tool", {"tool_name": "Read",
                                                   "tool_input": {"command": "echo ==="}}, None),
    ]
    for label, pl, raw in malformed:
        try:
            got = run(None, d3, payload=pl, raw=raw)
        except AssertionError as e:
            print(f"FAIL | malformed: {label} ({e})")
            failed += 1
            continue
        # session_id-is-a-dict is a real command and MAY warn; it must not crash.
        if label == "session_id is a dict":
            passed += 1
            print(f"PASS | malformed: {label} (exit 0, no crash)")
        elif got is None:
            passed += 1
            print(f"PASS | malformed: {label}")
        else:
            failed += 1
            print(f"FAIL | malformed: {label}: expected silence, got {got!r}")

    # unwritable state dir must not crash or block
    try:
        run("cd rel && ls", "/proc/nonexistent-nope")
        passed += 1
        print("PASS | unwritable state dir still exits 0")
    except AssertionError as e:
        failed += 1
        print(f"FAIL | unwritable state dir ({e})")

    for d in dirs:
        shutil.rmtree(d, ignore_errors=True)

    total = passed + failed
    print(f"\n{passed}/{total} passed, {failed} failed" + (f", {skipped} skipped (no ps)" if skipped else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
