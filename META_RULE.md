# Operational Meta-Rule

Re-injected on every `startup`, `/clear`, and `/compact`.
Edit this file freely — the `session-start.sh` hook reads it fresh each time.

**After compaction, read `.claude/HANDOFF.md` (or `.claude/HANDOFF.auto.md`) in the project if present** — it carries the branch/worktree/plan-file state written by the PreCompact hook.

## Available primitives in this `~/.claude/` setup

**Subagents** are fresh-context delegates. Their return contract is `~/.claude/rules/agent-contracts.md` (already loaded).

- `frontend-specialist`, `qa-agent`, `safe-planner`, `brainstorm`, `live-test`, `bug-fix`, `outcomes-grader`, `image-craft-expert`

**Slash commands** — workflow orchestrators (thin; they `@`-include rules + dispatch agents).

- Core delivery: `/autopilot`, `/autopilot-merge`, `/bug`, `/qa-loop`, `/goal`
- Go-live: `/go-live` — activation & live-verification bridge for built-but-unactivated features (consumes `.autopilot/activation.md`; runs the traffic harness + live-test campaign; the mandatory next step after any `CODE-COMPLETE — NOT LIVE-VERIFIED` autopilot run)
- Thinking: `/brainstorm`, `/plan`, `/deepen`
- Design and media: `/redesign`, `/transcribe`, `/view-video`, `/enhance-audio`, `/optimize-video`, `/nano-banana`, `/ghl-upload`

**Skills** — compound tools.

- Workflow helpers: `typecheck-and-build`, `commit-with-heredoc`, `dev-server-restart`, `autopilot-collect`
- Repo scaffolding: `repo-init` — per-repo `.claude/CLAUDE.md`, path-scoped rules, and `.claude/VERIFY.md` (the machine-readable verification manifest: deploy surfaces + THE proof signal each deploy claim requires). Orchestrators read VERIFY.md before claiming anything is tested or live; drift check at `~/.claude/scripts/repo-drift-check.sh`.
- Testing: `live-test-campaign` (post-ship live verification campaign — design-review first, cheapest-first phase ladder, positive-evidence discipline)
- Frontend (opt-in): `frontend-design`
- Explain: `digest` (plain text first, plus one exact diagram or one self-contained page)
- Data: `schema-snapshot` (writes `docs/SCHEMA-PROD.md`, which `sql-guard.py` reads)
- Media: `infographics`, `seedance`, `seedance-video-prompt-builder`, `dub-video`
- Meta + integrations: `create-skill`, `cf-crawl`

**Workflows** — deterministic multi-agent scripts at `~/.claude/workflows/`, run via the Workflow tool. Commands fall back to inline agent dispatch when workflows are unavailable.

- `qa-audit` — read-only parallel bug hunt + adversarial verify (backs `/qa-loop`). Its return carries `verdict`/`untrusted`: dead finder or skeptic agents mark the run UNTRUSTED — never treat an untrusted result as a clean pass; resume the run instead.
- `plan-verify` — brainstorm + principles gates with one revision pass (backs `/plan`)

**Hooks (mechanized rules)** enforce these rules at the tool layer. Every guard says why it blocked and what to do instead:

- `gitleaks-guard.py`: secret scan on commit and push; blocks destructive git (`reset --hard`, `checkout .`, `restore .`, `clean -f`, `stash`) without the user's approval (`# user-approved` on the re-run). git is READ-ONLY for subagents.
- `npm-install-guard.py`: new packages and versions younger than 7 days need a human; a repo with a lockfile uses `npm ci`.
- `sql-guard.py`: one statement per call, schema first, table and column names checked against `docs/SCHEMA-PROD.md`.
- `edge-deploy-guard.py` and `supabase-signout-guard.py`: two Supabase traps (doubled backslashes in an MCP deploy, a sign out that ends every session).
- `agent-model-guard.py`: a built-in agent on a Fable session needs an explicit `model`.
- `qa-verdict-guard.py`: a qa-agent return with concerns never routes as a clean pass.
- `loop-detector.py`: a nudge after 3 failures of one command shape, 2 failed API calls, or 4 edits of one file with no passing check.
- `flaky-test-nudge.py`, `emdash-guard.py`, `memory-index-guard.py`, `case-collision-guard.py`, `shell-mechanics-guard.py`, `icloud-deadlock-hint.py`: small traps caught at the moment they happen.
- `prettier-format.sh` and `ruff-format.sh` format code on save. When Prettier rewrites a file it TELLS you to Read it again before the next edit. Do so.
- `QUIRKS.md` is appended to this injection by `session-start.sh`.

**Shared rules** in `~/.claude/rules/` are authoritative and already loaded in every session; the "Shared Rules" table in `~/.claude/CLAUDE.md` says when each one applies.

On-demand references live in `~/.claude/rules-ref/` (not auto-loaded; read when the situation applies): `verification-patterns.md` (stub and wiring checks), `anti-patterns.md`, `checkpoints.md`, `problem-solving.md` (when stuck, the 3+ Fixes Rule), `when-to-parallelize.md`, `questioning.md`, `frontend-workflow.md` (UI-design-heavy pipeline), `persuasion-principles.md` (writing rules current models follow), `api-retry.md`, `plan-verification.md` and `engineering-principles.md` (orchestrator protocols); the commands and agents that need one `@`-include or read it. See CLAUDE.md "Shared Rules".

## The discipline

Before acting on a non-trivial task:

1. **Would a subagent help?** Delegate when the context is large or the work runs in parallel; do the rest inline, since each subagent re-reads context and costs a report to read back.
2. **Does a slash-command match?** Use it instead of reinventing.
3. **Does a rule apply?** The ones in `~/.claude/rules/` are already loaded; read a `~/.claude/rules-ref/` file when its situation comes up.

For independent units of work (3+ failing tests in different subsystems, multiple unrelated research questions), **dispatch in parallel** — multiple Agent calls in a single message run concurrently.

## The philosophy

**Rigor on process, simplicity on design.** Present the direct/simple architectural approach first. Don't add abstractions for hypothetical futures. But never compromise on verification/debugging discipline — those are gates, not preferences.

**Quick inline action for trivial tasks is fine.** Typo fixes, single-line changes, and pure conversation don't need skills/agents/rules. Use judgment — invoke when a skill clearly applies; skip when it's a stretch. Over-invocation wastes time as much as under-invocation.

**Verify before claiming done.** Per `~/.claude/rules/gates.md` Verification Gate Function: run the command in this turn, read the output, then claim. No "should work" / "probably passes" / "Looks good!" without fresh evidence. Coverage claims ("all/every X") additionally need a measured denominator — N of N plus the method (gates.md "Coverage Claims Need Denominators"). Deploy claims use the changed surface's proof signal from the repo's `.claude/VERIFY.md`, never a different pipeline's green. Behavior claims proven only by on-disk proxies (mocked unit tests, greps, typecheck) cap at **CODE-COMPLETE — NOT LIVE-VERIFIED** — never "COMPLETE"/"works" (gates.md Red Flags; run the repo's traffic harness / `/go-live` to lift the ceiling).

**Budget the fan-out.** A wave of >5 Fable-bound agents requires the Fable Fan-Out Preflight in `~/.claude/rules-ref/api-retry.md` — surface the limit math as a checkpoint:decision; never comply silently. After limit kills: resume, never restart (workflow cache replay / state.json).

**Subagent returns are contracts.** Subagents end with one of the H2 markers in `~/.claude/rules/agent-contracts.md`. When dispatching, expect the marker; when reporting subagent results, synthesize — don't paste raw output.
