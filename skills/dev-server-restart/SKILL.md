---
name: dev-server-restart
description: Kill any stale dev server on a given port, restart it cleanly in the project, poll until it accepts connections, and smoke-test a route — returning HTTP status + log tail. Use before testing UI in the browser, after env changes, or whenever Claude wrote "pkill -f 'next dev'" in a previous turn and needs the server back up. Replaces the 100+ hand-written kill+sleep+curl variants.
---

Get a dev server into a known-good state — killed, restarted, listening, responding — via a deterministic shell script. Do not hand-write the kill+sleep+curl chain; invoke `restart.sh`.

## When to invoke

- Before a `live-test` agent run when the dev server might be stale or down
- After `.env*` / `next.config.*` / `vite.config.*` / `package.json` changes (config needs reload)
- After installing/removing dependencies
- When the user says "restart the dev server" / "the dev server is stuck"
- Any time you wrote a `pkill -f 'next dev'` and need it back up

Skip for: production builds (use the deploy flow), one-shot scripts that don't host a server.

## Invocation

```bash
~/.claude/skills/dev-server-restart/restart.sh [--force-port] [PORT] [CWD] [PROBE_PATH]
```

**Defaults:** `PORT=3000`, `CWD=$(pwd)`, `PROBE_PATH=/`

**`--force-port`** (anywhere in the arguments): stop whatever listens on PORT even when it is not this worktree's server. Without it, another worktree's server is refused (exit 3). Use it only when you know the server on that port is stale and nobody else needs it; the better fix is this worktree's own port, `PORT=$(python3 ~/.claude/scripts/worktree-port.py)`.

**Examples:**

```bash
# Restart on default port 3000, probe root
~/.claude/skills/dev-server-restart/restart.sh

# Restart on port 5173 (Vite default)
~/.claude/skills/dev-server-restart/restart.sh 5173

# Restart in a specific project, probe /admin
~/.claude/skills/dev-server-restart/restart.sh 3000 /path/to/project /admin

# Or via env vars
PORT=4321 CWD=/path/to/astro-project PROBE=/blog \
  ~/.claude/skills/dev-server-restart/restart.sh
```

## What the script does

1. Detects package manager from lockfile (npm / pnpm / yarn / bun)
2. Asks `python3 ~/.claude/scripts/worktree-port.py --owner PORT --dir CWD` whose server holds the port, then:
   - **mine** (every listener runs in this worktree): kills it (`lsof -ti tcp:PORT -sTCP:LISTEN`) and restarts, as before;
   - **free**: just starts;
   - **other** (another worktree's or another user's server): refuses with exit 3, names the owner's pid and folder, and stops nothing, unless `--force-port` is passed;
   - the helper **missing** (an install without `~/.claude/scripts`): kills as before and prints a WARNING, because refusing there would break the skill on every such install and it has no worktree claims to protect;
   - the helper present but **failing**: a listener is refused (exit 3), a free port is started.
   It kills ONLY by port, never by process name: other sessions' `vite`, `vitest` and `next dev` runs on other ports are left alone. A stale server of yours on a different port is not touched; pass that port.
3. Starts `$PM run dev` detached via `nohup`, logs to `/tmp/dev-server-<PORT>.log`
4. Polls every 500ms for up to `TIMEOUT_S` (default 30s) until the port responds
5. Smoke-tests the probe path, reports HTTP status + response size + elapsed time
6. On 5xx, greps the log for error lines and surfaces the first 10

Tests: `bash ~/.claude/skills/dev-server-restart/restart.test.sh` (fails if a `pkill`/`killall` comes back, proves a runner on another port survives the kill step, and runs the whole script with two throwaway git worktrees: other refuses and kills nothing, mine kills and restarts, free starts, `--force-port` kills, a missing helper warns and kills, a failing helper refuses a held port).

## Exit codes

- `0` — server up, probe returned 2xx/3xx/4xx
- `1` — server failed to start within timeout (last 30 log lines printed to stderr)
- `2` — server up but probe returned 5xx (log error region printed to stderr)
- `3`: refused, the port is held by a server this worktree does not own (or whose owner could not be checked); nothing was stopped. Another worktree's server may hold it, so do not stop it: run this worktree's own server on its own port, `PORT=$(python3 ~/.claude/scripts/worktree-port.py)`, or record the browser check as not run. Pass `--force-port` only when you know that server is stale and nobody else needs it.

## Output shape

Success: `READY in Xs | :PORT/probe → HTTP 200 (NNNN bytes) | log=/tmp/dev-server-PORT.log`

Do NOT paste the full log into the conversation — the script already extracts the relevant region.

## Edge cases handled by the script

- **Port already held by another worktree's server or a non-dev process**: refused (exit 3); see exit code `3` for what to do instead
- **HTTPS-only dev** — script probes HTTP; if your dev runs HTTPS, modify the curl line in `restart.sh`
- **Different package manager** — auto-detected from lockfile
- **Hot-reload triggered by kill** — the poll loop handles this naturally
- **Tunneled dev (ngrok / Cloudflare Tunnel)** — only probes localhost; tunnel is downstream

## Pair with

- `live-test` agent — call this skill first to ensure the server is up, then dispatch `live-test` to interact via Playwright
- `typecheck-and-build` skill — if types/build fail, the dev server likely won't compile either; fix types first
