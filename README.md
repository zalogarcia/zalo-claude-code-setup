<p align="center">
  <img src="assets/banner.png" alt="Zalo's Claude Code Setup" width="100%">
</p>

# Zalo's Claude Code Setup

The setup I use to build production software with Claude Code: agents that plan, build and check each other, commands that run a whole task, and hooks that stop the mistakes a long session always makes.

<!-- counts:start -->
**8 agents, 16 commands, 15 skills, 20 hooks, 5 rules with 11 references, 2 workflows, 3 MCP servers.**
<!-- counts:end -->

Every number and table on this page is built from the files in this repo (`tools/inventory.py`), so it cannot drift.

**[Open the interactive map](https://zalogarcia.github.io/zalo-claude-code-setup/visualization/)**: click a piece to see what it does, or pick a flow to watch a request travel through the system.

<p align="center">
  <a href="https://zalogarcia.github.io/zalo-claude-code-setup/visualization/">
    <img src="docs/visualization/preview/dark.png" alt="Interactive map of the setup" width="100%">
  </a>
</p>

---

## Install

You need [Claude Code](https://code.claude.com/docs/en/overview), `python3` (3.9 or newer), `jq` and `git`.

```bash
git clone https://github.com/zalogarcia/zalo-claude-code-setup.git
cd zalo-claude-code-setup
./install.sh
```

Then restart Claude Code.

What the installer does:

1. It copies the pieces to `~/.claude/`. A file of yours with the same name is saved first in `~/.claude/backups/claude-code-setup/original/`.
2. It **keeps your `CLAUDE.md`** and adds one line that imports this setup's version. With no `CLAUDE.md`, it installs this one.
3. It **merges** the hooks into your settings and the MCP servers into `~/.claude.json`. What you have stays as it is.
4. It asks for no keys and writes no keys.

Run it again after a `git pull` to update. `./install.sh --no-mcp` leaves your MCP servers alone.

To remove it: `./uninstall.sh`. It takes out only what it added and puts your own files back.

### Optional tools

Each hook stays silent when its tool is missing.

| Tool | What it turns on |
| --- | --- |
| `gitleaks` | The secret scan on every commit and push |
| `prettier` | Formatting of TS, JS, CSS and JSON on save |
| `ruff` | Formatting of Python on save |
| `node` | The Playwright browser server, the diagram and page tools |
| `ffmpeg` | The video and audio commands |

### Before you start

- **Models.** The thinking agents and some workflow steps use `fable`, the rest `opus`. If your plan has no Fable access, replace `fable` with `opus` in `~/.claude/agents/`, `commands/autopilot.md` and `workflows/`: `grep -rln fable ~/.claude/agents ~/.claude/commands ~/.claude/workflows`.
- **macOS first.** I work on a Mac with zsh. The agents, commands and most hooks work on Linux too. The two macOS hooks switch themselves off elsewhere.
- **Your stack.** `CLAUDE.md` names my defaults (Next.js, Supabase, Stripe, Vercel). Change that section to yours.

---

## How I work

```
Plan  ->  Challenge the plan  ->  Build in small steps  ->  Verify each step  ->  Repeat
```

1. `/plan` writes a plan, then two agents attack it: one challenges the idea, one grades it against a rubric.
2. `/autopilot` builds it in a separate worktree, with QA after each phase.
3. `/qa-loop` audits and fixes until no real bug is left.
4. `live-test` opens the result in a browser.
5. `/go-live` turns it on and proves it with real traffic.

Three ideas hold it together:

- **The one who builds is not the one who checks.** A fresh agent, on another model where possible, verifies the work and picks its own proof.
- **"Done" needs evidence.** A command that ran in this turn, with its output. "All of them" needs a count.
- **A rule that matters becomes a hook.** Prose is forgotten an hour into a session. A hook fires every time.

---

## What is inside

### Agents

<!-- agents:start -->
| Agent | What it does |
| --- | --- |
| `brainstorm` | Challenges a plan or a decision: first principles, inversion, second-order effects |
| `bug-fix` | Traces the full user flow to the root cause and writes a fix plan before anything changes |
| `frontend-specialist` | Builds UI: components, styling, responsive layout, accessibility |
| `image-craft-expert` | Writes image prompts and generates the images |
| `live-test` | Opens the app in a real browser with Playwright and checks it with screenshots |
| `outcomes-grader` | Grades a plan or a result against a rubric, PASS or FAIL with quoted evidence |
| `qa-agent` | Audits a change for real bugs. Every finding carries a severity, its origin and its bug class |
| `safe-planner` | Reads all related code, maps the risks and writes a plan you can roll back |
<!-- agents:end -->

### Commands

<!-- commands:start -->
| Command | What it does |
| --- | --- |
| `/autopilot-merge` | Merge finished autopilot branches, one merge commit each |
| `/autopilot` | Plan, implement, QA and commit a whole task on its own, in a worktree |
| `/brainstorm` | Think a problem through and challenge the assumptions |
| `/bug` | Trace, diagnose, fix, validate |
| `/deepen` | Make a brief deeper, not bigger, before the work starts |
| `/enhance-audio` | Clean up the audio of a video or audio file with FFmpeg |
| `/ghl-upload` | Upload files to a GoHighLevel media library |
| `/go-live` | Turn a built feature on, then prove it live |
| `/goal` | Write a goal with acceptance criteria, then work until every criterion passes |
| `/nano-banana` | Generate images with the Gemini image CLI |
| `/optimize-video` | Compress a video and upload it to Supabase Storage |
| `/plan` | Write a plan, then have it challenged and graded |
| `/qa-loop` | Audit and fix until no real bug remains |
| `/redesign` | Redesign an existing UI: options first, then build and check |
| `/transcribe` | Transcribe audio or video with Whisper |
| `/view-video` | Pull frames from a video so Claude can see it |
<!-- commands:end -->

### Skills

<!-- skills:start -->
| Skill | What it does |
| --- | --- |
| `autopilot-collect` | Lists what your autopilot runs did and which are ready to merge |
| `cf-crawl` | Scrapes a page or a whole site through Cloudflare Browser Rendering |
| `commit-with-heredoc` | Multi-line commits with correct quoting and a line that says how the change was verified |
| `create-skill` | Writes a new skill, or tells you that you do not need one |
| `dev-server-restart` | Restarts the dev server of this worktree by port and waits until it answers |
| `digest` | Explains something in plain text, plus one exact diagram or one self-contained page |
| `dub-video` | Dubs a video into another language with ElevenLabs |
| `frontend-design` | Design direction that does not look like a template (by Anthropic) |
| `infographics` | Educational one-page graphics with gpt-image-2 |
| `live-test-campaign` | A full live test of a shipped feature: design review first, cheapest checks first |
| `repo-init` | Sets up a repo for Claude: CLAUDE.md, rules, and VERIFY.md with the proof each deploy needs |
| `schema-snapshot` | Writes your Supabase production schema to docs/SCHEMA-PROD.md, so SQL is never guessed |
| `seedance` | Generates video clips with Seedance 2.0 |
| `seedance-video-prompt-builder` | Turns a brief into a shot by shot Seedance prompt |
| `typecheck-and-build` | Runs the typecheck and the build, and shows only the part that failed |
<!-- skills:end -->

Some skills call a paid API and need your own key in your environment: `infographics` and `image-craft-expert` (`OPENAI_API_KEY`), `seedance` (`SEGMIND_API_KEY`), `dub-video` (`ELEVENLABS_API_KEY`), `cf-crawl` (`CF_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`).

### Hooks

All of them are wired by the installer. A guard that blocks always says why and what to do instead. None of them approves a tool call for you.

<!-- hooks:start -->
| Hook | What it does |
| --- | --- |
| `agent-model-guard.py` | Blocks a built-in agent with no model on a Fable session, so a big wave does not eat your limit |
| `case-collision-guard.py` | Blocks a write that would replace a file whose name differs only by letter case |
| `continue-if-incomplete.py` | Nudges Claude when a turn stops in the middle of the work |
| `edge-deploy-guard.py` | Blocks an edge function deploy that would double every backslash |
| `emdash-guard.py` | When your brief bans em dashes, catches one as it is written |
| `flaky-test-nudge.py` | Warns when a test gets a sleep or a retry instead of a fix |
| `gitleaks-guard.py` | Scans commits and pushes for secrets; blocks destructive git without your approval |
| `icloud-deadlock-hint.py` | Explains the macOS error for a file that iCloud moved away, and how to get it back |
| `loop-detector.py` | Nudges after repeated failures of the same command or endless edits of one file |
| `memory-index-guard.py` | Keeps the memory index small enough to be read whole |
| `npm-install-guard.py` | Holds new npm packages and versions younger than 7 days for you |
| `precompact-handoff.sh` | Saves branch, worktree and plan pointers before a compaction |
| `prettier-format.sh` | Formats TS, JS, CSS and JSON on save, only files that were formatted before |
| `qa-verdict-guard.py` | Stops a QA report with concerns from passing as clean |
| `reset-stop-counter.sh` | Resets the counter of `continue-if-incomplete.py` |
| `ruff-format.sh` | Formats and fixes Python on save |
| `session-start.sh` | Loads META_RULE.md and QUIRKS.md into every session |
| `shell-mechanics-guard.py` | Catches shell lines that always fail in zsh on macOS, and kill commands that hit too much |
| `sql-guard.py` | One SQL statement per call, with table and column names checked against your schema file |
| `supabase-signout-guard.py` | Blocks a script sign out that would end every session of the account |
<!-- hooks:end -->

Most Python hooks have a test next to them: `python3 ~/.claude/hooks/<name>.test.py`.

### Rules

These load into every session:

<!-- rules:start -->
| Rule | What it governs |
| --- | --- |
| `agent-contracts` | How a subagent reports back: one marker line, one status, evidence |
| `database-safety` | Migrations that never break the running app |
| `gates` | When work may go on, and the 5 steps before anyone says "done" |
| `git-safety` | Staging by name, checks before git operations, approval for destructive ones |
| `testing-safety` | Test a live app with the admin account only, never with fake users |
<!-- rules:end -->

These are read only when the situation comes up, so they cost nothing until then:

<!-- rules-ref:start -->
| Reference | What it covers |
| --- | --- |
| `anti-patterns` | Known ways to fail, and the list of placeholders that never ship |
| `api-retry` | Retries, fallback models, and the check before a large wave of agents |
| `checkpoints` | How to ask a person for a check, a decision or an action |
| `engineering-principles` | The rubric that plans are graded against |
| `frontend-workflow` | Design, build, verify for real UI work |
| `persuasion-principles` | How to write rules that current models follow |
| `plan-verification` | The two gates after every plan |
| `problem-solving` | What to try when stuck, the 3+ Fixes Rule, the 2-Strike Probe Rule |
| `questioning` | How to find the real problem behind a request |
| `verification-patterns` | A file that exists is not a feature that works: stub and wiring checks |
| `when-to-parallelize` | When parallel agents help and when they collide |
<!-- rules-ref:end -->

Blocks to paste into a brief for another agent:

<!-- brief-sections:start -->
| Block | What it adds to a brief |
| --- | --- |
| `independent-verifier` | A fresh agent checks the result and picks its own proof |
| `layout-check` | Measure a layout before the first review |
| `review-rounds` | Review rounds that end: origin tags, bug classes, risk tiers |
<!-- brief-sections:end -->

### Workflows

Scripts for Claude Code's Workflow tool. The commands fall back to plain agents when workflows are off.

<!-- workflows:start -->
| Workflow | What it does |
| --- | --- |
| `plan-verify` | Challenges and grades a plan, then allows one revision (used by `/plan`) |
| `qa-audit` | Six bug finders in parallel, then two skeptics per finding (used by `/qa-loop`) |
<!-- workflows:end -->

### Scripts

<!-- scripts:start -->
| Script | What it does |
| --- | --- |
| `dash-check.sh` | Counts em and en dashes in files |
| `repo-drift-check.sh` | Lists the repos in a folder that miss the Claude scaffold |
| `run-timeout.py` | `timeout` for macOS |
| `statusline.sh` | The status line: model, context and usage limits |
| `token-audit.py` | Counts tokens and their list price across your transcripts |
| `worktree-port.py` | One dev server port per git worktree |
<!-- scripts:end -->

### MCP servers

| Server | What it does | Sign in |
| --- | --- | --- |
| `context7` | Current docs for any library | none |
| `playwright` | Drives a real browser. `live-test` needs it | none |
| `supabase` | Reads your Supabase projects | run `/mcp` in Claude Code |

Supabase starts in read only mode. To let Claude write (migrations, deploys), remove `?read_only=true` from its URL in `~/.claude.json`.

For GitHub I use the `gh` command line tool instead of an MCP server.

### Extras

- `META_RULE.md` is loaded at every session start. It tells Claude which pieces exist.
- `QUIRKS.md` is a short list of environment traps, loaded with it.
- `memory/` holds design principles from the Apple Human Interface Guidelines, for UI work.
- `xbar/` has a small macOS menu bar menu that copies my most used prompts. Install it with `./install.sh --xbar` ([xbar](https://xbarapp.com/) must be installed).

---

## Make it yours

- Say "no, do it like this" to Claude. The Self-Learning Protocol in `CLAUDE.md` turns the correction into a hook or a rule.
- Open a project and say "set up this repo for Claude". `repo-init` writes its `CLAUDE.md` and a `VERIFY.md` that says what proves a deploy is live.
- Turn a hook off by removing its entry in your Claude settings file. The next install adds it back.

## What changed lately

- **December 2026.** A leaner repo. I took out the pieces that only worked on my machine: my own channels, my client tools, my video pipeline, and the Telegram and Linear integrations, which I no longer use. New: review rounds that end, risk tiers, the layout check, `/deepen`, one port per worktree, and an installer that keeps your files and can undo itself.

## Credits

Parts of the rules are adapted from [obra/superpowers](https://github.com/obra/superpowers) and [gsd-build/get-shit-done](https://github.com/gsd-build/get-shit-done). See [NOTICE.md](NOTICE.md).
