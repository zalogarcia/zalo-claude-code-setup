#!/bin/bash
# pr-assets-push.sh: push PR screenshots to a branch assets/<slug> cut from
# the remote's main, and print one image URL per file for the PR body.
#
#   pr-assets-push.sh [--dry-run] <repo-dir> <slug> <image>...
#
#   pr-assets-push.sh ~/dev/delta-agents outbound-fix-1010 /tmp/shot-1.png /tmp/shot-2.png
#   -> https://github.com/<owner>/<repo>/blob/assets/outbound-fix-1010/pr-assets/outbound-fix-1010/shot-1.png?raw=true
#      (one line per file on stdout; use it as ![shot-1](<url>) in the PR body)
#
# Why: workers made these branches by hand as ORPHANS (only PNGs, no parent).
# Vercel builds every branch push, and on an orphan the project's Root
# Directory (apps/dashboard) does not exist, so the deployment fails at
# build-container-init BEFORE the Ignored Build Step that skips assets/*,
# pr-assets/* and screenshots/* can run, and Zalo got a "preview failed"
# email per push. A branch cut from main reaches the skip rule and is
# CANCELED quietly (proven 2026-10-10). ~/.claude/hooks/pr-assets-guard.py
# blocks the hand-made shapes and points here.
#
# What it does, and what it never does:
#   1. Validates everything first: <repo-dir> is a git repo whose origin is on
#      GitHub; <slug> is [a-z0-9-]+ (no leading dash); every file is an image
#      (png jpg jpeg gif webp svg avif, checked by extension AND by content),
#      at most 5 MB, with a plain file name ([A-Za-z0-9._-]), no two alike.
#   2. Bases the commit on origin's default branch (main), or, when
#      assets/<slug> already exists on origin, on that branch's head (a re-run
#      adds a new commit on the same branch, earlier images stay). An existing
#      assets/<slug> with no history in common with main (a legacy orphan) is
#      refused: pick a new slug.
#   3. Builds the tree with a TEMPORARY index file (GIT_INDEX_FILE): the
#      working tree, the checked out branch, HEAD and the real index are never
#      touched. Only .git objects and the remote-tracking refs origin/main and
#      origin/assets/<slug> change, as with any git fetch.
#   4. Commits with the message "PR assets: <slug> (not for merge) [skip ci]"
#      ([skip ci] keeps GitHub Actions from running on the push) and pushes
#      <commit>:refs/heads/assets/<slug> WITHOUT force, then reads the remote
#      ref back.
#   Re-running with the same files changes nothing and prints the URLs again.
#
# --dry-run prints the plan (base, branch, files, URLs) and writes nothing:
# no fetch, no objects, no push.
#
# Env: PR_ASSETS_REPO=<owner>/<repo> overrides the GitHub name read from the
# origin URL (the test suite uses it with a local bare remote).
# Exit: 0 pushed (or up to date, or dry run), 1 a git step failed, 2 refused.
# Tests: bash ~/.claude/scripts/pr-assets-push.test.sh

MAX_BYTES=$((5 * 1024 * 1024))
REMOTE=origin

usage() {
  sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//' >&2
}
refuse() { echo "pr-assets-push: REFUSED: $*" >&2; exit 2; }
fail() { echo "pr-assets-push: FAILED: $*" >&2; exit 1; }
note() { echo "pr-assets-push: $*" >&2; }

DRY=0
ARGS=()
for a in "$@"; do
  case "$a" in
    --dry-run|-n) DRY=1 ;;
    -h|--help) usage; exit 0 ;;
    *) ARGS+=("$a") ;;
  esac
done
if [ "${#ARGS[@]}" -lt 3 ]; then
  usage
  refuse "need <repo-dir> <slug> and at least one image"
fi

REPO="${ARGS[0]}"
SLUG="${ARGS[1]}"
FILES=("${ARGS[@]:2}")

# 1. validate everything before any write
git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1 || refuse "not a git repo: $REPO"
REPO="$(cd "$REPO" && pwd)"

if ! [[ "$SLUG" =~ ^[a-z0-9][a-z0-9-]*$ ]] || [ "${#SLUG}" -gt 80 ]; then
  refuse "slug '$SLUG' must be lowercase letters, digits and dashes ([a-z0-9-]+, no leading dash, 80 chars at most)"
fi
BRANCH="assets/$SLUG"
DIR="pr-assets/$SLUG"

NAMES=()
ABS=()
for f in "${FILES[@]}"; do
  [ -e "$f" ] || refuse "no such file: $f"
  [ -f "$f" ] || refuse "not a regular file: $f"
  name="$(basename "$f")"
  [[ "$name" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || refuse "file name '$name' has characters a URL would mangle: rename it to [A-Za-z0-9._-]"
  ext="$(printf '%s' "${name##*.}" | tr 'A-Z' 'a-z')"
  case "$ext" in
    png|jpg|jpeg|gif|webp|svg|avif) ;;
    *) refuse "not an image (extension .$ext): $f. Allowed: png jpg jpeg gif webp svg avif" ;;
  esac
  mime="$(file --mime-type -b -- "$f" 2>/dev/null)"
  case "$mime" in
    image/*) ;;
    *) refuse "not an image by content ($mime): $f" ;;
  esac
  bytes="$(wc -c < "$f" | tr -d ' ')"
  [ "$bytes" -gt 0 ] || refuse "empty file: $f"
  [ "$bytes" -le "$MAX_BYTES" ] || refuse "over 5 MB ($bytes bytes): $f. Shrink it (sips -Z 1600 $f) or crop it"
  for prev in "${NAMES[@]}"; do
    [ "$prev" = "$name" ] && refuse "two files are both named $name: rename one"
  done
  NAMES+=("$name")
  ABS+=("$(cd "$(dirname "$f")" && pwd)/$name")
done

if [ -n "$PR_ASSETS_REPO" ]; then
  GH_REPO="$PR_ASSETS_REPO"
else
  # the URL as configured, before any url.<x>.insteadOf rewrite
  url="$(git -C "$REPO" config --get "remote.$REMOTE.url")" || refuse "$REPO has no remote named $REMOTE"
  GH_REPO="$(printf '%s' "$url" | sed -nE 's#^(https://|ssh://git@|git@)github\.com[:/]([^/]+/[^/]+)$#\2#p' | sed 's/\.git$//')"
  [ -n "$GH_REPO" ] || refuse "origin is not a GitHub repo ($url); set PR_ASSETS_REPO=<owner>/<repo> if it is one"
fi
[[ "$GH_REPO" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || refuse "bad GitHub name '$GH_REPO'"

# 2. the base: origin's default branch, or the existing asset branch
BASE="$(git -C "$REPO" ls-remote --symref "$REMOTE" HEAD 2>/dev/null | awk '$1 == "ref:" { sub("refs/heads/", "", $2); print $2; exit }')"
[ -n "$BASE" ] || BASE=main
BASE_SHA="$(git -C "$REPO" ls-remote "$REMOTE" "refs/heads/$BASE" 2>/dev/null | cut -f1)"
[ -n "$BASE_SHA" ] || fail "cannot read refs/heads/$BASE on $REMOTE (network or auth?)"
EXIST_SHA="$(git -C "$REPO" ls-remote "$REMOTE" "refs/heads/$BRANCH" 2>/dev/null | cut -f1)"

url_for() { printf 'https://github.com/%s/blob/%s/%s/%s?raw=true\n' "$GH_REPO" "$BRANCH" "$DIR" "$1"; }

if [ "$DRY" -eq 1 ]; then
  note "DRY RUN, nothing written or pushed"
  note "repo:   $REPO (GitHub $GH_REPO)"
  if [ -n "$EXIST_SHA" ]; then
    note "branch: $BRANCH exists at ${EXIST_SHA:0:12}; a new commit would go on top (its history is checked on the real run)"
  else
    note "branch: $BRANCH is new; its parent would be $BASE at ${BASE_SHA:0:12}"
  fi
  i=0
  for name in "${NAMES[@]}"; do
    note "file:   ${ABS[$i]} -> $DIR/$name ($(wc -c < "${ABS[$i]}" | tr -d ' ') bytes)"
    i=$((i + 1))
  done
  for name in "${NAMES[@]}"; do url_for "$name"; done
  exit 0
fi

git -C "$REPO" fetch --quiet --no-write-fetch-head "$REMOTE" "+refs/heads/$BASE:refs/remotes/$REMOTE/$BASE" \
  || fail "git fetch $REMOTE $BASE"
BASE_SHA="$(git -C "$REPO" rev-parse --verify --quiet "refs/remotes/$REMOTE/$BASE^{commit}")" || fail "no $REMOTE/$BASE after fetch"

if [ -n "$EXIST_SHA" ]; then
  git -C "$REPO" fetch --quiet --no-write-fetch-head "$REMOTE" "+refs/heads/$BRANCH:refs/remotes/$REMOTE/$BRANCH" \
    || fail "git fetch $REMOTE $BRANCH"
  PARENT="$(git -C "$REPO" rev-parse --verify --quiet "refs/remotes/$REMOTE/$BRANCH^{commit}")" || fail "no $REMOTE/$BRANCH after fetch"
  if ! git -C "$REPO" merge-base "$PARENT" "$BASE_SHA" >/dev/null 2>&1; then
    refuse "$BRANCH already exists on $REMOTE with no history in common with $BASE (an orphan branch, likely embedded in an old PR). Leave it alone and pick a new slug"
  fi
else
  PARENT="$BASE_SHA"
fi

# 3. the tree, built in a temporary index
TMPD="$(mktemp -d "${TMPDIR:-/tmp}/pr-assets.XXXXXX")" || fail "mktemp"
trap 'rm -rf "$TMPD"' EXIT
IDX="$TMPD/index"
GIT_INDEX_FILE="$IDX" git -C "$REPO" read-tree "$PARENT" || fail "read-tree $PARENT"
i=0
for name in "${NAMES[@]}"; do
  blob="$(git -C "$REPO" hash-object -w -- "${ABS[$i]}")" || fail "hash-object ${ABS[$i]}"
  GIT_INDEX_FILE="$IDX" git -C "$REPO" update-index --add --cacheinfo "100644,$blob,$DIR/$name" || fail "update-index $DIR/$name"
  i=$((i + 1))
done
TREE="$(GIT_INDEX_FILE="$IDX" git -C "$REPO" write-tree)" || fail "write-tree"

if [ -n "$EXIST_SHA" ] && [ "$TREE" = "$(git -C "$REPO" rev-parse "$PARENT^{tree}")" ]; then
  note "$BRANCH already holds these exact files at ${PARENT:0:12}; nothing to push"
  for name in "${NAMES[@]}"; do url_for "$name"; done
  exit 0
fi

# 4. commit on the parent, push without force, read back
COMMIT="$(git -C "$REPO" commit-tree "$TREE" -p "$PARENT" -m "PR assets: $SLUG (not for merge) [skip ci]")" || fail "commit-tree"
git -C "$REPO" push --quiet "$REMOTE" "${COMMIT}:refs/heads/${BRANCH}" \
  || fail "git push $COMMIT to $BRANCH (if the branch moved meanwhile, re-run)"
REMOTE_SHA="$(git -C "$REPO" ls-remote "$REMOTE" "refs/heads/$BRANCH" | cut -f1)"
[ "$REMOTE_SHA" = "$COMMIT" ] || fail "read back: $REMOTE has $BRANCH at '${REMOTE_SHA:-nothing}', expected $COMMIT"

note "pushed $BRANCH at ${COMMIT:0:12} (parent ${PARENT:0:12}, base $BASE ${BASE_SHA:0:12}); ${#NAMES[@]} file(s) under $DIR/"
for name in "${NAMES[@]}"; do url_for "$name"; done
