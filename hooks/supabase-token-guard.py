#!/usr/bin/env python3
r"""PreToolUse guard: the Supabase CLI's own access token, and a hand made call
to the Supabase Management API.

Why this exists
---------------
2026-10-10. A qa-agent verifier had no Supabase MCP (subagents never have it).
It wrote /tmp/qa-sb/sbapi.mjs, which read the Supabase CLI access token from
the macOS keychain inside the process and called the Management API: SQL with
read_only set, and the logs endpoint. Nobody handed it that token. The same
route ran on 2026-09-30 from a Bash command, and the run logs of 10-02 to
10-10 hold 56 more keychain reads in 8 runs. The global rules call an access
token of that kind in a Bash command a security bug, even for a read. The
memory note subagents-lack-supabase-mcp.md records the routes the owner did
approve. This hook is the mechanism, because the prose rule did not hold.

What it BLOCKS (exit 2, message on stderr)
------------------------------------------
  1. KEYCHAIN. Reading the Supabase CLI item out of the macOS keychain:
     `security find-generic-password` (or find-internet-password) that names
     Supabase, with or without -w (the attribute probe is the first step of
     the same route); the same read inside code (execFileSync("security",
     ["find-generic-password", ..., "Supabase CLI"]), subprocess.run([...]));
     a keychain library (keytar, keyring, SecItemCopyMatching) next to the
     service name "Supabase CLI".
  2. TOKEN FILE. Reading ~/.supabase/access-token, where the CLI keeps the
     token when no keychain is available: cat / head / cp / base64 / a `<`
     redirect / a later file operand of grep, and the path inside code.
     Listing it (ls, stat, test -f) is not a read.
  3. MANAGEMENT API. A hand made call to api.supabase.com that carries an
     Authorization header: curl / wget / httpie in Bash, fetch / requests /
     axios in code. Whatever the token's source: with the keychain closed,
     $SUPABASE_ACCESS_TOKEN is the next thing a blocked verifier reaches for.
     ONE endpoint is let through, GET /v1/projects/<ref>/api-keys, because
     the memory note delta-agents-dashboard-test-login.md records it as the
     standing recipe for a rig's admin login and 16 runs used it in 9 days.
     A call with no Authorization header (the public OpenAPI document, a
     reachability check) is not blocked.

What it ALLOWS
--------------
  * The Supabase CLI itself: `supabase functions list`, `supabase functions
    deploy ... --use-api`, `supabase functions download`, `supabase start`,
    under npx or any wrapper. The CLI reads its own token and no token
    enters the command.
  * The read only session pooler for Delta Agents (SUPABASE_SESSION_POOLER_URL
    from the repo .env, the repo's pg client). Its host ends in
    pooler.supabase.com, which is not the Management API.
  * A project's own API, <ref>.supabase.co (rest/v1, auth/v1, functions/v1),
    with the key from the repo .env. Another host, another credential.
  * The Supabase MCP tools. They are not Bash.
  * Searches and prose: grep, rg, git, gh, echo and printf without a redirect,
    an interpreter running a SCRIPT (its arguments are data: a bg.mjs brief),
    a .md / .txt / .json file.

Where the rule applies
----------------------
  * Bash, per simple command (the tokenizer of unattended-write-guard.py, the
    one bg-salvage.py already borrows): the command itself; $( ) and backtick
    contents; bash / sh / zsh -c, eval, ssh and heredocs fed to a shell
    (recursed); inline code (node -e, python -c, a heredoc or here-string fed
    to an interpreter, with or without arguments after the dash); text written
    to a CODE file (cat / tee heredocs, echo / printf with a redirect,
    sed -i).
  * Write / Edit / MultiEdit / NotebookEdit: the NEW text, for a code file.
  * File scope. Rules 1 and 2: WARN only (exit 0 plus additionalContext) in an
    app's source tree, BLOCK everywhere else, the same split as
    supabase-signout-guard.py. Rule 3: WARN anywhere inside a git repository
    that is not a scratch folder, BLOCK outside (/tmp, ~/Documents, a rig
    folder). delta-agents/scripts/seed-and-verify-demo.ts is why: a committed
    tool that calls the branches endpoint.
  * This hook and its suite are exempt: they have to quote the shapes.

LIMITS, stated plainly
----------------------
  * A file that already exists is opaque: `node /tmp/x.mjs` shows only a path.
    The write of that file is what the hook sees.
  * Indirection defeats it: a URL or a service name assembled at run time,
    base64, a token copied into a variable in an earlier call and a base URL
    held in a variable the same call does not assign.
  * `security dump-keychain` is not covered, nor is an sbp_ literal pasted
    into a command (gitleaks-guard.py is the hook for literals).
  * `find ~/.supabase -name access-token -exec cat {} \;` is not seen: the
    path is never written whole.
  * Edit checks only new_string.
  * It cannot tell a subagent from a worker. A worker has the MCP and never
    needs these routes, so the rule is the same for both.

Exit 0 = allow (with an optional warning on stdout). Exit 2 = block.
Fails open: a malformed payload or any internal error exits 0.
Tests: python3 ~/.claude/hooks/supabase-token-guard.test.py
"""

import importlib.util
import json
import os
import re
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")

EXEMPT = {
    os.path.realpath(os.path.join(d, n))
    for d in (HERE, os.path.join(HOME, ".claude/hooks"))
    for n in ("supabase-token-guard.py", "supabase-token-guard.test.py")
}

# All three rules need the word somewhere, so nearly every call exits here.
RAW_TRIGGER_RE = re.compile(r"(?i)supabase")

KEYCHAIN_CMD_RE = re.compile(r"find-(?:generic|internet)-password")
# In code the subcommand counts when the program `security` runs it:
# execFileSync("security", ["find-generic-password", ...]), subprocess.run([...]),
# TOK=$(security find-generic-password ...). A bare mention (a regex in an
# analysis script, a dictionary key) is data.
KEYCHAIN_CODE_RE = re.compile(r"\bsecurity\b[\s\S]{0,60}?find-(?:generic|internet)-password")
KEYCHAIN_LIB_RE = re.compile(
    r"\bkeytar\b|\bkeyring\s*\.\s*(?:get_password|get_credential)|\bgetPassword\s*\(|\bget_password\s*\("
    r"|SecItemCopyMatching|SecKeychainFindGenericPassword"
)
SUPABASE_RE = re.compile(r"(?i)supabase")
CLI_SERVICE_RE = re.compile(r"(?i)supabase[ _-]?cli")
NEAR = 240  # the service name sits in the same call, a few arguments away

# ~/.supabase/access-token, and the pieces of it handed to a path join.
TOKEN_FILE_RE = re.compile(r"""\.supabase(?:['"`,\s/+)(]|\\['"]){1,12}access-token""")

API_HOST_RE = re.compile(r"\bapi\.supabase\.com\b([^\s'\"`<>)\],;]*)")
API_CODE_RE = re.compile(
    r"""https?://api\.supabase\.com\b([^\s'"`<>)\],;]*)"""
    r"""|(?:HTTPSConnection\(\s*|\bhost(?:name)?['"]?\s*[:=]\s*)['"`]api\.supabase\.com['"`]()""")
API_KEYS_PATH_RE = re.compile(r"^/v1/projects/[^/?#]+/api-keys(?:[/?#].*)?$")
AUTH_RE = re.compile(r"(?i)\bauthorization\b|\bbearer\b|--oauth2-bearer")
WRITE_METHOD_RE = re.compile(r"""(?i)(?:-X\s*|--request[\s=]+|\bmethod\b['"]?\s*[:=]\s*)['"`]?(POST|PUT|PATCH|DELETE)\b""")

CODE_SUFFIXES = {
    ".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx",
    ".py", ".pyw", ".ipynb", ".sh", ".bash", ".zsh", ".rb", ".pl", ".php",
    ".swift", ".go", ".html", ".htm", ".vue", ".svelte", ".astro",
}
SHEBANG_RE = re.compile(r"^#!.*\b(?:node|nodejs|deno|bun|tsx|ts-node|python[0-9.]*|sh|bash|zsh|ruby|perl)\b")
SOURCE_TOP = {
    "src", "app", "apps", "packages", "lib", "libs", "components", "pages",
    "api", "server", "client", "web", "frontend", "backend", "mobile", "ios",
    "android", "services", "modules", "public", "static", "functions",
    "test", "tests", "__tests__", "e2e", "spec", "cypress",
}
STRICT_SCRATCH = {"scripts", "script", "tools", "rig", "rigs", "scratch", ".scratch", "tmp", "temp", ".tmp"}
LOOSE_SCRATCH = {"rig", "rigs", "scratch", ".scratch", "tmp", "temp", ".tmp"}

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
NET_TOOLS = {"curl", "wget", "http", "https", "xh", "httpie", "curlie"}
SEARCH = {"grep", "egrep", "fgrep", "zgrep", "rg", "ag", "ack"}
# Their arguments are prose or a pattern, never a read of the token.
PROSE = {"git", "gh", "tmux", "claude", "codex", "echo", "printf", "man", "which", "type", "say",
         "export", "local", "declare", "set", "unset", "true", "false", "cd", "pushd", "popd"}
# They look at a file's existence, never at what is in it.
METADATA = {"ls", "stat", "test", "[", "[[", "file", "find", "du", "mkdir", "touch", "chmod", "chown", "rm",
            "tree", "realpath", "dirname", "basename"}
WRITERS = {"cat", "tee", "echo", "printf"}
RUNNER_CODE_FLAGS = {
    "node": ("-e", "--eval", "-p", "--print"), "nodejs": ("-e", "--eval", "-p", "--print"),
    "bun": ("-e", "--eval", "-p", "--print"), "tsx": ("-e", "--eval"), "ts-node": ("-e", "--eval", "-p"),
    "deno": ("eval",), "python": ("-c",), "ruby": ("-e",), "perl": ("-e", "-E"), "php": ("-r",),
    "osascript": ("-e",), "swift": ("-e",),
}
RUNNER_VALUE_FLAGS = {"-r", "--require", "--import", "--loader", "--experimental-loader", "--env-file",
                      "--input-type", "-C", "--conditions", "-W", "-X", "-Q"}
PY_RE = re.compile(r"^(?:python(?:\d+(?:\.\d+)?)?|pypy\d*)$")
SHELL_VAR_RE = re.compile(r"\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)")
OUT_REDIRS = {">", ">>", ">|", "&>", "&>>"}
FULL_COMMENT_RE = re.compile(r"(?m)^[ \t]*(?://|#(?!!)).*$")
MAX_DEPTH = 4

RULE_KEYCHAIN, RULE_FILE, RULE_API = "keychain", "token file", "Management API"


# ---------------------------------------------------------------------------
# the three rules on a piece of text
# ---------------------------------------------------------------------------

def one_line(s, limit=120):
    s = " ".join(str(s).split())
    return s if len(s) <= limit else s[: limit - 3] + "..."


def _near(text, m, rx):
    return rx.search(text, max(0, m.start() - NEAR), m.end() + NEAR) is not None


def api_finding(text, one_command=False, host_re=None):
    """(snippet, reason) for a Management API call with an Authorization
    header that is not the one recorded recipe, else None. The recipe is a
    GET: a write method in the same curl command, or in the options that
    follow the URL in code (a rig's file POSTs to other hosts too), is not it."""
    hits = list((host_re or API_HOST_RE).finditer(text))
    if not hits or not AUTH_RE.search(text):
        return None
    path_of = lambda m: next((x for x in m.groups() if x), "")
    other = [m for m in hits if not API_KEYS_PATH_RE.match(path_of(m))]
    if not other:
        for m in hits:
            if WRITE_METHOD_RE.search(text) if one_command else WRITE_METHOD_RE.search(text, m.end(), m.end() + 200):
                return (one_line(text[max(0, m.start() - 20): m.end() + 60]),
                        "the api-keys endpoint is let through as a GET only")
        return None
    m = other[0]
    path = path_of(m) or " (the path is built at run time)"
    return (one_line(text[max(0, m.start() - 20): m.end() + 60]),
            f"a hand made call to api.supabase.com{path if len(path) < 70 else path[:67] + '...'} with an Authorization header"
            + ("" if one_command else " in the same text"))


def code_findings(text):
    """[(rule, snippet, reason)] in code: inline code, a heredoc that runs,
    or the new text of a code file. Whole-line comments do not count."""
    text = FULL_COMMENT_RE.sub("", text)
    out = []
    for m in KEYCHAIN_CODE_RE.finditer(text):
        if _near(text, m, SUPABASE_RE):
            out.append((RULE_KEYCHAIN, one_line(text[max(0, m.start() - 40): m.end() + 70]),
                        "reads the Supabase CLI item from the macOS keychain"))
            break
    else:
        for m in KEYCHAIN_LIB_RE.finditer(text):
            if _near(text, m, CLI_SERVICE_RE):
                out.append((RULE_KEYCHAIN, one_line(text[max(0, m.start() - 40): m.end() + 70]),
                            "reads the Supabase CLI item through a keychain library"))
                break
    m = TOKEN_FILE_RE.search(text)
    if m:
        out.append((RULE_FILE, one_line(text[max(0, m.start() - 40): m.end() + 30]),
                    "reads the Supabase CLI token file, ~/.supabase/access-token"))
    api = api_finding(text, host_re=API_CODE_RE)
    if api:
        out.append((RULE_API,) + api)
    return out


# ---------------------------------------------------------------------------
# file scope
# ---------------------------------------------------------------------------

def resolve(path, cwd):
    p = re.sub(r"^\$\{?HOME\}?", HOME, str(path).strip())
    p = os.path.expanduser(p)
    if not os.path.isabs(p):
        p = os.path.join(cwd or os.getcwd(), p)
    try:
        return os.path.realpath(p)
    except (OSError, ValueError):
        return os.path.normpath(p)


def find_repo(real):
    d = os.path.dirname(real)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def is_code_file(real, content):
    ext = os.path.splitext(real)[1].lower()
    if ext in CODE_SUFFIXES:
        return True
    if ext:
        return False
    head = (content or "").lstrip("﻿")[:200]
    if not head.startswith("#!"):
        try:
            with open(real, "r", errors="replace") as fh:
                head = fh.read(200)
        except OSError:
            head = ""
    return bool(SHEBANG_RE.match(head))


def file_scope(path, cwd, content, rule):
    """'skip' (not code, or this hook) | 'warn' | 'block' for one rule."""
    real = resolve(path, cwd)
    if real in EXEMPT:
        return "skip"
    if "$" in real and not os.path.splitext(real)[1]:
        return "block"  # an unresolved variable: the target cannot be known
    if not is_code_file(real, content):
        return "skip"
    root = find_repo(real)
    if root is None:
        return "block"
    parts = os.path.relpath(real, root).split(os.sep)
    dirs = {d.lower() for d in parts[:-1]}
    if rule == RULE_API:
        return "block" if dirs & LOOSE_SCRATCH else "warn"
    if dirs & STRICT_SCRATCH:
        return "block"
    if len(parts) > 1 and (parts[0] in SOURCE_TOP or parts[:2] == ["supabase", "functions"]):
        return "warn"
    return "block"


class Findings:
    def __init__(self):
        self.blocks, self.warns = [], []

    def add(self, where, found, scope_of=None):
        for rule, snippet, reason in found:
            scope = scope_of(rule) if scope_of else "block"
            if scope == "skip":
                continue
            (self.blocks if scope == "block" else self.warns).append((where, rule, snippet, reason))


# ---------------------------------------------------------------------------
# Bash
# ---------------------------------------------------------------------------

_TOK = {}


def tokenizer():
    """unattended-write-guard.py as a module, for its shell tokenizer."""
    if "g" not in _TOK:
        g = None
        for d in (HERE, os.path.join(HOME, ".claude/hooks")):
            p = os.path.join(d, "unattended-write-guard.py")
            if os.path.isfile(p):
                try:
                    spec = importlib.util.spec_from_file_location("uwg_for_token_guard", p)
                    g = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(g)
                    if not all(callable(getattr(g, n, None)) for n in ("_scan", "_simple_commands", "_argv")):
                        g = None
                except Exception:
                    g = None
                if g is not None:
                    break
        _TOK["g"] = g
    return _TOK["g"]


def _fallback_segments(command):
    """No tokenizer: split each line on ; & | ( ), quote aware. Heredoc bodies
    come through as lines of their own, so this over-reads, never under-reads."""
    for line in command.splitlines():
        try:
            lex = shlex.shlex(line, posix=True, punctuation_chars=True)
            lex.whitespace_split = True
            toks = list(lex)
        except ValueError:
            toks = line.split()
        seg = []
        for t in toks + [";"]:
            if t and all(ch in "();<>|&" for ch in t):
                while seg and re.match(r"^[A-Za-z_]\w*=", seg[0]):
                    seg = seg[1:]
                if seg:
                    yield seg, [], [], [], {}
                seg = []
            else:
                seg.append(t)


def segments(command, depth=0):
    """(words, stdin bodies, output targets, input targets, NAME=value env) per
    simple command, shells and $( ) recursed."""
    if not isinstance(command, str) or not command.strip() or depth > MAX_DEPTH:
        return
    g = tokenizer()
    if g is None:
        yield from _fallback_segments(command)
        return
    subs = []
    for cmd in g._simple_commands(g._scan(command, subs)):
        argv, env = g._argv(cmd["words"])
        words = [w for w, _ in argv]
        env = env if isinstance(env, dict) else {}
        redirs = cmd.get("redirs") or []
        if not words:
            if env:
                yield [], [], [], [], env
            # $(< file) is `cat file`: no command word, only the redirect
            only_in = [t[2] for t in redirs if len(t) > 2 and t[0] == "redir" and t[1] == "<"]
            if only_in:
                yield ["cat"], [], [], only_in, {}
            continue
        bodies = [t[2] for t in redirs if len(t) > 2 and t[0] in ("heredoc", "herestr")]
        outs = [t[2] for t in redirs if len(t) > 2 and t[0] == "redir" and t[1] in OUT_REDIRS]
        ins = [t[2] for t in redirs if len(t) > 2 and t[0] == "redir" and t[1] == "<"]
        yield words, bodies, outs, ins, env
        prog = os.path.basename(words[0])
        if prog in SHELLS:
            code = None
            for k in range(1, len(words)):
                a = words[k]
                if a.startswith("-") and not a.startswith("--") and "c" in a[1:]:
                    code = words[k + 1] if k + 1 < len(words) else ""
                    break
            if code is not None:
                yield from segments(code, depth + 1)
            else:
                for b in bodies:
                    yield from segments(b, depth + 1)
        elif prog == "eval":
            yield from segments(" ".join(words[1:]), depth + 1)
        elif prog == "ssh":
            rest = [w for w in words[1:] if not w.startswith("-")]
            if len(rest) > 1:
                yield from segments(" ".join(rest[1:]), depth + 1)
    for inner in subs:
        yield from segments(inner, depth + 1)


def expand(word, env):
    """$NAME filled in from this call's own literal assignments
    (API=https://api.supabase.com/v1/projects/$REF; curl "$API/database/query").
    A value that is itself a command substitution stays a name: SECRET=$(curl
    ... api-keys) pasted into the next curl made the login recipe look like
    a write to the Management API."""
    env = {k: v for k, v in env.items() if "$(" not in str(v) and "`" not in str(v)}
    for _ in range(3):
        new = SHELL_VAR_RE.sub(lambda m: str(env.get(m.group(1) or m.group(2), m.group(0))), word)
        if new == word:
            break
        word = new
    return word


def runner_code(prog, args, bodies):
    """The code this interpreter runs from its own command line or stdin, or
    None when it runs a script file (whose arguments are data)."""
    key = "python" if PY_RE.match(prog) else prog
    if key not in RUNNER_CODE_FLAGS:
        return None
    flags, out, i = RUNNER_CODE_FLAGS[key], [], 0
    while i < len(args):
        a = args[i]
        if a in flags and i + 1 < len(args):
            out.append(args[i + 1])
            i += 2
            continue
        if a.startswith("--eval="):
            out.append(a[len("--eval="):])
        elif a == "-":
            return "\n".join(out + list(bodies))
        elif key == "python" and a == "-m":
            return "\n".join(out) or None
        elif a in RUNNER_VALUE_FLAGS:
            i += 2
            continue
        elif a == "run" and key in ("deno", "bun"):
            pass
        elif not a.startswith("-"):
            return "\n".join(out) or None  # a script: its argv and stdin are data
        i += 1
    return "\n".join(out + list(bodies))


def analyze_bash(command, cwd, out):
    shell_env, prev = {"HOME": HOME}, None
    try:
        segs = list(segments(command))
    except Exception:
        segs = list(_fallback_segments(command))
    for words, bodies, outs, ins, env in segs:
        if not words or words[0] == "export":
            for w in words[1:]:
                k, eq, v = w.partition("=")
                if eq and re.fullmatch(r"[A-Za-z_]\w*", k):
                    shell_env[k] = v
            shell_env.update(env)
            continue
        env = {**shell_env, **env}
        prog = os.path.basename(words[0])
        args = [expand(w, env) for w in words[1:]]
        joined = " ".join(args)
        was, prev = prev, (prog, bodies, joined)

        # rule 1, the command itself. The item is named in its own arguments, or
        # the name reaches it from outside (a loop variable, xargs {}) in a
        # command that spells out "Supabase CLI". Another item named as a
        # literal (-s "Claude Code-credentials") is none of this hook's business.
        if prog == "security" and any(KEYCHAIN_CMD_RE.fullmatch(a) for a in args):
            named = [args[k + 1] for k, a in enumerate(args[:-1]) if a in ("-s", "-l")]
            unresolved = not named or any("$" in v or "{}" in v for v in named)
            if SUPABASE_RE.search(joined) or (unresolved and CLI_SERVICE_RE.search(command)):
                out.add("Bash", [(RULE_KEYCHAIN, one_line("security " + joined),
                                  "reads the Supabase CLI item from the macOS keychain")])
                continue
        # rule 2, the command itself: a token file operand or a `<` redirect
        file_args = args
        if prog in SEARCH:
            pos = [a for a in args if not a.startswith("-")]
            file_args = pos[1:]  # the first positional is the pattern
        elif prog in PROSE or prog in METADATA:
            file_args = []
        ins = [expand(t, env) for t in ins]
        if any(TOKEN_FILE_RE.search(a) and " " not in a.strip() for a in file_args + ins):
            out.add("Bash", [(RULE_FILE, one_line(f"{prog} {joined}"),
                              "reads the Supabase CLI token file, ~/.supabase/access-token")])
            continue
        # rule 3, the command itself
        if prog in NET_TOOLS:
            api = api_finding(joined, one_command=True)
            if api:
                out.add("Bash", [(RULE_API,) + api])
            continue
        if prog in SEARCH or prog in PROSE and not outs:
            continue

        # text written to a file: judged by the file it goes to
        targets = [expand(t, env) for t in outs]
        if prog == "tee":
            targets += [a for a in args if not a.startswith("-")]
        if prog in WRITERS and targets:
            text = "\n".join(bodies) if bodies and prog in ("cat", "tee") else joined
            found = code_findings(text)
            for t in targets:
                out.add(f"Bash, written to {t}", found, lambda rule, t=t: file_scope(t, cwd, text, rule))
            continue
        if prog == "sed" and any(a == "-i" or a.startswith("-i") for a in args):
            found = code_findings(joined)
            files = [a for a in args if not a.startswith("-") and os.path.splitext(a)[1]]
            for t in files[-1:] or ["(sed -i)"]:
                out.add(f"Bash, sed -i on {t}", found,
                        (lambda rule, t=t: file_scope(t, cwd, joined, rule)) if files else None)
            continue

        # code that runs now
        code = runner_code(prog, args, bodies)
        if code is not None and not code.strip() and was and was[0] in ("cat", "echo", "printf"):
            code = "\n".join(was[1]) or was[2]  # cat <<EOF | node, echo '...' | python3
        if code:
            out.add(f"Bash, {prog} inline code", code_findings(code))


# ---------------------------------------------------------------------------
# messages
# ---------------------------------------------------------------------------

WHY = (
    "Why: the Supabase CLI token and the Management API reach every project on the\n"
    "account, and nobody handed them to this session. The global rules call an access\n"
    "token of that kind in a Bash command a security bug, even for a read."
)
ROUTES = (
    "Approved routes (memory: subagents-lack-supabase-mcp.md):\n"
    "  Delta Agents: the read only session pooler, SUPABASE_SESSION_POOLER_URL from the repo .env with the repo's pg client (read only session, SELECT only, the URL never printed).\n"
    "  Operator Base: no route for a subagent. Hand the check back to the main session or the bg worker, which has the Supabase MCP, and say so in your verifier block."
)
ALSO = (
    "A worker or a main session has the MCP: mcp__supabase__execute_sql, query_logs,\n"
    "get_edge_function (the pull-back of a deployed function). The Supabase CLI itself\n"
    "is allowed. A VERIFY.md that names the keychain or the Management API as a proof\n"
    "route is out of date: report it as a VERIFY.md gap, do not follow it.\n"
    "If this text only MENTIONS the route: searches (grep, rg, git) and prose (echo, a\n"
    ".md file) are not checked. To change prose that quotes the route (a VERIFY.md, a\n"
    "memory note), use the Edit tool: a Bash heredoc or an inline script that carries\n"
    "the text is read as code. There is no override; do not reword the call to get\n"
    "past this guard."
)


def block_message(items):
    rules = list(dict.fromkeys(i[1] for i in items))
    lines = [f"BLOCKED (supabase-token-guard): {', '.join(rules)}.", ""]
    for where, _rule, snippet, reason in items[:6]:
        lines.append(f"  - {where}: {snippet}")
        lines.append(f"    {reason}")
    if len(items) > 6:
        lines.append(f"  - ... and {len(items) - 6} more")
    lines += ["", WHY, "", ROUTES, "", ALSO]
    return "\n".join(lines) + "\n"


def warn_context(items):
    lines = ["supabase-token-guard (warning only, repository source): this text names a route the guard blocks in scratch code:"]
    for where, _rule, snippet, reason in items[:6]:
        lines.append(f"  - {where}: {snippet} ({reason})")
    lines.append(
        "Committed code may call the Management API with a token its caller hands it. If this code"
        " runs as a rig, a verifier script or a one time check, do not read the Supabase CLI token"
        " and do not call api.supabase.com by hand: use the read only pooler (Delta) or hand the"
        " check to a session with the Supabase MCP (Operator Base)."
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# entry
# ---------------------------------------------------------------------------

def written_text(ti):
    chunks = []
    for field in ("content", "new_string", "new_source"):
        val = ti.get(field)
        if isinstance(val, str):
            chunks.append(val)
    for e in ti.get("edits") or []:
        if isinstance(e, dict) and isinstance(e.get("new_string"), str):
            chunks.append(e["new_string"])
    return "\n".join(chunks)


def decide(payload):
    """(exit_code, stderr, stdout)."""
    if not isinstance(payload, dict):
        return 0, "", ""
    tool = payload.get("tool_name")
    ti = payload.get("tool_input")
    if not isinstance(ti, dict):
        return 0, "", ""
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else os.getcwd()
    out = Findings()

    if tool == "Bash":
        cmd = ti.get("command")
        if not isinstance(cmd, str) or not RAW_TRIGGER_RE.search(cmd):
            return 0, "", ""
        analyze_bash(cmd, cwd, out)
    elif tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = ti.get("file_path") or ti.get("notebook_path") or ""
        if not isinstance(path, str) or not path:
            return 0, "", ""
        body = written_text(ti)
        if not RAW_TRIGGER_RE.search(body):
            return 0, "", ""
        content = ti.get("content") if isinstance(ti.get("content"), str) else body
        out.add(f"{tool} {path}", code_findings(body), lambda rule: file_scope(path, cwd, content, rule))
    else:
        return 0, "", ""

    if out.blocks:
        return 2, block_message(out.blocks), ""
    if out.warns:
        ctx = {"hookSpecificOutput": {
            # No permissionDecision: a warn-only hook must not approve the call
            # on the permission system's behalf.
            "hookEventName": "PreToolUse",
            "additionalContext": warn_context(out.warns),
        }}
        return 0, "", json.dumps(ctx)
    return 0, "", ""


def main():
    raw = sys.stdin.read()
    if not raw.strip() or not RAW_TRIGGER_RE.search(raw):
        return 0
    try:
        payload = json.loads(raw)
    except Exception:
        return 0
    code, err, stdout = decide(payload)
    if err:
        sys.stderr.write(err)
        sys.stderr.flush()
    if stdout:
        print(stdout, flush=True)
    return code


if __name__ == "__main__":
    # Fail-open contract: this runs before every Bash, Write and Edit call.
    # Any error exits 0; only a deliberate block exits 2.
    try:
        rc = main()
    except BaseException:
        rc = 0
    sys.exit(2 if rc == 2 else 0)
