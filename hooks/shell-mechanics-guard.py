#!/usr/bin/env python3
r"""
PreToolUse (Bash): shell mechanics that fail or destroy evidence in zsh on macOS.
Two tiers: a WARN class (once per class per session) and a BLOCK class (exit 2).

When it runs
------------
Claude Code's Bash tool runs commands in your own shell. This guard describes zsh
on a BSD (macOS) userland, so it does nothing unless the platform is macOS and
$SHELL is zsh. Set SHELL_MECHANICS_GUARD=on to force it, =off to switch it off.

WARN class: the hook adds a note with the right form and lets the command run
  exit:         `$?` read after piping into a filter (`| tail`, `| head`, `| grep`).
                `$?` is then the FILTER's status, so a failed build reads as 0.
  cd:           a command that starts with a RELATIVE `cd`. The Bash tool can reset
                the working directory between calls.
  pgrep:        a flag after the first pattern (see 6 below).
  head_zero:    `head -n` with a computed count: BSD head exits 1 when it is 0.
  unquoted_var: `cmd $VAR` where this command set VAR to a literal with a space:
                zsh passes it as ONE argument (SH_WORD_SPLIT is off).
  sed_angle:    `\<` or `\>` in a sed pattern: GNU word edges, but literal angle
                brackets in BSD sed.

BLOCK class: bash or GNU habits that fail EVERY time in that shell
  1. equals:     an unquoted word starting with `==` (or `=~`, `=-`...): zsh
                 `=cmd` expansion fails with `(eval):1: == not found`.
                 `echo ===`, `[ "$a" == "$b" ]`.
  2. timeout:    `timeout` / `gtimeout` when neither is installed.
  3. glob_opt:   an unquoted `*` / `?` inside `--option=value`: zsh globs the
                 whole word and aborts with `no matches found`.
  4. pipestatus: `$PIPESTATUS` in text zsh expands: it is bash only, so it is
                 ALWAYS empty (zsh has `$pipestatus`).
  5. for_scalar: `for x in $VAR` where this command assigned VAR a multi-word
                 scalar: zsh does not word-split, the loop runs once.
  6. kill_flag_after_pattern: pkill with a word starting with `-` after its first
                 pattern. BSD pkill stops reading flags at the first pattern, so
                 `pkill -f "server.py" -U $(id -u)` also signals every process whose
                 command line holds `-U` or your user id.
  7. kill_pattern_matches_self: a pkill pattern that matches this session's own
                 `claude` command line. Every other Claude session shares it.
  8. kill_matches_everything: pkill with only a user, group or tty filter, or -v.
  9. sed_gnu_word: BSD sed with `\b` in a pattern. BSD regex reads it as a plain
                 `b`, so the match silently fails. Use `[[:<:]]` / `[[:>:]]` or perl.

Shapes 1 (three or more `=`), 2 (a plain duration) and 3 have a mechanical fix, so in
a session that already skips permission prompts (bypassPermissions) the hook returns
the fixed command instead of a block. In every other mode it blocks and shows the
rewrite. It never answers a permission prompt for you.

`bash -c '..'`, `sh -c` and `zsh -c` scripts are read for the kill shapes too. The
kill check has a 1.5 s budget, so a runaway pattern fails open.

The detector is a small zsh-aware lexer: quotes, escapes, heredoc bodies, comments,
`$(..)`, backticks, arithmetic, `[[ .. ]]` and case patterns. It never blocks on
anything it cannot parse (fail open) and starts no subprocess for almost every command.

Tests: python3 ~/.claude/hooks/shell-mechanics-guard.test.py
"""

import json
import os
import re
import sys
import tempfile

STATE_DIR = os.environ.get("SHELL_MECH_STATE_DIR") or os.path.join(
    tempfile.gettempdir(), "claude-shell-mech-%d" % os.getuid()
)
# One line per internal error in the pkill code (it fails open, so the log is
# the only trace). The test suite points this at a scratch file.
LOG_PATH = os.environ.get("SHELL_MECH_LOG") or os.path.join(
    os.path.expanduser("~"), ".claude", "logs", "shell-mechanics-guard.log"
)

# Filters that swallow the status of what feeds them.
FILTERS = (
    "tail", "head", "grep", "egrep", "rg", "sed", "awk", "less", "more",
    "jq", "tee", "wc", "sort", "uniq", "cut", "column", "tr", "cat",
)
_FILTER_RE = re.compile(r"\|\s*(?:[\w./-]*/)?(%s)\b" % "|".join(FILTERS))
_DOLLAR_Q_RE = re.compile(r"\$\?")
_LEADING_CD_RE = re.compile(r"^\s*cd\s+(?!-\s*$)([^\s;&|]+)")

EXIT_MSG = (
    "⚠ shell-mechanics-guard (warn only, once per session): this command reads "
    "an exit status that will not be the one you want.\n"
    "  • `$?` after `| tail` / `| head` / `| grep` is the FILTER's status: "
    "`tail` exits 0 for a build that failed.\n"
    "  • `${PIPESTATUS[...]}` is bash only and always empty under zsh (this "
    "hook blocks it); zsh's form is `${pipestatus[1]}`.\n"
    "Canonical shape that survives both (QUIRKS.md line 1):\n"
    "    <cmd> > /tmp/out.log 2>&1; echo EXIT=$?; tail -40 /tmp/out.log\n"
    "Run the command, capture EXIT immediately, THEN look at the log. "
)

CD_MSG = (
    "⚠ shell-mechanics-guard (warn only, once per session): this command starts "
    "with a RELATIVE `cd`. The Bash tool resets the working directory between "
    "calls, so it may not start where your previous call ended, and the same "
    "relative path can resolve to a different repo.\n"
    "Use an absolute path: `cd /abs/path/to/<repo> && ...`, or pass the "
    "path to the tool directly (`git -C /abs/path status`, `npm --prefix "
    "/abs/path test`)."
)

PGREP_MSG = (
    "⚠ shell-mechanics-guard (warn only, once per session): this pgrep has a "
    "flag AFTER its first pattern. macOS pgrep stops reading flags at the first "
    "pattern, so that flag and every word after it are MORE PATTERNS, and the "
    "list holds every process whose command line contains them (`-U` is in "
    "the command line of many processes).\n"
    "Put the flags first: `pgrep -lf -U \"$(id -u)\" 'pattern'`. Never feed this "
    "list to kill: the same shape in pkill signals far more "
    "than you meant, and this hook blocks it."
)

HEAD_ZERO_MSG = (
    "⚠ shell-mechanics-guard (warn only, once per session): `head -n` takes a "
    "COMPUTED count here. BSD head (macOS) exits 1 with `head: illegal line count "
    "-- 0` when that count comes out 0.\n"
    "  Guard it: `[ \"$N\" -gt 0 ] && head -n \"$N\" FILE`, or use awk, which "
    "takes 0: `awk -v n=\"$N\" 'NR<=n' FILE`."
)
UNQUOTED_VAR_MSG = (
    "⚠ shell-mechanics-guard (warn only, once per session): `%s` passes `$%s` "
    "unquoted, and this command set %s to a value with a space. zsh does not "
    "word-split it (SH_WORD_SPLIT is off), so %s gets it as ONE argument, not "
    "several.\n"
    "  If you meant several arguments: `${=%s}` splits on whitespace, or make it "
    "an array: `%s=(a b c)` then `\"${%s[@]}\"`. If one argument is right, quote "
    "it (`\"$%s\"`) so the intent is plain."
)

SED_ANGLE_MSG = (
    "⚠ shell-mechanics-guard (warn only, once per session): a sed pattern here "
    "holds `\\<` or `\\>`. In GNU sed those are word edges; in BSD sed (this "
    "Mac) they are literal `<` and `>`. If you meant a word edge, use "
    "`[[:<:]]word[[:>:]]` or `perl -pe 's/\\bword\\b/x/'`; if you meant angle "
    "brackets, write `<` and `>` plainly so the intent reads one way."
)

_WARN_MSGS = {"exit": EXIT_MSG, "cd": CD_MSG, "pgrep": PGREP_MSG, "head_zero": HEAD_ZERO_MSG,
              "unquoted_var": UNQUOTED_VAR_MSG, "sed_angle": SED_ANGLE_MSG}


def find_unquoted_var(command):
    """PURE. (command word, NAME) for the first `cmd ... $NAME` (unquoted, its own
    word) where this command assigned NAME a literal value with a space, else None.
    Never raises."""
    try:
        if not isinstance(command, str) or not _ARG_PREFILTER.search(command) or "$" not in command:
            return None
        if _WORDSPLIT_ON_RE.search(command):
            return None
        lx = _Lexer(command).run()
        spaced = set()
        for toks in lx.lists:
            for words, pattern in _segments(toks):
                if pattern:
                    continue
                assigns, cmds, _, first = _head(words)
                cmd = cmds[-1].plain if cmds else ""
                if cmd == "" and first == len(words):
                    for w in assigns:
                        name = _ASSIGN_RE.match(w.plain).group(1)
                        literal = not w.subst and not w.array and _X not in w.val
                        if literal and any(ch in w.val[_ASSIGN_RE.match(w.plain).end():] for ch in " \t"):
                            spaced.add(name)
                        else:
                            spaced.discard(name)
                    continue
                if not cmd or cmd in _SPLIT_SAFE or cmd in _DECLARERS:
                    continue
                for w in words[words.index(cmds[-1]) + 1:]:
                    m = _PARAM_WORD_RE.match(w.raw)
                    if m and not w.in_dbr and (m.group(1) or m.group(2)) in spaced:
                        return cmd, m.group(1) or m.group(2)
        return None
    except Exception:
        return None


def _strip_quoted(command):
    """Neutralise string literals so a `|` or `$?` inside one is not read as
    shell mechanics, while preserving what the shell would really expand.

    Single quotes suppress expansion entirely, so they are blanked whole.
    Double quotes DO expand `$?`, so only the structural characters inside
    them are blanked.
    """

    def _sub(m):
        span = m.group(0)
        if span.startswith("'"):
            return " " * len(span)
        return re.sub(r"[|;&\n]", " ", span)

    return re.sub(r"'[^']*'|\"[^\"]*\"", _sub, command)


def classify(command):
    """Set of WARN classes this command earns. Conservative by design:
    anything ambiguous returns nothing. (PIPESTATUS is a BLOCK now, see
    find_blocks, so it is deliberately not a warn trigger any more.)"""
    hits = set()
    if not command or not command.strip():
        return hits
    bare = _strip_quoted(command)
    low = bare.lower()

    # `set -o pipefail` / `set -eo pipefail` makes $?-after-pipe meaningful.
    pipefail = "pipefail" in low

    if not pipefail:
        for q in _DOLLAR_Q_RE.finditer(bare):
            before = bare[: q.start()]
            # $? must belong to a LATER statement than the pipeline, otherwise
            # it is just the (correct) status of a non-piped command.
            sep = max(before.rfind(";"), before.rfind("&&"), before.rfind("\n"))
            if sep == -1:
                continue
            if _FILTER_RE.search(before[:sep]):
                hits.add("exit")
                break

    cd = _LEADING_CD_RE.match(command)
    if cd:
        target = cd.group(1).strip("'\"")
        if target and target[0] not in "/~$" and not target.startswith("%("):
            hits.add("cd")

    if "pgrep_flag_after_pattern" in find_warns(command):
        hits.add("pgrep")

    if "head" in bare and _HEAD_COMPUTED_RE.search(bare):
        hits.add("head_zero")

    if find_unquoted_var(command):
        hits.add("unquoted_var")

    if find_sed_angle(command):
        hits.add("sed_angle")

    return hits


# ---------------------------------------------------------------------------
# BLOCK class: a zsh-aware lexer and five shape checks.
# ---------------------------------------------------------------------------

_Q = "\x00"  # a quoted or escaped literal character in Word.plain
_X = "\x01"  # one expansion ($v, ${..}, $(..), `..`, $((..))) in plain/val

# Cheap gate: the lexer only runs when one of these substrings is present.
# The glob-option branch is anchored to a word start and its run is atomic (a
# lookahead captured and consumed whole): unanchored, `--x=` repeated 25,000
# times without a space took 12 s, past the hook timeout.
_PREFILTER = re.compile(
    r"==|(?:^|[\s;&|(`{])=[^\s(]|timeout|(?:^|[\s;&|(`{])--[\w.-]+=(?=([^\s*?]*))\1[*?]|PIPESTATUS"
    r"|\bfor\s+[A-Za-z_]\w*\s+in\b[^;\n]{0,2000}?\$|\bp(?:kill|grep)\b|\\b"
)
# a GNU word boundary escape BSD regex lacks; not after an escaped backslash. \b is
# silently a plain b in BSD sed; \< and \> are literal angle brackets there (a WARN:
# both readings exist).
_GNU_WORD_RE = re.compile(r"(?<!\\)(?:\\\\)*\\b")
_GNU_ANGLE_RE = re.compile(r"(?<!\\)(?:\\\\)*\\[<>]")
# the regex parts of a sed script: s/<pattern>/ with any delimiter, and /<address>/
def _sed_scripts(args):
    """The script words of a sed call (-e values, or the first operand), not files or -i suffixes."""
    scripts, files_only, i = [], False, 0
    while i < len(args):
        a = args[i]
        if a in ("-e", "--expression") and i + 1 < len(args):
            scripts.append(args[i + 1]); files_only = True; i += 2; continue
        if a.startswith("--expression="):
            scripts.append(a.split("=", 1)[1]); files_only = True; i += 1; continue
        if a.startswith("-e") and len(a) > 2:
            scripts.append(a[2:]); files_only = True; i += 1; continue
        if a in ("-f", "--file", "-i", "-I") and i + 1 < len(args):  # BSD -l takes no value
            if a == "-f" or a == "--file":
                files_only = True
            i += 2; continue
        if a.startswith("-") and a != "-":
            i += 1; continue
        if not files_only:
            scripts.append(a)
        break
    return scripts


def sed_regex_parts(script):
    """The patterns of the s commands and the /re/ (or \\cREc) addresses of one sed script, read
    IN ORDER: address, command, then that command's own fields, so an s command's replacement is
    skipped, never read as another command (`s/foo/\\/s|\\b|/` holds no pattern
    with \\b). Never raises; text it cannot read ends the walk."""
    parts, i, n = [], 0, len(script)
    lines = {}  # line end -> the last ] on that line (or -1): each line is scanned once
    cur = [-1, -1]  # the [start, end) of the line looked up last: no search while the parse stays on it

    def line_of(j):
        if cur[0] <= j < cur[1]:
            return cur[1]
        end = script.find("\n", j)
        end = n if end == -1 else end
        start = script.rfind("\n", 0, j) + 1
        if end not in lines:
            lines[end] = script.rfind("]", start, end)
        cur[0], cur[1] = start, end
        return end

    def field(j, d, regex=False):
        """(text up to the unescaped delimiter d, the index after it); stops at a newline. In a
        regex field a bracket expression is read whole (BSD sed keeps a delimiter inside `[/]`,
        see above) and comes back as `[]`: what it lists is literal characters, never an
        escape like \\b. The closing `]` of the line is found once, so the read
        stays linear however many `[` it holds."""
        out = []
        line_end = None  # found only when a [ needs it, so plain fields cost nothing extra
        while j < n and script[j] != d and script[j] != "\n":
            if regex and script[j] == "[" and line_end is None:
                line_end = line_of(j)
            if regex and script[j] == "[" and j < lines[line_end]:
                k = j + 1
                if k < n and script[k] == "^":
                    k += 1
                if k < n and script[k] == "]":
                    k += 1  # a ] first in the list is literal
                while k < line_end and script[k] != "]":
                    if script[k] == "[" and k + 1 < n and script[k + 1] in ":.=":
                        close = script.find(script[k + 1] + "]", k + 2, line_end)
                        k = close + 2 if close != -1 else line_end
                    else:
                        k += 1
                if k < line_end and script[k] == "]":
                    out.append("[]")
                    j = k + 1
                    continue
                lines[line_end] = -1  # no bracket closes on this line: the rest of its [ are plain
            step = 2 if script[j] == "\\" else 1
            out.append(script[j:j + step])
            j += step
        return "".join(out), min(j + 1, n)

    def address(j):
        if j < n and script[j] == "/":
            text, j = field(j + 1, "/", True)
            parts.append(text)
        elif j + 1 < n and script[j] == "\\" and script[j + 1] not in "\n\\":
            text, j = field(j + 2, script[j + 1], True)
            parts.append(text)
        else:
            while j < n and (script[j].isdigit() or script[j] in "$~+"):
                j += 1
        return j

    def skip_blank(j):
        while j < n and script[j] in " \t":
            j += 1
        return j

    def to_end(j, stops=";\n}"):
        while j < n and script[j] not in stops:
            j += 1
        return j

    guard = 0
    while i < n and guard <= n:  # every pass moves i forward, so n passes is the true bound
        guard += 1
        if script[i] in " \t\n;{}!":
            i += 1
            continue
        i = skip_blank(address(i))
        if i < n and script[i] == ",":
            i = skip_blank(address(skip_blank(i + 1)))
        while i < n and script[i] in " \t!":
            i += 1
        if i >= n:
            break
        c = script[i]
        i += 1
        if c in "{}":
            continue
        if c == "s" and i < n and script[i] not in "\\\n":
            d = script[i]
            pattern, i = field(i + 1, d, True)
            parts.append(pattern)
            _, i = field(i, d)  # the replacement: skipped
            i = to_end(i)  # the flags (a `w file` name would run to the end of the line; a `;` in it is rare)
        elif c == "y" and i < n and script[i] not in "\\\n":
            d = script[i]
            _, i = field(i + 1, d)
            _, i = field(i, d)
        elif c in "aicrw":
            i = to_end(i, "\n")
        else:
            i = to_end(i)
    return parts


def find_sed_angle(command):
    """PURE. The script word of a sed call whose regex holds \\< or \\> (a WARN), else None."""
    try:
        if not isinstance(command, str) or "sed" not in command or "\\" not in command:
            return None
        for toks in _Lexer(command).run().lists:
            for words, pattern in _segments(toks):
                cmds = _head(words)[1]
                if pattern or not cmds or os.path.basename(cmds[-1].plain) != "sed":
                    continue
                args = [w.val or "" for w in words[words.index(cmds[-1]) + 1:]]
                for sc in _sed_scripts(args):
                    if any(_GNU_ANGLE_RE.search(part) for part in sed_regex_parts(sc)):
                        return sc
        return None
    except Exception:
        return None
_HEAD_COMPUTED_RE = re.compile(
    r"(?:^|[\s;&|(`{])head\s+(?:-[^n\s]\S*\s+)*-(?:n\s*)?[\"']?\$"
)
_ARG_PREFILTER = re.compile(r"[A-Za-z_]\w*=(?:\"[^\"]*\s|'[^']*\s)")
_SPLIT_SAFE = frozenset(["echo", "print", "printf", "for", "[[", "[", "test", "export", "local", "typeset",
                         "declare", "readonly", "integer", "float", "read", "eval", "case", "return", "exit"])
_PK_PREFILTER = re.compile(r"\bp(?:kill|grep)\b")
_NAME_RE = re.compile(r"[A-Za-z_]\w*")
_BRACE_NAME_RE = re.compile(r"(?:\([^)]*\))?[#!^=~+]*([A-Za-z_]\w*)")
_ASSIGN_RE = re.compile(r"([A-Za-z_]\w*)(?:\[[^\]]*\])?(\+?)=")
_ARRAY_HEAD_RE = re.compile(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=\Z")
_GLOB_OPT_RE = re.compile(r"(--[A-Za-z0-9][\w.-]*)=(.*)\Z", re.S)
_PARAM_WORD_RE = re.compile(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})\Z")
_TIMEOUT_DEF_RE = re.compile(
    r"(?:^|[\s;&|({])(?:function\s+g?timeout\b|g?timeout\s*\(\s*\))|\balias\s+g?timeout="
)
# the command checks for timeout itself, or already carries the perl fallback
_TIMEOUT_GUARDED_RE = re.compile(
    r"\b(?:command\s+-[vV]|which|type|hash|whence)\s+(?:-\w+\s+)*g?timeout\b"
    r"|\bperl\s+(?:-\w+\s+)*-e\s*['\"][^'\"]*\balarm\b"
)
# a command substitution that yields one line, so `for x in $VAR` loops once
# over the right thing: `$(... | head -1)`, `$(... | wc -l)`
_ONE_LINE_SUBST_RE = re.compile(
    r"\|\s*(?:(?:head|tail)\s+-(?:n\s*)?1|wc\s+-[lcwm])\s*\)\s*\"?\Z"
)
# a command substitution whose whole output is one word by construction
# (for example `START=$(date +%s)`, `SHA=$(git rev-parse HEAD)`,
# `IPH=$(cat /tmp/verify-sim-iphone.id)` were blocked and would have worked)
_ONE_WORD_SUBST_RE = re.compile(
    r"\$\(\s*(?:date|pwd|basename|dirname|mktemp|uuidgen|whoami|hostname|uname"
    r"|id\s+-[ug]|git\s+rev-parse|git\s+branch\s+--show-current|git\s+rev-list\s+--count"
    r"|cat\s+[^\s|;&()`]+\.(?:id|pid|sha))(?![\w.-])[^|;&()`]*\)\s*\"?\Z"
)
# The option lists are bounded ({0,300}): an unbounded lazy span re-scanned the
# rest of the line from every `setopt`, and 20,000 of them took 63 s. No real setopt line is longer.
_NOMATCH_OFF_RE = re.compile(
    r"\b(?:setopt\s+[^;\n&|]{0,300}?\b(?:no_?nomatch|null_?glob|csh_?null_?glob)\b"
    r"|unsetopt\s+[^;\n&|]{0,300}?\bno_?match\b"
    r"|set\s+\+o\s+no_?match\b"
    r"|emulate\s+(?:-\w+\s+)*(?:sh|ksh|bash)\b)",
    re.I,
)
_WORDSPLIT_ON_RE = re.compile(
    r"\b(?:setopt\s+[^;\n&|]{0,300}?\bsh_?word_?split\b|set\s+-o\s+sh_?word_?split\b"
    r"|emulate\s+(?:-\w+\s+)*(?:sh|ksh|bash)\b)",
    re.I,
)

_SEPARATORS = frozenset(
    ["\n", ";", "&&", "||", "|", "|&", "&", "&!", "&|", ";;", ";&", ";|", "(", ")", "(("]
)
_REDIRECTS = frozenset(
    ["<", ">", ">>", ">|", ">!", ">&", "<&", "<>", "&>", "&>>", "<<<", ">>|", "&>|"]
)
_OPS3 = ("&>>", "<<<", "<<-", ">>|", "&>|")
_OPS2 = ("&&", "||", "|&", ";;", ";&", ";|", "&!", "&|", "&>", ">>", ">|", ">!",
         ">&", "<&", "<>", "<<")
_PREFIX_KEYWORDS = frozenset(
    ["!", "{", "}", "if", "then", "else", "elif", "do", "done", "fi", "while",
     "until", "time", "noglob", "nocorrect", "coproc", "esac"]
)
_WRAPPERS = frozenset(
    ["exec", "command", "builtin", "nohup", "sudo", "env", "xargs", "nice", "caffeinate"]
)
_DECLARERS = frozenset(["export", "local", "typeset", "declare", "readonly", "integer", "float"])
_WORD_END = frozenset(" \t\r\n;&|)")
_BLANKS_RE = re.compile(r"[ \t\r]+")
_WORD_RUN_RE = re.compile(r"[^\s;&|()<>\\'\"$`]+")
_DQ_RUN_RE = re.compile(r'[^"\\$`]+')
_FUNC_HDR_RE = re.compile(r"[\w.:+@-]+\(\)\Z")


def _keeps_cmd_pos(p):
    """A word after which the next word is still at command position:
    `if`, `then`, `{`, `!`, ..., or a function header `name()`."""
    return p in _PREFIX_KEYWORDS or _FUNC_HDR_RE.match(p) is not None


class _Unterminated(Exception):
    """Unbalanced quote/substitution: the shell would not run it as written."""


class _Word(object):
    __slots__ = ("raw", "plain", "val", "subst", "array", "in_dbr", "start", "end")

    def __init__(self):
        self.raw = self.plain = self.val = ""
        self.subst = self.array = self.in_dbr = False
        self.start = self.end = None  # span of raw in the lexed string


class _Lexer(object):
    """Linear zsh-ish lexer. Produces one token list per command context (the
    top level, each $(..), `..`, <(..), =(..)); tokens are _Word objects or
    operator strings. Heredoc bodies and comments produce nothing."""

    def __init__(self, s):
        self.s = s
        self.n = len(s)
        self.i = 0
        self.lists = []
        self.pipestatus = None
        self.heredocs = []
        self.ctx = []  # closers of the open command contexts: ")" or "`"
        self.parents = {}  # index in lists of a $(..) / `..` / <(..) -> the word holding it

    def run(self):
        self.lex_list(None)
        return self

    # -- command lists ------------------------------------------------------
    def lex_list(self, end):
        s, n = self.s, self.n
        toks = []
        self.lists.append(toks)
        self.ctx.append(end)
        depth = 0
        argpos = False  # a plain argument word was seen since the last separator
        redir = False  # the previous token was a redirection operator
        while True:
            i = self.i
            if i >= n:
                if end is not None:
                    raise _Unterminated()
                self.ctx.pop()
                return toks
            c = s[i]
            if c in " \t\r":
                self.i = _BLANKS_RE.match(s, i).end()
                continue
            if c == "\\" and i + 1 < n and s[i + 1] == "\n":
                self.i = i + 2
                continue
            if c == "\n":
                self.i = i + 1
                toks.append("\n")
                argpos = redir = False
                if self.heredocs:
                    self._read_heredocs()
                continue
            if c == "`" and end == "`":
                self.i = i + 1
                self.ctx.pop()
                return toks
            if c == "#":
                j = s.find("\n", i)
                self.i = n if j < 0 else j
                continue
            if c == ")":
                self.i = i + 1
                argpos = redir = False
                if depth > 0:
                    depth -= 1
                    toks.append(")")
                    continue
                if end == ")":
                    self.ctx.pop()
                    return toks
                toks.append(")")  # unmatched: the end of a case pattern
                continue
            if c == "(":
                if argpos:
                    # after an argument zsh reads `( .. )` as ONE pattern word,
                    # spaces included: `grep -n x (a === b)` globs it
                    j = self._skip_parens(i + 1, 1)
                    w = _Word()
                    w.raw = w.plain = w.val = s[i:j]
                    w.start, w.end = i, j
                    self.i = j
                    toks.append(w)
                    continue
                if s.startswith("((", i):
                    self.i = self._skip_parens(i + 2, 2)
                    toks.append("((")
                    continue
                self.i = i + 1
                depth += 1
                toks.append("(")
                continue
            if c in ";&|<>":
                if c in "<>" and i + 1 < n and s[i + 1] == "(":
                    toks.append(self._word())
                    continue
                op = self._op(i)
                self.i = i + len(op)
                if op == "<<" or op == "<<-":
                    self._heredoc_start(op == "<<-")
                    continue
                toks.append(op)
                if op in _REDIRECTS:
                    redir = True
                else:
                    argpos = redir = False
                continue
            w = self._word()
            if w is None:
                continue
            # an fd number glued to a redirection (`2>&1`) is not an argument
            if self.i < n and s[self.i] in "<>" and w.raw.isdigit():
                continue
            toks.append(w)
            if redir:
                redir = False
            elif not argpos and not _keeps_cmd_pos(w.plain):
                argpos = True

    def _op(self, i):
        s = self.s
        for op in _OPS3:
            if s.startswith(op, i):
                return op
        for op in _OPS2:
            if s.startswith(op, i):
                return op
        return s[i]

    # -- heredocs -----------------------------------------------------------
    def _heredoc_start(self, strip_tabs):
        s, n = self.s, self.n
        while self.i < n and s[self.i] in " \t":
            self.i += 1
        if self.i >= n or s[self.i] in "\n;&|()<>":
            return
        w = self._word()
        if w is not None:
            self.heredocs.append((w.val, strip_tabs))

    def _read_heredocs(self):
        s, n = self.s, self.n
        i = self.i
        for delim, strip_tabs in self.heredocs:
            while i < n:
                j = s.find("\n", i)
                line = s[i:] if j < 0 else s[i:j]
                i = n if j < 0 else j + 1
                if (line.lstrip("\t") if strip_tabs else line) == delim:
                    break
        self.i = i
        self.heredocs = []

    # -- skipping helpers ---------------------------------------------------
    def _skip_sq(self, k):
        e = self.s.find("'", k)
        if e < 0:
            raise _Unterminated()
        return e + 1

    def _skip_dq(self, k):
        s, n = self.s, self.n
        while k < n:
            c = s[k]
            if c == "\\":
                k += 2
                continue
            if c == '"':
                return k + 1
            k += 1
        raise _Unterminated()

    def _skip_parens(self, k, depth):
        """k is just past `depth` opening parens; returns the index after the
        parens that close them. Quote aware."""
        s, n = self.s, self.n
        while k < n:
            c = s[k]
            if c == "\\":
                k += 2
                continue
            if c == "'":
                k = self._skip_sq(k + 1)
                continue
            if c == '"':
                k = self._skip_dq(k + 1)
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return k + 1
            k += 1
        raise _Unterminated()

    def _skip_braces(self, k):
        s, n = self.s, self.n
        depth = 1
        while k < n:
            c = s[k]
            if c == "\\":
                k += 2
                continue
            if c == "'":
                k = self._skip_sq(k + 1)
                continue
            if c == '"':
                k = self._skip_dq(k + 1)
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return k + 1
            k += 1
        raise _Unterminated()

    # -- words --------------------------------------------------------------
    def _word(self):
        s, n = self.s, self.n
        start = i = self.i
        plain = []
        val = []
        w = _Word()
        # process substitution at the start of a word: <(..) >(..) =(..)
        if i + 1 < n and s[i] in "<>=" and s[i + 1] == "(":
            self.i = i + 2
            self.parents[len(self.lists)] = w
            self.lex_list(")")
            i = self.i
            plain.append(_X)
            val.append(_X)
            w.subst = True
        while i < n:
            c = s[i]
            if c in _WORD_END or c in "<>":
                break
            if c == "(":
                head = s[start:i]
                if i == start:
                    break
                if _ARRAY_HEAD_RE.match(head):
                    i = self._skip_parens(i + 1, 1)
                    w.array = True
                    plain.append(_X)
                    val.append(_X)
                    continue
                j = self._skip_parens(i + 1, 1)  # zsh glob group / qualifier
                plain.append(s[i:j])
                val.append(s[i:j])
                i = j
                continue
            if c == "\\":
                if i + 1 < n:
                    if s[i + 1] == "\n":
                        i += 2
                        continue
                    plain.append(_Q)
                    val.append(s[i + 1])
                    i += 2
                    continue
                plain.append(c)
                val.append(c)
                i += 1
                continue
            if c == "'":
                j = self._skip_sq(i + 1)
                content = s[i + 1:j - 1]
                plain.append(_Q * len(content))
                val.append(content)
                i = j
                continue
            if c == '"':
                i = self._dquote(i + 1, plain, val, w)
                continue
            if c == "$":
                i = self._dollar(i, plain, val, w, False)
                continue
            if c == "`":
                if self.ctx[-1] == "`":
                    break  # closes the enclosing `..`
                self.i = i + 1
                self.parents[len(self.lists)] = w
                self.lex_list("`")
                i = self.i
                plain.append(_X)
                val.append(_X)
                w.subst = True
                continue
            m = _WORD_RUN_RE.match(s, i)
            if m:
                plain.append(m.group(0))
                val.append(m.group(0))
                i = m.end()
                continue
            plain.append(c)
            val.append(c)
            i += 1
        if i == start:
            self.i = i + 1  # never loop on a character nothing consumes
            return None
        self.i = i
        w.raw = s[start:i]
        w.start, w.end = start, i
        w.plain = "".join(plain)
        w.val = "".join(val)
        return w

    def _dquote(self, i, plain, val, w):
        s, n = self.s, self.n
        while i < n:
            c = s[i]
            if c == '"':
                return i + 1
            if c == "\\" and i + 1 < n:
                nxt = s[i + 1]
                if nxt == "\n":
                    i += 2
                    continue
                if nxt in '$`"\\':
                    plain.append(_Q)
                    val.append(nxt)
                else:
                    plain.append(_Q + _Q)
                    val.append(c + nxt)
                i += 2
                continue
            if c == "$":
                i = self._dollar(i, plain, val, w, True)
                continue
            if c == "`":
                if self.ctx[-1] == "`":
                    raise _Unterminated()  # nested unescaped backticks: give up
                self.i = i + 1
                self.parents[len(self.lists)] = w
                self.lex_list("`")
                i = self.i
                plain.append(_X)
                val.append(_X)
                w.subst = True
                continue
            m = _DQ_RUN_RE.match(s, i)
            if m:
                run = m.group(0)
                plain.append(_Q * len(run))
                val.append(run)
                i = m.end()
                continue
            plain.append(_Q)
            val.append(c)
            i += 1
        raise _Unterminated()

    def _dollar(self, i, plain, val, w, dq):
        s, n = self.s, self.n
        j = i + 1
        c = s[j] if j < n else ""
        if c == "(":
            if s.startswith("((", j):
                k = self._skip_parens(j + 2, 2)
            else:
                self.i = j + 1
                self.parents[len(self.lists)] = w
                self.lex_list(")")
                k = self.i
                w.subst = True
            plain.append(_X)
            val.append(_X)
            return k
        if c == "{":
            k = self._skip_braces(j + 1)
            m = _BRACE_NAME_RE.match(s, j + 1)
            if (m and m.group(1) == "PIPESTATUS" and self.pipestatus is None
                    and "pipestatus" not in s[i:k]):  # `${PIPESTATUS[0]:-${pipestatus[1]}}` works
                self.pipestatus = s[i:k]
            plain.append(_X)
            val.append(_X)
            return k
        if c == "'" and not dq:  # $'..' (ANSI C quoting): never expands
            k = j + 1
            while k < n and s[k] != "'":
                k += 2 if s[k] == "\\" else 1
            if k >= n:
                raise _Unterminated()
            content = s[j + 1:k]
            plain.append(_Q * len(content))
            val.append(content)
            return k + 1
        if c == '"' and not dq:  # $".." behaves like ".."
            return self._dquote(j + 1, plain, val, w)
        m = _NAME_RE.match(s, j) if c else None
        if m:
            if m.group(0) == "PIPESTATUS" and self.pipestatus is None:
                self.pipestatus = s[i:m.end()]
            plain.append(_X)
            val.append(_X)
            return m.end()
        if c and c in "?#*@$!-0123456789":
            plain.append(_X)
            val.append(_X)
            return j + 1
        plain.append(_Q if dq else "$")
        val.append("$")
        return j


def _segments(toks, with_ops=False):
    """Split one token list into simple commands: [(words, is_case_pattern)],
    or with_ops [(words, is_case_pattern, the operator after it or None)].
    Redirect targets are dropped; words inside [[ ]] are flagged in_dbr."""
    segs = []
    cur = []
    depth = 0
    dbr = False
    target = False
    for t in toks:
        if t.__class__ is _Word:
            if target:
                target = False
                continue
            p = t.plain
            if dbr:
                t.in_dbr = True
                if p == "]]":
                    dbr = False
            elif p == "[[" and all(_keeps_cmd_pos(x.plain) for x in cur):
                dbr = True
                t.in_dbr = True
            cur.append(t)
            continue
        if dbr:
            continue  # `&&`, `<`, `(` inside [[ ]] are test syntax
        if t in _REDIRECTS:
            target = True
            continue
        pattern = t == ")" and depth == 0
        if cur:
            segs.append((cur, pattern, t) if with_ops else (cur, pattern))
            cur = []
        if t == "(":
            depth += 1
        elif t == ")" and depth > 0:
            depth -= 1
        target = False
    if cur:
        segs.append((cur, False, None) if with_ops else (cur, False))
    return segs


def _head(words):
    """-> (prefix assignment words, command-position words, noglob, index of
    the first command word). Behind a wrapper (`xargs -n1 timeout ..`) the
    wrapped command is at command position too."""
    i, n = 0, len(words)
    noglob = False
    assigns = []
    while i < n:
        p = words[i].plain
        if _keeps_cmd_pos(p):
            noglob = noglob or p == "noglob"
            i += 1
            continue
        if p == "function" and i + 1 < n:
            i += 2  # `function name [()] {`
            if i < n and words[i].plain == "()":
                i += 1
            continue
        if _ASSIGN_RE.match(p):
            assigns.append(words[i])
            i += 1
            continue
        break
    first = i
    cmds = []
    while i < n:
        w = words[i]
        cmds.append(w)
        if w.plain not in _WRAPPERS:
            break
        i += 1
        if w.plain == "command" and i < n and words[i].plain in ("-v", "-V"):
            break  # `command -v timeout` only asks whether it exists
        while i < n:
            q = words[i].plain
            if q.startswith("-") or q.isdigit() or q == "{}" or _ASSIGN_RE.match(q):
                i += 1
                continue
            if q in ("noglob", "nocorrect"):
                noglob = noglob or q == "noglob"
                i += 1
                continue
            break
    return assigns, cmds, noglob, first


def _equals_bad(p):
    """True for an unquoted word zsh will `=`-expand and fail on."""
    if len(p) < 2 or p[0] != "=":
        return False
    r = p[1]
    if r == "=":
        return True
    # `=name` / `=/path` / `=$var` may resolve to a real command: fail open.
    # `=[` is left literal by zsh.
    return not (r.isalnum() or r in "_./[" or r == _Q or r == _X)


def _installed(name):
    import shutil  # only on a timeout hit: keeps the every-call import cost flat

    if shutil.which(name):
        return True
    for d in ("/opt/homebrew/bin", "/usr/local/bin",
              "/opt/homebrew/opt/coreutils/libexec/gnubin",
              "/usr/local/opt/coreutils/libexec/gnubin"):
        if os.access(os.path.join(d, name), os.X_OK):
            return True
    return False


def _classify_value(word):
    """Kind of the value an assignment word gives its variable."""
    if word.array:
        return "array"
    m = _ASSIGN_RE.match(word.plain)
    if m.group(2):
        return "other"  # `+=`: appends, kind unknown
    value = word.val[m.end():]
    if word.subst:
        if _ONE_LINE_SUBST_RE.search(word.raw) or _ONE_WORD_SUBST_RE.search(word.raw):
            return "single"
        return "multi"
    if any(ch in value for ch in " \t\n"):
        return "multi"
    return "single"


# ---------------------------------------------------------------------------
# pkill / pgrep: shapes 6 to 8 and the pgrep WARN
# ---------------------------------------------------------------------------

_PK_VALUE_FLAGS = frozenset("FGMNPUdgstuJTc")  # the value is the next word, or the rest of this one
_PK_NARROW = "PFg"  # one parent, a pidfile, one process group: sibling sessions are outside
_PK_BROAD = "UuGt"  # user, group and tty filters: every sibling session passes them
_SIGNAL_NAMES = frozenset(
    "hup int quit ill trap abrt iot emt fpe kill bus segv sys pipe alrm term urg stop"
    " tstp cont chld ttin ttou io xcpu xfsz vtalrm prof winch info usr1 usr2".split()
)
_SIGNAL_WORD_RE = re.compile(r"-(?:\d+|(?:sig)?([a-z0-9]+))\Z", re.I)
_SHELLS = frozenset(["bash", "sh", "zsh", "dash", "ksh"])
_POSIX_CLASSES = (
    ("[:alpha:]", "a-zA-Z"), ("[:digit:]", "0-9"), ("[:alnum:]", "a-zA-Z0-9"),
    ("[:upper:]", "A-Z"), ("[:lower:]", "a-z"), ("[:space:]", r"\s"),
    ("[:blank:]", r" \t"), ("[:xdigit:]", "0-9A-Fa-f"), ("[:punct:]", r"!-/:-@\[-`{-~"),
)
_EXPANSION_WORD = "__smg_expansion__"  # stands for $(..) / $VAR inside a `bash -c` script
_UNSET = object()


def _log(msg):
    """One line to LOG_PATH. Never raises."""
    try:
        import time

        with open(LOG_PATH, "a") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"),
                                 str(msg).replace("\n", " ")[:300]))
    except Exception:
        pass


def _self_claude_cmdline():
    """The command line of this hook's nearest `claude` ancestor (the session
    that will run the command), or None when there is none or ps fails. Sibling
    sessions are usually started with the same arguments, so this line stands
    for them too. Called only for a pkill that has a pattern."""
    import subprocess

    try:
        pid = os.getppid()
        for _ in range(12):
            if pid <= 1:
                return None
            out = subprocess.run(
                ["/bin/ps", "-ww", "-o", "ppid=,command=", "-p", str(pid)],
                capture_output=True, text=True, timeout=3,
            ).stdout.strip()
            parts = out.split(None, 1)
            if len(parts) < 2:
                return None
            argv = parts[1].split()
            base = os.path.basename(argv[0])
            if base == "claude" or (base in ("node", "bun") and len(argv) > 1 and (
                    "@anthropic-ai/claude-code" in argv[1] or os.path.basename(argv[1]) == "claude")):
                return parts[1]
            pid = int(parts[0])
        return None
    except Exception as e:
        _log("reading the parent claude command line failed (rule 2 skipped): %r" % e)
        return None


def _line_getter(self_cmdline):
    """A memoised reader of the parent command line; an injected value wins."""
    if self_cmdline is not _UNSET:
        return lambda: self_cmdline
    memo = []

    def get():
        if not memo:
            memo.append(_self_claude_cmdline())
        return memo[0]

    return get


_ERE_MEMO = {}


def _ere(pattern, icase):
    """A POSIX extended regex as a compiled Python regex, or None when it
    cannot be read that way (then it is not evaluated: fail open). Memoised:
    a long command repeats the same few patterns."""
    key = (pattern, icase)
    if key not in _ERE_MEMO:
        if len(_ERE_MEMO) > 2000:
            _ERE_MEMO.clear()
        _ERE_MEMO[key] = _ere_compile(pattern, icase)
    return _ERE_MEMO[key]


def _ere_compile(pattern, icase):
    if not pattern or len(pattern) > 400 or _X in pattern:
        return None
    for posix, py in _POSIX_CLASSES:
        pattern = pattern.replace(posix, py)
    import warnings

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return re.compile(pattern, re.I if icase else 0)
    except (re.error, OverflowError, RecursionError):
        return None


def _pk_parse(name, args):
    """BSD getopt the way pkill and pgrep run it: flags end at `--` or at the
    first word that is not a flag. -> (flag letters, {letter: value},
    pattern words, the first word after the first pattern that starts with
    `-`, or None)."""
    flags, values = set(), {}
    i, n = 0, len(args)
    if name == "pkill" and n:
        v0 = args[0].val
        m = _SIGNAL_WORD_RE.match(v0)
        if v0 == "-" or (m and (m.group(1) is None or m.group(1).lower() in _SIGNAL_NAMES)):
            i = 1  # `-9`, `-KILL`, `-SIGTERM`: a signal, read only as the first argument
    while i < n:
        v = args[i].val
        if v == "--":
            i += 1
            break
        if len(v) < 2 or v[0] != "-":
            break
        for j in range(1, len(v)):
            c = v[j]
            if c in _PK_VALUE_FLAGS:
                if j + 1 < len(v):
                    values[c] = v[j + 1:]
                else:
                    i += 1
                    values[c] = args[i].val if i < n else ""
                break
            flags.add(c)
        i += 1
    patterns = args[i:]
    late = next((w for w in patterns[1:] if w.val.startswith("-")), None)
    return flags, values, patterns, late


def _pk_scope(flags, values, patterns, get_line, text, dl):
    """Shapes 7 and 8 for one pkill (or one pgrep whose list goes to kill):
    (shape, evidence) when the match set holds the sibling sessions, else
    None. The ps read and each regex match run under the deadline `dl`; a
    step past it is skipped (fail open for that step only)."""
    if any(c in values for c in _PK_NARROW) or values.get("t", "-") != "-":
        return None
    if "v" in flags:
        return ("kill_matches_everything", (text, "v"))
    if not patterns:
        if any(c in values for c in _PK_BROAD):
            return ("kill_matches_everything", (text, "none"))
        return None  # no pattern and no filter: pkill refuses to run
    target = None
    for w in patterns:
        rx = _ere(w.val, "i" in flags)
        if rx is None:
            continue
        if target is None:
            if "line" not in dl.memo:
                dl.memo["line"] = dl.run(get_line, "reading the parent command line")
            line = dl.memo["line"]
            if not line:
                return None  # the parent command line could not be read: fail open
            target = line if "f" in flags else os.path.basename(line.split()[0])[:16]
        key = (rx, "x" in flags, target)
        if key not in dl.memo:
            match = rx.fullmatch if "x" in flags else rx.search
            dl.memo[key] = dl.run(lambda: match(target), "the regex %r" % w.val[:60]) is not None
        if dl.memo[key]:
            return ("kill_pattern_matches_self", (w.raw, "f" in flags, target))
    return None


def _shell_c_script(args):
    """The script of `bash -c 'script'` (also -lc, -ec, -o opt -c), or None."""
    i, n = 0, len(args)
    while i < n:
        v = args[i].val
        if v.startswith("--"):
            i += 1
            continue
        if len(v) > 1 and v[0] in "-+":
            if "c" in v[1:]:
                return args[i + 1].val.replace(_X, _EXPANSION_WORD) if i + 1 < n else None
            i += 2 if v.endswith("o") else 1  # `-o pipefail`, `-euo pipefail`
            continue
        return None
    return None


_OPENERS = frozenset(["while", "until", "if", "{", "for", "case", "select"])
_CLOSERS = frozenset(["done", "fi", "}", "esac"])
_READ_VALUE_FLAGS = frozenset(["-a", "-d", "-n", "-N", "-p", "-t", "-u", "-i", "-k"])


class _PkTimeout(BaseException):
    """A slow step of the pkill check ran past the deadline. A BaseException
    so that no `except Exception` on the way (the ps read has one) swallows
    it before _Deadline.run sees it."""


class _Deadline(object):
    """One wall-clock budget shared by the slow steps of one pkill check:
    the ps read and each regex match (a pattern like `(.|.)*Q` runs for
    minutes against a long line; SIGALRM interrupts Python's regex engine). A step that runs past it is skipped and logged
    once; everything else in the check still runs, so a rule 1 hit is never
    lost to a slow rule 2. Off the main thread there is no timer."""

    def __init__(self, seconds=1.5):
        import time

        self.end = time.monotonic() + seconds
        self.seconds = seconds
        self.armed = False
        self.logged = False
        self.old = None
        self.memo = {}  # the parent line and each (regex, exact, target) result, once per check

    def __enter__(self):
        import signal

        def on_alarm(signum, frame):
            raise _PkTimeout()

        try:
            self.old = signal.signal(signal.SIGALRM, on_alarm)
            self.armed = True
        except (ValueError, OSError, AttributeError):
            self.armed = False
        return self

    def __exit__(self, *exc):
        if self.armed:
            import signal

            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, self.old)
            self.armed = False
        return False

    def run(self, fn, what):
        """fn() within what is left of the budget, or None (skipped)."""
        import time

        left = self.end - time.monotonic()
        try:
            if left <= 0.005:
                raise _PkTimeout()
            if self.armed:
                import signal

                signal.setitimer(signal.ITIMER_REAL, left)
            try:
                return fn()
            finally:
                if self.armed:
                    signal.setitimer(signal.ITIMER_REAL, 0)
        except _PkTimeout:
            self.end = 0.0  # spent: every later slow step is skipped at once
            if not self.logged:
                self.logged = True
                _log("pkill check: %s ran past the %.1f s budget; skipped it (fail open)"
                     % (what, self.seconds))
            return None


# wrapper options whose value is the next word (`xargs -I % kill %`, `sudo -u root`)
_WRAPPER_VALUE_FLAGS = {
    "xargs": frozenset(["-I", "-J", "-L", "-n", "-P", "-s", "-E", "-R", "-S"]),
    "sudo": frozenset(["-u", "-g", "-C", "-D", "-h", "-p", "-U", "-r", "-t", "-T"]),
    "env": frozenset(["-u", "-S", "-P", "-C"]),
    "nice": frozenset(["-n"]),
}


def _cmd_name(words):
    """(basename of the command word behind any wrappers, its index), or
    (None, -1) for an assignment-only command. Unlike _head (which the five
    older shapes use and is left as it is), wrappers are matched by basename
    (`/usr/bin/xargs`) and their option values are skipped (`xargs -I %`)."""
    i, n = _head(words)[3], len(words)
    while i < n:
        base = os.path.basename(words[i].val)
        if base not in _WRAPPERS:
            return base, i
        if base == "command" and i + 1 < n and words[i + 1].val in ("-v", "-V"):
            return base, i  # `command -v pkill` only asks whether it exists
        i += 1
        takes = _WRAPPER_VALUE_FLAGS.get(base, ())
        while i < n:
            v = words[i].val
            if v in takes:
                i += 2
            elif (v.startswith("-") or v.isdigit() or v == "{}" or v in ("noglob", "nocorrect")
                  or _ASSIGN_RE.match(words[i].plain)):
                i += 1
            else:
                break
    return None, -1


def _signals(words, idx):
    """False for a kill that sends nothing: `kill -0 pid` (only checks that
    the pid exists), `kill -s 0`, `kill -n 0`, `kill -l` (lists signals)."""
    args = [w.val for w in words[idx + 1:idx + 3]]
    if not args:
        return True
    if args[0] in ("-0", "-l", "-L") or args[0].upper() == "-SIG0":
        return False
    return not (args[0] in ("-s", "-n") and len(args) > 1 and args[1] == "0")


def _runs_kill(words, depth=0):
    """True when this simple command is a kill that sends a signal (also
    behind sudo / xargs, or inside a `sh -c` script)."""
    name, idx = _cmd_name(words)
    if name == "kill":
        return _signals(words, idx)
    if name in _SHELLS and depth < 3:
        script = _shell_c_script(words[idx + 1:])
        if script and "kill" in script:
            try:
                inner = _Lexer(script).run()
            except _Unterminated:
                return False
            return any(_runs_kill(w, depth + 1) for toks in inner.lists
                       for w, pat in _segments(toks) if not pat)
    return False


def _read_loop_vars(words):
    """The variables of `while read a b` / `while IFS= read -r p`, or None
    when this command does not open such a loop."""
    plains = [w.plain for w in words]
    if not plains or plains[0] not in ("while", "until"):
        return None
    name, idx = _cmd_name(words[1:])
    if name != "read":
        return None
    out, skip = [], False
    for w in words[1 + idx + 1:]:
        if skip:
            skip = False
        elif w.plain in _READ_VALUE_FLAGS:
            skip = True
        elif not w.plain.startswith("-") and _NAME_RE.fullmatch(w.plain):
            out.append(w.plain)
    return out or ["REPLY"]


def _loop_kills(sl, j, names):
    """True when the `while read` loop that opens at command j of one token
    list runs, before its `done`, a kill that reads one of the loop's
    variables (`.. | while read p; do kill $p; done`)."""
    rx = re.compile(r"\$(?:\{[=^~#]*)?(?:%s)(?![A-Za-z0-9_])" % "|".join(map(re.escape, names)))
    depth = 0
    for k in range(j, len(sl)):
        words = sl[k][0]
        for w in words:
            if w.plain in _OPENERS:
                depth += 1
            elif w.plain in _CLOSERS:
                depth -= 1
            elif not _keeps_cmd_pos(w.plain):
                break
        if k > j and any(rx.search(w.raw) for w in words) and (_runs_kill(words) or _pipes_to_kill(sl, k)):
            return True
        if depth <= 0:
            return False
    return False


def _pipes_to_kill(sl, k):
    """True when command k of one token list pipes straight into a kill:
    `.. | xargs kill`, `.. | sudo kill` (through plain filters such as grep
    or head on the way), `.. | sh -c 'xargs kill'`, or a `while read p` loop
    whose kill reads $p. A compound command is not followed further."""
    while sl[k][2] in ("|", "|&") and k + 1 < len(sl):
        k += 1
        words = sl[k][0]
        names = _read_loop_vars(words)
        if names is not None:
            return _loop_kills(sl, k, names)
        if _runs_kill(words):
            return True
        if _cmd_name(words)[0] not in FILTERS:
            return False
    return False


def _list_feeds_kill(lx, segs, where, L, k):
    """True when the output of command k of list L reaches a kill through
    one of the exact idioms: a pipe (_pipes_to_kill), or a substitution that
    is an argument of kill (`kill $(pgrep ..)`, backticks), also nested
    (`echo $(pgrep ..) | xargs kill`). Not followed, on purpose: variables,
    `for` loops, subshells and process substitution. Tracking them by name
    produced false associations ; a pgrep of
    the bad shape there still gets the WARN."""
    for _hop in range(8):
        if _pipes_to_kill(segs[L], k):
            return True
        parent = lx.parents.get(L)
        loc = where.get(id(parent)) if parent is not None else None
        if loc is None:
            return False
        L, k = loc
        words = segs[L][k][0]
        name, idx = _cmd_name(words)
        if name == "kill":
            return _signals(words, idx)
    return False


def _pk_scan(lx, get_line, dl, hits, depth=0):
    """Adds the BLOCK hits {shape: evidence} of every pkill, pgrep and `sh -c`
    script in the lexed command to `hits` (owned by the caller, so an error
    half way keeps what was found) -> (WARN shapes, loose pgreps). A pgrep
    only lists, so it counts as a kill only where its list reaches a kill.
    A script's loose pgreps are judged again at the shell's own place in the
    outer command (`bash -c 'pgrep ..' | xargs kill`)."""
    warns, loose = set(), []
    segs = [_segments(toks, with_ops=True) for toks in lx.lists]
    where = {id(w): (L, k) for L, sl in enumerate(segs) for k, seg in enumerate(sl) for w in seg[0]}
    pgreps = []  # (list index, command index, evidence, parsed)
    for L, sl in enumerate(segs):
        for k, (words, pattern, _op) in enumerate(sl):
            if pattern:
                continue
            name, idx = _cmd_name(words)
            if name not in ("pkill", "pgrep") and name not in _SHELLS:
                continue
            args = words[idx + 1:]
            if name in _SHELLS:
                script = _shell_c_script(args)
                if depth < 3 and script and _PK_PREFILTER.search(script):
                    try:
                        inner = _Lexer(script).run()
                    except _Unterminated:
                        continue
                    w, left = _pk_scan(inner, get_line, dl, hits, depth + 1)
                    warns |= w
                    pgreps.extend((L, k, text, parsed) for text, parsed in left)
                continue
            text = " ".join(w.raw for w in words[idx:])[:200]
            parsed = _pk_parse(name, args)
            if name == "pgrep":
                pgreps.append((L, k, text, parsed))
                continue
            flags, values, patterns, late = parsed
            if late is not None:
                hits.setdefault("kill_flag_after_pattern", text)
            scope = _pk_scope(flags, values, patterns, get_line, text, dl)
            if scope:
                hits.setdefault(scope[0], scope[1])
    for L, k, text, parsed in pgreps:
        if not _list_feeds_kill(lx, segs, where, L, k):
            loose.append((text, parsed))
            continue
        flags, values, patterns, late = parsed
        if late is not None:
            hits.setdefault("kill_flag_after_pattern", text)
        scope = _pk_scope(flags, values, patterns, get_line, text, dl)
        if scope:
            hits.setdefault(scope[0], scope[1])
    if depth == 0:
        if any(parsed[3] is not None for _t, parsed in loose):
            warns.add("pgrep_flag_after_pattern")
        loose = []
    return warns, loose


def _analyse(command, lx, get_line=lambda: None):
    hits = {}
    timeout_defined = (_TIMEOUT_DEF_RE.search(command) is not None
                       or _TIMEOUT_GUARDED_RE.search(command) is not None)
    nomatch_off = _NOMATCH_OFF_RE.search(command) is not None
    wordsplit_on = _WORDSPLIT_ON_RE.search(command) is not None
    for toks in lx.lists:
        kinds = {}
        for words, pattern in _segments(toks):
            if pattern:
                continue
            assigns, cmds, noglob, first = _head(words)
            cmd = cmds[0].plain if cmds else ""

            # 1. equals: any word, plus the value of a real assignment
            if "equals" not in hits:
                for w in words:
                    if not w.in_dbr and _equals_bad(w.plain):
                        hits["equals"] = w.raw
                        break
                if "equals" not in hits:
                    decl = words[first + 1:] if cmd in _DECLARERS else []
                    for w in assigns + decl:
                        m = _ASSIGN_RE.match(w.plain)
                        if m and _equals_bad(w.plain[m.end():]):
                            hits["equals"] = w.raw[m.end():]
                            break

            # 9. sed with a GNU word boundary escape (BSD sed ignores it silently)
            if "sed_gnu_word" not in hits and cmds and os.path.basename(cmds[-1].plain) == "sed":
                after = words[words.index(cmds[-1]) + 1:]
                raw_of = {}
                for w in after:
                    raw_of.setdefault(w.val or "", w.raw)
                for sc in _sed_scripts([w.val or "" for w in after]):
                    if any(_GNU_WORD_RE.search(part) for part in sed_regex_parts(sc)):
                        hits["sed_gnu_word"] = raw_of.get(sc, sc)  # the word as typed, not its parsed value
                        break

            # 2. timeout at command position
            if "timeout" not in hits and not timeout_defined:
                for w in cmds:
                    if w.plain in ("timeout", "gtimeout") and not _installed(w.plain):
                        hits["timeout"] = w.plain
                        break

            # 3. unquoted * or ? in --option=value
            if "glob_opt" not in hits and not noglob and not nomatch_off:
                for w in words:
                    if w.in_dbr:
                        continue
                    m = _GLOB_OPT_RE.match(w.plain)
                    if m and ("*" in m.group(2) or "?" in m.group(2)):
                        hits["glob_opt"] = w.raw
                        break

            # 5. for x in $SCALAR (bookkeeping of assignments in source order)
            if cmd == "" and first == len(words):
                for w in assigns:
                    kinds[_ASSIGN_RE.match(w.plain).group(1)] = _classify_value(w)
            elif cmd in _DECLARERS:
                flags = "".join(x.plain for x in words[first + 1:] if x.plain.startswith("-"))
                for w in words[first + 1:]:
                    m = _ASSIGN_RE.match(w.plain)
                    if m:
                        kinds[m.group(1)] = (
                            "array" if ("a" in flags or "A" in flags) else _classify_value(w)
                        )
                    elif _NAME_RE.fullmatch(w.plain):
                        kinds[w.plain] = "array" if ("a" in flags or "A" in flags) else "other"
            elif cmd == "read":
                for w in words[first + 1:]:
                    if _NAME_RE.fullmatch(w.plain):
                        kinds[w.plain] = "other"
            elif cmd == "for" and len(words) > first + 2 and words[first + 2].plain == "in":
                var = words[first + 1].plain
                items = [w for w in words[first + 3:] if w.plain != "do"]
                # Two or more items (`for S in $IPH $IPD`) is an enumeration of
                # one value per variable: the replay's only certain false
                # blocks had that shape.
                if "for_scalar" not in hits and not wordsplit_on and len(items) == 1:
                    for w in items:
                        m = _PARAM_WORD_RE.match(w.raw)
                        if not m:
                            continue
                        name = m.group(1) or m.group(2)
                        if kinds.get(name) == "multi":
                            hits["for_scalar"] = (var, name, w.raw)
                            break
                kinds[var] = "other"

    # 4. PIPESTATUS in text zsh expands (the lexer saw it outside '..',
    #    heredoc bodies, comments and backslash escapes)
    if lx.pipestatus is not None:
        hits["pipestatus"] = lx.pipestatus

    # 6 to 8. pkill / pgrep (its own fail-open boundary: an error here is
    #    logged and drops only these shapes)
    if _PK_PREFILTER.search(command):
        found = {}
        try:
            with _Deadline() as dl:
                _pk_scan(lx, get_line, dl, found)
        except _PkTimeout:  # the alarm landed between steps: keep what was found
            _log("pkill check: the budget ran out between steps; kept %d hit(s)" % len(found))
        except Exception as e:
            _log("pkill check failed open: %r" % e)
        hits.update(found)
    return hits


_ORDER = ("equals", "timeout", "glob_opt", "pipestatus", "for_scalar",
          "kill_flag_after_pattern", "kill_pattern_matches_self", "kill_matches_everything", "sed_gnu_word")
_PK_SHAPES = frozenset(["kill_flag_after_pattern", "kill_pattern_matches_self", "kill_matches_everything"])


def find_blocks(command, self_cmdline=_UNSET):
    """All BLOCK shapes in `command`, as [(shape, evidence)] in a fixed order.
    [] means allow. Never raises: any parse or internal error is an allow
    (fail open), because this runs before every Bash call.

    PURE except for one read: for a pkill with a pattern, the nearest
    `claude` ancestor's command line (`ps`), once per call. Pass
    `self_cmdline` (a string, or None for "could not be read") to skip it."""
    try:
        if not isinstance(command, str) or not _PREFILTER.search(command):
            return []
        lx = _Lexer(command).run()
        hits = _analyse(command, lx, _line_getter(self_cmdline))
        return [(k, hits[k]) for k in _ORDER if k in hits]
    except Exception:
        return []


def find_block(command, self_cmdline=_UNSET):
    """The first BLOCK shape as (shape, evidence), or None."""
    hits = find_blocks(command, self_cmdline)
    return hits[0] if hits else None


def find_warns(command):
    """PURE. WARN shapes the lexer finds (today: a pgrep with a flag after
    its first pattern whose list does not go to kill). Never raises."""
    try:
        if not isinstance(command, str) or not _PK_PREFILTER.search(command):
            return set()
        lx = _Lexer(command).run()
        with _Deadline() as dl:
            return _pk_scan(lx, lambda: None, dl, {})[0]
    except _Unterminated:
        return set()
    except (Exception, _PkTimeout) as e:
        _log("pgrep warn check failed open: %r" % e)
        return set()


# The shapes whose fix is mechanical: a word that is 3 or more `=` (an
# `echo ======` separator), an unquoted glob in --opt=value (only a word with
# no quote, escape or expansion of its own, and none of the characters whose
# meaning bash and zsh would not share once quoted: { } brace expansion, ~),
# and `timeout N` with a plain duration and no option.
_REWRITE_SHAPES = frozenset(["equals", "glob_opt", "timeout"])
_DURATION_RE = re.compile(r"(?:\d+(?:\.\d+)?|\.\d+)[smhd]?\Z")
RUN_TIMEOUT = "python3 " + os.path.join(os.path.expanduser("~"), ".claude", "scripts", "run-timeout.py")


def _timeout_span(words, w):
    """(start, end, replacement) turning `timeout N` into `python3 .../run-timeout.py N`, or None.
    run-timeout.py keeps GNU timeout's contract (the whole process group ended, exit 124, 0 means
    no limit, fractions and s/m/h/d), so N is passed through as written."""
    i = words.index(w)
    if i + 2 >= len(words) or w.start is None or w.raw != w.plain:
        return None
    dur = words[i + 1]
    if dur.raw != dur.plain or dur.end is None or not _DURATION_RE.match(dur.raw):
        return None
    return w.start, dur.end, "%s %s" % (RUN_TIMEOUT, dur.raw)
_SAFE_EQ_RE = re.compile(r"={3,}[\w.,:/@%+=-]*\Z")
_SAFE_GLOB_RE = re.compile(r"(--[A-Za-z0-9][\w.-]*=)([\w.,:/@%+=*?\[\]-]+)\Z")


def safe_rewrite(command):
    """(new_command, [(old_word, new_word)]) when every BLOCK shape in
    `command` is equals or glob_opt and quoting the offending words clears
    them all, else None. The rewrite is checked by running find_blocks on the
    new command: anything still found means the original is blocked as
    before. PURE apart from find_blocks' one ps read; never raises."""
    try:
        hits = find_blocks(command)
        if not hits or any(s not in _REWRITE_SHAPES for s, _ in hits):
            return None
        lx = _Lexer(command).run()
        nomatch_off = _NOMATCH_OFF_RE.search(command) is not None
        spans = {}
        for toks in lx.lists:
            for words, pattern in _segments(toks):
                if pattern:
                    continue
                noglob = _head(words)[2]
                for w in _head(words)[1]:
                    if w.plain in ("timeout", "gtimeout") and any(sh == "timeout" for sh, _ in hits):
                        span = _timeout_span(words, w)
                        if span is None:
                            return None  # an option or an odd duration: every timeout must rewrite, or none
                        spans[(span[0], span[1])] = (command[span[0]:span[1]], span[2])
                for w in words:
                    if w.in_dbr or w.start is None or w.raw != w.plain:
                        continue
                    if _SAFE_EQ_RE.match(w.raw):
                        spans[(w.start, w.end)] = (w.raw, "'%s'" % w.raw)
                        continue
                    m = _SAFE_GLOB_RE.match(w.raw)
                    if (m and not noglob and not nomatch_off
                            and ("*" in m.group(2) or "?" in m.group(2))):
                        spans[(w.start, w.end)] = (w.raw, "%s'%s'" % (m.group(1), m.group(2)))
        if not spans:
            return None
        new, last = command, None
        for (start, end), (_, rep) in sorted(spans.items(), reverse=True):
            if last is not None and end > last:
                return None  # overlapping spans: not a mechanical edit
            new = new[:start] + rep + new[end:]
            last = start
        if find_blocks(new):
            return None
        return new, [spans[k] for k in sorted(spans)]
    except Exception:
        return None


def rewrite_output(payload, new_command, pairs, who="shell-mechanics-guard"):
    """The PreToolUse JSON that runs `new_command` in place of the original.
    main() calls it only under bypassPermissions; the `ask` branch is a fallback
    for a direct caller."""
    tool_input = dict(payload.get("tool_input") or {})
    tool_input["command"] = new_command
    mode = payload.get("permission_mode")
    note = rewrite_note(pairs, who)
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow" if mode == "bypassPermissions" else "ask",
            "permissionDecisionReason": note,
            "updatedInput": tool_input,
            "additionalContext": note,
        }
    }


def rewrite_note(pairs, who="shell-mechanics-guard"):
    """One line on what safe_rewrite changed and why."""
    quoted = [(a, b) for a, b in pairs if "run-timeout.py" not in b]
    timed = [(a, b) for a, b in pairs if "run-timeout.py" in b]
    parts = []
    if quoted:
        parts.append("%s quoted %s: unquoted, zsh (EQUALS and NOMATCH on) aborts on it before the command runs"
                     % (who, ", ".join("`%s` as `%s`" % (a, b) for a, b in quoted)))
    if timed:
        parts.append("%s rewrote %s: `timeout` is not installed here; run-timeout.py keeps its "
                     "contract (the whole process group ended, exit 124 on time out, 0 means no limit)"
                     % (who, ", ".join("`%s` as `%s`" % (a, b) for a, b in timed)))
    return "; ".join(parts) + ". The command ran as rewritten; write it that way next time."


def _quote_rewrite(word):
    m = re.match(r"(--[\w.-]+=)(.*)\Z", word, re.S)
    if m and "'" not in m.group(2):
        return "%s'%s'" % (m.group(1), m.group(2))
    return "--include='*.tsx'"


def _shape_message(shape, ev):
    if shape == "equals":
        return (
            "[equals] `%s` is an unquoted word starting with `=`. zsh expands "
            "`=name` to the path of the command `name`, so this fails with "
            "`(eval):1: %s not found` and ABORTS everything after it in the "
            "command (the same trap as `echo ===` and `[ \"$a\" == \"$b\" ]`).\n"
            "  Rewrite: quote it (`echo '==='`, `echo \"== done ==\"`), or compare "
            "with a single `=` or inside `[[ ]]`: `[ \"$a\" = \"$b\" ]`, "
            "`[[ \"$a\" == \"$b\" ]]`." % (ev, ev[1:])
        )
    if shape == "timeout":
        return (
            "[timeout] `%s` is not installed here (macOS ships no "
            "coreutils), so this fails with `command not found: "
            "%s` (exit 127).\n"
            "  Rewrite with the GNU compatible helper (whole process group, exit 124):\n"
            "      python3 ~/.claude/scripts/run-timeout.py 300 <cmd> <args>\n"
            "  Exit 124 means it timed out (as GNU timeout); otherwise you get "
            "<cmd>'s own exit status. 0 means no limit. In a Claude Code session "
            "under bypassPermissions a plain `timeout N cmd` is rewritten to this "
            "form for you; an option (-k, -s, --preserve-status) or a computed "
            "duration is not." % (ev, ev)
        )
    if shape == "glob_opt":
        return (
            "[glob_opt] `%s` has an unquoted `*` or `?`. zsh globs the WHOLE word, "
            "finds no file named like it, and aborts with `no matches found: %s` "
            "before the command runs.\n"
            "  Rewrite: quote the word: %s (or \"%s\"); for a URL, quote the "
            "whole URL." % (ev, ev, _quote_rewrite(ev), ev)
        )
    if shape == "pipestatus":
        return (
            "[pipestatus] `%s`: PIPESTATUS is bash only. The Bash tool runs zsh, "
            "where it does not exist, so it is ALWAYS EMPTY and any exit code "
            "read from it is invented.\n"
            "  Rewrite: `$pipestatus` (zsh, lowercase, 1-indexed: "
            "`${pipestatus[1]}` is the first command of the last pipeline), or "
            "drop the pipe and read `$?` (QUIRKS.md line 1):\n"
            "      <cmd> > /tmp/out.log 2>&1; echo EXIT=$?; tail -40 /tmp/out.log\n"
            "  In a script bash will run, single-quote it or escape it as "
            "`\\${PIPESTATUS[0]}`." % ev
        )
    if shape == "for_scalar":
        var, name, raw = ev
        return (
            "[for_scalar] `for %s in %s` loops over `%s`, which this command "
            "assigned a SCALAR that can hold several words (a string with spaces "
            "or a command's output). zsh does not word-split unquoted scalars "
            "(SH_WORD_SPLIT is off), so when it holds several words the loop "
            "runs ONCE with the whole string.\n"
            "  Rewrite: `for %s in ${=%s}` (split on whitespace; also correct "
            "when it holds one word, so it is always safe), make it an array "
            "(`%s=(a b c)`, or `%s=(${(f)\"$(cmd)\"})` for lines), or loop over "
            "the command directly: `for %s in $(cmd)`."
            % (var, raw, name, var, name, name, name, var)
        )
    if shape == "sed_gnu_word":
        return (
            "[sed_gnu_word] the sed script `%s` uses `\\b`, the GNU word boundary, in "
            "a pattern. This is BSD sed (macOS): there `\\b` is a plain `b`, so the "
            "pattern silently matches something else or NOTHING and the file is left "
            "unchanged with exit 0 (a rename that renamed nothing).\n"
            "  Rewrite: BSD word boundaries `[[:<:]]word[[:>:]]` "
            "(`sed 's/[[:<:]]foo[[:>:]]/bar/g'`), or perl, which has `\\b`: "
            "`perl -pi -e 's/\\bfoo\\b/bar/g' FILE`." % ev
        )
    if shape == "kill_flag_after_pattern":
        return (
            "[kill_flag_after_pattern] `%s`: macOS pkill and pgrep stop reading "
            "flags at the first pattern, so every word after it, flags included, "
            "is ONE MORE PATTERN. With -f, `-U` or `501` then matches every process "
            "whose command line contains it: other Claude sessions, browsers, chat "
            "apps. A pgrep of this shape whose "
            "list goes to kill is the same kill.\n"
            "  Rewrite: flags first, the pattern last: "
            "`pkill -U \"$(id -u)\" -f 'my-server.py'`. Better: kill the pid "
            "you started (`srv & SRV=$!; ...; kill $SRV`) or its children "
            "(`pkill -P $SRV`)." % ev
        )
    if shape == "kill_pattern_matches_self":
        pat, full, target = ev
        what = ("this session's own claude command line" if full
                else "this session's process name `%s`" % target)
        return (
            "[kill_pattern_matches_self] the pattern `%s`, read as an extended "
            "regex the way pkill reads it, matches %s. pkill spares only its own "
            "ancestors, so it would signal every OTHER session started the same "
            "way: they share one command line.\n"
            "  Rewrite: kill the pid you started (`srv & SRV=$!; ...; kill $SRV`), "
            "its children (`pkill -P $SRV`), or a pattern only your process has "
            "(its script path or port: `pkill -f 'my-server.py'`)." % (pat, what)
        )
    if shape == "kill_matches_everything":
        text, why = ev
        reason = ("with -v it signals every process that does NOT match the pattern"
                  if why == "v" else
                  "it has no pattern, so it signals every process that passes the "
                  "user, group or tty filter")
        return (
            "[kill_matches_everything] `%s`: %s. That is every process of yours: "
            "every Claude session, every app.\n"
            "  Rewrite: kill the pid you started (`srv & SRV=$!; ...; kill $SRV`), "
            "its children (`pkill -P $SRV`), or name the process: "
            "`pkill -U \"$(id -u)\" -f 'my-server.py'`." % (text, reason)
        )
    return "[%s] %s" % (shape, ev)


def block_message(hits):
    """Stderr text for one hit (shape, evidence) or a list of them."""
    if isinstance(hits, tuple):
        hits = [hits]
    parts = []
    if any(s not in _PK_SHAPES for s, _ in hits):
        parts.append(
            "BLOCKED by shell-mechanics-guard: this command contains a shape that "
            "fails or misleads in this shell (the Bash tool runs `eval` in zsh with "
            "EQUALS on, on a BSD/macOS userland; NOMATCH is on by default). Nothing "
            "ran; rewrite and run again."
        )
    if any(s in _PK_SHAPES for s, _ in hits):
        parts.append(
            "BLOCKED by shell-mechanics-guard: this kill would signal far more "
            "processes than you meant, sibling sessions included. Nothing ran; "
            "rewrite and run again."
        )
    for shape, ev in hits:
        parts.append(_shape_message(shape, ev))
    return "\n\n".join(parts) + "\n"


def _state_path(session_id):
    sid = re.sub(r"[^A-Za-z0-9_-]", "", str(session_id or "")) or "unknown"
    return os.path.join(STATE_DIR, sid + ".json")


def _load(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return set(x for x in data if isinstance(x, str)) if isinstance(data, list) else set()
    except Exception:
        return set()


def _save(path, fired):
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".sm-", suffix=".json")
        with os.fdopen(fd, "w") as f:
            json.dump(sorted(fired), f)
        os.replace(tmp, path)
    except Exception:
        pass


def _applies_here():
    """This guard describes zsh on macOS. SHELL_MECHANICS_GUARD=on or off overrides."""
    force = os.environ.get("SHELL_MECHANICS_GUARD", "").lower()
    if force in ("on", "off"):
        return force == "on"
    return sys.platform == "darwin" and os.path.basename(os.environ.get("SHELL", "")) == "zsh"


def main():
    """Returns the process exit code: 2 = block (message on stderr), 0 = allow."""
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    if not _applies_here():
        return 0
    payload = json.loads(raw)
    if payload.get("tool_name") != "Bash":
        return 0
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str):
        return 0

    # BLOCK first. A blocked command never reaches the warn path, so it
    # cannot also emit a warning or spend a warn class's once-per-session budget.
    blocks = find_blocks(command)
    if blocks:
        # A shape with a mechanical fix is rewritten, not blocked, but only in a Claude
        # Code session that already skips permission prompts. Any other mode blocks.
        rewrite = safe_rewrite(command) if (payload.get("permission_mode") == "bypassPermissions"
                                            and os.environ.get("CLAUDECODE") == "1") else None
        if rewrite is not None:
            new_command, pairs = rewrite
            print(json.dumps(rewrite_output(payload, new_command, pairs)), flush=True)
            return 0
        sys.stderr.write(block_message(blocks))
        sys.stderr.flush()
        return 2

    hits = classify(command)
    if not hits:
        return 0

    os.makedirs(STATE_DIR, exist_ok=True)
    path = _state_path(payload.get("session_id"))
    fired = _load(path)
    new = [h for h in ("exit", "cd", "pgrep", "head_zero", "unquoted_var", "sed_angle") if h in hits and h not in fired]
    if not new:
        return 0
    fired.update(new)
    _save(path, fired)

    def text(h):
        if h == "unquoted_var":
            cmd, name = find_unquoted_var(command)
            return _WARN_MSGS[h] % (cmd, name, name, cmd, name, name, name, name)
        return _WARN_MSGS[h]

    msg = "\n\n".join(text(h) for h in new)
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    # No permissionDecision: a warning must never answer a permission prompt.
                    "additionalContext": msg,
                }
            }
        ),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    # Fail-open contract: this runs before EVERY Bash call on this machine.
    # Any error, malformed payload, or signal exits 0 and allows; only a
    # deliberate block (main returned 2 after writing stderr) exits 2.
    code = 0
    try:
        code = main()
    except BaseException:
        code = 0
    sys.exit(2 if code == 2 else 0)
