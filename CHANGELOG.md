# Changelog

## 2026-12-14

- A leaner setup: every piece now works on a machine that is not mine
- New installer: keeps your CLAUDE.md, merges hooks and MCP servers, asks for no keys, and can undo itself
- All hooks are wired on install, and none of them answers a permission prompt for you
- Review rounds that end: findings carry their origin and their bug class, and only new bugs block
- Risk tiers: the changed paths decide how much review a change gets
- New: `/deepen`, the layout check, the flaky test nudge, the iCloud hint, one dev server port per worktree
- Five rules load in every session; eleven more wait until they are needed
- Reviewers run at high effort, builders at medium
- Removed: the Telegram and Linear integrations, the Codex bridge and the skills tied to my own business

## 2026-10-20

- Guards for file names that differ only by letter case and for pushes of secrets
- Schema checks read the newest snapshot of a project

## 2026-09-27

- A guard for shell lines that always fail in zsh on macOS
- Agents in headless runs stay in the foreground, so no report is lost

## 2026-09-23

- Autopilot runs that are not proven live merge to the integration branch only
- Rules that only orchestrators need moved out of every session

## 2026-07-19

- Hooks for secrets, SQL and model choice: rules that were skipped in long sessions became mechanisms
- `/goal` and the live test campaign

## 2026-06-11

- Workflows: a parallel bug hunt with skeptics, and a plan check with two gates
