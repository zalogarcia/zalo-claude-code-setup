# Environment Quirks (each one has cost a wrong turn before)

- Exit codes: `cmd > /tmp/out.log 2>&1; echo EXIT=$?`. Never trust `$?` after a pipe. For tsc and build use the `typecheck-and-build` skill.
- zsh: `status` is a reserved variable. Pick another name.
- The working directory can reset between Bash calls: use absolute paths.
- Scripts in a temp folder cannot resolve a project's `node_modules`: run node from the project folder.
- Git worktrees need a real `npm ci`. Never symlink the parent's `node_modules`.
- Monorepos: rebuild a shared package before you run the tests that import it. A stale `dist` shows up as false type errors.
- Headless runs (`claude -p`): keep Bash and Agent calls in the foreground. A background call is lost when the run ends.
- Apply the additive migration BEFORE you deploy code that reads the new schema.
- Two failed guesses against an external API: the next step is a probe that shows the truth (a dry run, or a GET of the live resource), never a third guess.
- Formatter hooks rewrite ts, js, css and json files on save. If an Edit says "String not found", Read the file again.
- git is read only for subagents. Destructive git operations (`reset --hard`, `checkout .`, `clean -f`, `stash`) are blocked by a hook without the user's approval.
- macOS zsh shapes that fail every time: an unquoted `===`, `[ a == b ]`, `timeout` (use `python3 ~/.claude/scripts/run-timeout.py 300 <cmd>`), an unquoted `*` in `--opt=value`, `${PIPESTATUS}` (zsh has `${pipestatus[1]}`), `for x in $SCALAR` (use `${=VAR}`). `shell-mechanics-guard.py` catches them.
- macOS `find` and `sed` are BSD: use `-mmin -360` for "in the last 6 hours", and `[[:<:]]word[[:>:]]` or perl for word edges.
- Apple silicon with two Homebrews: `/usr/local/bin` holds Intel builds that run many times slower. Check with `file $(command -v <tool>)`.
