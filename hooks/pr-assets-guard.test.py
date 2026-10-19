#!/usr/bin/env python3
"""Tests for pr-assets-guard.py. Run: python3 pr-assets-guard.test.py

Every case runs the real hook as a subprocess with a Bash payload, so the
exit code and the stderr message are what Claude Code would see.
"""

import json
import os
import subprocess
import sys

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pr-assets-guard.py")
ALLOW, BLOCK = 0, 2
passed = failed = 0


def run(command=None, payload=None):
    if payload is None:
        payload = {"tool_name": "Bash", "tool_input": {"command": command}}
    data = payload if isinstance(payload, str) else json.dumps(payload)
    p = subprocess.run([sys.executable, HOOK], input=data, capture_output=True, text=True, timeout=20)
    return p.returncode, p.stderr


def check(label, command, expected, expect_in_stderr=None, payload=None):
    global passed, failed
    code, err = run(command, payload)
    ok = code == expected and (expected == ALLOW or not expect_in_stderr or expect_in_stderr in err)
    if expected == ALLOW and err.strip():
        ok = False  # an allow must stay silent
    if ok:
        passed += 1
        print(f"  PASS  {label}")
    else:
        failed += 1
        print(f"  FAIL  {label}: exit {code} (wanted {expected}) stderr: {err[:400]!r}")


HEREDOC_COMMIT = """git -C ~/.claude commit -m "$(cat <<'EOF'
hooks: pr-assets-guard blocks git checkout --orphan assets/x and
git push origin "${C}:refs/heads/assets/<slug>" (Zalo's emails (the half fixed one)
EOF
)" """

print("block: orphan shapes aimed at an asset branch")
check("checkout --orphan assets/x", "git checkout --orphan assets/x", BLOCK, "ORPHAN asset branch")
check("switch --orphan pr-assets/x", "git switch --orphan pr-assets/demo-1010", BLOCK, "ORPHAN")
check("checkout --orphan=screenshots/x", "git checkout --orphan=screenshots/x", BLOCK, "ORPHAN")
check("checkout --orphan refs-less in a worktree dir", "cd /tmp/w && git checkout --orphan assets/foo-1010", BLOCK)
check("symbolic-ref HEAD to an asset branch", "git symbolic-ref HEAD refs/heads/assets/x && git rm -rf --cached .", BLOCK, "unborn")
check("worktree add --orphan -b assets/x", "git worktree add --orphan -b assets/x /tmp/wt", BLOCK)
check("init -b assets/x", "git init -b assets/x /tmp/shots", BLOCK, "git init -b assets/x")
check("init --initial-branch=pr-assets/x", "git init --initial-branch=pr-assets/x", BLOCK, "ORPHAN")
check("init -c init.defaultBranch=screenshots/x", "git -c init.defaultBranch=screenshots/x init /tmp/s", BLOCK, "ORPHAN")
check(
    "fresh repo pushed with push -u origin HEAD (QA 2026-10-10)",
    "cd /tmp/shots && git init -q -b assets/demo-1010 && git add a.png && git commit -qm s && "
    "git remote add origin https://github.com/zalogarcia/delta-agents.git && git push -u origin HEAD",
    BLOCK,
    "assets/demo-1010",
)
check("init then checkout -b an asset branch", "git init /tmp/s && cd /tmp/s && git checkout -b assets/x", BLOCK, "same command")
check(
    "orphan of another name, renamed to an asset branch",
    "git checkout --orphan tmp-shots && git rm -rf . && cp /tmp/a.png . && git add a.png && git commit -m x && git branch -m assets/x",
    BLOCK,
    "same command",
)
check(
    "parentless commit-tree plus update-ref",
    'T=$(git write-tree); C=$(git commit-tree "$T" -m shots); git update-ref refs/heads/assets/x "$C"',
    BLOCK,
    "commit-tree with no -p",
)

print("block: git push to an asset branch")
check("push HEAD:assets/x", "git push origin HEAD:assets/x", BLOCK, "git push to the asset branch assets/x")
check("push a local asset branch", "git push -u origin assets/x", BLOCK)
check("push refs/heads/pr-assets", "git push origin tmp:refs/heads/pr-assets/x", BLOCK)
check("push screenshots", "git push origin +HEAD:screenshots/x", BLOCK)
check("push --force", "git push --force origin shots:assets/x", BLOCK)
check("push second refspec", "git push origin main assets/x", BLOCK)
check("push sha refspec with braces", 'git push origin "${C}:refs/heads/assets/demo-1010"', BLOCK, "assets/demo-1010")
check("push sha refspec without braces", 'git push origin "$C:refs/heads/assets/demo"', BLOCK)
check("braces end where they close", 'git push origin "${C}:refs/heads/assets/demo-1010"', BLOCK, "refs/heads/assets/demo-1010\n")
check("a push after a ${VAR} word", 'echo "${HOME}"; git push origin HEAD:assets/z', BLOCK, "assets/z")
check("a push after ${VAR:-x} outside quotes", 'D=${TMPDIR:-/tmp}; git push origin HEAD:assets/w', BLOCK, "assets/w")
check("a push after $((arith))", 'N=$((1 + 2)); git push origin HEAD:assets/v', BLOCK, "assets/v")
check("push the brief's own recipe", (
    "git fetch origin main\n"
    "export GIT_INDEX_FILE=/tmp/idx-x; git read-tree origin/main\n"
    'git update-index --add --cacheinfo "100644,$(git hash-object -w shot.png),pr-assets/x/shot.png"\n'
    "TREE=$(git write-tree); unset GIT_INDEX_FILE; rm -f /tmp/idx-x\n"
    'C=$(git commit-tree "$TREE" -p origin/main -m "PR assets: x (not for merge)")\n'
    'git push origin "${C}:refs/heads/assets/x"'
), BLOCK)
check("push the orphan recipe in one line", (
    "git checkout --orphan tmp && git rm -rf . && cp ~/Desktop/*.png . && git add *.png && "
    "git commit -m shots && git push origin tmp:assets/shots-1010"
), BLOCK)
check("push branch from a variable", "B=assets/x-1010; git push origin HEAD:$B", BLOCK, "assets/x-1010")
check("push branch from an exported variable", "export B=refs/heads/pr-assets/y; git push origin HEAD:${B}", BLOCK)
check("push wildcard", "git push origin 'refs/heads/assets/*:refs/heads/assets/*'", BLOCK)
check("push branch with a substitution in it", "git push origin HEAD:assets/shots-$(date +%s)", BLOCK)
check("push --dry-run is still a push rehearsal", "git push --dry-run origin HEAD:assets/x", BLOCK)
check("gh api creates an asset ref", "gh api repos/o/r/git/refs -f ref=refs/heads/assets/x -f sha=abc123", BLOCK, "gh api")
check("gh api force moves an asset ref", "gh api -X PATCH repos/o/r/git/refs/heads/assets/x -f sha=abc -F force=true", BLOCK)

print("block: through wrappers")
check("bash -c", "bash -c 'git push origin HEAD:assets/x'", BLOCK)
check("zsh -c", 'zsh -c "git checkout --orphan assets/x"', BLOCK)
check("sh -lc", "sh -lc 'cd /tmp/r && git push origin x:refs/heads/assets/y'", BLOCK)
check("bash -o pipefail -c", "bash -o pipefail -c 'git push origin x:assets/y | tail -3'", BLOCK)
check("bash -c with an escaped refspec", 'bash -c "git push origin \\"\\$C:refs/heads/assets/x\\""', BLOCK)
check("eval", "eval \"git push origin HEAD:assets/x\"", BLOCK)
check("command substitution", "echo $(git push origin HEAD:assets/x)", BLOCK)
check("quoted command substitution", 'OUT="$(git push origin HEAD:assets/x 2>&1)"', BLOCK)
check("backticks", "R=`git push origin HEAD:assets/x`", BLOCK)
check("subshell", "( cd /tmp/r && git push origin HEAD:assets/x )", BLOCK)
check("brace group", "{ git push origin HEAD:assets/x; }", BLOCK)
check("if then", "if true; then git push origin HEAD:assets/x; fi", BLOCK)
check("env prefix", "env GIT_TRACE=1 git push origin HEAD:assets/x", BLOCK)
check("assignment prefix", "GIT_SSH_COMMAND=ssh git push origin HEAD:assets/x", BLOCK)
check("command and nohup", "command git push origin HEAD:assets/x; nohup git push origin HEAD:pr-assets/y", BLOCK)
check("git -C and -c globals", "git -C ~/dev/delta-agents -c core.quotepath=off push origin x:refs/heads/assets/y", BLOCK)
check("absolute git path", "/usr/bin/git push origin HEAD:assets/x", BLOCK)
check("xargs", "git commit-tree $T -p origin/main -m x | xargs -I{} git push origin {}:refs/heads/assets/x", BLOCK)
check("heredoc fed to bash", "bash <<'EOF'\ncd /tmp/r\ngit push origin HEAD:assets/x\nEOF", BLOCK)
check("heredoc piped into sh", "cat <<'EOF' | sh\ngit checkout --orphan assets/x\nEOF", BLOCK)
check("echo piped into bash", "echo 'git push origin HEAD:assets/x' | bash", BLOCK)
check("line continuation", "git push origin \\\n  HEAD:assets/x", BLOCK)
check("second line of a script", "cd /tmp/r\ngit push origin HEAD:assets/x 2>&1 | tail -5", BLOCK)
check("after a redirect", "git push origin HEAD:assets/x > /tmp/push.log 2>&1", BLOCK)

print("allow: the helper and deletions")
check("helper", "~/.claude/scripts/pr-assets-push.sh ~/dev/delta-agents demo-1010 /tmp/a.png /tmp/b.png", ALLOW)
check("helper via bash", "bash /Users/zalo/.claude/scripts/pr-assets-push.sh --dry-run ~/dev/delta-agents demo-1010 /tmp/a.png", ALLOW)
check("helper then read back", "~/.claude/scripts/pr-assets-push.sh ~/dev/x s /tmp/a.png && git -C ~/dev/x ls-remote origin refs/heads/assets/s", ALLOW)
check("helper test suite", "bash ~/.claude/scripts/pr-assets-push.test.sh", ALLOW)
check("push --delete", "git push origin --delete assets/vercel-skip-test-1010", ALLOW)
check("push -d", "git -C ~/dev/delta-agents push -d origin assets/x pr-assets/y", ALLOW)
check("push :dst deletes", "git push origin :refs/heads/assets/x", ALLOW)
check("gh api DELETE", "gh api -X DELETE repos/o/r/git/refs/heads/assets/x", ALLOW)
check("gh api GET an asset ref", "gh api repos/o/r/git/refs/heads/assets/x --jq .object.sha", ALLOW)

print("allow: other orphan branches, other refs, paths and prose")
check("orphan gh-pages", "git checkout --orphan gh-pages && git rm -rf . && cp -r public/assets/ . && git add . && git commit -m site", ALLOW)
check("switch --orphan docs-site", "git switch --orphan docs-site", ALLOW)
check("plain git init", "git init /tmp/newrepo && git -C /tmp/newrepo add . ", ALLOW)
check("init -b main", "git init -b main /tmp/x && git -C /tmp/x commit --allow-empty -m root", ALLOW)
check("init --bare", "git init --bare -b main /tmp/o.git", ALLOW)
check("init beside an unrelated asset fetch", "git init /tmp/x && git -C /tmp/x fetch origin assets/x", ALLOW)
check("orphan plus an asset FILE path", "git checkout --orphan site && git add pr-assets/x/a.png", ALLOW)
check("parentless commit-tree, unrelated ref", 'C=$(git commit-tree "$T" -m root); git update-ref refs/heads/scratch "$C"', ALLOW)
check("main-based commit-tree to a feature branch", 'C=$(git commit-tree "$T" -p origin/main -m x); git push origin "${C}:refs/heads/feature/x"', ALLOW)
check("push a feature branch", "git push -u origin feat/assets-page", ALLOW)
check("push a branch with assets/ mid-name", "git push origin src/assets/fix", ALLOW)
check("push a tag under pr-assets", "git push origin refs/tags/pr-assets/x", ALLOW)
check("push to a remote-tracking namespace", "git push origin HEAD:refs/notes/assets/x", ALLOW)
check("switch -c an asset branch, no orphan", "git switch -c assets/x origin/main", ALLOW)
check("fetch and log an asset branch", "git fetch origin assets/x && git log --oneline origin/assets/x -3", ALLOW)
check("ls-remote asset branches", "git ls-remote origin 'refs/heads/assets/*'", ALLOW)
check("git add an assets path", "git add apps/dashboard/public/assets/logo.png && git commit -m logo", ALLOW)
check("gh api creates a feature ref", "gh api repos/o/r/git/refs -f ref=refs/heads/feature/x -f sha=abc", ALLOW)
check("gh pr create body with asset URLs", 'gh pr create --title t --body "![s](https://github.com/o/r/blob/assets/x/pr-assets/x/a.png?raw=true)"', ALLOW)
check("echo prose", 'echo "never git push origin HEAD:assets/x or git checkout --orphan assets/x"', ALLOW)
check("grep prose", "grep -rn 'checkout --orphan assets/' ~/.claude/hooks", ALLOW)
check("commit message heredoc in a substitution", HEREDOC_COMMIT, ALLOW)
check("brief written by a heredoc", "cat > /tmp/brief.md <<'EOF'\ngit checkout --orphan assets/x\ngit push origin tmp:assets/x\nEOF", ALLOW)
check("commit -F heredoc", "git commit -F - <<'EOF'\nblock git push origin HEAD:assets/x\nEOF", ALLOW)
check("comment", "git status # later: git push origin HEAD:assets/x", ALLOW)
check("single-quoted text to a non shell", "python3 -c 'print(\"git push origin HEAD:assets/x\")'", ALLOW)
check("here-string to a non shell", "wc -c <<< 'git push origin HEAD:assets/x'", ALLOW)
check("no git at all", "ls ~/dev/assets/ && cat screenshots/notes.md", ALLOW)
check("plain git push", "git push origin dev", ALLOW)

print("fail open")
check("other tool", None, ALLOW, payload={"tool_name": "Write", "tool_input": {"file_path": "/tmp/x", "content": "git push origin HEAD:assets/x"}})
check("no command", None, ALLOW, payload={"tool_name": "Bash", "tool_input": {}})
check("command not a string", None, ALLOW, payload={"tool_name": "Bash", "tool_input": {"command": 7}})
check("payload not JSON", None, ALLOW, payload="not json")
check("unterminated quote", "git push origin 'HEAD:assets/x", BLOCK)
check("deep nesting", "bash -c " * 40 + "true", ALLOW)

print("the message")
code, err = run("git push origin HEAD:assets/x")
for want in ("pr-assets-push.sh", "<repo-dir> <slug> <image>", "--dry-run", "--delete", "build-container-init"):
    if want in err:
        passed += 1
        print(f"  PASS  message names {want!r}")
    else:
        failed += 1
        print(f"  FAIL  message lacks {want!r}")
dashes = [ch for ch in err if ch in "\u2012\u2013\u2014\u2015"]
if not dashes:
    passed += 1
    print("  PASS  message has no em or en dashes")
else:
    failed += 1
    print("  FAIL  message has em or en dashes")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
