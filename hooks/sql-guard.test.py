#!/usr/bin/env python3
"""Behaviour suite for sql-guard.

Run: python3 ~/.claude/hooks/sql-guard.test.py
     SQL_GUARD_HOOK=/tmp/sql-guard-v3.py python3 ~/.claude/hooks/sql-guard.test.py

sql-guard is a PreToolUse hook on mcp__supabase__execute_sql. A broken one
blocks every Supabase MCP call on this machine, so this suite must be green
before the file is installed.

The bias the suite encodes (audit 2026-08-28, P1): FALSE NEGATIVES ARE
ACCEPTABLE, FALSE POSITIVES ARE NOT. Every "allow" case below is a real query
shape that v2 wrongly blocked, or a drift shape that must never be blocked.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

# Default: the hook NEXT TO this file. Installed, that is ~/.claude/hooks/sql-guard.py
# as before; in a worktree checkout it is the copy under edit, not the live one.
HOOK = os.environ.get("SQL_GUARD_HOOK") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "sql-guard.py")
REF = "abcdefghijklmnopqrst"      # a fake 20-letter project ref
OTHER_REF = "zyxwvutsrqponmlkjihg"

ALLOW, BLOCK = "allow", "block"

passed = failed = 0
_dirs = []


def check(label, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS | {label}")
    else:
        failed += 1
        print(f"FAIL | {label}{(' — ' + detail) if detail else ''}")


SNAPSHOT = """# SCHEMA-PROD, Production Database Snapshot

> **Generated:** {date} UTC
> **Source:** Supabase prod project `{ref}`, `public` schema

## Tables

### `tenants`

| column       | type        | null | default             |
| ------------ | ----------- | ---- | ------------------- |
| `id`         | uuid        | NO   | `gen_random_uuid()` |
| `slug`       | varchar(64) | NO   |                     |
| `created_at` | timestamptz | NO   | `now()`             |

### `tenant_contacts`

| column       | type         | null | default |
| ------------ | ------------ | ---- | ------- |
| `id`         | uuid         | NO   |         |
| `tenant_id`  | uuid         | NO   |         |
| `email`      | varchar(255) | YES  |         |
| `created_at` | timestamptz  | NO   |         |

### `agency_billable_actions`

| column        | type    | null | default |
| ------------- | ------- | ---- | ------- |
| `id`          | uuid    | NO   |         |
| `action_key`  | text    | NO   |         |
| `price_cents` | integer | NO   |         |
"""

DRIFT_NOTE = (
    "\n### Applied AFTER this snapshot was taken\n\n"
    "| Migration | Effect |\n| --- | --- |\n"
    "| `00154_tenant_contacts_notes.sql` | `tenant_contacts.notes text NULL` is "
    "live in prod but absent from the body below | \n"
)


class Env:
    """A fake machine: a dev root with repos, snapshots, and a settings file."""

    def __init__(self, repos, date="2026-08-27", settings_env=None):
        self.root = tempfile.mkdtemp(prefix="sql-guard-test-")
        _dirs.append(self.root)
        self.dev = os.path.join(self.root, "dev")
        self.state = os.path.join(self.root, "state")
        os.makedirs(self.dev, exist_ok=True)
        os.makedirs(self.state, exist_ok=True)
        for name, body in repos.items():
            d = os.path.join(self.dev, name, "docs")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "SCHEMA-PROD.md"), "w") as f:
                f.write(body if body.startswith("#") else SNAPSHOT.format(date=date, ref=body))
        self.settings = os.path.join(self.root, "settings.local.json")
        with open(self.settings, "w") as f:
            json.dump({"env": settings_env or {}}, f)

    def env(self):
        return dict(
            os.environ,
            SQL_GUARD_DEV_ROOT=self.dev,
            SQL_GUARD_SETTINGS=self.settings,
            SQL_GUARD_STATE_DIR=self.state,
        )

    def run(self, query, session="s1", project_id=REF, cwd=None, tool=None,
            event="PreToolUse", raw=None, tool_input=None, extra_env=None,
            tool_response=None):
        payload = {
            "session_id": session,
            "hook_event_name": event,
            "tool_name": tool or "mcp__supabase__execute_sql",
            "tool_input": tool_input if tool_input is not None else {
                "project_id": project_id, "query": query},
            "cwd": cwd if cwd is not None else self.dev,
            "tool_response": {"success": True} if tool_response is None else tool_response,
        }
        env = self.env()
        env.update(extra_env or {})
        p = subprocess.run(
            [sys.executable, HOOK],
            input=raw if raw is not None else json.dumps(payload),
            capture_output=True, text=True, env=env,
        )
        assert p.returncode in (0, 2), f"unexpected exit {p.returncode}: {p.stderr[:300]}"
        return (BLOCK if p.returncode == 2 else ALLOW), p.stdout, p.stderr

    def primed(self, session="s1", project_id=REF):
        """Satisfy the one-time schema hold so later calls exercise validation."""
        self.run("SELECT 1 FROM tenants", session=session, project_id=project_id)
        return session


# ------------------------------------------------- P4 (2026-10-13) fixtures --

def build_snapshot(ref, tables, date="2026-08-27", prose="", style="delta", notes=None):
    """A snapshot in one of the two real formats on this machine: "delta"
    (backticked cells, delta-agents) or "ob" (bare cells, Operator Base).
    A table whose column list is None gets a section with no column table.
    `notes` annotates a heading the way the 2026-10 delta snapshots do:
    ### `wallet_ledger` (partitioned parent)."""
    out = [f"# SCHEMA-PROD, Production Database Snapshot\n\n"
           f"> **Generated:** {date} 10:00 UTC\n"
           f"> **Source:** Supabase prod project `{ref}`, `public` schema\n\n"
           f"{prose}\n## Tables\n"]
    for t, cols in tables.items():
        note = f" ({notes[t]})" if notes and t in notes else ""
        out.append(f"\n### `{t}`{note}\n\n_RLS: enabled (forced)_\n")
        if cols is None:
            out.append("\n_Legacy table; columns not rendered._\n")
            continue
        out.append("\n| column | type | null | default |\n| --- | --- | --- | --- |\n")
        for c in cols:
            out.append(f"| `{c}` | text | YES |  |\n" if style == "delta"
                       else f"| {c} | text | YES |  |\n")
    return "".join(out)


# The tables the cited escapes touched, with the columns that made them escapes:
# `name` and `status` exist on SOME table, just not the one the alias names.
DELTA_TABLES = {
    "tenants": ["id", "slug", "config", "created_at"],
    "tenant_contacts": ["id", "tenant_id", "name", "display_name", "email"],
    "tenant_agents": ["id", "tenant_id", "slug", "name", "config", "created_at"],
    "tenant_alerts": ["id", "tenant_id", "status", "message"],
    "tenant_voice_calls": ["id", "tenant_id", "agent_id", "direction",
                           "duration_seconds", "disconnection_reason", "created_at"],
    "tenant_workflows": ["id", "tenant_id", "webhook_token_encrypted"],
    "wallets": ["id", "balance_minor"],
    "wallet_ledger": ["id", "wallet_id", "type", "amount_minor", "balance_after_minor"],
    "legacy_events": None,
}
# Mirrors the real snapshot: the wrong-guesses table NAMES the wrong guesses,
# so a "table.column mentioned anywhere" allowance would whitelist them.
DELTA_PROSE = """## Known drift vs migrations

- `00190_alert_notify` added `tenant_alerts.notified_at`; it is live in prod
  but absent from the body below.

## Common wrong guesses

| You guessed | Reality |
| --- | --- |
| `agents` table | It's `tenant_agents` |
| `tenants.name` | No name column, use `slug` |
| `tenant_agents.status` | There is no status column |
| `wallet_ledger.entry_type` | It is `type` |

## `contact_id` type varies by table (42P08 trap)

Cast explicitly: `contact_id = $1::text`.
"""
DELTA_NOTES = {"wallet_ledger": "partitioned parent"}

OB_TABLES = {
    "team_members": ["id", "owner_id", "member_id", "member_email", "status"],
    "user_profiles": ["user_id", "timezone", "created_at"],
    "prompt_files": ["id", "name", "title"],
}
OB_PROSE = """## Common wrong guesses

| Guess | Reality |
| --- | --- |
| `tenants` | no such table. It is `demo_tenants` |
| `prompt_files.label` | `prompt_files.title` |

## Realtime, cron and functions

- **pg_cron:** 45 jobs are scheduled. Query `cron.job` for the full list.
"""


def make_repo(parent, name, body, git=None, main=None):
    """A repo dir holding docs/SCHEMA-PROD.md. git='main' makes .git a
    directory (a main checkout); git='worktree' makes it a gitdir pointer file
    into `main`'s .git/worktrees/, as `git worktree add` does."""
    d = os.path.join(parent, name)
    os.makedirs(os.path.join(d, "docs"), exist_ok=True)
    with open(os.path.join(d, "docs", "SCHEMA-PROD.md"), "w") as f:
        f.write(body)
    if git == "main":
        os.makedirs(os.path.join(d, ".git"), exist_ok=True)
    elif git == "worktree":
        with open(os.path.join(d, ".git"), "w") as f:
            f.write(f"gitdir: {main}/.git/worktrees/{name}\n")
    return d


def main():
    # ---------------------------------------------------------------- holds --
    e = Env({"delta-agents": REF})
    v, _, err = e.run("SELECT id FROM tenants")
    check("1a: first data query of a session is held once", v == BLOCK)
    check("1b: the hold names the snapshot", "SCHEMA-PROD.md" in err)
    v, _, _ = e.run("SELECT id FROM tenants")
    check("1c: the hold does not fire twice", v == ALLOW)

    e = Env({"delta-agents": REF})
    v, _, _ = e.run("SELECT column_name FROM information_schema.columns WHERE table_name='tenants'")
    check("2a: a catalog query is never held", v == ALLOW)
    v, _, _ = e.run("SELECT id FROM tenants")
    check("2b: a catalog query satisfies the hold for the session", v == ALLOW)

    # ------------------------------------------------------ multi-statement --
    e = Env({"delta-agents": REF}); e.primed()
    v, _, err = e.run("SELECT 1 FROM tenants; SELECT 2 FROM tenants")
    check("3a: multi-statement SQL is blocked", v == BLOCK and "multi-statement" in err)
    v, _, _ = e.run("SELECT id FROM tenants WHERE slug = 'a; b'")
    check("3b: a semicolon inside a string literal is not multi-statement", v == ALLOW)
    v, _, _ = e.run("SELECT id FROM tenants;")
    check("3c: one trailing semicolon is fine", v == ALLOW)

    # ----------------------------------------------- table validation (v2) --
    e = Env({"delta-agents": REF}); e.primed()
    v, _, err = e.run("SELECT id FROM tenatns")
    check("4a: an unknown table is blocked", v == BLOCK and "tenatns" in err)
    check("4b: the block suggests the real table", "tenants" in err)
    v, _, _ = e.run("SELECT id FROM tenants JOIN tenant_contacts ON true")
    check("4c: known tables pass", v == ALLOW)

    # --------------------------------- P1.2 — alias false positives (v2 bugs) --
    e = Env({"delta-agents": REF}); e.primed()
    alias_cases = [
        ("CTE alias", "WITH t AS (SELECT id FROM tenants) SELECT * FROM t"),
        ("CTE with a column list", "WITH t (a) AS (SELECT id FROM tenants) SELECT * FROM t"),
        ("CTE MATERIALIZED", "WITH npa AS MATERIALIZED (SELECT id FROM tenants) SELECT * FROM npa"),
        ("second CTE in a chain",
         "WITH a AS (SELECT id FROM tenants), straddle AS (SELECT id FROM a) SELECT * FROM straddle"),
        ("VALUES alias", "SELECT * FROM (VALUES (1),(2)) AS t(n) JOIN tenants ON true"),
        ("derived table alias", "SELECT * FROM (SELECT id FROM tenants) AS npa"),
        ("IS DISTINCT FROM", "SELECT id FROM tenants WHERE slug IS DISTINCT FROM created_at::text"),
        ("IS NOT DISTINCT FROM", "SELECT id FROM tenants WHERE slug IS NOT DISTINCT FROM slug"),
        ("EXTRACT(... FROM ...)", "SELECT extract(month FROM created_at) FROM tenants"),
        ("SUBSTRING(... FROM ...)", "SELECT substring(slug FROM 1 FOR 3) FROM tenants"),
        ("TRIM(both ... FROM ...)", "SELECT trim(both ' ' FROM slug) FROM tenants"),
        ("set-returning function", "SELECT * FROM unnest(ARRAY[1,2]) AS n"),
        ("schema-qualified table", "SELECT id FROM public.tenants"),
        # added 2026-09-19 by the QA pass on v3: every one of these was blocked
        # by a real hook, three of them by v3's new bare-column scan.
        ("AT TIME ZONE", "SELECT created_at AT TIME ZONE 'UTC' FROM tenants"),
        ("ISNULL", "SELECT id FROM tenants WHERE slug ISNULL"),
        ("COLLATE a quoted identifier", 'SELECT id FROM tenants ORDER BY slug COLLATE "C"'),
        ("double-quoted identifier", 'SELECT "slug" FROM tenants'),
        ("FOR UPDATE SKIP LOCKED", "SELECT id FROM tenants WHERE slug = 'x' FOR UPDATE SKIP LOCKED"),
        ("FOR NO KEY UPDATE NOWAIT", "SELECT id FROM tenants FOR NO KEY UPDATE NOWAIT"),
        ("a non-public schema is out of the snapshot's scope", "SELECT id FROM auth.users"),
        ("a pg_* catalog view outside the old allowlist", "SELECT rolname FROM pg_roles"),
        # added 2026-09-19 by the SECOND QA pass: the token-blacklist bare-column
        # scan flagged every one of these; it was replaced by a closed grammar.
        ("alias of a JOINed non-public table",
         "SELECT t.slug, u.email FROM tenants t JOIN auth.users u ON u.id = t.id"),
        ("comma join", "SELECT a.slug FROM tenants a, tenants b WHERE a.id = b.id"),
        ("E'...' escape string", "SELECT id FROM tenants WHERE slug LIKE E'%x%' LIMIT 5"),
        ("system column", "SELECT ctid, id FROM tenants LIMIT 1"),
    ]
    ok = True
    for label, q in alias_cases:
        v, _, err = e.run(q)
        if v != ALLOW:
            check(f"5: alias/keyword shape allowed — {label}", False, err[:160])
            ok = False
    check("5: every CTE/VALUES/DISTINCT-FROM/EXTRACT/locking shape is allowed (25 cases)", ok)

    # --------------------------------------- P1.1 — column validation (new) --
    e = Env({"delta-agents": REF}); e.primed()
    v, _, err = e.run("SELECT t.nonexistent_zzz FROM tenants t")
    check("6a: a qualified guessed column is blocked", v == BLOCK and "nonexistent_zzz" in err)
    check("6b: the block echoes the table's real columns", "slug" in err and "created_at" in err)

    v, _, _ = e.run("SELECT t.slug FROM tenants t")
    check("6c: a real qualified column passes", v == ALLOW)
    v, _, _ = e.run("SELECT slug, created_at FROM tenants")
    check("6d: real bare columns pass", v == ALLOW)
    v, _, err = e.run("SELECT bogus_col_xyz FROM tenants")
    check("6e: a bare guessed column is blocked in a single-table query",
          v == BLOCK and "bogus_col_xyz" in err)
    v, _, err = e.run("SELECT id FROM tenants WHERE bogus_where_xyz = 'x'")
    check("6f: a bare guessed column in a simple WHERE is blocked",
          v == BLOCK and "bogus_where_xyz" in err)

    # 7a INVERTED by P4 (2026-10-13): this allowance WAS the escape. `t.name`
    # passed for any alias because some other table has a `name` column (9 name
    # guesses reached Postgres in one week). A qualified column is now checked
    # against the one table its alias names.
    v, _, err = e.run("SELECT t.action_key FROM tenants t")
    check("7a: a column that exists only on ANOTHER table is blocked (P4)",
          v == BLOCK and "action_key" in err, err[:200])
    e2 = Env({"delta-agents": SNAPSHOT.format(date="2026-08-27", ref=REF) + DRIFT_NOTE})
    e2.primed()
    v, _, _ = e2.run("SELECT c.notes FROM tenant_contacts c")
    check("7b: a column named only in a drift note is allowed", v == ALLOW)

    # multi-table queries: bare names are never attributed
    v, _, _ = e.run("SELECT bogus_col_xyz FROM tenants JOIN tenant_contacts ON true")
    check("7c: bare names in a multi-table query are not attributed", v == ALLOW)
    v, _, _ = e.run("WITH x AS (SELECT id FROM tenants) SELECT bogus_col_xyz FROM x")
    check("7d: bare names inside a CTE query are not attributed", v == ALLOW)

    # shapes that must not be read as columns
    for label, q in [
        ("output alias", "SELECT slug AS bogus_alias_zzz FROM tenants"),
        ("function call", "SELECT count(*) FROM tenants"),
        ("cast", "SELECT id::text FROM tenants"),
        ("json operator with a literal key", "SELECT id FROM tenants WHERE slug = 'x'"),
        ("null/boolean keywords", "SELECT id FROM tenants WHERE slug IS NOT NULL AND true"),
        ("order/limit keywords", "SELECT id FROM tenants ORDER BY created_at DESC LIMIT 10"),
        ("type name in a cast", "SELECT created_at::timestamptz FROM tenants"),
    ]:
        v, _, err = e.run(q)
        check(f"8: not a column reference — {label}", v == ALLOW, err[:160])

    # ----------------------------- P1.3 — snapshot resolution by project ref --
    e = Env({"delta-agents": REF, "other-repo": OTHER_REF})
    v, _, err = e.run("SELECT id FROM tenants", project_id=REF)
    check("9a: the hold resolves the snapshot by project ref", v == BLOCK)
    v, _, _ = e.run("SELECT id FROM tenants", project_id=REF)
    check("9b: tables of the matching snapshot pass", v == ALLOW)

    # THE 2026-08-28 BUG: a project with no snapshot must not be validated
    # against another repo's snapshot.
    e = Env({"delta-agents": REF})
    v, _, err = e.run("SELECT id FROM lessons", project_id=OTHER_REF, session="s9")
    check("10a: an unmatched project ref is held once, not validated",
          v == BLOCK and "declares project ref" in err)
    v, _, err = e.run("SELECT id FROM lessons", project_id=OTHER_REF, session="s9")
    check("10b: a table absent from ANOTHER repo's snapshot is NOT blocked",
          v == ALLOW, err[:200])
    v, _, err = e.run("SELECT anything_at_all FROM lessons", project_id=OTHER_REF, session="s9")
    check("10c: columns are not validated for an unmatched ref either", v == ALLOW, err[:200])

    # the ref may be declared via a $VAR resolved from settings.local.json
    e = Env({"delta-agents": SNAPSHOT.format(date="2026-08-27", ref="$DELTA_PROD_PROJECT_REF")},
            settings_env={"DELTA_PROD_PROJECT_REF": REF})
    e.primed()
    v, _, err = e.run("SELECT id FROM tenatns")
    check("11: a $VAR project ref resolves via settings.local.json",
          v == BLOCK and "tenatns" in err)

    # an explicit in-query hint wins
    e = Env({"delta-agents": REF, "other-repo": OTHER_REF})
    e.primed(project_id=REF)
    v, _, err = e.run("-- schema-repo: delta-agents\nSELECT id FROM tenatns", project_id=REF)
    check("12: `-- schema-repo:` hint selects the snapshot", v == BLOCK and "tenatns" in err)

    # several snapshots claim the same ref (repo + worktrees): pick one, say so
    e = Env({"delta-agents": REF, "delta-agents-wt": REF})
    v, _, err = e.run("SELECT id FROM tenants", project_id=REF)
    check("13: an ambiguous ref names the other candidates in the hold",
          v == BLOCK and "several snapshots declare" in err.lower())

    # ------------------------------------------------------ staleness hold ---
    e = Env({"delta-agents": REF}, date="2020-01-01")
    v, _, err = e.run("SELECT id FROM tenants")
    check("14: a snapshot older than 7 days holds with a staleness message",
          v == BLOCK and "days old" in err)

    # ------------------------------- P1.4 — apply_migration re-arms the hold --
    e = Env({"delta-agents": REF})
    e.primed(session="s5")
    v, out, _ = e.run("", session="s5", tool="mcp__supabase__apply_migration",
                      event="PostToolUse", tool_input={"name": "00160_add_thing"})
    check("15a: apply_migration PostToolUse exits 0 with a note",
          v == ALLOW and "SNAPSHOT NOW STALE" in out)
    check("15b: the note names the migration", "00160_add_thing" in out)
    v, _, err = e.run("SELECT id FROM tenants", session="s5")
    check("15c: the next query is held again, citing the migration",
          v == BLOCK and "migration was applied" in err)
    v, _, _ = e.run("SELECT id FROM tenants", session="s5")
    check("15d: and only once", v == ALLOW)
    v, _, _ = e.run("", session="s6", tool="mcp__supabase__apply_migration",
                    event="PreToolUse", tool_input={"name": "x"})
    check("15e: apply_migration on PreToolUse never blocks", v == ALLOW)

    # ------------------------------------------------------------ malformed --
    e = Env({"delta-agents": REF}); e.primed(session="s7")
    bad = [
        ("unparseable JSON", dict(raw='{"tool_name": ')),
        ("empty stdin", dict(raw="")),
        ("top-level list", dict(raw="[1,2,3]")),
        ("no tool_name", dict(raw=json.dumps({"tool_input": {"query": "SELECT 1"}}))),
        ("wrong tool", dict(raw=json.dumps({"tool_name": "Bash",
                                            "tool_input": {"command": "ls"}}))),
        ("tool_input is null", dict(raw=json.dumps({"tool_name": "mcp__supabase__execute_sql",
                                                    "tool_input": None}))),
        ("query is a dict", dict(session="s7", tool_input={"project_id": REF,
                                                           "query": {"a": 1}})),
        ("query missing", dict(session="s7", tool_input={"project_id": REF})),
        ("project_id is a list", dict(session="s7", tool_input={"project_id": [REF],
                                                                "query": "SELECT id FROM tenants"})),
        ("empty query", dict(session="s7", tool_input={"project_id": REF, "query": "   "})),
        ("cwd is null", dict(session="s7", cwd="")),
        # added 2026-09-19: a non-string cwd crashed the hook with TypeError
        # (exit 1) — the same class as the two AttributeErrors above, which the
        # original 11 cases did not cover.
        ("cwd is a list", dict(session="s7", cwd=["/x"])),
    ]
    ok = True
    for label, kw in bad:
        try:
            v, _, err = e.run(kw.pop("query", "SELECT id FROM tenants"), **kw)
        except AssertionError as ex:
            check(f"16: malformed — {label}", False, str(ex))
            ok = False
            continue
        if v != ALLOW:
            check(f"16: malformed — {label}", False, f"blocked: {err[:160]}")
            ok = False
    check("16: every malformed payload exits 0 and allows (12 cases)", ok)

    # a snapshot in an unreadable/garbage format must not block anything
    e = Env({"delta-agents": "# not a snapshot at all\n\njust prose, no tables\n"})
    e.run("SELECT 1 FROM tenants", project_id=REF)  # burn the hold
    v, _, err = e.run("SELECT whatever FROM made_up_table", project_id=REF)
    check("17: an unparseable snapshot validates nothing", v == ALLOW, err[:200])

    # no snapshot anywhere on the machine
    e = Env({})
    e.run("SELECT 1 FROM tenants", project_id=REF)
    v, _, err = e.run("SELECT whatever FROM made_up_table", project_id=REF)
    check("18: no snapshot at all validates nothing", v == ALLOW, err[:200])

    # =========================================================================
    # P4 (2026-10-13): the escapes and false blocks of the 10-13 self-audit.
    # Queries marked with a session id are the real queries from that session,
    # literals shortened.
    # =========================================================================

    # ------------------------- 19: qualified columns are scoped to THEIR table --
    delta = build_snapshot(REF, DELTA_TABLES, prose=DELTA_PROSE, notes=DELTA_NOTES)
    e = Env({"delta-agents": delta}); e.primed()
    v, _, err = e.run("SELECT t.slug, t.name FROM tenants t")
    check("19a: tenants.name is blocked though tenant_contacts has `name` (516501e7)",
          v == BLOCK and "'name'" in err, err[:300])
    check("19a2: the block says which table does have it",
          "tenant_contacts" in err, err[:400])
    v, _, err = e.run("SELECT slug, name FROM tenants WHERE id = '0a0a0001';")
    check("19b: the bare form is blocked too (516501e7, exact shape)",
          v == BLOCK and "'name'" in err, err[:300])
    c909 = ("-- schema-repo: delta-agents\nselect left(w.id::text,8) wf, "
            "w.webhook_token_encrypted is not null has_encrypted_url, t.slug, t.{col} "
            "from tenant_workflows w join tenants t on t.id=w.tenant_id "
            "where w.tenant_id='0a0a0002';")
    v, _, err = e.run(c909.format(col="name"))
    check("19c: t.name on an aliased tenants is blocked (c909c108)",
          v == BLOCK and "'name'" in err, err[:300])
    v, _, err = e.run(c909.format(col="display_name"))
    check("19d: ...and so is the follow-up guess t.display_name (c909c108)",
          v == BLOCK and "display_name" in err, err[:300])
    v, _, err = e.run("SELECT a.id, a.name, a.status, a.config->'voice'->>'engine' AS engine "
                      "FROM tenant_agents a WHERE a.tenant_id='0a0a0003'::uuid "
                      "AND a.config ? 'voice' ORDER BY a.name;")
    check("19e: a.status on tenant_agents is blocked (b4fb681c)",
          v == BLOCK and "'status'" in err, err[:300])
    check("19e2: ...while its real `name` column is not flagged", "'name'" not in err, err[:300])
    v, _, err = e.run("SELECT a.id, a.name FROM tenant_agents a")
    check("19f: a column literally called `name` is a real column, not a header row",
          v == ALLOW, err[:300])
    v, _, err = e.run("SELECT status FROM tenant_voice_calls WHERE tenant_id = 'x' LIMIT 5")
    check("19g: bare `status` on tenant_voice_calls is blocked (9d9607ee)",
          v == BLOCK and "'status'" in err, err[:300])
    v, _, err = e.run("select w.balance_minor, (select json_build_object('amount', l.amount_minor, "
                      "'type', l.entry_type, 'after', l.balance_after_minor) from wallet_ledger l "
                      "where l.id = '0a0a0004') as ledger_row from wallets w where w.id = 'd7b0';")
    check("19h: l.entry_type on `wallet_ledger` (partitioned parent) is blocked (9d9607ee)",
          v == BLOCK and "entry_type" in err
          and "wallet_ledger columns per the snapshot: amount_minor, balance_after_minor, id, type"
          in err, err[:300])
    v, _, err = e.run("SELECT c.name, c.display_name, c.email FROM tenant_contacts c")
    check("19i: real qualified columns still pass", v == ALLOW, err[:300])
    v, _, err = e.run("SELECT a.notified_at FROM tenant_alerts a")
    check("19j: a table.column named in a drift note passes for THAT table", v == ALLOW, err[:300])
    v, _, err = e.run("SELECT t.notified_at FROM tenants t")
    check("19k: ...but not for another table", v == BLOCK, err[:300])
    v, _, err = e.run("SELECT k.provider, a.name FROM agents a JOIN tenant_agents k ON k.id = a.id")
    check("19l: a table named only in the wrong-guesses section is still unknown",
          v == BLOCK and "'agents'" in err, err[:300])
    # If "## `contact_id` type varies by table" were read as a table heading,
    # x would resolve to it and x.anything would be blocked as appearing nowhere.
    v, _, err = e.run("SELECT x.anything FROM contact_id x")
    check("19m: a prose heading that starts with a backticked word is not a table",
          v == ALLOW, err[:300])

    # --------- 20: Operator Base format, and guesses riding on a catalog query --
    ob = build_snapshot(REF, OB_TABLES, prose=OB_PROSE, style="ob")
    e = Env({"90-day-cmaa-game-app": ob}); e.primed()
    v, _, err = e.run("SELECT tm.status, tm.member_user_id FROM team_members tm")
    check("20a: tm.member_user_id is blocked, real column suggested (e1d873ff)",
          v == BLOCK and "member_user_id" in err and "member_id" in err, err[:300])
    v, _, err = e.run("select up.timezone, count(*) n from user_profiles up join auth.users u "
                      "on u.id = up.id where u.raw_app_meta_data->>'role' in ('elite','admin') "
                      "group by 1 order by 2 desc limit 15")
    check("20b: up.id is blocked where user_profiles has no id (e1d873ff)",
          v == BLOCK and "'id'" in err, err[:300])
    v, _, err = e.run("SELECT p.name, p.title FROM prompt_files p")
    check("20c: a bare-cell `name` column (OB format) is a real column", v == ALLOW, err[:300])
    v, _, err = e.run("select id, name, slug from tenants where id in ('0a0a0005')")
    check("20c2: OB's guesses table saying `tenants` does not exist no longer whitelists it",
          v == BLOCK and "'tenants'" in err, err[:300])
    e1d8 = ("select json_build_object(\n 'team_cols', (select string_agg(column_name||':'||data_type, "
            "', ' order by ordinal_position) from information_schema.columns where "
            "table_schema='public' and table_name='team_members'),\n 'team_counts', (select "
            "json_agg(x) from (select tm.status, u.raw_app_meta_data->>'role' member_role, "
            "count(*) n from team_members tm left join auth.users u on u.id = tm.{col} "
            "group by 1, 2) x))")
    v, _, err = e.run(e1d8.format(col="member_user_id"), session="s20")
    check("20d: a guess riding on an information_schema subquery is still validated (e1d873ff)",
          v == BLOCK and "member_user_id" in err, err[:300])
    v, _, err = e.run(e1d8.format(col="member_id"), session="s21")
    check("20e: the same mixed query with real columns passes, and is never held",
          v == ALLOW, err[:300])
    v, _, err = e.run("SELECT id FROM team_members", session="s21")
    check("20f: a mixed catalog query satisfies the schema-first hold", v == ALLOW, err[:300])
    v, _, err = e.run("SELECT extname FROM pg_extension", session="s22")
    check("20g: a catalog-only query is never held or validated", v == ALLOW, err[:300])
    # A query that consults the catalog about existence is not blocked on the
    # existence of a relation the snapshot lacks (made after it, 40d9332a).
    v, _, err = e.run("select to_regclass('public.billing_email_sends') as table_exists, "
                      "(select relrowsecurity from pg_class where oid = "
                      "'public.billing_email_sends'::regclass) as rls_on, "
                      "(select count(*) from public.billing_email_sends) as n_rows, "
                      "(select count(*) from cron.job) as jobs", session="s22")
    check("20h: a mixed catalog query is not blocked on relation existence", v == ALLOW, err[:300])

    # -------------- 21: a non-public relation the snapshot does not cover --
    e = Env({"delta-agents": delta}); e.primed()
    q9978 = ("SELECT t.slug, t.created_at, (SELECT count(*) FROM cron.job WHERE schedule "
             "LIKE '30 4 %') AS cron_jobs_at_0430 FROM public.tenants t WHERE t.created_at "
             ">= '2026-10-11'")
    v, _, err = e.run(q9978)
    check("21a: cron.job is held when the snapshot does not cover it (9978bd1e, 42P01)",
          v == BLOCK and "cron.job" in err and "pg_extension" in err, err[:300])
    v, _, err = e.run(q9978)
    check("21b: ...once per schema per session: the re-run passes", v == ALLOW, err[:300])
    v, _, err = e.run("SELECT jobid FROM cron.job_run_details")
    check("21c: another relation in the checked schema passes", v == ALLOW, err[:300])
    ok = True
    e.primed(session="s23")
    for q in ("SELECT id FROM auth.users", "SELECT id FROM storage.objects",
              "SELECT version FROM supabase_migrations.schema_migrations",
              "SELECT id FROM extensions.whatever", "SELECT id FROM realtime.messages"):
        v, _, err = e.run(q, session="s23")
        if v != ALLOW:
            check(f"21d: standard schema never held — {q}", False, err[:200])
            ok = False
    check("21d: standard Supabase schemas are never held", ok)
    e2 = Env({"90-day-cmaa-game-app": ob}); e2.primed()
    v, _, err = e2.run("SELECT jobname, schedule FROM cron.job")
    check("21e: a relation the snapshot itself names (`cron.job`) is not held", v == ALLOW, err[:300])
    v, _, err = e2.run("SELECT status FROM cron.job_run_details LIMIT 5")
    check("21e2: ...nor another relation of a schema the snapshot documents (pg_cron)",
          v == ALLOW, err[:300])
    v, _, err = e.run("SELECT substring(upper(t.slug) FROM t.slug) FROM tenants t")
    check("21f: alias.column after a FROM the neutralizer misses is not a schema",
          v == ALLOW, err[:300])

    # ---------------------------------------------- 22: path hints (fix 2) --
    root_env = Env({})
    plain = build_snapshot(REF, DELTA_TABLES, date="2026-10-10")
    with_outbound = build_snapshot(REF, dict(DELTA_TABLES, outbound_campaigns=["id", "status"]),
                                   date="2026-10-09")
    main_repo = make_repo(root_env.dev, "delta-agents", plain, git="main")
    wt = make_repo(os.path.join(root_env.root, "elsewhere"), "da-outbound-activate-1009",
                   with_outbound, git="worktree", main=main_repo)
    e = root_env; e.primed()
    v, _, err = e.run("SELECT id FROM outbound_campaigns")
    check("22a: without a hint the main snapshot is used (it lacks the table)", v == BLOCK, err[:200])
    v, _, err = e.run(f"-- schema-repo: {wt}\nSELECT id FROM outbound_campaigns")
    check("22b: an absolute path hint selects that worktree's snapshot (c4477e9f)",
          v == ALLOW, err[:300])
    v, _, err = e.run("-- schema-repo: ~/elsewhere/da-outbound-activate-1009\n"
                      "SELECT id, status FROM outbound_campaigns",
                      extra_env={"HOME": e.root})
    check("22c: a ~ path hint resolves too", v == ALLOW, err[:300])
    v, _, err = e.run(f"-- schema-repo: {wt}/docs/SCHEMA-PROD.md\nSELECT id FROM outbound_campaigns")
    check("22d: a hint may name the snapshot file itself", v == ALLOW, err[:300])
    v, _, err = e.run("-- schema-repo: /nope/missing-worktree\nSELECT id FROM tenatns")
    check("22e: a hint that resolves to nothing says so in the block",
          v == BLOCK and "did not resolve" in err and "/nope/missing-worktree" in err, err[:400])
    v, _, err = e.run("-- schema-repo: no-such-repo\nSELECT id FROM tenants", session="s24")
    check("22f: ...and in the once-per-session hold", v == BLOCK and "did not resolve" in err,
          err[:400])

    # ------------------------------- 23: one snapshot per project (fix 4) --
    # Every copy is a dump of the same prod database, so the NEWEST dump wins
    # wherever it lives; a main checkout wins ties. (P4 proposed "the main
    # checkout, always"; on 2026-10-13 both main checkouts held the stalest
    # copy on the machine, so that rule would have blocked real columns.)
    e = Env({})
    with_widgets = build_snapshot(REF, dict(DELTA_TABLES, tenant_widgets=["id", "label"]),
                                  date="2026-08-27")
    main_repo = make_repo(e.dev, "delta-agents", with_widgets, git="main")
    # `da-wt` has the SAME header stamp and sorts before `delta-agents`: v3's
    # tie-break by path picked it. The `-old` copies are stale worktree copies.
    make_repo(e.dev, "da-wt", build_snapshot(REF, DELTA_TABLES, date="2026-08-27"),
              git="worktree", main=main_repo)
    for i in range(4):
        old = make_repo(e.dev, f"delta-agents-old{i}",
                        build_snapshot(REF, DELTA_TABLES, date="2026-08-01"),
                        git="worktree", main=main_repo)
    v, _, err = e.run("SELECT id FROM tenants")
    check("23a: the hold names the main checkout's snapshot",
          v == BLOCK and f"Snapshot: {os.path.join(main_repo, 'docs', 'SCHEMA-PROD.md')}" in err,
          err[:400])
    check("23b: ...and lists a few of the other copies, not all of them",
          "and 2 more" in err, err[:600])
    v, _, err = e.run("SELECT w.id, w.label FROM tenant_widgets w")
    check("23c: the main checkout wins over stale and same-stamp worktree copies",
          v == ALLOW, err[:300])
    e.primed(session="s25")
    v, _, err = e.run("SELECT w.id, w.label FROM tenant_widgets w", session="s25", cwd=old)
    check("23d: cwd inside a stale copy's repo no longer pins that copy (c4477e9f)",
          v == ALLOW, err[:300])
    v, _, err = e.run("-- schema-repo: da-wt\nSELECT w.id FROM tenant_widgets w")
    check("23e: a hint naming a worktree uses that worktree's copy", v == BLOCK, err[:300])
    e = Env({})
    main_repo = make_repo(e.dev, "delta-agents", with_widgets, git="main")
    make_repo(e.dev, "da-refreshed-1011",
              build_snapshot(REF, dict(DELTA_TABLES, tenant_widgets=["id", "label"],
                                       tenant_gadgets=["id"]), date="2026-10-11"),
              git="worktree", main=main_repo)
    e.primed()
    v, _, err = e.run("SELECT g.id FROM tenant_gadgets g")
    check("23f: a worktree copy refreshed after the main checkout's wins (the real 10-13 state)",
          v == ALLOW, err[:300])

    # ------------------------------------ 24: own-migration overlay (fix 3) --
    e = Env({"delta-agents": delta}); e.primed(session="s30")
    migration = (
        "-- widgets\nCREATE TABLE IF NOT EXISTS public.tenant_widgets (\n"
        "  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),\n  label text NOT NULL\n);\n"
        "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS display_label text, "
        "ADD COLUMN \"Archived_At\" timestamptz, ADD CONSTRAINT tenants_label_chk "
        "CHECK (display_label <> '');\n"
        "ALTER TABLE ONLY public.tenant_contacts ADD phone_e164 text;\n"
        "ALTER TABLE public.tenants RENAME COLUMN config TO settings_json;\n"
        "DO $$ BEGIN ALTER TABLE tenants ADD COLUMN IF NOT EXISTS region text; END $$;\n"
        "CREATE SCHEMA IF NOT EXISTS ops;\nCREATE TABLE ops.jobs (id bigint);\n"
        "CREATE OR REPLACE VIEW widget_totals AS SELECT count(*) AS total FROM tenant_widgets;\n"
        "COMMENT ON COLUMN tenants.region IS 'ADD COLUMN not_a_real_column';\n")
    v, out, _ = e.run("", session="s30", tool="mcp__supabase__apply_migration",
                      event="PostToolUse",
                      tool_input={"project_id": REF, "name": "00191_widgets", "query": migration})
    check("24a: the PostToolUse names what the migration created",
          v == ALLOW and "tenant_widgets" in out and "display_label" in out, out[:400])
    v, _, err = e.run("SELECT id FROM tenants", session="s30")
    check("24b: the re-armed hold still fires once after a migration", v == BLOCK, err[:200])
    for label, q in [
        ("a table it created", "SELECT w.id, w.label FROM tenant_widgets w"),
        ("ADD COLUMN IF NOT EXISTS, and a second ADD COLUMN, quoted",
         "SELECT t.display_label, t.archived_at FROM tenants t"),
        ("ADD (no COLUMN keyword) on ONLY public.x", "SELECT c.phone_e164 FROM tenant_contacts c"),
        ("RENAME COLUMN ... TO", "SELECT t.settings_json FROM tenants t"),
        ("ADD COLUMN inside a DO block", "SELECT region FROM tenants"),
        ("a schema-qualified table in a new schema", "SELECT id FROM ops.jobs"),
        ("a view it created", "SELECT v.total FROM widget_totals v"),
    ]:
        v, _, err = e.run(q, session="s30")
        check(f"24c: own migration — {label}", v == ALLOW, err[:300])
    v, _, err = e.run("SELECT t.not_a_real_column FROM tenants t", session="s30")
    check("24d: names inside string literals are not read as created", v == BLOCK, err[:300])
    v, _, err = e.run("SELECT t.never_added FROM tenants t", session="s30")
    check("24e: the overlay is exact: other guesses on the table are still blocked",
          v == BLOCK, err[:300])
    e.primed(session="s31")
    v, _, err = e.run("SELECT w.id FROM tenant_widgets w", session="s31")
    check("24f: the overlay is per session", v == BLOCK, err[:300])

    e = Env({"delta-agents": delta, "other": build_snapshot(OTHER_REF, DELTA_TABLES)})
    e.primed(session="projects")
    e.run("", session="projects", tool="mcp__supabase__apply_migration",
          event="PostToolUse", tool_input={"project_id": REF, "query": migration})
    e.primed(session="projects", project_id=OTHER_REF)
    v, _, err = e.run("SELECT w.id FROM tenant_widgets w", session="projects", project_id=OTHER_REF)
    check("24g: migration names cannot leak to another project", v == BLOCK, err[:300])
    for i, response in enumerate(({"success": False}, {"isError": True},
                                  {"error": "migration failed"}, {})):
        sid = "failed-migration-%s" % i
        e.primed(session=sid)
        e.run("", session=sid, tool="mcp__supabase__apply_migration", event="PostToolUse",
              tool_input={"project_id": REF, "query": migration}, tool_response=response)
        v, _, err = e.run("SELECT w.id FROM tenant_widgets w", session=sid)
        check("24h: failed or unknown migration result %s teaches nothing" % i,
              v == BLOCK and "missing" in err, err[:300])

    # --------------------- 25: no new false blocks where attribution is unsure --
    e = Env({"delta-agents": delta}); e.primed()
    v, _, err = e.run("SELECT (SELECT t.name FROM tenant_agents t LIMIT 1) AS a, "
                      "(SELECT t.slug FROM tenants t LIMIT 1) AS b")
    check("25a: an alias bound to two tables falls back to the snapshot-wide check",
          v == ALLOW, err[:300])
    v, _, err = e.run("SELECT (SELECT t.zzz_nowhere FROM tenant_agents t LIMIT 1) AS a, "
                      "(SELECT t.slug FROM tenants t LIMIT 1) AS b")
    check("25b: ...which still blocks a name that is nowhere", v == BLOCK, err[:300])
    for label, q in [
        ("a CTE alias", "WITH x AS (SELECT id FROM tenants) SELECT x.whatever FROM x"),
        ("a non-public table alias", "SELECT u.raw_app_meta_data FROM auth.users u"),
        ("a derived-table alias", "SELECT d.n FROM (SELECT count(*) AS n FROM tenants) d"),
        ("a function alias", "SELECT kv.key, kv.value FROM tenants t, jsonb_each(t.config) kv"),
        ("a renamed column alias", "SELECT t.email FROM tenants AS t(id, email)"),
        ("a renamed column absent everywhere", "SELECT t.brand_new_name FROM tenants t(id, brand_new_name)"),
    ]:
        v, _, err = e.run(q)
        check(f"25c: unresolved alias is not validated — {label}", v == ALLOW, err[:300])
    v, _, err = e.run("SELECT e.slug FROM legacy_events e")
    check("25d: a table with no column list falls back to the snapshot-wide check",
          v == ALLOW, err[:300])
    v, _, err = e.run("SELECT e.zzz_nowhere FROM legacy_events e")
    check("25e: ...which still blocks a name that is nowhere", v == BLOCK, err[:300])

    # -------------------------------------------- 26: still fails open --
    e = Env({"delta-agents": delta}); e.primed(session="s40")
    ok = True
    for label, ti in [("query is a dict", {"name": "x", "query": {"a": 1}}),
                      ("query is a list", {"name": "x", "query": ["CREATE TABLE a (id int)"]}),
                      ("name is a number", {"name": 7, "query": "ALTER TABLE"}),
                      ("tool_input is a list", ["CREATE TABLE a (id int)"])]:
        try:
            v, _, err = e.run("", session="s40", tool="mcp__supabase__apply_migration",
                              event="PostToolUse", tool_input=ti)
        except AssertionError as ex:
            check(f"26a: malformed apply_migration — {label}", False, str(ex))
            ok = False
            continue
        if v != ALLOW:
            check(f"26a: malformed apply_migration — {label}", False, err[:160])
            ok = False
    check("26a: malformed apply_migration payloads exit 0 (4 cases)", ok)
    e.run("SELECT id FROM tenants", session="s40")  # burn the re-armed hold
    for suffix, junk in ((".created", "{not json"), (".schemas", "\x00\x01")):
        with open(os.path.join(e.state, "s40" + suffix), "w") as f:
            f.write(junk)
    try:
        v, _, err = e.run("SELECT t.slug FROM tenants t", session="s40")
        check("26b: corrupt overlay and schema state files are ignored", v == ALLOW, err[:300])
    except AssertionError as ex:
        check("26b: corrupt overlay and schema state files are ignored", False, str(ex))
    blocker = os.path.join(e.root, "not-a-dir")
    with open(blocker, "w") as f:
        f.write("x")
    try:
        v, _, err = e.run("SELECT t.slug FROM tenants t", session="s41",
                          extra_env={"SQL_GUARD_STATE_DIR": os.path.join(blocker, "state")})
        check("26c: an unwritable state dir does not hold every query forever",
              v == ALLOW, err[:300])
    except AssertionError as ex:
        check("26c: an unwritable state dir does not hold every query forever", False, str(ex))

    for d in _dirs:
        shutil.rmtree(d, ignore_errors=True)
    total = passed + failed
    print(f"\n{passed}/{total} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
