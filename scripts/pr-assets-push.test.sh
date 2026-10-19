#!/bin/bash
# Tests for pr-assets-push.sh against a throwaway local bare repo: no network,
# no real remote. The work clone's origin is configured as a GitHub URL and
# mapped to the bare repo with url.<path>.insteadOf, so the URL derivation and
# every git step run for real, offline.
#
#   bash ~/.claude/scripts/pr-assets-push.test.sh
# PR_ASSETS_PUSH_UNDER_TEST points the suite at another copy of the script.
S="${PR_ASSETS_PUSH_UNDER_TEST:-$HOME/.claude/scripts/pr-assets-push.sh}"; pass=0; fail=0
ok() { pass=$((pass+1)); echo "ok   $1"; }; bad() { fail=$((fail+1)); echo "FAIL $1"; }
[ -x "$S" ] || { bad "pr-assets-push.sh is not executable"; echo "0/1 passed"; exit 1; }

ROOT="$(mktemp -d /tmp/pr-assets-test.XXXXXX)"
trap 'rm -rf "$ROOT"' EXIT
export GIT_CONFIG_GLOBAL="$ROOT/gitconfig" GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.invalid GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.invalid
: > "$GIT_CONFIG_GLOBAL"
unset PR_ASSETS_REPO

O="$ROOT/origin.git"; SEED="$ROOT/seed"; W="$ROOT/work"
git init -q --bare -b main "$O"
git init -q -b main "$SEED"
mkdir -p "$SEED/apps/dashboard"; echo app > "$SEED/apps/dashboard/index.ts"; echo readme > "$SEED/README.md"
git -C "$SEED" add README.md apps/dashboard/index.ts; git -C "$SEED" commit -qm base
git -C "$SEED" push -q "$O" main
git clone -q "$O" "$W"
git -C "$W" config remote.origin.url https://github.com/acme/widgets.git
git config --global url."$O".insteadOf https://github.com/acme/widgets.git
MAIN1="$(git -C "$O" rev-parse main)"

# images: a 1x1 PNG, a 1x1 GIF, one over 5 MB, one text file named .png
IMG="$ROOT/img"; mkdir -p "$IMG/sub"
python3 - "$IMG" <<'PY'
import base64, os, sys
d = sys.argv[1]
png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
gif = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
open(os.path.join(d, "shot.png"), "wb").write(png)
open(os.path.join(d, "anim.gif"), "wb").write(gif)
open(os.path.join(d, "shot-v2.png"), "wb").write(png + b"\0" * 64)
open(os.path.join(d, "big.png"), "wb").write(png + b"\0" * (5 * 1024 * 1024 + 1))
open(os.path.join(d, "fake.png"), "w").write("just text\n")
open(os.path.join(d, "notes.txt"), "w").write("notes\n")
open(os.path.join(d, "my shot.png"), "wb").write(png)
open(os.path.join(d, "sub", "shot.png"), "wb").write(png)
PY

# the work clone is dirty on purpose: another branch, a staged and an
# unstaged change, an untracked file
git -C "$W" checkout -q -b feature/x
echo staged >> "$W/README.md"; git -C "$W" add README.md
echo unstaged >> "$W/apps/dashboard/index.ts"
echo untracked > "$W/notes.txt"
snapshot() {
  git -C "$W" rev-parse HEAD; git -C "$W" symbolic-ref HEAD; git -C "$W" ls-files --stage
  git -C "$W" diff; git -C "$W" diff --cached; git -C "$W" status --porcelain=v1 --untracked-files=all
  shasum "$W/README.md" "$W/apps/dashboard/index.ts" "$W/notes.txt"
}
BEFORE="$(snapshot)"
refs() { git -C "$O" for-each-ref --format='%(refname) %(objectname)'; }

# 1. static checks on the script
dashes=0
for b in '\xe2\x80\x92' '\xe2\x80\x93' '\xe2\x80\x94' '\xe2\x80\x95'; do
  LC_ALL=C grep -q "$(printf "$b")" "$S" && dashes=1
done
[ "$dashes" -eq 0 ] && ok "no em or en dashes" || bad "em or en dash in the script"
if grep -nE 'git[^|;]* (checkout|switch|reset|stash|add|clean|restore|rm) ' "$S" | grep -v '^ *[0-9]*: *#' >/dev/null; then
  bad "script runs a git command that touches the working tree or index"
else
  ok "script never runs checkout/switch/reset/stash/add/clean/restore/rm"
fi
grep -qE 'push[^#]*(--force|-f )' "$S" && bad "script force pushes" || ok "script never force pushes"
grep -qF 'GIT_INDEX_FILE="$IDX"' "$S" && ok "tree is built in a temporary index" || bad "no temporary index"

# 2. dry run writes nothing
OBJ_BEFORE="$(git -C "$W" count-objects -v | tr '\n' ' ')"; REFS_BEFORE="$(refs)"
out="$("$S" --dry-run "$W" s1 "$IMG/shot.png" 2>"$ROOT/err")"; rc=$?
[ "$rc" -eq 0 ] && ok "dry run exits 0" || bad "dry run exit $rc: $(cat "$ROOT/err")"
[ "$out" = "https://github.com/acme/widgets/blob/assets/s1/pr-assets/s1/shot.png?raw=true" ] && ok "dry run prints the URL" || bad "dry run URL: $out"
grep -q "parent would be main at ${MAIN1:0:12}" "$ROOT/err" && ok "dry run names the main base" || bad "dry run plan: $(cat "$ROOT/err")"
[ "$(refs)" = "$REFS_BEFORE" ] && ok "dry run pushed nothing" || bad "dry run changed the remote"
[ "$(git -C "$W" count-objects -v | tr '\n' ' ')" = "$OBJ_BEFORE" ] && ok "dry run wrote no objects" || bad "dry run wrote objects"
git -C "$W" rev-parse --verify --quiet refs/remotes/origin/assets/s1 >/dev/null && bad "dry run made a tracking ref" || ok "dry run made no tracking ref"

# 3. the real push: main based, files under pr-assets/<slug>/, tree untouched
IDX_BEFORE="$(shasum "$W/.git/index")"; IDX_MTIME="$(stat -f %m "$W/.git/index")"
out="$("$S" "$W" s1 "$IMG/shot.png" "$IMG/anim.gif" 2>"$ROOT/err")"; rc=$?
IDX_AFTER="$(shasum "$W/.git/index")"; IDX_MTIME2="$(stat -f %m "$W/.git/index")"
[ "$rc" -eq 0 ] && ok "push exits 0" || bad "push exit $rc: $(cat "$ROOT/err")"
want="https://github.com/acme/widgets/blob/assets/s1/pr-assets/s1/shot.png?raw=true
https://github.com/acme/widgets/blob/assets/s1/pr-assets/s1/anim.gif?raw=true"
[ "$out" = "$want" ] && ok "prints one raw URL per file, in order" || bad "URLs: $out"
C1="$(git -C "$O" rev-parse --verify --quiet refs/heads/assets/s1)"
[ -n "$C1" ] && ok "assets/s1 exists on the remote" || bad "assets/s1 missing"
[ "$(git -C "$O" rev-parse "$C1^1" 2>/dev/null)" = "$MAIN1" ] && ok "the commit's parent is origin/main's head" || bad "parent is not main"
[ "$(git -C "$O" rev-list --parents -n1 "$C1" | wc -w | tr -d ' ')" = 2 ] && ok "exactly one parent" || bad "parent count"
tree="$(git -C "$O" ls-tree -r --name-only "$C1" | tr '\n' ' ')"
[ "$tree" = "README.md apps/dashboard/index.ts pr-assets/s1/anim.gif pr-assets/s1/shot.png " ] && ok "tree is main plus pr-assets/s1/*" || bad "tree: $tree"
git -C "$O" cat-file blob "$C1:pr-assets/s1/shot.png" | cmp -s - "$IMG/shot.png" && ok "image bytes intact" || bad "image bytes differ"
git -C "$O" log -1 --format=%B "$C1" | grep -qF 'PR assets: s1 (not for merge) [skip ci]' && ok "commit message carries [skip ci]" || bad "commit message: $(git -C "$O" log -1 --format=%B "$C1")"
[ "$IDX_BEFORE" = "$IDX_AFTER" ] && [ "$IDX_MTIME" = "$IDX_MTIME2" ] && ok "real index file byte identical and not rewritten" || bad "the real index changed"
[ "$(snapshot)" = "$BEFORE" ] && ok "HEAD, branch, index, diffs, status and files unchanged" || bad "work clone changed"

# 4. re-run: same files is a no-op, new files add a commit on the same branch
out="$("$S" "$W" s1 "$IMG/shot.png" 2>"$ROOT/err")"; rc=$?
[ "$rc" -eq 0 ] && [ "$(git -C "$O" rev-parse assets/s1)" = "$C1" ] && ok "same files again: no new commit" || bad "same-files re-run: rc $rc, $(cat "$ROOT/err")"
[ "$out" = "https://github.com/acme/widgets/blob/assets/s1/pr-assets/s1/shot.png?raw=true" ] && ok "same files again: URL printed" || bad "re-run URL: $out"
cp "$IMG/shot-v2.png" "$ROOT/shot.png"
out="$("$S" "$W" s1 "$ROOT/shot.png" "$IMG/shot-v2.png" 2>"$ROOT/err")"; rc=$?
C2="$(git -C "$O" rev-parse assets/s1)"
[ "$rc" -eq 0 ] && [ "$C2" != "$C1" ] && ok "changed files: a new commit" || bad "re-run: rc $rc, $(cat "$ROOT/err")"
[ "$(git -C "$O" rev-parse "$C2^1")" = "$C1" ] && ok "new commit sits on the previous asset commit (no force push)" || bad "re-run parent"
tree="$(git -C "$O" ls-tree -r --name-only "$C2" -- pr-assets | tr '\n' ' ')"
[ "$tree" = "pr-assets/s1/anim.gif pr-assets/s1/shot-v2.png pr-assets/s1/shot.png " ] && ok "earlier images kept, new ones added" || bad "re-run tree: $tree"
git -C "$O" cat-file blob "$C2:pr-assets/s1/shot.png" | cmp -s - "$IMG/shot-v2.png" && ok "same name, new content replaced" || bad "replaced content"
[ "$(snapshot)" = "$BEFORE" ] && ok "work clone still unchanged after re-runs" || bad "work clone changed on re-run"

# 5. main moved: a new slug bases on the new main
echo more >> "$SEED/README.md"; git -C "$SEED" commit -qam more; git -C "$SEED" push -q "$O" main
MAIN2="$(git -C "$O" rev-parse main)"
"$S" "$W" s2 "$IMG/anim.gif" >/dev/null 2>"$ROOT/err"; rc=$?
[ "$rc" -eq 0 ] && [ "$(git -C "$O" rev-parse assets/s2^1)" = "$MAIN2" ] && ok "new slug bases on the moved main" || bad "moved main: rc $rc, $(cat "$ROOT/err")"

# 6. refusals: exit 2, nothing pushed
REFS_BEFORE="$(refs)"
refused() { # label, then the helper's arguments
  local label="$1"; shift
  "$S" "$@" >"$ROOT/out" 2>"$ROOT/err"; local rc=$?
  if [ "$rc" -eq 2 ] && grep -q REFUSED "$ROOT/err" && [ ! -s "$ROOT/out" ] && [ "$(refs)" = "$REFS_BEFORE" ]; then ok "refuses $label"; else bad "refuses $label: rc $rc, $(cat "$ROOT/err")"; fi
}
refused "an uppercase slug" "$W" Bad "$IMG/shot.png"
refused "a slug with a slash" "$W" a/b "$IMG/shot.png"
refused "a slug with an underscore" "$W" a_b "$IMG/shot.png"
refused "a slug with dots" "$W" ../x "$IMG/shot.png"
refused "a slug with a leading dash" "$W" -x "$IMG/shot.png"
refused "a text file by extension" "$W" s3 "$IMG/notes.txt"
refused "a text file named .png" "$W" s3 "$IMG/fake.png"
refused "a file over 5 MB" "$W" s3 "$IMG/big.png"
refused "a missing file" "$W" s3 "$IMG/nope.png"
refused "a folder" "$W" s3 "$IMG/sub"
refused "two files with one name" "$W" s3 "$IMG/shot.png" "$IMG/sub/shot.png"
refused "a file name with a space" "$W" s3 "$IMG/my shot.png"
refused "a folder that is not a repo" "$IMG" s3 "$IMG/shot.png"
refused "no images" "$W" s3
refused "a valid file mixed with a bad one" "$W" s3 "$IMG/shot.png" "$IMG/fake.png"

# 7. a legacy ORPHAN branch under the slug is left alone
git -C "$SEED" checkout -q --orphan tmp-orphan && git -C "$SEED" rm -rq --cached . && cp "$IMG/shot.png" "$SEED/legacy.png"
git -C "$SEED" add legacy.png && git -C "$SEED" commit -qm orphan && git -C "$SEED" push -q "$O" tmp-orphan:refs/heads/assets/legacy
REFS_BEFORE="$(refs)"
refused "to reuse a legacy orphan asset branch" "$W" legacy "$IMG/shot.png"

# 8. GitHub name from every common origin URL form; non GitHub refused
for form in https://github.com/acme/widgets.git https://github.com/acme/widgets git@github.com:acme/widgets.git ssh://git@github.com/acme/widgets.git; do
  git -C "$W" config remote.origin.url "$form"
  git config --global url."$O".insteadOf "$form"
  out="$("$S" --dry-run "$W" s4 "$IMG/shot.png" 2>"$ROOT/err")"
  [ "$out" = "https://github.com/acme/widgets/blob/assets/s4/pr-assets/s4/shot.png?raw=true" ] && ok "GitHub name from $form" || bad "GitHub name from $form: $out $(cat "$ROOT/err")"
  git config --global --unset-all url."$O".insteadOf
done
git -C "$W" config remote.origin.url "$O"
REFS_BEFORE="$(refs)"
refused "a non GitHub origin" "$W" s4 "$IMG/shot.png"
out="$(PR_ASSETS_REPO=acme/other "$S" --dry-run "$W" s4 "$IMG/shot.png" 2>/dev/null)"
[ "$out" = "https://github.com/acme/other/blob/assets/s4/pr-assets/s4/shot.png?raw=true" ] && ok "PR_ASSETS_REPO overrides the name" || bad "PR_ASSETS_REPO: $out"

# 9. the guard lets the helper's own invocation through
G="$HOME/.claude/hooks/pr-assets-guard.py"
if [ -f "$G" ]; then
  printf '%s' '{"tool_name":"Bash","tool_input":{"command":"~/.claude/scripts/pr-assets-push.sh ~/dev/delta-agents demo-1010 /tmp/a.png"}}' | python3 "$G" 2>/dev/null
  [ $? -eq 0 ] && ok "pr-assets-guard allows the helper" || bad "pr-assets-guard blocks the helper"
fi

total=$((pass + fail))
echo "$pass/$total passed"
[ "$fail" -eq 0 ]
