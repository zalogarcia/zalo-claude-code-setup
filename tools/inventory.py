#!/usr/bin/env python3
"""Keep README.md true: every table and count in it is built from the files in this repo.

  python3 tools/inventory.py          rewrite the generated blocks of README.md
  python3 tools/inventory.py --check  exit 1 when README.md, a path or a link does not match the files

The one line descriptions below are written by hand. A file with no line, or a line with no file,
is an error, so a new or removed piece cannot be forgotten. Maintainer tool: install.sh does not
copy it.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXT = {
    "agents": {
        "brainstorm": "Challenges a plan or a decision: first principles, inversion, second-order effects",
        "bug-fix": "Traces the full user flow to the root cause and writes a fix plan before anything changes",
        "frontend-specialist": "Builds UI: components, styling, responsive layout, accessibility",
        "image-craft-expert": "Writes image prompts and generates the images",
        "live-test": "Opens the app in a real browser with Playwright and checks it with screenshots",
        "outcomes-grader": "Grades a plan or a result against a rubric, PASS or FAIL with quoted evidence",
        "qa-agent": "Audits a change for real bugs. Every finding carries a severity, its origin and its bug class",
        "safe-planner": "Reads all related code, maps the risks and writes a plan you can roll back",
    },
    "commands": {
        "autopilot": "Plan, implement, QA and commit a whole task on its own, in a worktree",
        "autopilot-merge": "Merge finished autopilot branches, one merge commit each",
        "brainstorm": "Think a problem through and challenge the assumptions",
        "bug": "Trace, diagnose, fix, validate",
        "deepen": "Make a brief deeper, not bigger, before the work starts",
        "enhance-audio": "Clean up the audio of a video or audio file with FFmpeg",
        "ghl-upload": "Upload files to a GoHighLevel media library",
        "go-live": "Turn a built feature on, then prove it live",
        "goal": "Write a goal with acceptance criteria, then work until every criterion passes",
        "nano-banana": "Generate images with the Gemini image CLI",
        "optimize-video": "Compress a video and upload it to Supabase Storage",
        "plan": "Write a plan, then have it challenged and graded",
        "qa-loop": "Audit and fix until no real bug remains",
        "redesign": "Redesign an existing UI: options first, then build and check",
        "transcribe": "Transcribe audio or video with Whisper",
        "view-video": "Pull frames from a video so Claude can see it",
    },
    "skills": {
        "autopilot-collect": "Lists what your autopilot runs did and which are ready to merge",
        "cf-crawl": "Scrapes a page or a whole site through Cloudflare Browser Rendering",
        "commit-with-heredoc": "Multi-line commits with correct quoting and a line that says how the change was verified",
        "create-skill": "Writes a new skill, or tells you that you do not need one",
        "dev-server-restart": "Restarts the dev server of this worktree by port and waits until it answers",
        "digest": "Explains something in plain text, plus one exact diagram or one self-contained page",
        "dub-video": "Dubs a video into another language with ElevenLabs",
        "frontend-design": "Design direction that does not look like a template (by Anthropic)",
        "infographics": "Educational one-page graphics with gpt-image-2",
        "live-test-campaign": "A full live test of a shipped feature: design review first, cheapest checks first",
        "repo-init": "Sets up a repo for Claude: CLAUDE.md, rules, and VERIFY.md with the proof each deploy needs",
        "schema-snapshot": "Writes your Supabase production schema to docs/SCHEMA-PROD.md, so SQL is never guessed",
        "seedance": "Generates video clips with Seedance 2.0",
        "seedance-video-prompt-builder": "Turns a brief into a shot by shot Seedance prompt",
        "typecheck-and-build": "Runs the typecheck and the build, and shows only the part that failed",
    },
    "workflows": {
        "plan-verify": "Challenges and grades a plan, then allows one revision (used by `/plan`)",
        "qa-audit": "Six bug finders in parallel, then two skeptics per finding (used by `/qa-loop`)",
    },
    "rules": {
        "agent-contracts": "How a subagent reports back: one marker line, one status, evidence",
        "database-safety": "Migrations that never break the running app",
        "gates": "When work may go on, and the 5 steps before anyone says \"done\"",
        "git-safety": "Staging by name, checks before git operations, approval for destructive ones",
        "testing-safety": "Test a live app with the admin account only, never with fake users",
    },
    "rules-ref": {
        "anti-patterns": "Known ways to fail, and the list of placeholders that never ship",
        "api-retry": "Retries, fallback models, and the check before a large wave of agents",
        "checkpoints": "How to ask a person for a check, a decision or an action",
        "engineering-principles": "The rubric that plans are graded against",
        "frontend-workflow": "Design, build, verify for real UI work",
        "persuasion-principles": "How to write rules that current models follow",
        "plan-verification": "The two gates after every plan",
        "problem-solving": "What to try when stuck, the 3+ Fixes Rule, the 2-Strike Probe Rule",
        "questioning": "How to find the real problem behind a request",
        "verification-patterns": "A file that exists is not a feature that works: stub and wiring checks",
        "when-to-parallelize": "When parallel agents help and when they collide",
    },
    "brief-sections": {
        "independent-verifier": "A fresh agent checks the result and picks its own proof",
        "layout-check": "Measure a layout before the first review",
        "review-rounds": "Review rounds that end: origin tags, bug classes, risk tiers",
    },
    "hooks": {
        "agent-model-guard.py": "Blocks a built-in agent with no model on a Fable session, so a big wave does not eat your limit",
        "case-collision-guard.py": "Blocks a write that would replace a file whose name differs only by letter case",
        "continue-if-incomplete.py": "Nudges Claude when a turn stops in the middle of the work",
        "edge-deploy-guard.py": "Blocks an edge function deploy that would double every backslash",
        "emdash-guard.py": "When your brief bans em dashes, catches one as it is written",
        "flaky-test-nudge.py": "Warns when a test gets a sleep or a retry instead of a fix",
        "gitleaks-guard.py": "Scans commits and pushes for secrets; blocks destructive git without your approval",
        "icloud-deadlock-hint.py": "Explains the macOS error for a file that iCloud moved away, and how to get it back",
        "loop-detector.py": "Nudges after repeated failures of the same command or endless edits of one file",
        "memory-index-guard.py": "Keeps the memory index small enough to be read whole",
        "npm-install-guard.py": "Holds new npm packages and versions younger than 7 days for you",
        "precompact-handoff.sh": "Saves branch, worktree and plan pointers before a compaction",
        "prettier-format.sh": "Formats TS, JS, CSS and JSON on save, only files that were formatted before",
        "qa-verdict-guard.py": "Stops a QA report with concerns from passing as clean",
        "reset-stop-counter.sh": "Resets the counter of `continue-if-incomplete.py`",
        "ruff-format.sh": "Formats and fixes Python on save",
        "session-start.sh": "Loads META_RULE.md and QUIRKS.md into every session",
        "shell-mechanics-guard.py": "Catches shell lines that always fail in zsh on macOS, and kill commands that hit too much",
        "sql-guard.py": "One SQL statement per call, with table and column names checked against your schema file",
        "supabase-signout-guard.py": "Blocks a script sign out that would end every session of the account",
    },
    "scripts": {
        "dash-check.sh": "Counts em and en dashes in files",
        "repo-drift-check.sh": "Lists the repos in a folder that miss the Claude scaffold",
        "run-timeout.py": "`timeout` for macOS",
        "statusline.sh": "The status line: model, context and usage limits",
        "token-audit.py": "Counts tokens and their list price across your transcripts",
        "worktree-port.py": "One dev server port per git worktree",
    },
}
HEAD = {"agents": ("Agent", "What it does"), "commands": ("Command", "What it does"), "skills": ("Skill", "What it does"),
        "workflows": ("Workflow", "What it does"), "rules": ("Rule", "What it governs"), "rules-ref": ("Reference", "What it covers"),
        "brief-sections": ("Block", "What it adds to a brief"), "hooks": ("Hook", "What it does"), "scripts": ("Script", "What it does")}


def names(kind):
    folder = os.path.join(ROOT, kind)
    if kind == "skills":
        return sorted(n for n in os.listdir(folder) if os.path.exists(os.path.join(folder, n, "SKILL.md")))
    out = []
    for n in sorted(os.listdir(folder)):
        if not os.path.isfile(os.path.join(folder, n)) or ".test." in n or n == "settings.json" or n.startswith("."):
            continue
        out.append(n if kind in ("hooks", "scripts") else os.path.splitext(n)[0])
    return out


def table(kind):
    have, text = names(kind), TEXT[kind]
    if set(have) != set(text):
        sys.exit(f"{kind}: no description for {sorted(set(have) - set(text))}; no file for {sorted(set(text) - set(have))}")
    label = (lambda n: f"`/{n}`") if kind == "commands" else (lambda n: f"`{n}`")
    rows = [f"| {HEAD[kind][0]} | {HEAD[kind][1]} |", "| --- | --- |"]
    return "\n".join(rows + [f"| {label(n)} | {text[n]} |" for n in have])


def counts():
    with open(os.path.join(ROOT, "mcp", "mcp-servers.json")) as f:
        servers = len(json.load(f))
    c = {k: len(names(k)) for k in TEXT}
    return (f"**{c['agents']} agents, {c['commands']} commands, {c['skills']} skills, {c['hooks']} hooks, "
            f"{c['rules']} rules with {c['rules-ref']} references, {c['workflows']} workflows, {servers} MCP servers.**")


def build(text):
    for kind in list(TEXT) + ["counts"]:
        body = counts() if kind == "counts" else table(kind)
        text, n = re.subn(rf"(<!-- {kind}:start -->\n).*?(<!-- {kind}:end -->)", lambda m: m.group(1) + body + "\n" + m.group(2), text, flags=re.S)
        if n != 1:
            sys.exit(f"README.md needs exactly one {kind} block, found {n}")
    return text


def broken_references():
    """Paths under ~/.claude and relative links that point at nothing, and hooks with no file."""
    runtime = ("settings", "state", "logs", "cache", "projects", "backups", "CLAUDE.setup.md", "claude-code-setup", "plans", "hooks/.stop-state", "hooks/state", "hooks/name", "skills/<")
    bad = []
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "visualization", "__pycache__")]
        for n in files:
            if not n.endswith((".md", ".py", ".sh", ".js", ".mjs", ".cjs", ".json")) or ".test." in n or n in ("inventory.py", "installer.py"):
                continue
            path = os.path.join(root, n)
            body = open(path, encoding="utf-8", errors="replace").read()
            for m in re.finditer(r"(?:~|\$HOME)/\.claude/([A-Za-z0-9_./-]+)", body):
                p = m.group(1).rstrip("./")
                if p and not p.startswith(runtime) and not os.path.exists(os.path.join(ROOT, p)):
                    bad.append(f"{os.path.relpath(path, ROOT)}: ~/.claude/{p}")
            if n.endswith(".md") and root == ROOT:
                for m in re.finditer(r"\]\((?!https?:|#|mailto:)([^)\s]+)\)", body):
                    if not os.path.exists(os.path.join(root, m.group(1).split("#")[0])):
                        bad.append(f"{n}: link to {m.group(1)}")
    return sorted(set(bad))


readme = os.path.join(ROOT, "README.md")
old = open(readme, encoding="utf-8").read()
new = build(old)
bad = broken_references()
for b in bad:
    print("points at nothing:", b)
if "--check" in sys.argv:
    if new != old:
        print("README.md does not match the files. Run: python3 tools/inventory.py")
    sys.exit(1 if bad or new != old else 0)
with open(readme, "w", encoding="utf-8") as f:
    f.write(new)
print("README.md:", counts().strip("*"))
sys.exit(1 if bad else 0)
