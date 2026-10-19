#!/usr/bin/env python3
"""Project the Claude Code setup in ~/.claude into Codex CLI's ~/.codex.

ONE source of truth. ~/.claude is it. Everything this script writes under
~/.codex and ~/.agents is generated and disposable: edit the source, re-run,
never hand-edit the projection.

What it generates
-----------------
  agents-md  ~/.codex/AGENTS.md          from codex/AGENTS.delta.md + META_RULE.md
                                         + ~/.claude/CLAUDE.md + ~/dev/CLAUDE.md
  skills     ~/.agents/skills/*          symlinks to ~/.claude/skills/*, plus a
                                         generated SKILL.md per slash command
  hooks      ~/.codex/hooks.json         from ~/.claude/settings.json, with the
                                         Edit/Write/MultiEdit hooks rerouted
                                         through hooks/codex-shim.py
  agents     ~/.codex/agents/*.toml      from ~/.claude/agents/*.md
  mcp        ~/.codex/config.toml        a sentinel-delimited managed block:
                                         project_doc_max_bytes,
                                         check_for_update_on_startup + [mcp_servers.*]

Usage
-----
  codex-sync.py all              regenerate everything
  codex-sync.py check            report drift, write nothing, exit 1 if stale
  codex-sync.py agents-md|skills|hooks|agents|mcp
  codex-sync.py all --if-stale --quiet     the SessionStart self-heal shape
  codex-sync.py --on-edit        reads a Claude PostToolUse payload on stdin and
                                 regenerates only what that file feeds

Idempotent by construction: every write goes through write_if_changed, so a
second run reports zero changes.
"""

import base64
import hashlib
import json
import os
import re
import subprocess
import sys

HOME = os.path.expanduser("~")
CLAUDE = os.path.join(HOME, ".claude")
CODEX = os.path.join(HOME, ".codex")
AGENTS_HOME = os.path.join(HOME, ".agents")
DEV = os.path.join(HOME, "dev")

CLAUDE_JSON = os.path.join(HOME, ".claude.json")
SETTINGS = os.path.join(CLAUDE, "settings.json")
DELTA = os.path.join(CLAUDE, "codex", "AGENTS.delta.md")
META_RULE = os.path.join(CLAUDE, "META_RULE.md")
CLAUDE_MD = os.path.join(CLAUDE, "CLAUDE.md")
DEV_MD = os.path.join(DEV, "CLAUDE.md")
SHIM = os.path.join(CLAUDE, "hooks", "codex-shim.py")

AGENTS_MD_OUT = os.path.join(CODEX, "AGENTS.md")
HOOKS_OUT = os.path.join(CODEX, "hooks.json")
AGENTS_DIR_OUT = os.path.join(CODEX, "agents")
CONFIG_OUT = os.path.join(CODEX, "config.toml")
SKILLS_OUT = os.path.join(AGENTS_HOME, "skills")

BEGIN = "# BEGIN codex-sync (generated, do not edit)"
END = "# END codex-sync"
SENTINEL_KEY = "CODEX-SYNC-SENTINEL"

# Codex has no per-agent tool allowlist and no ToolSearch, so a Claude model pin
# maps to (codex model slug, reasoning effort). ONE table: changing the tiers is
# a one-line edit here and a re-run.
#   fable  -> GPT-6 Astra at the preserved xhigh effort. These are the low-volume,
#             high-leverage thinkers whose single verdict cascades downstream.
#   opus   -> GPT-5.6 Sol at high. The high-volume implement/verify tier, one
#             generation behind the thinkers, which keeps the "the model that
#             verifies is not the model that authored" property the Claude
#             split policy exists for. (Zalo 2026-09-04: 5.6 Sol, not 5.5.)
MODEL_MAP = {
    "fable": ("gpt-6-astra", "xhigh"),
    "opus": ("gpt-5.6-sol", "high"),
}
DEFAULT_MODEL = MODEL_MAP["opus"]

# Claude tools that simply do not exist in Codex.
PATCH_TOOLS = {"Edit", "Write", "MultiEdit"}
# SendMessage resumes or steers a Claude subagent; Codex has no equivalent, and
# the hook wired on it (background-lane-guard, headless warning) belongs to the
# Agent|Task guards that are deliberately not ported (codex/README.md).
AGENT_TOOLS = {"Agent", "Task", "SendMessage"}

# Codex rejects nothing here but warns and clamps; keep the numbers sane.
MAX_HOOK_TIMEOUT = 600

# Skills that make no sense inside Codex.
SKILL_DENYLIST = {"codex"}

# MCP servers that are Claude-only. codex-cu is the ChatGPT app's own Computer
# Use server (cua_repl), which Codex already loads natively from its plugin, so
# a projected copy would duplicate it; matchers aimed at it are dropped too, so
# hooks.json (and the hook trust bound to its hash) does not change for them.
CLAUDE_ONLY_MCP = {"codex-cu"}

# Hook scripts that stay Claude-only, by file name. A new guard that is
# projected adds an entry to hooks.json, and Codex then stops at its hooks
# review panel on the next start until Zalo trusts it (peer-ask exit 5), which
# stalls the unattended codex-bare runs. Register a new guard here first and
# port it later, on a day he can re-trust once.
CLAUDE_ONLY_HOOKS = {"case-collision-guard.py", "pr-assets-guard.py", "supabase-token-guard.py",
                     "agent-model-guard.py", "heavy-gate-guard.py", "relay-claim-guard.py"}

WATCHED_EXACT = {
    os.path.realpath(CLAUDE_MD): ["agents-md"],
    os.path.realpath(DEV_MD): ["agents-md"],
    os.path.realpath(META_RULE): ["agents-md"],
    os.path.realpath(DELTA): ["agents-md"],
    os.path.realpath(SETTINGS): ["hooks"],
    os.path.realpath(CLAUDE_JSON): ["mcp"],
}
WATCHED_DIRS = [
    (os.path.join(CLAUDE, "agents"), ".md", ["agents"]),
    (os.path.join(CLAUDE, "commands"), ".md", ["skills"]),
    (os.path.join(CLAUDE, "skills"), "SKILL.md", ["skills"]),
]

HOOKS_RETRUST_WARNING = (
    "\n!! ~/.codex/hooks.json changed. Codex binds hook trust to the file hash, "
    "so EVERY mirrored guard (gitleaks, money, npm-install, emdash, sql, "
    "edge-deploy, tmux-peer) is now UNTRUSTED and SILENT in Codex until you "
    "re-trust them once: run `codex` interactively and use /hooks."
)

GENERATED_BANNER = (
    "GENERATED by ~/.claude/scripts/codex-sync.py from {sources}.\n"
    "Do NOT edit this file by hand: the next sync overwrites it. Edit the "
    "source, then run: python3 ~/.claude/scripts/codex-sync.py all"
)


# ---------------------------------------------------------------------------
# plumbing
# ---------------------------------------------------------------------------


class Sync:
    def __init__(self, dry=False, quiet=False):
        self.dry = dry
        self.quiet = quiet
        self.changed = []
        self.notes = []
        self.hooks_changed = False

    def say(self, msg):
        if not self.quiet:
            print(msg)

    def note(self, msg):
        self.notes.append(msg)

    def write(self, path, content, mode=None):
        old = None
        if os.path.exists(path) and not os.path.islink(path):
            try:
                with open(path, encoding="utf-8") as f:
                    old = f.read()
            except OSError:
                old = None
        if old == content:
            if mode is not None and not self.dry:
                try:
                    os.chmod(path, mode)
                except OSError:
                    pass
            return False
        self.changed.append(path)
        if self.dry:
            return True
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp.%d" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(content)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
        return True

    def symlink(self, link, target):
        if os.path.islink(link) and os.path.realpath(link) == os.path.realpath(target):
            return False
        self.changed.append(link)
        if self.dry:
            return True
        os.makedirs(os.path.dirname(link), exist_ok=True)
        subprocess.run(["ln", "-sfn", target, link], check=False)
        return True

    def remove(self, path):
        """Unlink a symlink or a file. NEVER recursively delete a directory.

        This generator owns symlinks and generated files, nothing else. It once
        rm -rf'd 11 real skill directories that turned out to be the ORIGINALS
        (~/.claude/skills held symlinks pointing INTO ~/.agents/skills, not
        copies of it), and the content was only recoverable from upstream.
        A projection tool has no business deleting a directory tree.
        """
        if not os.path.lexists(path):
            return False
        if os.path.isdir(path) and not os.path.islink(path):
            self.note("refused to delete the real directory %s (this tool only "
                      "removes symlinks and files it generated)" % path)
            return False
        self.changed.append(path)
        if self.dry:
            return True
        os.unlink(path)
        return True


def read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return default


def frontmatter(text):
    """-> (dict of top-level scalar keys, body). Nested YAML blocks are skipped."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("\n", 1)
    if len(parts) < 2 or parts[0].strip() != "---":
        return {}, text
    rest = parts[1]
    end = rest.find("\n---")
    if end == -1:
        return {}, text
    head = rest[:end]
    body = rest[end + 4:]
    if body.startswith("\n"):
        body = body[1:]
    meta = {}
    for line in head.splitlines():
        if not line.strip() or line.startswith((" ", "\t", "#", "-")):
            continue
        if ":" not in line:
            continue
        k, _, v = line.partition(":")
        v = v.strip()
        if v.startswith("'") and v.endswith("'") and len(v) > 1:
            v = v[1:-1].replace("''", "'")
        elif v.startswith('"') and v.endswith('"') and len(v) > 1:
            v = v[1:-1]
        meta[k.strip()] = v
    return meta, body


def toml_str(s):
    """A TOML basic string."""
    out = s.replace("\\", "\\\\").replace('"', '\\"')
    out = out.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    out = "".join(c if ord(c) >= 0x20 or c in "\n\t" else "\\u%04x" % ord(c) for c in out)
    return '"%s"' % out


def toml_key(k):
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k or "") else toml_str(k)


def toml_multiline(s):
    """A TOML multiline string, literal where possible so backslashes survive."""
    if "'''" not in s and not s.endswith("'"):
        return "'''\n" + s + "'''"
    esc = s.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
    return '"""\n' + esc + '"""'


# ---------------------------------------------------------------------------
# 1. AGENTS.md
# ---------------------------------------------------------------------------

AGENTS_MD_SOURCES = [
    ("the Codex adapter", DELTA),
    ("~/.claude/META_RULE.md", META_RULE),
    ("~/.claude/CLAUDE.md", CLAUDE_MD),
    ("~/dev/CLAUDE.md", DEV_MD),
]


def gen_agents_md(s):
    bodies = []
    names = []
    for label, path in AGENTS_MD_SOURCES:
        body = read(path)
        if not body.strip():
            s.note("agents-md: source missing or empty, skipped: %s" % path)
            continue
        names.append(label)
        bodies.append(body.rstrip("\n"))

    concatenated = "\n\n".join(bodies)
    digest = hashlib.sha256(concatenated.encode("utf-8")).hexdigest()[:12]

    header = [
        "<!--",
        GENERATED_BANNER.format(sources=", ".join(names)),
        "-->",
        "",
    ]
    tail = [
        "",
        "---",
        "",
        "%s: %s" % (SENTINEL_KEY, digest),
        "",
    ]
    content = "\n".join(header) + concatenated + "\n" + "\n".join(tail)
    if s.write(AGENTS_MD_OUT, content):
        s.say("  wrote %s (%d bytes, sentinel %s)" % (AGENTS_MD_OUT, len(content), digest))
    return digest


# ---------------------------------------------------------------------------
# 2. skills
# ---------------------------------------------------------------------------


def command_description(meta, body):
    desc = (meta.get("description") or "").strip()
    if desc:
        return " ".join(desc.split())
    for para in re.split(r"\n\s*\n", body.strip()):
        para = para.strip()
        if not para or para.startswith(("#", "@", "```", "|", "-", "*")):
            continue
        return " ".join(para.split())
    return "Projected from a Claude Code slash command."


INCLUDE_RE = re.compile(r"^@(~?[/\w.\-]+\.md)\s*$", re.M)


def rewrite_command_body(body):
    body = INCLUDE_RE.sub(
        lambda m: "Read %s before proceeding (it is a rule file, not a reference; "
                  "its contents are load-bearing)." % m.group(1),
        body,
    )
    return body.replace("$ARGUMENTS", "the user's request text")


def gen_skills(s):
    claude_skills = os.path.join(CLAUDE, "skills")
    names = sorted(
        d for d in os.listdir(claude_skills)
        if os.path.isdir(os.path.join(claude_skills, d)) and d not in SKILL_DENYLIST
    ) if os.path.isdir(claude_skills) else []

    linked = kept = already = 0
    for name in names:
        src = os.path.join(claude_skills, name)
        dst = os.path.join(SKILLS_OUT, name)

        # Already one file tree. Eleven skills (mediabunny, the remotion set,
        # watch) live physically in ~/.agents/skills and are symlinked INTO
        # ~/.claude/skills, i.e. the reverse of the direction this generator
        # projects. Codex already sees them; linking them back would build a
        # loop and orphan the only copy of the content. Leave them alone.
        if os.path.lexists(dst) and os.path.realpath(src) == os.path.realpath(dst):
            already += 1
            continue

        if os.path.islink(dst):
            if s.symlink(dst, src):
                s.say("  relinked skill %s" % name)
            linked += 1
            continue

        if os.path.isdir(dst):
            # A real directory here is somebody else's data. Report it, never
            # replace it: "identical" is not a licence to delete.
            kept += 1
            diff = subprocess.run(["diff", "-rq", src, dst], capture_output=True, text=True)
            summary = ("identical content" if diff.returncode == 0
                       else " / ".join(diff.stdout.strip().splitlines()[:3]) or "differs")
            s.note("skills: %s already exists as a real directory, left untouched "
                   "(%s vs ~/.claude/skills/%s)" % (dst, summary, name))
            continue

        s.symlink(dst, src)
        linked += 1

    # slash commands become one-file skills
    cmd_dir = os.path.join(CLAUDE, "commands")
    cmds = sorted(f[:-3] for f in os.listdir(cmd_dir) if f.endswith(".md")) \
        if os.path.isdir(cmd_dir) else []
    generated = 0
    for cmd in cmds:
        if cmd in names:
            s.note("skills: command /%s collides with skill %s, command skipped" % (cmd, cmd))
            continue
        raw = read(os.path.join(cmd_dir, cmd + ".md"))
        meta, body = frontmatter(raw)
        desc = command_description(meta, body)
        out = os.path.join(SKILLS_OUT, cmd, "SKILL.md")
        content = (
            "---\n"
            "name: %s\n"
            "description: %s\n"
            "---\n\n"
            "<!--\n%s\n-->\n\n"
            "This skill is the Codex projection of the Claude Code slash command "
            "`/%s`. Invoke it as `$%s`.\n\n"
            "%s\n"
            % (cmd, json.dumps(desc),
               GENERATED_BANNER.format(sources="~/.claude/commands/%s.md" % cmd),
               cmd, cmd, rewrite_command_body(body).strip())
        )
        if s.write(out, content):
            s.say("  wrote command skill %s" % cmd)
        generated += 1

    removed = prune_orphan_skills(s, set(names), set(cmds))
    s.say("  skills: %d symlinked, %d already unified, %d real dirs kept, "
          "%d command skills, %d orphans removed"
          % (linked, already, kept, generated, removed))
    return linked + already + generated


def prune_orphan_skills(s, skill_names, command_names):
    """Delete projections whose source is gone. Deletions must propagate too.

    Without this, renaming a command leaves Codex offering the OLD one with a
    stale body, and `check` still reports "in sync" because it only ever looks
    at sources that still exist. Only two shapes are ever removed, both of
    which this generator created:
      - a symlink pointing into ~/.claude/skills whose target no longer exists
      - a directory holding nothing but a SKILL.md carrying our banner, whose
        source command file is gone
    Anything else is somebody else's data and is left alone.
    """
    if not os.path.isdir(SKILLS_OUT):
        return 0
    claude_skills = os.path.realpath(os.path.join(CLAUDE, "skills"))
    cmd_dir = os.path.join(CLAUDE, "commands")
    removed = 0
    for name in sorted(os.listdir(SKILLS_OUT)):
        path = os.path.join(SKILLS_OUT, name)

        if os.path.islink(path):
            target = os.path.realpath(path)
            if not target.startswith(claude_skills + os.sep):
                continue  # not ours
            if name in skill_names and os.path.exists(target):
                continue
            s.remove(path)
            s.say("  removed orphaned skill symlink %s" % name)
            removed += 1
            continue

        if not os.path.isdir(path):
            continue

        # A REVERSE ORIGINAL: ~/.claude/skills/<name> is a symlink pointing AT
        # this directory, so this is the only physical copy of a real skill
        # (mediabunny, the remotion set, watch). Never a projection, never
        # ours to delete. This exact shape already cost 11 skill directories
        # once; a single stray mention of this script's name inside a
        # SKILL.md must not be enough to lose one.
        claude_side = os.path.join(claude_skills, name)
        if os.path.islink(claude_side) and os.path.realpath(claude_side) == os.path.realpath(path):
            continue

        if name in command_names and os.path.isfile(
                os.path.join(cmd_dir, name + ".md")):
            continue
        entries = os.listdir(path)
        if entries != ["SKILL.md"]:
            continue  # a real skill directory, never ours to delete
        if "codex-sync.py" not in read(os.path.join(path, "SKILL.md")):
            continue  # not generated by us
        s.remove(os.path.join(path, "SKILL.md"))
        if not s.dry:
            try:
                os.rmdir(path)  # only ever succeeds on an EMPTY directory
            except OSError:
                pass
        s.say("  removed orphaned command skill %s" % name)
        removed += 1
    return removed


# ---------------------------------------------------------------------------
# 3. hooks
# ---------------------------------------------------------------------------


def wrap_in_shim(command):
    """Route a Claude Edit/Write/MultiEdit or Stop hook through the shim.

    Plain `-- <cmd>` where the command is shell-safe, base64 where it is not:
    the hooks.json string is handed to a shell, which would otherwise expand a
    wrapped one-liner's $(...) before the shim ever ran.
    """
    if re.fullmatch(r"[\w./~ \-]+", command or ""):
        return "python3 %s -- %s" % (SHIM, command)
    blob = base64.b64encode(command.encode("utf-8")).decode("ascii")
    return "python3 %s --b64 %s" % (SHIM, blob)


def clamp(timeout):
    if not isinstance(timeout, int):
        return None
    return min(timeout, MAX_HOOK_TIMEOUT)


def claude_only_tool(matcher_part):
    """True for a matcher alternative aimed at a CLAUDE_ONLY_MCP server's tools."""
    return any(matcher_part.startswith("mcp__%s__" % n) for n in CLAUDE_ONLY_MCP)


def claude_only_hook(command):
    """True for a hook command that runs one of the CLAUDE_ONLY_HOOKS scripts."""
    return any(os.path.basename(word) in CLAUDE_ONLY_HOOKS for word in command.split())


def gen_hooks(s):
    try:
        settings = json.loads(read(SETTINGS, "{}"))
    except json.JSONDecodeError:
        s.note("hooks: ~/.claude/settings.json does not parse, hooks.json untouched")
        return False
    src = settings.get("hooks") or {}
    out = {}
    dropped = []

    def add(event, entry):
        out.setdefault(event, []).append(entry)

    def hook_entries(hooks, transform=None):
        res = []
        for h in hooks or []:
            if h.get("type") != "command" or not h.get("command"):
                continue
            cmd = h["command"]
            if claude_only_hook(cmd):
                continue
            if transform:
                cmd = transform(cmd)
            item = {"type": "command", "command": cmd}
            t = clamp(h.get("timeout"))
            if t is not None:
                item["timeout"] = t
            res.append(item)
        return res

    for event in ("PreToolUse", "PostToolUse"):
        for entry in src.get(event) or []:
            matcher = entry.get("matcher") or ""
            tools = [t for t in matcher.split("|") if t and not claude_only_tool(t)]
            keep = [t for t in tools if t not in PATCH_TOOLS and t not in AGENT_TOOLS]
            patchy = [t for t in tools if t in PATCH_TOOLS]
            agenty = [t for t in tools if t in AGENT_TOOLS]

            if keep and hook_entries(entry["hooks"]):
                add(event, {"matcher": "|".join(keep), "hooks": hook_entries(entry["hooks"])})
            if patchy and hook_entries(entry["hooks"]):
                add(event, {"matcher": "apply_patch",
                            "hooks": hook_entries(entry["hooks"], wrap_in_shim)})
            if agenty and not keep and not patchy:
                for h in entry.get("hooks") or []:
                    dropped.append("%s %s -> %s" % (event, matcher, h.get("command", "")))

    # SessionStart: session-start.sh is deliberately NOT ported. It injects
    # META_RULE.md as additionalContext, and Codex caps that at 2500 chars,
    # which would truncate an 8 KB rule file into nonsense. META_RULE.md is
    # folded into AGENTS.md instead. The slot is reused to self-heal drift.
    add("SessionStart", {
        "matcher": ".*",
        "hooks": [{
            "type": "command",
            "command": "python3 %s all --if-stale --quiet"
                       % os.path.join(CLAUDE, "scripts", "codex-sync.py"),
            "timeout": 60,
        }],
    })

    for event in ("PreCompact", "UserPromptSubmit"):
        for entry in src.get(event) or []:
            hooks = hook_entries(entry["hooks"])
            if hooks:
                add(event, {"hooks": hooks})

    # Stop reads the last assistant turn out of the transcript, and a Codex
    # rollout is not a Claude transcript, so it goes through the shim's
    # translation path.
    for entry in src.get("Stop") or []:
        hooks = hook_entries(entry["hooks"], wrap_in_shim)
        if hooks:
            add("Stop", {"hooks": hooks})

    content = json.dumps({"hooks": out}, indent=2) + "\n"
    changed = s.write(HOOKS_OUT, content)
    if changed:
        s.hooks_changed = True
        s.say("  wrote %s" % HOOKS_OUT)
    for d in dropped:
        s.note("hooks: NOT ported (no Codex equivalent that the guard can use): %s" % d)
    return changed


# ---------------------------------------------------------------------------
# 4. custom agents
# ---------------------------------------------------------------------------

READ_ONLY_TOOLSETS = {"read", "grep", "glob", "bash"}

# The Claude tool lists cannot separate "reports a verdict" from "drives a dev
# server and a browser": brainstorm, bug-fix, live-test, outcomes-grader,
# qa-agent and safe-planner all declare exactly `Read, Grep, Glob, Bash`. In
# Claude a Bash grant can write; a Codex read-only sandbox cannot, so the two
# agents whose job is to RUN things would fail on their first mkdir or
# `npm run dev`. Name them explicitly.
SANDBOX_OVERRIDES = {
    "live-test": "workspace-write",   # starts servers, drives a browser, saves screenshots
    "bug-fix": "workspace-write",     # reproduces the bug, which means running the code
}


def gen_agents(s):
    src_dir = os.path.join(CLAUDE, "agents")
    if not os.path.isdir(src_dir):
        return 0
    written = 0
    seen = set()
    for fn in sorted(os.listdir(src_dir)):
        if not fn.endswith(".md"):
            continue
        meta, body = frontmatter(read(os.path.join(src_dir, fn)))
        name = meta.get("name") or fn[:-3]
        seen.add(name + ".toml")
        desc = " ".join((meta.get("description") or name).split())
        model, effort = MODEL_MAP.get((meta.get("model") or "").strip(), DEFAULT_MODEL)

        tools_raw = (meta.get("tools") or "").strip()
        tools = [t.strip() for t in tools_raw.split(",") if t.strip()]
        read_only = bool(tools) and all(t.lower() in READ_ONLY_TOOLSETS for t in tools)
        sandbox = SANDBOX_OVERRIDES.get(
            name, "read-only" if read_only else "workspace-write")
        read_only = sandbox == "read-only"

        guidance = [body.rstrip()]
        guidance.append("\n## Tools (Codex)\n")
        if tools:
            guidance.append(
                "The Claude definition of this agent granted exactly these tools: "
                "%s. Codex has no per-agent tool allowlist, so treat that list as "
                "a boundary you keep yourself." % ", ".join(tools)
            )
        else:
            guidance.append(
                "The Claude definition of this agent granted all tools. Use what "
                "the task needs and nothing more."
            )
        if read_only:
            guidance.append(
                "\nThis agent runs read-only: you cannot write files, and you are "
                "not supposed to. Report findings; the orchestrator applies them."
            )
        guidance.append(
            "\nTranslations: `Edit`/`Write`/`MultiEdit` is `apply_patch`; the "
            "`Agent` tool is `spawn_agent`; `ToolSearch` is unnecessary because "
            "MCP tools are preloaded; `@~/.claude/rules/x.md` means read that "
            "file before proceeding."
        )

        lines = [
            "# %s" % GENERATED_BANNER.format(
                sources="~/.claude/agents/%s" % fn).replace("\n", "\n# "),
            "",
            "name = %s" % toml_str(name),
            "description = %s" % toml_str(desc),
            "model = %s" % toml_str(model),
            "model_reasoning_effort = %s" % toml_str(effort),
            "sandbox_mode = %s" % toml_str(sandbox),
            "developer_instructions = %s" % toml_multiline("\n".join(guidance) + "\n"),
            "",
        ]
        if s.write(os.path.join(AGENTS_DIR_OUT, name + ".toml"), "\n".join(lines)):
            s.say("  wrote agent %s (%s, %s, %s)" % (name, model, effort, sandbox))
        written += 1

    # A renamed or deleted Claude agent must not leave a ghost behind, but only
    # remove files this generator recognises as its own.
    if os.path.isdir(AGENTS_DIR_OUT):
        for fn in sorted(os.listdir(AGENTS_DIR_OUT)):
            if not fn.endswith(".toml") or fn in seen:
                continue
            if "codex-sync.py" in read(os.path.join(AGENTS_DIR_OUT, fn)):
                s.remove(os.path.join(AGENTS_DIR_OUT, fn))
                s.say("  removed stale agent %s" % fn)
    return written


# ---------------------------------------------------------------------------
# 5. MCP servers + config block
# ---------------------------------------------------------------------------

PROJECT_DOC_MAX_BYTES = 262144

# Codex's own startup update prompt stays off: scripts/codex-autoupdate.sh
# upgrades the Homebrew cask daily (Zalo, 2026-10-03), and the prompt held the
# codex-bare session for a morning, so two outreach runs failed.
CHECK_FOR_UPDATE_ON_STARTUP = False

# Some vendors route MCP by client family in the URL path. leadconnector
# answers a Codex client on /mcp/anthropic/v2 with
#   HTTP 400 client_path_mismatch: This MCP client must use /mcp/openai/v2
# so the Claude URL cannot be copied across verbatim. Measured 2026-09-04.
URL_REWRITES = (
    ("services.leadconnectorhq.com/mcp/anthropic/", "/mcp/anthropic/", "/mcp/openai/"),
)


def codex_url(url):
    for host_marker, old, new in URL_REWRITES:
        if host_marker in url:
            return url.replace(old, new)
    return url



def gen_mcp(s):
    try:
        cfg = json.loads(read(CLAUDE_JSON, "{}"))
    except json.JSONDecodeError:
        s.note("mcp: ~/.claude.json does not parse, config block untouched")
        return False
    servers = {k: v for k, v in (cfg.get("mcpServers") or {}).items()
               if k not in CLAUDE_ONLY_MCP}

    lines = [
        BEGIN,
        "# Regenerate with: python3 ~/.claude/scripts/codex-sync.py mcp",
        "# Source: ~/.claude.json mcpServers. Everything outside this block is "
        "preserved byte for byte.",
        "",
        "project_doc_max_bytes = %d" % PROJECT_DOC_MAX_BYTES,
        "check_for_update_on_startup = %s" % str(CHECK_FOR_UPDATE_ON_STARTUP).lower(),
        "",
    ]
    for name in sorted(servers):
        spec = servers[name] or {}
        head = "[mcp_servers.%s]" % toml_key(name)
        lines.append(head)
        url = spec.get("url")
        if url:
            lines.append("url = %s" % toml_str(codex_url(url)))
        else:
            if spec.get("command"):
                lines.append("command = %s" % toml_str(spec["command"]))
            args = spec.get("args") or []
            if args:
                lines.append("args = [%s]" % ", ".join(toml_str(a) for a in args))
        # Claude's per-server `timeout` is milliseconds; Codex wants seconds.
        t = spec.get("timeout")
        if isinstance(t, int) and t > 0:
            lines.append("tool_timeout_sec = %d" % max(1, round(t / 1000)))
        env = spec.get("env") or {}
        if env:
            lines.append("")
            lines.append("[mcp_servers.%s.env]" % toml_key(name))
            for k in sorted(env):
                lines.append("%s = %s" % (toml_key(k), toml_str(str(env[k]))))
        lines.append("")
    lines.append(END)
    block = "\n".join(lines) + "\n"

    existing = read(CONFIG_OUT, "")
    new = splice_block(existing, block)
    changed = s.write(CONFIG_OUT, new, mode=0o600)
    if changed:
        s.say("  wrote managed block in %s (%d mcp servers)" % (CONFIG_OUT, len(servers)))
    return changed


def splice_block(existing, block):
    """Replace the managed block, preserving every other line byte for byte.

    The block carries root-level keys, so it must sit above the first table
    header or TOML would read those keys as belonging to that table. Any root
    keys the file already had before its first table stay above the block.
    """
    lines = existing.splitlines(keepends=True)
    start = end = None
    for i, line in enumerate(lines):
        if line.strip() == BEGIN and start is None:
            start = i
        elif line.strip() == END and start is not None:
            end = i
            break
    if start is not None and end is not None:
        return "".join(lines[:start]) + block + "".join(lines[end + 1:])

    leading, rest = [], lines
    for i, line in enumerate(lines):
        if line.lstrip().startswith("["):
            leading, rest = lines[:i], lines[i:]
            break
    else:
        leading, rest = lines, []
    head = "".join(leading)
    if head and not head.endswith("\n"):
        head += "\n"
    if head.strip():
        head += "\n"
    return head + block + "\n" + "".join(rest)


# ---------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------

TARGETS = {
    "agents-md": gen_agents_md,
    "skills": gen_skills,
    "hooks": gen_hooks,
    "agents": gen_agents,
    "mcp": gen_mcp,
}
ORDER = ["agents-md", "skills", "hooks", "agents", "mcp"]


def run_targets(targets, dry=False, quiet=False):
    s = Sync(dry=dry, quiet=quiet)
    for name in targets:
        s.say("%s:" % name)
        TARGETS[name](s)
    return s


def report(s, quiet):
    if s.notes and not quiet:
        print("\nnotes:")
        for n in s.notes:
            print("  - %s" % n)
    if not quiet:
        print("\n%d file(s) changed." % len(s.changed))
    if s.hooks_changed:
        print(HOOKS_RETRUST_WARNING, file=sys.stderr)


def on_edit(argv):
    """PostToolUse entry point: regenerate only what the edited file feeds."""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return 0
    path = ((payload.get("tool_input") or {}).get("file_path") or "").strip()
    if not path:
        return 0
    real = os.path.realpath(os.path.expanduser(path))
    targets = list(WATCHED_EXACT.get(real) or [])
    if not targets:
        for d, suffix, t in WATCHED_DIRS:
            if real.startswith(os.path.realpath(d) + os.sep) and real.endswith(suffix):
                targets = list(t)
                break
    if not targets:
        return 0
    s = run_targets([t for t in ORDER if t in targets], quiet=True)
    if not s.changed:
        return 0
    print("codex-sync: regenerated %s after an edit to %s"
          % (", ".join(targets), path), file=sys.stderr)
    if s.hooks_changed:
        # Exit 2 on purpose. Codex binds hook trust to the hooks.json hash, so
        # this rewrite just turned EVERY mirrored guard off over there. A
        # PostToolUse hook that exits 0 does not surface its stderr, so a quiet
        # return here would disarm gitleaks, money-guard, npm-install-guard and
        # the rest without anyone being told.
        print(HOOKS_RETRUST_WARNING, file=sys.stderr)
        return 2
    return 0


def main(argv):
    quiet = "--quiet" in argv
    if_stale = "--if-stale" in argv
    if "--on-edit" in argv:
        return on_edit(argv)

    positional = [a for a in argv if not a.startswith("-")]
    cmd = positional[0] if positional else "all"

    if cmd == "check":
        s = run_targets(ORDER, dry=True, quiet=True)
        if s.changed:
            print("STALE: %d projected file(s) differ from the source." % len(s.changed))
            for p in s.changed:
                print("  %s" % p)
            return 1
        print("in sync")
        return 0

    if cmd == "all":
        targets = ORDER
    elif cmd in TARGETS:
        targets = [cmd]
    else:
        print(__doc__)
        return 2

    if if_stale:
        pre = run_targets(targets, dry=True, quiet=True)
        if not pre.changed:
            return 0
    s = run_targets(targets, quiet=quiet)
    report(s, quiet)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
