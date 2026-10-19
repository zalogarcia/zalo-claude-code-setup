#!/usr/bin/env python3
"""PreToolUse Bash: send full test/build gates through the two-slot helper.

Heavy commands: scripts/check.sh; npm/pnpm/yarn/bun test, build, check,
test:run, test:all, test:ci, test:integration, build:all, check:all, gate or
gates; bare vitest/jest/pytest full runs; next/vite/turbo build or full tests.
This includes Operator Base npm run test:run and npm run build, and Delta
scripts/check.sh. A positional test path or -t/-k filter is a narrow run.
Lint, typecheck, ordinary node/git/gh/curl/psql calls do not count. Opaque
script bodies and dynamically constructed command names are not inspected.
Use the existing shell lexer to avoid matching prose or heredoc file writes.
No updatedInput permission assumption: block with a safely quoted command.
Exit 0 on errors; exit 2 only for a recognized unwrapped gate.
"""
import importlib.util
import json
import os
import re
from pathlib import Path
import shlex
import sys

sys.dont_write_bytecode = True
HEAVY = {"test", "build", "check", "test:run", "test:all", "test:ci",
         "test:integration", "build:all", "check:all", "gate", "gates"}
HELPER = str(Path.home() / ".claude/scripts/heavy-slot.py")


class UnsafeWrapper(ValueError):
    pass


def check_wrapper(words, parser, depth):
    args = words[2:]
    if args[:1] == ["--wait"]:
        args = args[2:]
    if args[:1] != ["--"]:
        raise UnsafeWrapper("Use the default machine-wide root and put the foreground command after --.")
    child = args[1:]
    if child and os.path.basename(child[0]) in parser.SHELLS:
        body = parser.shell_c_script(child)
        if body is not None:
            lex = shlex.shlex(body, posix=True, punctuation_chars=True)
            lex.whitespace_split = True
            punctuation = list(lex)
            segments, _ = parser.Lexer(body).lex()
            count = sum(heavy_words(seg, parser, depth + 1) for seg in segments)
            if "&" in punctuation or ("|" in punctuation and count > 1):
                raise UnsafeWrapper("Split parallel/background gates into separate foreground wrapper calls.")


def parser_module():
    spec = importlib.util.spec_from_file_location("heavy_shell", Path(__file__).with_name("pr-assets-guard.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def narrow(args):
    value_flags = {"--config", "-c", "--reporter", "--maxWorkers", "--minWorkers", "--pool", "--outputFile",
                   "--maxForks", "--minForks", "--maxThreads", "--minThreads", "--testTimeout", "--hookTimeout",
                   "--coverage.provider", "--project", "--environment", "--poolOptions.threads.maxThreads",
                   "--poolOptions.forks.maxForks", "--root", "--dir", "--mode"}
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg in {"-t", "--testNamePattern", "-k", "--testPathPattern", "--testPathPatterns", "--runTestsByPath"}:
            return True
        if any(arg.startswith(flag + "=") for flag in ("--testNamePattern", "--testPathPattern", "--testPathPatterns")):
            return True
        if arg in value_flags:
            skip = True
        elif not arg.startswith("-") and re.search(r"\.(?:[cm]?[jt]sx?|py)(?:::[^ ]+)?$", arg):
            # Only an explicit test file proves a narrow run. An unknown
            # option's ordinary value (for example 'unit') is not a file.
            return True
    return False


def heavy_words(words, parser, depth):
    words = parser.command_words(words)
    if not words:
        return False
    base = os.path.basename(words[0])
    if base in {"python", "python3"} and len(words) > 1 and words[1] == HELPER:
        # Only this command is covered. A later unwrapped segment still gets checked.
        check_wrapper(words, parser, depth)
        return False
    if base in parser.SHELLS:
        body = parser.shell_c_script(words)
        if body is not None:
            return detect(body, parser, depth + 1)
        words = [w for w in words[1:] if not w.startswith("-")]
        if not words:
            return False
        base = os.path.basename(words[0])
    if base == "check.sh" and words[0].endswith("scripts/check.sh"):
        return True
    if base in {"npx", "pnpm", "npm", "yarn", "bun"}:
        words = words[1:]
        while words and words[0].startswith("-"):
            option = words.pop(0)
            if option in {"--prefix", "--dir", "-C", "-w", "--workspace", "--filter"} and words:
                words.pop(0)
        if words[:1] in (["run"], ["run-script"], ["exec"]):
            words = words[1:]
        if not words:
            return False
        if words[0] in HEAVY:
            return not (words[0].startswith("test") and narrow(words[1:]))
        base = os.path.basename(words[0])
    if base in {"vitest", "jest", "pytest", "py.test"}:
        return not narrow(words[1:])
    return base in {"vite", "next", "turbo"} and len(words) > 1 and words[1] in {"build", "test"} and not (words[1] == "test" and narrow(words[2:]))


def detect(command, parser=None, depth=0):
    if depth > 8 or not isinstance(command, str):
        return False
    parser = parser or parser_module()
    segments, bodies = parser.Lexer(command).lex()
    return any(heavy_words(seg, parser, depth) for seg in segments) or any(detect(body, parser, depth + 1) for body in bodies)


def main():
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") != "Bash":
            return 0
        command = data.get("tool_input", {}).get("command", "")
        if not detect(command):
            return 0
        wrapped = shlex.join(["python3", HELPER, "--", "/bin/zsh", "-c", command])
        print("BLOCKED (heavy-gate-guard): full test/build gates share two machine-wide slots. "
              "Run one foreground gate per wrapper (split parallel/background gates first). "
              "Re-run with this command:\n" + wrapped, file=sys.stderr)
        return 2
    except UnsafeWrapper as error:
        print(f"BLOCKED (heavy-gate-guard): {error}", file=sys.stderr)
        return 2
    except Exception:
        return 0


if __name__ == "__main__":
    sys.exit(main())
