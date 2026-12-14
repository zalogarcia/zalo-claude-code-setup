#!/usr/bin/env python3
"""
PreToolUse guard: agent-initiated package installs.

Why this exists
---------------
npm supply chain attacks publish a poisoned version with a `preinstall` script
that runs during `npm install` and harvests tokens, keys and .env files.
Detection usually comes within hours or days of publish, which is exactly the
window a cooldown closes. An agent that runs unattended on a machine with live
credentials should not be the one that installs a version published an hour ago.
Every Bash tool call is agent-initiated, so this guard gates all of them, and
you stay completely free in your own terminal.

Division of labour with ~/.npmrc
-------------------------------
`min-release-age=7` in ~/.npmrc covers the WHOLE dependency tree, transitive
deps included, but it needs npm >= 11.10.0; older versions ignore the key
silently. This hook enforces the same 7-day cooldown for direct installs, over
the live registry. With a new npm the two overlap, deliberately.

What it BLOCKS
--------------
1. Installing a named package that is not already a dependency of the repo
   being worked in. Adding a dependency is a decision, not a mechanical step.
2. Installing a named package whose resolved version is younger than 7 days,
   even when it IS already a dependency.
3. Bare `npm install` in a repo that has a lockfile -> must be `npm ci`, which
   installs exactly the lockfile and cannot pull a new version through a caret
   range.
4. Global installs (`-g` / `--global`): system-wide, needs a human.
5. Anything that weakens the protections: `--min-release-age` below 7,
   `--ignore-scripts=false`, `npm config set min-release-age <7`.
6. yarn add / pnpm add / bun add equivalents.

What it ALLOWS
--------------
`npm ci` (any flags), `npm run|test|rebuild|ls|view|outdated|audit|why`,
bare `npm install` where no lockfile exists yet, re-installing an existing
dependency that has cleared the cooldown, and every non-install command.

Not covered, on purpose: `npx <pkg>` downloads and executes in one step and is
not gated here, because `npx tsx` or `npx playwright` are everyday commands.

There is no in-band override. If you want a package installed, install it in
your own terminal. An agent that hits this guard reports the block.

Exit 0 = allow. Exit 2 = block (stderr is shown to Claude).
Tests: python3 ~/.claude/hooks/npm-install-guard.test.py
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from urllib.parse import quote

COOLDOWN_DAYS = 7
REGISTRY = "https://registry.npmjs.org"
NET_TIMEOUT = 6

# Subcommands that add/resolve packages from the registry.
INSTALL_VERBS = {
    "npm": {"install", "i", "add", "in", "ins", "isnt", "isntall", "install-test", "it"},
    "yarn": {"add", "install"},
    "pnpm": {"add", "install", "i"},
    "bun": {"add", "install"},
}
# Subcommands that are safe: they never resolve a NEW version from the registry.
SAFE_VERBS = {
    "ci",
    "run",
    "run-script",
    "test",
    "start",
    "rebuild",
    "ls",
    "list",
    "view",
    "info",
    "outdated",
    "audit",
    "why",
    "exec",
    "link",
    "pack",
    "version",
    "publish",
    "whoami",
    "ping",
    "dedupe",
    "prune",
    "uninstall",
    "remove",
    "rm",
    "un",
}

OPERATORS = {"&&", "||", ";", "|", "&", "\n"}
# Markers around the segments of a `bash -c "..."`: a cd in there does not change the outer shell.
SUBSHELL_START, SUBSHELL_END = "\0subshell-start", "\0subshell-end"
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}

HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def strip_heredocs(command: str) -> str:
    """Remove heredoc BODIES before parsing.

    Writing a brief or a doc that CONTAINS the text `npm install foo` is not
    installing anything, but shlex would happily tokenise the heredoc body and
    read it as a command. The
    body is dropped and only the surrounding command is parsed.
    """
    lines = command.splitlines()
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        m = HEREDOC_RE.search(line)
        i += 1
        if not m:
            continue
        delim = m.group(2)
        while i < len(lines) and lines[i].strip() != delim:
            i += 1
        if i < len(lines):
            i += 1  # consume the terminator too
    return "\n".join(out)


def segments(command: str, _depth: int = 0):
    """Split a shell command into candidate sub-commands, as TOKEN LISTS.

    Tokenising BEFORE splitting is the whole point. An earlier version split
    the raw text on `&&|;|` first, which tore quoted strings apart: a perfectly
    innocent

        grep -h "npm install\\|npm i " file

    was cut at the `\\|` inside the quotes and the fragment `npm i " file` read
    as an install of a package literally named `"`. That is the failure mode
    that teaches agents to route around a guard instead of reporting it, so it
    matters more than it looks. shlex keeps a quoted string as ONE token, so
    text that merely MENTIONS an install command is never mistaken for one.

    `punctuation_chars=True` makes `;`, `|`, `&&` separate tokens even when not
    space-padded (`echo hi;npm install x`).

    Also unwraps `bash -c "..."` one level — the obvious smuggling route.
    """
    out = []
    for line in strip_heredocs(command).splitlines():
        # Newlines must be split BEFORE tokenising: shlex treats "\n" as plain
        # whitespace, so `echo hi\nnpm install evil` would collapse into one
        # segment starting with `echo` and sail straight past this guard.
        if not line.strip():
            continue
        try:
            lex = shlex.shlex(line, posix=True, punctuation_chars=True)
            lex.whitespace_split = True
            tokens = list(lex)
        except ValueError:
            # Unbalanced quotes: fall back to a naive split rather than
            # allowing the line through unexamined.
            tokens = line.split()

        cur = []
        for tok in tokens:
            if tok in OPERATORS:
                if cur:
                    out.append(cur)
                    cur = []
            else:
                cur.append(tok)
        if cur:
            out.append(cur)

    if _depth < 2:  # unwrap `bash -c "..."` in place, so order (and so cd tracking) is kept
        nested = []
        for seg in out:
            nested.append(seg)
            if (
                len(seg) >= 3
                and os.path.basename(seg[0]) in SHELLS
                and seg[1].startswith("-")
                and "c" in seg[1]
            ):
                nested.append([SUBSHELL_START])
                nested.extend(segments(seg[2], _depth + 1))
                nested.append([SUBSHELL_END])
        out = nested
    return out


def find_package_json(start: str):
    """Walk up from `start` looking for a package.json (max 4 levels)."""
    cur = os.path.abspath(start or ".")
    for _ in range(4):
        candidate = os.path.join(cur, "package.json")
        if os.path.isfile(candidate):
            return candidate
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def existing_deps(cwd: str):
    """Every dependency name already declared in the nearest package.json."""
    pj = find_package_json(cwd)
    if not pj:
        return set(), None
    try:
        with open(pj) as fh:
            data = json.load(fh)
    except Exception:
        return set(), pj
    names = set()
    for field in (
        "dependencies",
        "devDependencies",
        "peerDependencies",
        "optionalDependencies",
    ):
        names.update((data.get(field) or {}).keys())
    return names, pj


def has_lockfile(cwd: str):
    pj = find_package_json(cwd)
    if not pj:
        return False
    root = os.path.dirname(pj)
    return any(
        os.path.isfile(os.path.join(root, f))
        for f in ("package-lock.json", "npm-shrinkwrap.json")
    )


def split_spec(spec: str):
    """'foo@1.2.3' -> ('foo','1.2.3'); '@scope/foo@1.2.3' -> ('@scope/foo','1.2.3')."""
    if spec.startswith("@"):
        at = spec.find("@", 1)
        if at == -1:
            return spec, None
        return spec[:at], spec[at + 1 :] or None
    name, _, version = spec.partition("@")
    return name, version or None


def age_days(name: str, version: str | None):
    """Days since `version` (or dist-tags.latest) was published. None = unknown.

    Shells out to curl rather than urllib on purpose: the system python
    has no usable CA bundle (`CERTIFICATE_VERIFY_FAILED` on every https call),
    which made urllib return None for every package and — because this guard
    fails closed — would have blocked every install on the machine. curl works.
    """
    import datetime
    import subprocess

    url = f"{REGISTRY}/{quote(name, safe='@/')}"
    try:
        proc = subprocess.run(
            ["curl", "-sSf", "--max-time", str(NET_TIMEOUT), url],
            capture_output=True,
            timeout=NET_TIMEOUT + 4,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None, None
        meta = json.loads(proc.stdout)
    except Exception:
        return None, None
    times = meta.get("time") or {}
    tags = meta.get("dist-tags") or {}
    if version and version in times:
        resolved = version
    elif version and version in tags:  # a tag such as `beta` or `canary`
        resolved = tags[version]
    elif not version:
        resolved = tags.get("latest")
    else:  # a range such as ^1 or 1.x: the version npm picks is not known here, so fail closed
        return None, version
    stamp = times.get(resolved)
    if not stamp:
        return None, resolved
    try:
        published = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except Exception:
        return None, resolved
    now = datetime.datetime.now(datetime.timezone.utc)
    return (now - published).total_seconds() / 86400.0, resolved


# Options that take a value as the NEXT token, per tool. Their value must not be
# read as the subcommand (`npm --prefix web install x`), and the ones in DIR_OPTS
# move the project the install lands in.
VALUE_OPTS = {
    "npm": {"--prefix", "-C", "--workspace", "-w", "--registry", "--cache", "--userconfig",
            "--globalconfig", "--tag", "--loglevel", "--location", "--min-release-age",
            "--omit", "--include", "--install-strategy"},
    "yarn": {"--cwd", "--registry", "--cache-folder", "--modules-folder", "--network-timeout"},
    "pnpm": {"-C", "--dir", "--filter", "-F", "--registry", "--store-dir", "--reporter"},
    "bun": {"--cwd", "--registry", "--cache-dir", "-c", "--config"},
}
DIR_OPTS = {"--prefix", "-C", "--cwd", "--dir"}


def parse_args(binary: str, rest: list, cwd: str):
    """Split the tokens after the binary into (flags, positional args, project dir)."""
    flags, args, where = [], [], cwd
    takes = VALUE_OPTS.get(binary, set())
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok.startswith("-"):
            name, eq, val = tok.partition("=")
            boolean_value = name == "--ignore-scripts" and i + 1 < len(rest) and rest[i + 1].lower() in (
                "true", "false", "0", "1", "yes", "no")
            if not eq and (name in takes or boolean_value) and i + 1 < len(rest):
                i += 1
                val = rest[i]
                tok = f"{name}={val}"
            flags.append(tok)
            if name in DIR_OPTS and val:
                where = os.path.normpath(os.path.join(where, os.path.expanduser(val)))
        else:
            args.append(tok)
        i += 1
    return flags, args, where


def change_dir(state: dict, tokens: list) -> None:
    """Follow cd, pushd and popd so later segments are checked in the right project.

    state holds cwd, prev (for `cd -`) and stack (for pushd and popd).
    """
    verb, args = os.path.basename(tokens[0]), tokens[1:]
    while args and args[0] in ("-P", "-L", "-e", "-@", "--"):
        args = args[1:]
    cwd = state["cwd"]
    if verb == "popd":
        if state["stack"]:
            state["prev"], state["cwd"] = cwd, state["stack"].pop()
        return
    if not args:
        if verb == "pushd":
            return  # swapping the top two entries: rare, leave the directory as it is
        target = os.path.expanduser("~")
    elif args[0] == "-" and verb == "cd":
        state["prev"], state["cwd"] = cwd, state["prev"]
        return
    elif args[0].startswith(("-", "+")):
        return  # an option or stack index this guard does not model: keep the directory
    else:
        target = os.path.normpath(os.path.join(cwd, os.path.expanduser(args[0])))
    if verb == "pushd":
        state["stack"].append(cwd)
    state["prev"], state["cwd"] = cwd, target


HEADER = "BLOCKED (npm-install-guard): "
FOOTER = (
    "\nThere is no in-band override. If this package genuinely needs to be\n"
    "added, say so and let the user run it in their own terminal. Do not rewrite the\n"
    "command to get around this guard — report the block instead.\n"
)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0  # never block on a malformed payload

    if payload.get("tool_name") != "Bash":
        return 0

    tool_input = payload.get("tool_input") or {}
    command = str(tool_input.get("command") or "")
    if not command.strip():
        return 0
    state = {"cwd": payload.get("cwd") or os.getcwd(), "stack": []}
    state["prev"] = state["cwd"]

    saved = []
    for tokens in segments(command):
        if not tokens:
            continue
        if tokens == [SUBSHELL_START]:
            saved.append(dict(state, stack=list(state["stack"])))
            continue
        if tokens == [SUBSHELL_END]:
            if saved:
                state = saved.pop()
            continue
        seg = " ".join(tokens)

        # Strip a leading env-var assignment prefix (FOO=bar npm install ...), and
        # read npm's own config variables as the flags they stand for.
        idx, env_flags = 0, []
        while idx < len(tokens) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[idx]):
            name, _, val = tokens[idx].partition("=")
            if name.lower().startswith("npm_config_"):
                env_flags.append("--" + name[len("npm_config_"):].lower().replace("_", "-") + "=" + val)
            idx += 1
        tokens = tokens[idx:]
        if not tokens:
            continue

        binary = os.path.basename(tokens[0])
        if binary in ("cd", "pushd", "popd"):
            change_dir(state, tokens)
            continue
        cwd = state["cwd"]
        if binary not in INSTALL_VERBS:
            continue
        rest = tokens[1:]
        if not rest:
            continue

        flags, args, where = parse_args(binary, rest, cwd)
        flags = env_flags + flags
        verb = args[0] if args else ""

        # --- weakening flags, on every subcommand (`npm ci` included) ------
        joined = " ".join(flags)
        if re.search(r"--ignore-scripts=(false|0|no|)(?=\s|$)|--no-ignore-scripts\b", joined):
            sys.stderr.write(
                f"{HEADER}--ignore-scripts=false re-enables install scripts.\n\n"
                f"  {seg}\n\n"
                "Most npm compromises run entirely through a `preinstall`\n"
                "script. Do not turn that surface back on.\n" + FOOTER
            )
            return 2
        ages = re.findall(r"--min-release-age=(\S*)", joined)
        if any(not (a.isdigit() and int(a) >= COOLDOWN_DAYS) for a in ages):
            sys.stderr.write(
                f"{HEADER}--min-release-age below the {COOLDOWN_DAYS}-day floor.\n\n"
                f"  {seg}\n" + FOOTER
            )
            return 2

        # `npm config set min-release-age <N>` (or `key=N`): never lower the floor.
        if binary == "npm" and verb in ("config", "c") and len(args) > 2 and args[1] in ("delete", "rm", "del"):
            if any(a.replace("_", "-").lower() in ("min-release-age", "ignore-scripts") for a in args[2:]):
                sys.stderr.write(f"{HEADER}removing an install protection from the npm config.\n\n  {seg}\n" + FOOTER)
                return 2
            continue
        if binary == "npm" and (verb == "set" or (verb in ("config", "c") and len(args) > 1 and args[1] == "set")):
            if verb == "set":  # `npm set` is an alias of `npm config set`
                args = ["config"] + args
            pairs = []
            rest_args = args[2:]
            j = 0
            while j < len(rest_args):
                key, eq, val = rest_args[j].partition("=")
                if not eq:
                    val = rest_args[j + 1] if j + 1 < len(rest_args) else ""
                    j += 1
                pairs.append((key, val))
                j += 1
            for key, val in pairs:
                key = key.replace("_", "-").lower()
                if key in ("min-release-age", "minimumreleaseage") and not (
                    val.isdigit() and int(val) >= COOLDOWN_DAYS
                ):
                    sys.stderr.write(
                        f"{HEADER}lowering the install cooldown.\n\n"
                        f"  {seg}\n\n"
                        f"min-release-age is the 7-day floor that keeps this machine from being\n"
                        f"the first to install a fresh compromise. Keep it set in ~/.npmrc.\n" + FOOTER
                    )
                    return 2
                if key == "ignore-scripts" and val.lower() in ("false", "0", "no", ""):
                    sys.stderr.write(
                        f"{HEADER}turning install scripts back on.\n\n  {seg}\n" + FOOTER
                    )
                    return 2
            continue

        if verb not in INSTALL_VERBS[binary]:
            continue

        # --- global installs ---------------------------------------------
        if any(f in ("-g", "--global", "--global=true", "--location=global") for f in flags):
            sys.stderr.write(
                f"{HEADER}global install.\n\n"
                f"  {seg}\n\n"
                "A -g install changes the whole machine, outside any repo or\n"
                "lockfile, and usually needs sudo anyway.\n" + FOOTER
            )
            return 2

        packages = args[1:]

        # --- bare install: must be `npm ci` when a lockfile exists ---------
        if not packages:
            if binary == "npm" and has_lockfile(where):
                sys.stderr.write(
                    f"{HEADER}bare `npm install` where a lockfile exists.\n\n"
                    f"  {seg}\n\n"
                    "`npm install` re-resolves caret ranges and can silently pull a\n"
                    "newly published version into the tree, which is\n"
                    "how npm worms spread. `npm ci` installs the\n"
                    "lockfile verbatim and cannot.\n\n"
                    "Use instead:\n"
                    "  npm ci\n" + FOOTER
                )
                return 2
            continue

        # --- named packages ------------------------------------------------
        deps, pj = existing_deps(where)
        for spec in packages:
            name, version = split_spec(spec)
            if not name:
                continue

            if name not in deps:
                where = pj or "(no package.json found)"
                sys.stderr.write(
                    f"{HEADER}adding a NEW dependency.\n\n"
                    f"  {seg}\n"
                    f"  package: {name}\n"
                    f"  not declared in: {where}\n\n"
                    "Adding a dependency is a decision, not a mechanical step, and\n"
                    "unattended installs are the exposure this guard exists for:\n"
                    "a typosquat or a compromised publish runs its preinstall\n"
                    "script on a machine that holds live credentials.\n\n"
                    "Prefer finishing the task without the dependency. If it is\n"
                    "genuinely required, say which package and why.\n" + FOOTER
                )
                return 2

            days, resolved = age_days(name, version)
            if days is None:
                sys.stderr.write(
                    f"{HEADER}could not verify publish age for {name}.\n\n"
                    f"  {seg}\n\n"
                    f"The registry lookup failed, returned no timestamp, or the version is a\n"
                    f"range, so the {COOLDOWN_DAYS}-day cooldown cannot be confirmed. Pin an\n"
                    "exact version. This guard fails closed on purpose.\n" + FOOTER
                )
                return 2
            if days < COOLDOWN_DAYS:
                sys.stderr.write(
                    f"{HEADER}{name}@{resolved} is {days:.1f} days old.\n\n"
                    f"  {seg}\n\n"
                    f"The {COOLDOWN_DAYS}-day cooldown is not met. Malicious publishes are\n"
                    "typically caught within hours; waiting the window out means this\n"
                    "machine is never the one that installs a compromise first.\n\n"
                    f"Pin a version older than {COOLDOWN_DAYS} days, or wait.\n" + FOOTER
                )
                return 2

    return 0


if __name__ == "__main__":
    sys.exit(main())
