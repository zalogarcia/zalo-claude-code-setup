# Global Claude Code Instructions

## Self-Learning Protocol

When the user corrects you, says "no", "wrong", "don't do that", "stop", or otherwise shows that you made a mistake:

1. **Find the root cause.** Which assumption or pattern led to the error?
2. **Mechanism first.** Can a hook, lint rule, CI step, script or skill catch this class of mistake every time? If yes, build or extend that (see `~/.claude/hooks/` for the pattern) and leave one line of prose that points to it. A prose rule is the fallback for judgment calls only. Prose is forgotten in a long session; a hook fires every time.
3. **Update the right file at once:**
   - Specific to the project: the project's `.claude/CLAUDE.md` or `.claude/rules/*.md`
   - Applies everywhere: this file
   - About one file type: a rule in the project's `.claude/rules/` with a `paths:` scope
4. **Add it under `## Learned Mistakes`** at the bottom of that file.
5. Never add a vague rule like "be more careful". Say what went wrong and what to do instead.

## Project Init Protocol

When you start work on a new project, or the user asks to set up a project for Claude, **invoke the `repo-init` skill; do not write the scaffold by hand.** It scans the codebase, runs the build, test and typecheck commands, and generates `.claude/CLAUDE.md`, path-scoped `.claude/rules/*.md` and `.claude/VERIFY.md`: the list of deploy surfaces with the proof signal each deploy claim needs. It fills gaps and never overwrites.

- `.claude/VERIFY.md` is the source of truth for verification in a repo. `/autopilot`, `/bug`, `qa-agent` and `live-test` read it before they claim that anything is tested or live. A change to the pipeline updates VERIFY.md in the same commit.
- `~/.claude/scripts/repo-drift-check.sh <folder>` lists the repos in a folder that miss the scaffold.
- Update these files as you learn about the project. Do not wait for a mistake.

## Workflow Commands

- `/autopilot`: plan, implement, QA and commit on its own
- `/autopilot-merge`: merge finished autopilot branches
- `/go-live`: turn a built feature on and prove it live
- `/goal`: set a goal with acceptance criteria and repeat until all of them pass
- `/bug`: trace, diagnose, fix, validate
- `/qa-loop`: audit and fix until clean
- `/plan`: plan, then challenge and grade the plan
- `/brainstorm`: deep thinking, challenge assumptions
- `/deepen`: make a brief deeper, not bigger, before the work starts
- `/redesign`: redesign an existing UI with options to pick from

## Git & Deployment

- **Never push to a remote branch without the user's explicit permission.** Commit freely, then stop and ask before `git push`.
- When the user says "push", confirm the target branch first.
- Never force-push to a shared branch without explicit approval.
- Pushing, deploying and migrations need the user's go-ahead everywhere, also inside skills and commands that run on their own. Approval for one push is not approval for the next.
- Apply an additive migration before you deploy the code that reads the new schema.

## Shared Rules

`~/.claude/META_RULE.md` is injected at every session start and names the pieces of this setup. Five rules load into every main session (a subagent that needs one reads it):

| Rule                                 | Use When                                                                                     |
| ------------------------------------ | -------------------------------------------------------------------------------------------- |
| `~/.claude/rules/agent-contracts.md` | You dispatch or read subagents: H2 markers + DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED |
| `~/.claude/rules/gates.md`           | 4 workflow gate types + the 5-step Verification Gate Function for "is it really done?"       |
| `~/.claude/rules/git-safety.md`      | Any git operation: staging, checks, approval for destructive operations                      |
| `~/.claude/rules/database-safety.md` | Any database migration: additive only, expand-contract for breaking changes                  |
| `~/.claude/rules/testing-safety.md`  | Testing in a live app: the admin account only, no fake users                                 |

On demand in `~/.claude/rules-ref/` (not loaded on their own; read one when its situation comes up): `verification-patterns.md` (a file that exists is not a feature that works), `anti-patterns.md`, `checkpoints.md`, `problem-solving.md` (when stuck, the 3+ Fixes and 2-Strike Probe rules), `when-to-parallelize.md`, `questioning.md`, `frontend-workflow.md`, `api-retry.md`, `plan-verification.md`, `engineering-principles.md`, `persuasion-principles.md` (how to write rules that models follow).

Blocks to paste into a brief for another agent, in `~/.claude/brief-sections/`: `review-rounds.md`, `independent-verifier.md`, `layout-check.md`.

## Debugging Protocol

1. **Check live evidence first:** server logs, edge function logs, the browser console. Read them before you form a theory.
2. **Never conclude "no error found"** without the runtime logs of the last 5 minutes.
3. **Trace the full flow:** user action, frontend, API, database. Do not guess which layer failed.
4. If the user says "I just reproduced this", the bug is real. Go straight to the logs.
5. Apply the 4 phases in `~/.claude/agents/bug-fix.md` (understand, trace backward, find the root cause, STOP at 3 failed fixes).
6. When stuck, use the symptom table in `~/.claude/rules-ref/problem-solving.md`.

## Verification & QA

Always verify your work. Apply the **Verification Gate Function** in `~/.claude/rules/gates.md` Part 2: every claim of "done" needs a fresh command, its output, and the evidence in the same turn.

- After writing code: run the build, lint or typecheck command
- After fixing a bug: run the relevant test or reproduce the fix
- After a frontend change: take a screenshot or check the browser (`live-test`)
- After an API change: curl the endpoint or run the test suite
- If there is no automatic way to verify, tell the user what to check by hand
- Never say "this should work". Prove that it works.
- **Find a way to run the live test yourself before you ask the user.** Build the rig (a test account session, a fabricated webhook against the dev stack). Involve the user only for their own credentials, decisions that cannot be undone, spending, or a judgment that needs a human eye.
- **Before you call a feature or fix complete**, invoke the `typecheck-and-build` skill.
- For commits, invoke the `commit-with-heredoc` skill.
- For dev server restarts, invoke the `dev-server-restart` skill. In a git worktree, take the port from `python3 ~/.claude/scripts/worktree-port.py`, so two agents never share one.
- To check a shipped feature against the deployed app, invoke the `live-test-campaign` skill.
- **3+ changed files: QA is mandatory, tiered by risk. The changed paths set the tier, not the author.**
  - **`docs`** (only Markdown or comments): lint and links, no review agents.
  - **`standard`**: the full `/qa-loop` by default. One `qa-agent` dispatch with no loop is enough only when all of these hold: at most 150 changed lines, behavior-preserving or narrowly additive, no data deletion, no new dependencies.
  - **`sensitive`** (billing and pricing; sign in, roles, RLS; migrations; deploy workflows, installers; bulk messages to customers): the full loop, a deep pass (the `qa-audit` workflow or a reviewer from another model family), and the user's explicit OK before the merge, given after they saw the tier and the paths.
  - **Review rounds end** (`~/.claude/brief-sections/review-rounds.md`): only INTRODUCED findings start a fix round; every finding names its bug class and every site of it; round 2 reads only the new diff; after round 3 without a pass, change the structure instead of starting round 4.
  - When in doubt, take the higher tier. `/autopilot` and `/bug` have their own QA phases, which satisfy this rule.

## Default Tech Stack

When the user doesn't specify:

- **Frontend**: React + TypeScript + Tailwind CSS (Next.js)
- **Backend**: Supabase (Edge Functions, Auth, RLS, Storage)
- **Payments**: Stripe
- **Deployment**: Vercel or Supabase hosting
- **Package manager**: npm
- **Testing**: Vitest for unit, Playwright for e2e

## Design Principles

- **Present the direct, simple approach first.** No extra queues, steps or patterns unless the user asks.
- For CSS and UI fixes, **read all style sources** (parents, layouts, global CSS, Tailwind config) before you change anything.
- Prefer flat, obvious code over clever abstractions.
- **Agents build, so size work for agents.** Estimate in hours of agent time from how long similar jobs really took, plus the waits that are not build time (approvals, usage limits, store review). A human-day figure appears only with that label.

## Frontend Workflow (Opt-In)

For real UI design work (a new page, a component library piece, a redesign), read `~/.claude/rules-ref/frontend-workflow.md`: `frontend-design`, then `frontend-specialist`, then `live-test`. Skip it for copy and style tweaks.

## Writing to the user

- The answer or the decision comes first. Short sentences, active voice, numbered steps, one word per thing.
- For a long explanation, a report or a system, invoke the `digest` skill: plain text first, plus at most one extra (an exact diagram or a self-contained page).

## When to Use Subagents

| Agent                 | When to Use                                                                    |
| --------------------- | ------------------------------------------------------------------------------ |
| `live-test`           | After a frontend change: check it in the browser before you report done        |
| `qa-agent`            | After a feature or before a deploy: audit for real bugs                        |
| `safe-planner`        | Before a refactor, a migration or a multi-file change: map the risks first     |
| `bug-fix`             | When something is broken and the cause is not obvious                          |
| `frontend-specialist` | For UI components, styling, responsive design, accessibility                   |
| `brainstorm`          | For deep analysis, and to stress-test a plan before you commit to it           |
| `outcomes-grader`     | To grade a result against its acceptance criteria                              |
| `image-craft-expert`  | To write image prompts and generate images                                     |
| `Explore`             | For broad codebase questions that need many searches                           |

- **Model per role; the verifier is not the author.** Low-volume thinking agents (`brainstorm`, `safe-planner`, `bug-fix`, `qa-agent`) pin `model: fable`. High-volume agents (`live-test`, `frontend-specialist`, `outcomes-grader`, `image-craft-expert`) pin `model: opus`. Built-in agents (`Explore`, `general-purpose`, `Plan`) inherit the session model, so pass `model` on every dispatch. QA waves with many agents pass `model: "opus"`. If your plan has no Fable access, replace `fable` with `opus` everywhere: `grep -rln fable ~/.claude/agents ~/.claude/commands ~/.claude/workflows`.
- **Effort per role.** Reviewers and planners `high`, builders and testers `medium`, search agents `low`. Go higher only after two failed reviews.
- **Delegate by judgment.** Delegate when the context is large or the work runs in parallel. Do small and sequential steps yourself: each subagent reads the context again and costs a report to read back.
- Launch independent subagents in one message, so they run in parallel.
- In a headless run (`claude -p`), dispatch in the foreground: a background agent is lost when the run ends.
- When a subagent returns, report the key points in your own words.

## Plans & Context Survival

For a plan of 3+ steps:

- **Write the plan to a file** (`docs/PLAN.md` or `.claude/PLAN.md`): every step, the acceptance criteria, the status.
- **Update the file** as you finish steps. It survives compaction and a new session.
- Never compact in the middle of a step. After compaction, read the plan file again.

## MCP vs CLI

- **`gh` CLI** over a GitHub MCP server.
- **Supabase MCP** over raw `curl` with an inline token. Never write an access token in a command.
- Most MCP tools load on demand, so an idle server costs little context.

## Code Quality

- No `console.log` in production code
- No silent failures: handle errors explicitly
- Validate at the system boundary (user input, API responses, webhooks)
- No features, abstractions or "improvements" beyond what was asked

## Learned Mistakes

Mistakes that a hook catches need no entry here: the hook's message carries the fix. Keep this list for judgment calls.

- **JSX in a scratch file gets a `;` from the formatter.** Prettier reads a bare `<div>...</div>` file as an expression and appends a semicolon, which then renders on the page. Wrap the fragment in `export default () => (...)`, or strip the trailing `;` before you splice it in.
- **"Copies" that are symlinks.** Before you treat two folders as copies, run `ls -la` on BOTH sides and `readlink` on each entry. Never delete a real folder to make room for a link.
<!-- Add entries here when corrected. Format: **what went wrong**: what to do instead. -->
