#!/usr/bin/env python3
r"""PreToolUse (Bash) guard: PR screenshot branches must be cut from main.

Why this exists
---------------
Workers attach PR screenshots by pushing a branch named assets/<slug> and
linking the images from the PR body. Every one of them so far made it an
ORPHAN branch (no parent, only PNGs). Vercel builds every branch push of
zalogarcia/delta-agents, and on an orphan branch the project's Root
Directory (apps/dashboard) does not exist, so the deployment fails at
build-container-init (NOW_SANDBOX_WORKER_ROOTDIR_NOT_EXIST) BEFORE the
Ignored Build Step that skips assets/*, pr-assets/* and screenshots/* can
run. Each push mailed Zalo a "preview failed" email (3 real asset commits,
all orphans; proven 2026-10-10, report bg73). A branch cut from origin/main
holds the Root Directory, reaches the skip rule and is CANCELED, no email.
No skill or rule told workers how to make the branch, so they improvised.

The fix is the helper ~/.claude/scripts/pr-assets-push.sh: it builds the
commit from origin/main with a temporary index (never touching the working
tree, the checked out branch or the real index), pushes assets/<slug> and
prints the image URLs. This hook makes the helper the only road.

What it BLOCKS (exit 2, message on stderr)
------------------------------------------
1. An orphan shape aimed at an asset branch:
     git checkout --orphan <asset>, git switch --orphan <asset>,
     git symbolic-ref HEAD refs/heads/<asset>, git init -b <asset>
     (also --initial-branch=, -c init.defaultBranch=: a fresh repo's first
     branch is an orphan);
   or an orphan shape of ANY name (checkout/switch/worktree add --orphan,
   git commit-tree with no -p, git init) when the same compound command also names an
   asset branch in a git ref position (branch, update-ref, checkout -b,
   switch -c, push).
2. git push whose destination is an asset branch (assets/*, pr-assets/*,
   screenshots/*, with or without refs/heads/), from any source: the helper
   is the only sanctioned way to update one. Its own git push runs inside
   the script, where no hook sees it, so calling the helper is allowed.
3. gh api writing an asset branch ref: POST git/refs with ref=refs/heads/
   <asset>, or PATCH/POST git/refs/heads/<asset>.

What it ALLOWS
--------------
The helper itself; deleting an asset branch (git push --delete / -d, or a
":dst" refspec; gh api -X DELETE); orphan branches of any other name
(gh-pages and friends are not this guard's business); tags
(refs/tags/pr-assets/...); file paths such as public/assets/x.png or
pr-assets/<slug>/a.png; and text that only MENTIONS these shapes: echo,
grep, a commit message, a heredoc written to a file.

Wrappers it sees through: bash/sh/zsh -c (also -lc, -ec), eval, $(...),
backticks, a heredoc fed to a shell, ( ... ), { ...; }, if/then, env, command,
nohup, time, exec, xargs, git -C/-c globals, /usr/bin/git, variables
assigned in the same command ($B, ${C}), line continuations.

LIMITS, stated plainly
----------------------
  * A push whose destination is not written out (git push origin HEAD while
    on an asset branch, git push with no refspec, a branch name built from
    pieces or read from a file) is not seen.
  * A script file that already exists is opaque (bash push.sh).
  * gh api --input <file> and GraphQL createRef are not read.
It fails OPEN on any parse error or malformed payload.

Exit 0 = allow. Exit 2 = block.
Tests: python3 ~/.claude/hooks/pr-assets-guard.test.py
"""

import json
import os
import re
import sys

HELPER = "~/.claude/scripts/pr-assets-push.sh"

# Cheap prefilter on the raw command: almost every Bash call exits here.
RAW_ASSET_RE = re.compile(r"(?:assets|screenshots)/")
RAW_TOOL_RE = re.compile(r"(?<![\w.-])(?:git|gh)(?![\w-])")

ASSET_BRANCH_RE = re.compile(r"(?:pr-assets|assets|screenshots)/[^\s]")
ASSIGN_RE = re.compile(r"([A-Za-z_]\w*)=(.*)\Z", re.S)
VAR_RE = re.compile(r"\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)")

SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
# Words that may precede the real command word and take no argument.
PREFIX_WORDS = {
    "{", "}", "!", "then", "do", "else", "elif", "if", "while", "until",
    "time", "exec", "command", "builtin", "nohup", "noglob", "sudo",
}
# Wrappers whose leading -flags are skipped before the real command word.
FLAG_WRAPPERS = {"caffeinate", "nice", "env", "xargs", "sudo"}
WRAPPER_ARG_FLAGS = {
    "env": {"-u", "-C", "-S", "-P"},
    "xargs": {"-I", "-n", "-L", "-P", "-s", "-E", "-d", "-a", "-J", "-R"},
    "nice": {"-n"},
    "caffeinate": {"-t", "-w"},
    "sudo": {"-u", "-g"},
}
GIT_GLOBAL_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env"}
PLACEHOLDER = "\x01"  # stands for one command substitution inside a word


# ---------------------------------------------------------------------------
# A small zsh-aware lexer: quotes, escapes, comments, heredocs, $(...),
# backticks, redirects. It returns command segments (lists of words) and the
# bodies that execute somewhere else (a heredoc fed to a shell).
# ---------------------------------------------------------------------------


class Lexer:
    def __init__(self, text):
        self.s = text
        self.n = len(text)
        self.segments = []
        self.seps = []  # the separator that ended each segment
        self.shell_bodies = []

    def lex(self):
        self.run(0, until_paren=False)
        return self.segments, self.shell_bodies

    def _skip_arith(self, i):
        """s[i:] starts with '$(('; return the index after the closing '))'."""
        depth = 0
        j = i + 1
        while j < self.n:
            c = self.s[j]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
        return self.n

    def _skip_brace(self, i):
        """s[i:] starts with '${'; return the index after the matching '}'."""
        depth = 0
        j = i + 1
        while j < self.n:
            c = self.s[j]
            if c == "\\":
                j += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
        return self.n

    def _backtick(self, i):
        """s[i] is '`'; lex its body as commands, return the index after it."""
        j = i + 1
        buf = []
        while j < self.n and self.s[j] != "`":
            if self.s[j] == "\\" and j + 1 < self.n:
                buf.append(self.s[j + 1])
                j += 2
                continue
            buf.append(self.s[j])
            j += 1
        sub = Lexer("".join(buf))
        segs, bodies = sub.lex()
        self.segments.extend(segs)
        self.seps.extend(sub.seps)
        self.shell_bodies.extend(bodies)
        return j + 1

    def _read_heredoc_delim(self, i):
        """s[i:] is just after '<<' (and an optional '-'). Return (delim, i)."""
        while i < self.n and self.s[i] in " \t":
            i += 1
        buf = []
        while i < self.n and self.s[i] not in " \t\n;&|()<>":
            c = self.s[i]
            if c in "'\"":
                j = self.s.find(c, i + 1)
                if j == -1:
                    j = self.n
                buf.append(self.s[i + 1 : j])
                i = j + 1
                continue
            if c == "\\" and i + 1 < self.n:
                buf.append(self.s[i + 1])
                i += 2
                continue
            buf.append(c)
            i += 1
        return "".join(buf), i

    def feeds_shell(self, seg):
        """True when seg's stdin or stdout goes to a shell reading a script:
        `bash <<EOF`, or `cat <<EOF | bash`."""
        if is_bare_shell(command_words(seg)):
            return True
        for k, other in enumerate(self.segments):
            if other is seg:
                return (
                    self.seps[k] == "|"
                    and k + 1 < len(self.segments)
                    and is_bare_shell(command_words(self.segments[k + 1]))
                )
        return False

    def _read_heredoc_bodies(self, i, pending):
        """s[i] is the newline that ends the heredoc's command line."""
        for delim, strip_tabs, seg in pending:
            body = []
            j = i + 1
            while j <= self.n:
                k = self.s.find("\n", j)
                if k == -1:
                    k = self.n
                line = self.s[j:k]
                probe = line.lstrip("\t") if strip_tabs else line
                if probe == delim:
                    j = k
                    break
                body.append(line)
                j = k + 1
            else:
                j = self.n
            if self.feeds_shell(seg):
                self.shell_bodies.append("\n".join(body))
            i = j
        return i

    def run(self, i, until_paren):
        s, n = self.s, self.n
        seg = []
        word = []
        in_word = False
        skip_next = False
        pending = []
        depth = 0

        def end_word():
            nonlocal word, in_word, skip_next
            if in_word:
                if skip_next:
                    skip_next = False
                else:
                    seg.append("".join(word))
            word = []
            in_word = False

        def end_segment(sep=""):
            nonlocal seg
            end_word()
            if seg:
                self.segments.append(seg)
                self.seps.append(sep)
            seg = []

        while i < n:
            c = s[i]
            if c == "\\":
                if i + 1 < n and s[i + 1] == "\n":
                    i += 2  # line continuation
                    continue
                if i + 1 < n:
                    word.append(s[i + 1])
                    in_word = True
                i += 2
                continue
            if c == "'":
                j = s.find("'", i + 1)
                if j == -1:
                    j = n
                word.append(s[i + 1 : j])
                in_word = True
                i = j + 1
                continue
            if c == "$" and i + 1 < n and s[i + 1] == "'":
                j = i + 2
                buf = []
                while j < n and s[j] != "'":
                    if s[j] == "\\" and j + 1 < n:
                        buf.append(s[j + 1])
                        j += 2
                        continue
                    buf.append(s[j])
                    j += 1
                word.append("".join(buf))
                in_word = True
                i = j + 1
                continue
            if c == '"':
                i = self._double(i + 1, word)
                in_word = True
                continue
            if c == "$" and s.startswith("$((", i):
                j = self._skip_arith(i)
                word.append(s[i:j])
                in_word = True
                i = j
                continue
            if c == "$" and i + 1 < n and s[i + 1] == "(":
                i = self.run(i + 2, until_paren=True)
                word.append(PLACEHOLDER)
                in_word = True
                continue
            if c == "$" and i + 1 < n and s[i + 1] == "{":
                j = self._skip_brace(i)
                word.append(s[i:j])
                in_word = True
                i = j
                continue
            if c == "`":
                i = self._backtick(i)
                word.append(PLACEHOLDER)
                in_word = True
                continue
            if c == "#" and not in_word:
                j = s.find("\n", i)
                i = n if j == -1 else j
                continue
            if c in "<>":
                if c == "<" and s.startswith("<<<", i):
                    end_word()
                    i += 3
                    skip_next = True  # a here-string: its word is data
                    continue
                if c == "<" and s.startswith("<<", i):
                    end_word()
                    i += 2
                    strip = False
                    if i < n and s[i] == "-":
                        strip = True
                        i += 1
                    delim, i = self._read_heredoc_delim(i)
                    if delim:
                        pending.append((delim, strip, seg))
                    continue
                if i + 1 < n and s[i + 1] == "(":
                    i = self.run(i + 2, until_paren=True)  # process substitution
                    word.append(PLACEHOLDER)
                    in_word = True
                    continue
                if in_word and "".join(word).isdigit():
                    word = []
                    in_word = False  # an fd number: 2>&1
                end_word()
                while i < n and s[i] in "<>&|":
                    i += 1
                skip_next = True  # the redirect target is not an argument
                continue
            if c == "&" and i + 1 < n and s[i + 1] == ">":
                end_word()
                i += 2
                while i < n and s[i] in ">|":
                    i += 1
                skip_next = True
                continue
            if c == "\n":
                end_segment("\n")
                if pending:
                    i = self._read_heredoc_bodies(i, pending)
                    pending = []
                i += 1
                continue
            if c in ";&|":
                if c == "|":
                    double = s[i + 1 : i + 2] == "|" or s[i - 1 : i] == "|"
                    end_segment("||" if double else "|")
                else:
                    end_segment(c)
                i += 1
                continue
            if c == "(":
                end_segment()
                depth += 1
                i += 1
                continue
            if c == ")":
                end_segment()
                if depth == 0 and until_paren:
                    return i + 1
                depth = max(0, depth - 1)
                i += 1
                continue
            if c in " \t\r":
                end_word()
                i += 1
                continue
            word.append(c)
            in_word = True
            i += 1
        end_segment()
        return n

    def _double(self, i, word):
        """Inside "...": keep the text, run $(...) and backticks as commands."""
        s, n = self.s, self.n
        while i < n and s[i] != '"':
            c = s[i]
            if c == "\\" and i + 1 < n:
                nxt = s[i + 1]
                if nxt in '"\\$`':
                    word.append(nxt)
                elif nxt != "\n":
                    word.append(c + nxt)
                i += 2
                continue
            if c == "$" and s.startswith("$((", i):
                j = self._skip_arith(i)
                word.append(s[i:j])
                i = j
                continue
            if c == "$" and i + 1 < n and s[i + 1] == "(":
                i = self.run(i + 2, until_paren=True)
                word.append(PLACEHOLDER)
                continue
            if c == "$" and i + 1 < n and s[i + 1] == "{":
                j = self._skip_brace(i)
                word.append(s[i:j])
                i = j
                continue
            if c == "`":
                i = self._backtick(i)
                word.append(PLACEHOLDER)
                continue
            word.append(c)
            i += 1
        return i + 1


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


def shell_c_script(words):
    """For `bash -c 'script'` (also -lc, -ec, -x -c, -o opt -c): the script.
    "" when the shell has -c and no script, None when it has no -c."""
    k = 1
    while k < len(words):
        w = words[k]
        if w in ("-o", "+o", "-O", "+O"):
            k += 2
            continue
        if w.startswith("-") and not w.startswith("--"):
            if "c" in w[1:]:
                return words[k + 1] if k + 1 < len(words) else ""
            k += 1
            continue
        if w.startswith("--"):
            k += 1
            continue
        return None
    return None


def is_bare_shell(words):
    """A shell that reads its script from stdin: no -c and no script file."""
    if not words or os.path.basename(words[0]) not in SHELLS:
        return False
    if shell_c_script(words) is not None:
        return False
    rest = [w for w in words[1:] if not w.startswith("-") and not w.startswith("+")]
    return not rest or rest[0] == "-"


def command_words(seg, assigns=None):
    """Strip prefix words, assignments and wrappers; return the real command."""
    w = list(seg)
    i = 0
    while i < len(w):
        t = w[i]
        base = os.path.basename(t)
        if t in PREFIX_WORDS:
            if t == "sudo":
                i += 1
                while i < len(w) and w[i].startswith("-"):
                    i += 2 if w[i] in WRAPPER_ARG_FLAGS["sudo"] else 1
                continue
            i += 1
            continue
        m = ASSIGN_RE.match(t)
        if m:
            if assigns is not None:
                assigns[m.group(1)] = m.group(2)
            i += 1
            continue
        if base in FLAG_WRAPPERS:
            argf = WRAPPER_ARG_FLAGS.get(base, set())
            i += 1
            while i < len(w):
                a = w[i]
                if a.startswith("-") and len(a) > 1:
                    i += 2 if a in argf else 1
                    continue
                if base == "env" and ASSIGN_RE.match(a):
                    m2 = ASSIGN_RE.match(a)
                    if assigns is not None:
                        assigns[m2.group(1)] = m2.group(2)
                    i += 1
                    continue
                break
            continue
        break
    return w[i:]


def resolve(text, assigns):
    """Expand $NAME / ${NAME} from assignments made in the same command."""
    for _ in range(3):
        new = VAR_RE.sub(lambda m: assigns.get(m.group(1) or m.group(2), m.group(0)), text)
        if new == text:
            break
        text = new
    return text


def is_asset_branch(ref, assigns):
    r = resolve(ref, assigns)
    if r.startswith("+"):
        r = r[1:]
    if r.startswith("refs/heads/"):
        r = r[len("refs/heads/") :]
    elif r.startswith("refs/"):
        return False  # a tag or another namespace: Vercel does not build it
    return bool(ASSET_BRANCH_RE.match(r))


def split_refspec(spec):
    """Split src:dst on the colon outside ${...}; None for no colon."""
    depth = 0
    for k, ch in enumerate(spec):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == ":" and depth == 0:
            return spec[:k], spec[k + 1 :]
    return None


def opt_value(args, names):
    """Values of options in names, as --opt=v, --opt v, -ov or -o v."""
    out = []
    j = 0
    while j < len(args):
        a = args[j]
        for nm in names:
            if a == nm and j + 1 < len(args):
                out.append(args[j + 1])
            elif nm.startswith("--") and a.startswith(nm + "="):
                out.append(a[len(nm) + 1 :])
            elif not nm.startswith("--") and a.startswith(nm) and len(a) > len(nm):
                out.append(a[len(nm) :])
        j += 1
    return out


def positionals(args, takes_arg=()):
    out = []
    j = 0
    while j < len(args):
        a = args[j]
        if a == "--":
            out.extend(args[j + 1 :])
            break
        if a.startswith("-") and len(a) > 1:
            j += 2 if a in takes_arg else 1
            continue
        out.append(a)
        j += 1
    return out


class State:
    def __init__(self):
        self.assigns = {}
        self.orphan_ops = []  # descriptions of orphan shapes of any name
        self.asset_refs = []  # asset branches named in a git ref position
        self.blocks = []


def analyze_git(words, st):
    init_branch = None
    j = 1
    while j < len(words):
        a = words[j]
        if a in GIT_GLOBAL_ARG:
            if a == "-c" and j + 1 < len(words) and words[j + 1].lower().startswith("init.defaultbranch="):
                init_branch = words[j + 1].split("=", 1)[1]
            j += 2
            continue
        if a.startswith("-"):
            j += 1
            continue
        break
    if j >= len(words):
        return
    sub = words[j]
    args = words[j + 1 :]
    A = st.assigns

    if sub == "push":
        delete = False
        pos = []
        k = 0
        while k < len(args):
            a = args[k]
            if a == "--":
                pos.extend(args[k + 1 :])
                break
            if a.startswith("--"):
                name = a.split("=", 1)[0]
                if name == "--delete":
                    delete = True
                if "=" not in a and name in ("--repo", "--push-option", "--receive-pack", "--exec"):
                    k += 1
                k += 1
                continue
            if a.startswith("-") and len(a) > 1:
                if a == "-o":
                    k += 2
                    continue
                if "d" in a[1:]:
                    delete = True
                k += 1
                continue
            pos.append(a)
            k += 1
        if delete:
            return
        for spec in pos[1:]:
            parts = split_refspec(spec.lstrip("+"))
            if parts is None:
                dst = spec
            else:
                src, dst = parts
                if src == "":
                    continue  # ":dst" deletes the branch
                if dst == "":
                    dst = src
            if is_asset_branch(dst, A):
                st.blocks.append(f"git push to the asset branch {resolve(dst, A)}")
        return

    if sub in ("checkout", "switch"):
        for name in opt_value(args, ["--orphan"]):
            st.orphan_ops.append(f"git {sub} --orphan {name}")
            if is_asset_branch(name, A):
                st.blocks.append(f"git {sub} --orphan {resolve(name, A)} makes an ORPHAN asset branch")
        flags = ["-b", "-B"] if sub == "checkout" else ["-c", "-C", "--create", "--force-create"]
        for name in opt_value(args, flags):
            if is_asset_branch(name, A):
                st.asset_refs.append(name)
        return

    if sub == "worktree":
        if args[:1] == ["add"] and "--orphan" in args:
            st.orphan_ops.append("git worktree add --orphan")
        for name in opt_value(args, ["-b", "-B"]):
            if is_asset_branch(name, A):
                st.asset_refs.append(name)
                if "--orphan" in args:
                    st.blocks.append(f"git worktree add --orphan -b {resolve(name, A)} makes an ORPHAN asset branch")
        return

    if sub == "init":
        names = opt_value(args, ["-b", "--initial-branch"]) or ([init_branch] if init_branch else [])
        st.orphan_ops.append("git init (a fresh repo's first commit has no parent)")
        for name in names:
            if is_asset_branch(name, A):
                st.blocks.append(f"git init -b {resolve(name, A)} starts an unborn (ORPHAN) asset branch")
        return

    if sub == "commit-tree":
        if not any(a == "-p" or (a.startswith("-p") and len(a) > 2) for a in args):
            st.orphan_ops.append("git commit-tree with no -p (a parentless commit)")
        return

    if sub == "symbolic-ref":
        pos = positionals(args, ("-m",))
        if len(pos) >= 2 and pos[0] == "HEAD" and is_asset_branch(pos[1], A):
            st.blocks.append(f"git symbolic-ref HEAD {resolve(pos[1], A)} starts an unborn (ORPHAN) asset branch")
        return

    if sub == "update-ref":
        if "-d" in args:
            return
        pos = positionals(args, ("-m",))
        if pos and is_asset_branch(pos[0], A):
            st.asset_refs.append(pos[0])
        return

    if sub == "branch":
        if any(a in ("-d", "-D", "--delete", "-l", "--list", "-a", "-r", "--contains", "--merged") for a in args):
            return
        for name in positionals(args, ("-u", "--set-upstream-to", "-t", "--track")):
            if is_asset_branch(name, A):
                st.asset_refs.append(name)
        return


def analyze_gh(words, st):
    if len(words) < 2 or words[1] != "api":
        return
    args = words[2:]
    method = (opt_value(args, ["-X", "--method"]) or [""])[-1].upper()
    takes = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "-H", "--header", "--input", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview")
    pos = positionals(args, takes)
    endpoint = pos[0] if pos else ""
    fields = opt_value(args, ["-f", "-F", "--field", "--raw-field"])
    effective = method or ("POST" if fields or any(a.startswith("--input") for a in args) else "GET")
    if "git/refs" not in endpoint or effective in ("GET", "HEAD", "DELETE"):
        return
    for f in fields:
        if f.startswith("ref=") and is_asset_branch(f[4:], st.assigns):
            st.blocks.append(f"gh api creates the asset branch {resolve(f[4:], st.assigns)}")
    m = re.search(r"git/refs/(heads/\S+)", endpoint)
    if m and is_asset_branch("refs/" + m.group(1), st.assigns):
        st.blocks.append(f"gh api moves the asset branch refs/{m.group(1)}")


def analyze(script, st, depth=0):
    if depth > 6:
        return
    lx = Lexer(script)
    segments, bodies = lx.lex()
    nested = list(bodies)
    for idx, seg in enumerate(segments):
        words = command_words(seg, st.assigns)
        if not words:
            continue
        base = os.path.basename(words[0])
        if base == "export":
            for a in words[1:]:
                m = ASSIGN_RE.match(a)
                if m:
                    st.assigns[m.group(1)] = m.group(2)
            continue
        if base in SHELLS:
            script = shell_c_script(words)
            if script:
                nested.append(script)
            continue
        if base in ("echo", "printf") and idx < len(lx.seps) and lx.seps[idx] == "|":
            nxt = command_words(lx.segments[idx + 1]) if idx + 1 < len(lx.segments) else []
            if is_bare_shell(nxt):
                nested.append(" ".join(words[1:]))  # text piped into a shell runs
            continue
        if base == "eval":
            nested.append(" ".join(words[1:]))
            continue
        if base == "git":
            analyze_git(words, st)
        elif base == "gh":
            analyze_gh(words, st)
    for body in nested:
        analyze(body, st, depth + 1)


def find_blocks(command):
    """Reasons to block this command ([] = allow). Never raises."""
    try:
        if not isinstance(command, str) or not RAW_ASSET_RE.search(command):
            return []
        if not RAW_TOOL_RE.search(command):
            return []
        st = State()
        analyze(command, st)
        if st.orphan_ops and st.asset_refs:
            st.blocks.append(
                f"{st.orphan_ops[0]} in the same command as the asset branch "
                f"{resolve(st.asset_refs[0], st.assigns)}"
            )
        return list(dict.fromkeys(st.blocks))
    except Exception:
        return []


def message(reasons):
    lines = "\n".join(f"  - {r}" for r in reasons[:5])
    if len(reasons) > 5:
        lines += f"\n  - and {len(reasons) - 5} more"
    return (
        "BLOCKED (pr-assets-guard): PR screenshot branches go through the helper.\n\n"
        f"{lines}\n\n"
        "Why: an ORPHAN asset branch (only images, no parent) makes Vercel fail at "
        "build-container-init (Root Directory apps/dashboard does not exist) "
        "BEFORE the Ignored Build Step that skips assets/*, pr-assets/* and "
        "screenshots/* can run, and every such push mails Zalo a \"preview "
        "failed\" email. A branch cut from origin/main is CANCELED quietly.\n\n"
        "Use the helper. It builds the commit from origin/main with a temporary "
        "index (your working tree, branch and index stay untouched), pushes "
        "assets/<slug>, and prints one image URL per file for the PR body:\n\n"
        f"  {HELPER} [--dry-run] <repo-dir> <slug> <image>...\n"
        f"  {HELPER} ~/dev/delta-agents outbound-fix-1010 /tmp/shot-1.png /tmp/shot-2.png\n\n"
        "Slug: lowercase letters, digits and dashes. Images only, 5 MB each at most. "
        "Re-running with the same slug adds a new commit on the same branch.\n"
        "Deleting an asset branch (git push origin --delete assets/<slug>) is allowed. "
        "There is no in-band override."
    )


def main():
    try:
        payload = json.load(sys.stdin)
        if payload.get("tool_name") != "Bash":
            return 0
        command = payload.get("tool_input", {}).get("command", "")
    except Exception:
        return 0
    reasons = find_blocks(command)
    if not reasons:
        return 0
    print(message(reasons), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
