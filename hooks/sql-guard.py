#!/usr/bin/env python3
"""PreToolUse guard for mcp__supabase__execute_sql (+ a PostToolUse note on
mcp__supabase__apply_migration).

v1 (2026-07-11) mechanized two prose rules a 60-session audit showed were
routinely skipped under momentum:
  1. Multi-statement SQL is always blocked — execute_sql returns only the
     LAST statement's result, so earlier output is silently lost.
  2. Schema-first: the first data query of a session is held once, pointing
     at the schema snapshot, to kill column-name guessing.

v2 (2026-07-19 weekly audit, P3): the one-time hold worked 4/4 on first
queries, but guessing resumed on LATER queries. Added:
  3. Per-query table validation against docs/SCHEMA-PROD.md.
  4. Snapshot staleness: >7 days old holds the first query once.

v3 (2026-09-19, making sql-guard.test.py green). The suite is the spec; every
change below is a test it asserts:
  5. Snapshot resolution is by PROJECT REF, not by walking up from cwd. Each
     snapshot declares its project in the header ("Supabase prod project `X`",
     where X may be a $VAR resolved from settings.local.json); a snapshot is
     used only when its ref equals the call's project_id. THE 2026-08-28 BUG
     this fixes: cwd-relative resolution validated project B's query against
     project A's snapshot. An unmatched ref now disables validation entirely
     rather than validating against the wrong file. `-- schema-repo: <dir>`
     in the query overrides. Several snapshots claiming one ref (repo +
     worktrees, the normal state of ~/dev) pick one and say so in the hold.
  6. Column validation, in its most conservative possible form: a name is an
     offender only when it appears NOWHERE in the resolved snapshot document,
     and only when attribution is unambiguous — a qualified alias.column whose
     alias resolves to a snapshot table, or a bare name in a query matching
     SIMPLE_SELECT, a closed grammar covering exactly
     `select a, b from t [where a = 'x'] [limit n]`. The grammar replaced a
     token blacklist after two QA passes found four false-positive classes in
     the blacklist in one hour; a whitelist of shapes cannot drift that way.
     (Superseded in part by v4 item 9.)
  7. apply_migration on PostToolUse prints a "snapshot now stale" note and
     re-arms the once-per-session hold, citing the migration.
  8. Malformed payloads ALWAYS exit 0. A top-level JSON list, a non-string
     `query` and a non-string `cwd` all crashed v2 with AttributeError/TypeError,
     i.e. exit 1 — a hook that exits 1 is a hook that broke. Every field read
     off the payload is now type-checked before use. Never block on input that
     could not be parsed.

v4 (2026-10-13 self-audit, P4: in one week 9 name guesses got past the guard
and failed in Postgres, and 11 queries on real tables were blocked):
  9. Columns are checked against THEIR table. v3 let `t.name` through for any
     alias because some other table has a `name` column. An alias bound to
     exactly one snapshot table is now checked against that table's column
     list, plus `table.column` mentions in drift notes (never in a "wrong
     guesses" section, which names the guesses) and the session's own
     migrations. An alias bound to several relations, or a table whose
     section lists no columns, keeps the v3 snapshot-wide check; an alias
     bound to no snapshot table is still not validated. The bare-name grammar
     is scoped the same way. A column called `name` is no longer dropped from
     a table's list as if it were the header row.
 10. A relation in a non-public schema that is neither a standard Supabase
     schema nor named in the snapshot (cron.job, net._http_response) is held
     once per schema per session: such a schema exists only if an extension
     or a migration made it (42P01 on cron.job, session 9978bd1e).
 11. `-- schema-repo:` takes a path (absolute, ~, or relative to the dev root
     or cwd; a repo, a worktree or the snapshot file itself) as well as a repo
     name. A hint that resolves to nothing is named in every hold and block
     instead of being dropped without a word.
 12. Own-migration overlay: apply_migration's PostToolUse records what its
     SQL creates (CREATE TABLE / VIEW, ADD COLUMN, RENAME) in a per-session
     state file, and later queries in that session treat those names as known.
 13. One snapshot per project, chosen by content age, not by location: when
     several copies declare one ref, the NEWEST header wins (each copy is a
     dump of the same prod database); ties go to the repo cwd is inside, then
     to a main checkout (.git is a directory), then to path order. The hold
     names the pick and why, and lists 3 of the other ~150 copies, not all.
     (P4 asked for "the main checkout's copy"; on this machine that is the
     stalest copy — see choose_copy.)
 14. A query that mixes catalog relations with data tables still satisfies
     the schema-first hold, and its columns on snapshot tables are now
     checked (session e1d873ff's guesses rode in on an information_schema
     subquery). Relation existence (Rules 3 and 5) is not checked in such a
     query: it is consulting the catalog about exactly that. A catalog-only
     query still always passes.

The bias, from the suite's header: FALSE NEGATIVES ARE ACCEPTABLE, FALSE
POSITIVES ARE NOT. Every rule here fails open on any parse uncertainty, and
any state the hook cannot read or write disables the rule that needs it.

Exit 0 = allow. Exit 2 = block (stderr is shown to Claude).
"""

import datetime
import difflib
import glob
import hashlib
import json
import os
import re
import sys

SNAPSHOT_RELPATH = os.path.join("docs", "SCHEMA-PROD.md")
SNAPSHOT_MAX_STALE_DAYS = 7
SNAPSHOT_MAX_BYTES = 8 * 1024 * 1024  # a hint may name any file; never slurp a huge one
HEADER_LINES = 20          # header region scanned for the project ref + date
PROBE_BYTES = 8192         # bytes read per candidate when probing that header
OTHERS_SHOWN = 3           # other snapshot copies named in a hold (there are ~150)

DEV_ROOT = os.environ.get("SQL_GUARD_DEV_ROOT") or os.path.expanduser("~/dev")
SETTINGS = os.environ.get("SQL_GUARD_SETTINGS") or os.path.expanduser(
    "~/.claude/settings.local.json")
STATE_DIR = os.environ.get("SQL_GUARD_STATE_DIR") or os.path.join(
    "/tmp", f"claude-sql-guard-{os.getuid()}")

# Words that are never a column reference. Only used to SUPPRESS blocking, so
# an omission here can cost a false positive — when in doubt, add the word.
SQL_NOISE = frozenset("""
select from where group by having order limit offset fetch first next rows row only
join left right full inner outer cross lateral natural on using as and or not
in is null true false unknown distinct all any some exists case when then else end
asc desc nulls last union intersect except with recursive materialized
insert into values update set delete returning conflict do nothing
array cast collate similar to like ilike between symmetric escape
current_date current_time current_timestamp localtime localtimestamp now
count sum avg min max coalesce nullif greatest least abs round length lower upper
explain analyze verbose costs settings buffers format begin commit rollback savepoint
table tablesample repeatable window partition over range groups preceding following
unbounded current filter within of share no wait skip locked for nowait ties key
at zone local isnull notnull epoch century millennium quarter dow doy
ctid xmin xmax cmin cmax tableoid
day hour minute second millisecond microsecond week month year decade timezone
text integer int int2 int4 int8 bigint smallint numeric decimal real float
double precision boolean bool date timestamp timestamptz time timetz interval
uuid json jsonb varchar character char bytea serial bigserial inet cidr macaddr
money xml tsvector tsquery point line lseg box path polygon circle citext vector
""".split())

# Schemas a Supabase project has out of the box, plus the catalogs. A relation
# in one of them is out of the snapshot's scope (it covers `public`) and is
# never held. Any OTHER non-public schema (cron, net, pgmq, a custom one)
# exists only if an extension or a migration created it, so it is held once.
STANDARD_SCHEMAS = frozenset("""
auth storage extensions realtime vault graphql graphql_public pgsodium
pgsodium_masks pgbouncer supabase_functions supabase_migrations
information_schema pg_catalog pg_toast
""".split())

# The ONLY query shape the bare-column scan will look at:
#   select [distinct] a, b from [public.]t [where a = 'x' and b > 3] [limit 5] [;]
# Literals are already collapsed to '' by strip_sql. No functions, casts,
# aliases, joins, commas after the table, subqueries, CTEs, ORDER BY, GROUP BY,
# locking clauses or operator keywords can appear: any of them and the query
# simply does not match, so nothing in it is validated as a column.
_NAME = r"[a-z_]\w*"
_PRED = (rf"{_NAME}\s*(?:=|<>|!=|<=|>=|<|>)\s*(?:''|\d+(?:\.\d+)?)")
SIMPLE_SELECT = re.compile(
    rf"^select\s+(?:distinct\s+)?(?P<cols>{_NAME}(?:\s*,\s*{_NAME})*)"
    rf"\s+from\s+(?P<tbl>[a-z_][\w.]*)"
    rf"(?:\s+where\s+(?P<pred>{_PRED}(?:\s+(?:and|or)\s+{_PRED})*))?"
    rf"(?:\s+limit\s+\d+)?\s*;?\s*$"
)

# A relation and the alias after it: FROM/JOIN/UPDATE/INTO x [AS] a.
ALIAS_RE = re.compile(r"\b(?:from|join|update|into)\s+(?:lateral\s+|only\s+)?"
                      r"([a-z_][\w.]*)\b(?!\s*\()\s*(?:as\s+)?([a-z_]\w*)?")
# The alias of a parenthesised FROM item: `(SELECT ...) d`, `fn(x) AS kv`.
# Over-matches output aliases (`count(*) n`); that only ever makes a name
# ambiguous, which falls back to the v3 check, never to a stricter one.
DERIVED_ALIAS_RE = re.compile(r"\)\s*(?:as\s+)?([a-z_]\w*)")
QUALIFIED_RE = re.compile(r"(?<![\w.])([a-z_]\w*)\.([a-z_]\w*)\b")
OTHER = "<other>"  # alias_map marker: also bound to something not in the snapshot

HINT_RE = re.compile(r"--\s*schema-repo:\s*([\w./~@-]+)")
CATALOG_RE = re.compile(r"\b(information_schema|pg_[a-z_]+)\b", re.I)


def strip_sql(q: str) -> str:
    """Remove string literals, dollar-quoted bodies, and comments so structural
    checks don't false-positive.

    Single left-to-right pass: strings/dollar-bodies/comments are consumed by ONE
    alternation, so a `--` inside a quoted region can never be eaten as a comment.
    (Sequential re.sub passes with comments first false-blocked legit single
    statements AND false-passed real multi-statement SQL — QA finding 2026-07-11.)
    """
    return re.sub(
        r"'(?:[^']|'')*'"  # standard string literal ('' = escaped quote)
        r'|"(?:[^"]|"")*"'  # double-quoted identifier / COLLATE "C" (QA 2026-09-19)
        r"|\$([A-Za-z_][A-Za-z0-9_]*|)\$.*?\$\1\$"  # dollar-quoted body, tag may have digits or be empty
        r"|--[^\n]*"  # line comment
        r"|/\*.*?\*/",  # block comment
        # strings/dollar-bodies collapse to a placeholder token; comments must
        # vanish entirely — replacing a trailing "-- comment" with '' made
        # "SELECT 1; -- done" look multi-statement (QA iteration-2 finding)
        lambda m: "" if m.group(0).startswith("--") or m.group(0).startswith("/*") else "''",
        q,
        flags=re.S,
    )


def neutralize_from_operators(s: str) -> str:
    """Blank keywords that look like a clause but are not: the FROM of IS [NOT]
    DISTINCT FROM and of EXTRACT/SUBSTRING/TRIM/OVERLAY/POSITION, and the UPDATE
    of the FOR UPDATE row-locking clause.

    Without this, `WHERE slug IS DISTINCT FROM created_at` and
    `trim(both ' ' FROM slug)` read "created_at"/"slug" as tables and block a
    perfectly legal query (the suite's alias/keyword group, 4 of its 13 cases).
    """
    s = re.sub(r"\bis\s+(?:not\s+)?distinct\s+from\b", " <> ", s)
    # FOR UPDATE / FOR SHARE is a row-locking clause; without this the UPDATE
    # pattern reads "SELECT ... FOR UPDATE SKIP LOCKED" as UPDATE of a table
    # named "skip" (QA 2026-09-19: 237 of 2370 real-schema queries, v2 and v3).
    s = re.sub(r"\bfor\s+(?:no\s+key\s+|key\s+)?(?:update|share)\b", " ", s)
    s = re.sub(
        r"\b(extract|substring|substr|trim|overlay|position)\s*\(([^()]*?)\bfrom\b",
        lambda m: f"{m.group(1)}({m.group(2)} ", s)
    return s


# ---------------------------------------------------------------- snapshots --

def settings_env() -> dict:
    """The `env` map from settings.local.json, used to resolve a $VAR ref."""
    try:
        with open(SETTINGS, encoding="utf-8", errors="replace") as f:
            data = json.load(f)
        env = data.get("env") if isinstance(data, dict) else None
        return {str(k): str(v) for k, v in env.items()} if isinstance(env, dict) else {}
    except Exception:
        return {}


def declared_ref(header: str):
    """The project ref a snapshot's header declares, $VARs resolved. None if
    the header declares none (such a snapshot is never matched to a call)."""
    m = re.search(r"project\s+`([^`]+)`", header, re.I)
    if not m:
        return None
    ref = m.group(1).strip()
    if ref.startswith("$"):
        return settings_env().get(ref[1:].lstrip("{").rstrip("}")) or None
    return ref or None


def header_of(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "\n".join(f.read(PROBE_BYTES).splitlines()[:HEADER_LINES])
    except Exception:
        return ""


def snapshot_age_days(text: str):
    """Age in days from the first YYYY-MM-DD in the header lines; None if
    no parseable date (fail open — absence of a date never blocks)."""
    for line in text.splitlines()[:HEADER_LINES]:
        m = re.search(r"(\d{4}-\d{2}-\d{2})", line)
        if m:
            try:
                gen = datetime.date.fromisoformat(m.group(1))
            except ValueError:
                continue
            return (datetime.date.today() - gen).days
    return None


def header_stamp(path: str) -> str:
    """'YYYY-MM-DD HH:MM' from the first dated header line, '' if none. Only
    used to ORDER copies, so the minutes matter when two share a date."""
    for line in header_of(path).splitlines():
        m = re.search(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?", line)
        if m:
            return f"{m.group(1)} {m.group(2) or '00:00'}"
    return ""


def is_main_checkout(repo: str) -> bool:
    """A repo's main checkout has a .git DIRECTORY; a `git worktree add`
    checkout has a .git FILE (a gitdir pointer)."""
    return os.path.isdir(os.path.join(repo, ".git"))


def resolve_hint(token: str, cwd: str):
    """(snapshot path or None, [paths tried]) for a `-- schema-repo:` value: a
    repo name under DEV_ROOT, or a path (absolute, ~, or relative to DEV_ROOT
    then cwd) to a repo, a worktree, or the snapshot file itself."""
    if token.startswith("~"):
        bases = [os.path.expanduser(token)]
    elif os.path.isabs(token):
        bases = [token]
    else:
        bases = [os.path.join(DEV_ROOT, token)]
        if isinstance(cwd, str) and cwd:
            bases.append(os.path.join(cwd, token))
    tried = []
    for base in bases:
        base = os.path.normpath(base)
        if os.path.isfile(base):
            return base, tried
        candidate = os.path.join(base, SNAPSHOT_RELPATH)
        if os.path.isfile(candidate):
            return candidate, tried
        tried.append(candidate)
    return None, tried


def choose_copy(matches, cwd: str):
    """One snapshot out of several that declare the same ref. Returns
    (path, why). Every copy is a dump of the SAME prod database, so the newest
    dump is the most accurate one wherever it lives. Ties (the copies a
    worktree inherited from one refresh) go to the repo cwd is inside, then to
    a main checkout, then to path order.

    Not "the main checkout always": on 2026-10-13 both main checkouts held the
    STALEST copy on the machine (delta-agents on a feature branch at
    2026-09-14, Operator Base's local main at 2026-09-18, while worktrees cut
    from origin/main held 2026-10-11 and 2026-10-02). And not v3's "the copy
    in the repo cwd is inside, however old": that pinned session c4477e9f to a
    25-day-old copy. Nor v3's tie-break by path alone, under which every `da-*`
    worktree sorted ahead of `delta-agents`."""
    repo = {p: os.path.realpath(os.path.dirname(os.path.dirname(p))) for p in matches}
    stamp = {p: header_stamp(p) for p in matches}
    here = os.path.realpath(cwd) if isinstance(cwd, str) and cwd else ""

    def in_cwd(p):
        return bool(here) and (here == repo[p] or here.startswith(repo[p] + os.sep))

    pick = sorted(sorted(matches),
                  key=lambda p: (stamp[p], in_cwd(p), is_main_checkout(repo[p])),
                  reverse=True)[0]
    why = f"the newest header ({stamp[pick] or 'undated'})"
    if in_cwd(pick):
        why += ", in the repo cwd is inside"
    elif is_main_checkout(repo[pick]):
        why += ", a main checkout"
    return pick, why + (". Every copy is a dump of the same prod database, so the newest "
                        "wins wherever it lives; a `-- schema-repo:` hint overrides")


def resolve_snapshot(project_id, cwd: str, raw_query: str):
    """Pick the snapshot for THIS call. Returns (path, others, reason, notes)
    where `path` is None when nothing resolved, `others` are the also-claiming
    candidates, `reason` is 'ok' | 'hint' | 'ambiguous' | 'unmatched', and
    `notes` are lines every hold and block repeats (an ignored hint, which
    copy was chosen and why)."""
    notes = []
    hint = HINT_RE.search(raw_query or "")
    if hint:
        path, tried = resolve_hint(hint.group(1), cwd)
        if path:
            return path, [], "hint", []
        notes.append(
            f"The `-- schema-repo: {hint.group(1)}` hint did not resolve to a snapshot "
            f"(looked for {', '.join(tried) or 'nothing'}), so it was IGNORED and the "
            f"snapshot was picked by project ref. Name a repo under {DEV_ROOT}, or give "
            "an absolute or ~ path to a repo, a worktree or its docs/SCHEMA-PROD.md.")

    if not isinstance(project_id, str) or not project_id.strip():
        return None, [], "unmatched", notes

    candidates = sorted(glob.glob(os.path.join(DEV_ROOT, "*", SNAPSHOT_RELPATH)))
    matches = [p for p in candidates if declared_ref(header_of(p)) == project_id.strip()]
    if not matches:
        return None, [], "unmatched", notes
    if len(matches) == 1:
        return matches[0], [], "ok", notes

    # Several repos/worktrees hold a snapshot for one project: the normal state
    # of ~/dev (about 150 copies, one per worktree, each frozen at creation).
    path, why = choose_copy(matches, cwd)
    others = [m for m in matches if m != path]
    shown = ", ".join(others[:OTHERS_SHOWN])
    if len(others) > OTHERS_SHOWN:
        shown += f" and {len(others) - OTHERS_SHOWN} more"
    notes.append(f"Several snapshots declare this project ref ({len(matches)}); using "
                 f"{why}. The others: {shown}.")
    return path, others, "ambiguous", notes


def read_snapshot(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(SNAPSHOT_MAX_BYTES)
    except Exception:
        return ""


# A table's heading: `### tenants`, ``### `tenants` `` or, since the 2026-10
# delta-agents snapshots, ``### `wallet_ledger` (partitioned parent)``. Not
# ``## `contact_id` type varies by table``: only a (...) may follow the name.
TABLE_HEADING_RE = re.compile(
    r"^#{2,4}\s+(?:`([A-Za-z_]\w*)`(?:\s+\([^()\n]*\))?|([A-Za-z_]\w*))\s*$")


def heading_table(line: str):
    m = TABLE_HEADING_RE.match(line)
    return (m.group(1) or m.group(2)).lower() if m else None


def snapshot_tables(text: str):
    """Table inventory from markdown headers (## table / ### table). Returns
    a set, or None when the format is unrecognized (fewer than 3 headers) —
    None means membership can't be judged, so validation is skipped."""
    tables = {t for t in map(heading_table, text.splitlines()) if t}
    return tables if len(tables) >= 3 else None


def strip_guess_sections(text: str) -> str:
    """The snapshot minus any section whose heading says guess/wrong/mistake.
    The real snapshots' "Common wrong guesses" tables list exactly the
    guesses (`tenants.name`, the `agents` table), so every allowance read
    from prose must be read from this, never from the whole document."""
    out, skip_level = [], None
    for line in text.splitlines():
        h = re.match(r"^(#{1,6})\s+(.*)$", line)
        if h:
            level = len(h.group(1))
            if skip_level is not None and level > skip_level:
                continue  # a subsection of the skipped section
            skip_level = level if re.search(r"guess|wrong|mistake", h.group(2), re.I) else None
        if skip_level is None:
            out.append(line)
    return "\n".join(out)


def snapshot_columns(text: str):
    """table -> set(column names), read from the first cell of each row of the
    markdown tables in that table's section. A row followed by a `| --- |`
    separator is a header row, whatever its words. (v3 instead skipped any
    cell reading column/columns/name, which dropped every real column called
    `name`: harmless while columns were checked snapshot-wide, a false block
    on `a.name` once they are checked per table.)"""
    out, cur = {}, None
    any_hdr = re.compile(r"^#{1,6}\s")
    row = re.compile(r"^\|\s*(`?)([A-Za-z_]\w*)`?\s*\|")
    sep = re.compile(r"^\|\s*:?-{3,}")
    lines = text.splitlines()
    for i, line in enumerate(lines):
        tbl = heading_table(line)
        if tbl:
            cur = tbl
            out.setdefault(cur, set())
            continue
        if any_hdr.match(line):
            cur = None  # a prose heading ("Applied AFTER this snapshot"): no table's rows
            continue
        if not cur:
            continue
        r = row.match(line)
        if not r:
            continue
        if i + 1 < len(lines) and sep.match(lines[i + 1]):
            continue  # header row
        name = r.group(2).lower()
        if not r.group(1) and name in ("column", "columns"):
            continue  # a header row with no separator under it
        out[cur].add(name)
    return out


def snapshot_tokens(prose: str):
    """EVERY word token in the snapshot minus its wrong-guess sections (pass
    strip_guess_sections output), drift notes included. Used where attribution
    to one table is impossible (the v3 check): a name found here is never an
    offender."""
    return set(re.findall(r"[a-z_][a-z0-9_]*", prose.lower()))


def snapshot_mentions(prose: str, known):
    """table -> columns the snapshot's prose (strip_guess_sections output)
    names as `table.column`, e.g. a drift note "`tenant_contacts.notes` is
    live in prod but absent from the body below"."""
    out = {}
    for tbl, col in QUALIFIED_RE.findall(prose.lower()):
        if tbl in known:
            out.setdefault(tbl, set()).add(col)
    return out


def snapshot_section(text: str, table: str) -> str:
    """The snapshot's section for `table` (up to 20 lines), or ''. Best effort."""
    lines = text.splitlines()
    start = None
    any_header = re.compile(r"^#{2,4}\s+\S")
    for i, line in enumerate(lines):
        if heading_table(line) == table.lower():
            start = i
            break
    if start is None:
        return ""
    out = [lines[start]]
    for line in lines[start + 1:start + 21]:
        if any_header.match(line):
            break
        out.append(line)
    return "\n".join(out).strip()


# ------------------------------------------------------------ query reading --

def cte_names(s: str):
    """Names bound by a WITH clause, including `x (a, b) AS (` and
    `x AS MATERIALIZED (`. A CTE is never validated as a table."""
    names = set()
    for m in re.finditer(r"(?:\bwith\s+(?:recursive\s+)?|,\s*)"
                         r"([a-z_]\w*)\s*(?:\([^()]*\)\s*)?as\s+(?:not\s+)?"
                         r"(?:materialized\s+)?\(", s):
        names.add(m.group(1))
    return names


def extract_relations(stripped: str):
    """{(schema, name)} for every relation the query reads or writes, lowercased;
    schema is '' when unqualified. CTE names and set-returning function calls
    are excluded. Deliberately dumb; anything it can't see simply isn't
    validated."""
    s = neutralize_from_operators(stripped.lower())
    ctes = cte_names(s)
    refs = set()
    for pat in (
        # \b before the lookahead prevents backtracking one char to defeat it
        # (without it, "unnest(" matched as table "unnes" — caught in testing).
        # LATERAL/ONLY are consumed as optional keywords so "JOIN LATERAL fn(...)"
        # validates fn (excluded by the paren lookahead), not the keyword itself
        # (QA 2026-07-19: 'lateral'/'only' were captured as phantom tables).
        r"\b(?:from|join)\s+(?:lateral\s+|only\s+)?([a-z_][\w.]*)\b(?!\s*\()",
        r"\bupdate\s+(?:only\s+)?([a-z_][\w.]*)",
        r"\binsert\s+into\s+([a-z_][\w.]*)",
        r"\bdelete\s+from\s+(?:only\s+)?([a-z_][\w.]*)",
    ):
        refs |= set(re.findall(pat, s))
    refs -= {"lateral", "only"}  # belt-and-braces: never validate SQL keywords
    out = set()
    for r in refs:
        parts = r.split(".")
        name = parts[-1]
        schema = parts[-2] if len(parts) > 1 else ""
        if name and not (not schema and name in ctes):
            out.add((schema, name))
    return out


def is_catalog_relation(schema: str, name: str) -> bool:
    return (schema in ("information_schema", "pg_catalog", "pg_toast")
            or schema.startswith("pg_") or name.startswith("pg_"))


def extract_tables(stripped: str):
    """Public-schema tables referenced by the query, schema prefix dropped.
    The snapshot covers `public` only, so auth.users / storage.objects are not
    absences — they are out of scope (QA 2026-09-19); catalogs (pg_class,
    unqualified) are never data tables."""
    return {name for schema, name in extract_relations(stripped)
            if schema in ("", "public") and not is_catalog_relation(schema, name)}


def alias_map(stripped: str, known):
    """alias or table name -> the set of snapshot tables it is bound to in this
    query. OTHER in a set means the name is ALSO bound to something that is
    not a public snapshot table (a derived table, a function, a non-public
    relation), so it cannot be pinned to one table. A name bound only to
    such things is absent, and its columns are never validated."""
    s = neutralize_from_operators(stripped.lower())
    ctes = cte_names(s)
    out, others, renamed = {}, set(), set()
    for m in ALIAS_RE.finditer(s):
        parts = m.group(1).split(".")
        tbl = parts[-1]
        schema = parts[-2] if len(parts) > 1 else ""
        alias = m.group(2) if m.group(2) and m.group(2) not in SQL_NOISE else None
        if alias and re.match(r"\s*\(", s[m.end():]):
            # SQL column alias lists rename the relation's exposed columns.
            # Without parsing that list, attribution is uncertain: fail open.
            renamed.add(alias)
            continue
        if tbl in known and tbl not in ctes and schema in ("", "public"):
            out.setdefault(tbl, set()).add(tbl)
            if alias and alias not in ctes:
                out.setdefault(alias, set()).add(tbl)
        elif alias:
            others.add(alias)
    for m in DERIVED_ALIAS_RE.finditer(s):
        if m.group(1) not in SQL_NOISE:
            others.add(m.group(1))
    for name in others:
        if name in out:
            out[name].add(OTHER)
    for name in renamed:
        out.pop(name, None)
    return out


def validate_columns(stripped: str, known, columns, tokens, mentions, overlay):
    """[(name, table, scoped)] for names this query attributes to a snapshot
    table that the snapshot does not have. scoped=True: checked against that
    one table's column list. scoped=False: the v3 check, used when attribution
    is ambiguous or the table lists no columns — the name appears NOWHERE in
    the snapshot. Empty on any uncertainty."""
    s = neutralize_from_operators(stripped.lower())
    ctes = cte_names(s)
    created = overlay["tables"]
    added = overlay["columns"]
    amap = alias_map(stripped, set(known) | created)
    wide = tokens.union(*added.values()) if added else tokens

    def scope_of(tbl):
        cols = columns.get(tbl)
        if not cols:
            return None
        return cols | mentions.get(tbl, set()) | added.get(tbl, set())

    offenders = []

    # qualified: alias.column, where the alias resolves to a snapshot table
    for m in QUALIFIED_RE.finditer(s):
        qual, col = m.group(1), m.group(2)
        bound = amap.get(qual)
        if not bound or qual in ctes or col in SQL_NOISE:
            continue
        if bound & created:
            continue  # a table this session's migration made: columns unknown
        tables = sorted(t for t in bound if t != OTHER)
        if len(bound) == 1:
            scope = scope_of(tables[0])
            if scope is not None:
                if col not in scope:
                    offenders.append((col, tables[0], True))
                continue
        if col not in wide:
            offenders.append((col, tables[0], False))

    # bare: ONLY when the whole query matches SIMPLE_SELECT — a closed grammar
    # (see its definition) that a query must match end to end to be scanned.
    #
    # This is deliberately a whitelist of query SHAPES, not a blacklist of
    # tokens. The blacklist version shipped on 2026-09-19 and two independent
    # QA passes found four distinct false-positive classes in it within the
    # hour: `AT TIME ZONE`/`ISNULL`/`COLLATE "C"` (unknown keywords), the alias
    # of a JOINed non-public table read as a column of the public one, the
    # second alias of a comma join, and the `E` of an E'...' escape string.
    # Each fix was another token or shape added to the blacklist, which is the
    # signature of an unbounded surface. A grammar cannot drift that way: a
    # query either matches these few productions or is never scanned at all.
    if not offenders and not ctes:
        m = SIMPLE_SELECT.match(s.strip())
        if m:
            tbl = m.group("tbl").split(".")[-1]
            schema = m.group("tbl").split(".")[-2] if "." in m.group("tbl") else ""
            if tbl in known and schema in ("", "public") and tbl not in created:
                scope = scope_of(tbl)
                names = [n.strip() for n in m.group("cols").split(",")]
                names += re.findall(r"(?:^|\band\b|\bor\b)\s*([a-z_]\w*)\s*(?:=|<|>|!)",
                                    m.group("pred") or "")
                for name in names:
                    if name in SQL_NOISE or name in amap or name == tbl:
                        continue
                    if scope is not None:
                        if name not in scope:
                            offenders.append((name, tbl, True))
                    elif name not in wide:
                        offenders.append((name, tbl, False))

    seen, out = set(), []
    for name, tbl, scoped in offenders:
        if (name, tbl) not in seen:
            seen.add((name, tbl))
            out.append((name, tbl, scoped))
    return out


def foreign_relations(stripped: str, prose: str, overlay):
    """[(schema, 'schema.name')] for relations in a non-public schema that is
    not a standard Supabase schema, that the snapshot never mentions (neither
    `schema.anything` nor its extension `pg_<schema>`: Operator Base's
    snapshot documents pg_cron and `cron.job`, and cron worked in 31 of its
    sessions), and that this session's migrations did not create."""
    s = neutralize_from_operators(stripped.lower())
    # A qualifier that is an alias is a column reference after a FROM the
    # neutralizer missed (`substring(upper(t.x) FROM t.y)`), not a schema.
    bound = {m.group(2) for m in ALIAS_RE.finditer(s) if m.group(2)}
    bound |= {m.group(1).split(".")[-1] for m in ALIAS_RE.finditer(s)}
    bound |= {m.group(1) for m in DERIVED_ALIAS_RE.finditer(s)}
    low = prose.lower()
    out = []
    for schema, name in sorted(extract_relations(stripped)):
        if (not schema or schema == "public" or schema in STANDARD_SCHEMAS
                or is_catalog_relation(schema, name) or schema in bound):
            continue
        rel = f"{schema}.{name}"
        if rel in overlay["relations"]:
            continue
        if re.search(r"(?<![\w.])(?:" + re.escape(schema) + r"\.[a-z_]|pg_"
                     + re.escape(schema) + r"\b)", low):
            continue
        out.append((schema, rel))
    return out


# ----------------------------------------------------------------- session --

def session_paths(session_id):
    name = re.sub(r"[^A-Za-z0-9_-]", "_", str(session_id or "nosession"))[:120] or "nosession"
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
    except Exception:
        return None, None
    return os.path.join(STATE_DIR, name), os.path.join(STATE_DIR, name + ".migration")


def write_quiet(path, text):
    if not path:
        return
    try:
        with open(path, "w") as f:
            f.write(text)
    except Exception:
        pass


def remove_quiet(path):
    if not path:
        return
    try:
        os.remove(path)
    except Exception:
        pass


def read_quiet(path):
    if not path:
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except Exception:
        return ""


def read_overlay(marker):
    """What this session's own migrations created, from <marker>.created:
    {'tables': set, 'columns': {table: set}, 'relations': set('schema.name')}.
    Empty on a missing or unreadable file."""
    overlay = {"tables": set(), "columns": {}, "relations": set()}
    try:
        data = json.loads(read_quiet(marker + ".created" if marker else "") or "{}")
    except Exception:
        return overlay
    if not isinstance(data, dict):
        return overlay
    for key in ("tables", "relations"):
        val = data.get(key)
        if isinstance(val, list):
            overlay[key] = {v for v in val if isinstance(v, str)}
    cols = data.get("columns")
    if isinstance(cols, dict):
        overlay["columns"] = {t: {c for c in v if isinstance(c, str)}
                              for t, v in cols.items()
                              if isinstance(t, str) and isinstance(v, list)}
    return overlay


def project_overlay_marker(marker, tool_input):
    """A migration in one project cannot teach names for another project."""
    ref = tool_input.get("project_id") if isinstance(tool_input, dict) else None
    if not marker or not isinstance(ref, str) or not ref:
        return None
    return marker + "." + hashlib.sha256(ref.encode()).hexdigest()[:20]


def migration_succeeded(response):
    """Learn only from a positive MCP success result, never an error envelope."""
    if isinstance(response, str):
        try:
            return migration_succeeded(json.loads(response))
        except ValueError:
            return False
    if not isinstance(response, dict) or response.get("isError") or response.get("error"):
        return False
    if response.get("success") is True:
        return True
    return any(migration_succeeded(b.get("text")) for b in response.get("content", [])
               if isinstance(b, dict) and b.get("type") == "text")


# Identifiers in migration SQL, which is read after lowercasing: plain, or
# "quoted" (quotes kept here, removed by _unquote).
_IDENT = r'(?:"(?:[^"]|"")+"|[a-z_][\w$]*)'
_QNAME = rf"{_IDENT}(?:\s*\.\s*{_IDENT})?"
MIG_CREATE_RE = re.compile(
    r"\bcreate\s+(?:or\s+replace\s+)?(?:(?:global|local)\s+)?"
    r"(?:(?:temp|temporary|unlogged)\s+)?(?:recursive\s+)?(?:materialized\s+)?"
    rf"(?:table|view)\s+(?:if\s+not\s+exists\s+)?({_QNAME})")
MIG_ALTER_RE = re.compile(
    rf"\balter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?({_QNAME})\s*\*?(.*?)(?:;|$)", re.S)
MIG_ADD_RE = re.compile(rf"\badd\s+(?:column\s+)?(?:if\s+not\s+exists\s+)?({_IDENT})")
MIG_RENAME_COL_RE = re.compile(rf"\brename\s+(?:column\s+)?({_IDENT})\s+to\s+({_IDENT})")
MIG_RENAME_TBL_RE = re.compile(rf"\brename\s+to\s+({_IDENT})")
NOT_A_COLUMN = frozenset({"constraint", "primary", "unique", "check", "foreign",
                          "exclude", "column", "if"})


def _unquote(ident: str) -> str:
    return ident[1:-1].replace('""', '"') if ident.startswith('"') else ident


def _split_qname(qname: str):
    parts = [_unquote(p) for p in re.findall(_IDENT, qname)]
    return (parts[-2] if len(parts) > 1 else ""), parts[-1]


def parse_migration(sql: str):
    """(tables, {table: columns}, relations) a migration's SQL creates: CREATE
    [MATERIALIZED] TABLE/VIEW, ALTER TABLE ... ADD [COLUMN] [IF NOT EXISTS]
    (any number per ALTER), RENAME [COLUMN] a TO b and RENAME TO. Public or
    unqualified names land in tables/columns, other schemas in relations as
    'schema.name'. Comments and string literals are removed first; dollar
    bodies are kept, so an ALTER inside a DO block counts."""
    text = re.sub(r"'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/",
                  lambda m: "''" if m.group(0).startswith("'") else " ",
                  sql, flags=re.S).lower()
    tables, columns, relations = set(), {}, set()

    def add_relation(schema, name):
        if schema in ("", "public"):
            tables.add(name)
        else:
            relations.add(f"{schema}.{name}")

    for m in MIG_CREATE_RE.finditer(text):
        add_relation(*_split_qname(m.group(1)))
    for m in MIG_ALTER_RE.finditer(text):
        schema, tbl = _split_qname(m.group(1))
        body = m.group(2)
        new_cols = [_unquote(c.group(1)) for c in MIG_ADD_RE.finditer(body)]
        new_cols += [_unquote(r.group(2)) for r in MIG_RENAME_COL_RE.finditer(body)
                     if _unquote(r.group(1)) not in ("constraint", "to")]
        new_cols = [c for c in new_cols if c not in NOT_A_COLUMN]
        if new_cols and schema in ("", "public"):
            columns.setdefault(tbl, set()).update(new_cols)
        for r in MIG_RENAME_TBL_RE.finditer(body):
            add_relation(schema, _unquote(r.group(1)))
    return tables, columns, relations


def handle_apply_migration(data) -> None:
    """PostToolUse on apply_migration: note the snapshot is now behind prod,
    re-arm the once-per-session hold so the next data query cites it, and add
    what the migration created to the session's overlay."""
    if not migration_succeeded(data.get("tool_response")):
        return
    tool_input = data.get("tool_input")
    name, sql = "", ""
    if isinstance(tool_input, dict):
        raw = tool_input.get("name") or tool_input.get("migration_name") or ""
        name = raw if isinstance(raw, str) else ""
        raw = tool_input.get("query") or tool_input.get("sql") or ""
        sql = raw if isinstance(raw, str) else ""
    label = name or "(unnamed migration)"
    marker, migfile = session_paths(data.get("session_id"))
    write_quiet(migfile, label)
    remove_quiet(marker)
    marker = project_overlay_marker(marker, tool_input)

    learned = ""
    try:
        tables, columns, relations = parse_migration(sql) if sql else (set(), {}, set())
    except Exception:
        tables, columns, relations = set(), {}, set()
    if marker and (tables or columns or relations):
        overlay = read_overlay(marker)
        overlay["tables"] |= tables
        overlay["relations"] |= relations
        for tbl, cols in columns.items():
            overlay["columns"].setdefault(tbl, set()).update(cols)
        write_quiet(marker + ".created", json.dumps({
            "tables": sorted(overlay["tables"]),
            "relations": sorted(overlay["relations"]),
            "columns": {t: sorted(c) for t, c in sorted(overlay["columns"].items())},
        }))
        parts = []
        if tables:
            parts.append("tables " + ", ".join(sorted(tables)))
        if columns:
            parts.append("columns " + ", ".join(f"{t}.{c}" for t in sorted(columns)
                                                for c in sorted(columns[t])))
        if relations:
            parts.append("relations " + ", ".join(sorted(relations)))
        learned = (" What it created is treated as known by this guard for the rest of "
                   "the session: " + "; ".join(parts) + ".")
    print(
        f"SNAPSHOT NOW STALE (sql-guard): migration `{label}` was just applied, so "
        f"{SNAPSHOT_RELPATH} no longer matches prod. Refresh it with /schema-snapshot "
        "before relying on it. The next execute_sql in this session is held once as "
        "a reminder." + learned
    )
    sys.exit(0)


def with_notes(message: str, notes) -> str:
    return message + ("\nNote:\n" + "\n".join(f"- {n}" for n in notes) if notes else "")


def main() -> None:
    try:
        data = json.loads(sys.stdin.read())
    except Exception:
        sys.exit(0)
    if not isinstance(data, dict):
        sys.exit(0)

    tool = data.get("tool_name")
    if tool == "mcp__supabase__apply_migration":
        if data.get("hook_event_name") == "PostToolUse":
            handle_apply_migration(data)
        sys.exit(0)
    if tool != "mcp__supabase__execute_sql":
        sys.exit(0)

    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        sys.exit(0)
    query = tool_input.get("query")
    if not isinstance(query, str) or not query.strip():
        sys.exit(0)

    stripped = strip_sql(query)

    # --- Rule 1: multi-statement block (always) ---
    if re.search(r";\s*\S", stripped):
        print(
            "BLOCKED (sql-guard): multi-statement SQL — execute_sql returns only "
            "the LAST statement's result; earlier statements' output is silently "
            "lost. Split into one execute_sql call per statement.",
            file=sys.stderr,
        )
        sys.exit(2)

    marker, migfile = session_paths(data.get("session_id"))

    # Any pg_* relation or function, not a fixed list — pg_stat_activity,
    # pg_roles, pg_extension and pg_trigger were all missing from it (QA
    # 2026-09-19). Schema was consulted: that satisfies the hold for the rest of
    # the session. A catalog-only query passes outright; one that also reads
    # data tables goes on to validation (v4 item 14).
    catalog = bool(CATALOG_RE.search(stripped))
    if catalog:
        write_quiet(marker, "schema-consulted\n")
        remove_quiet(migfile)
        if all(is_catalog_relation(sch, n) for sch, n in extract_relations(stripped)):
            sys.exit(0)

    cwd = data.get("cwd")
    path, others, reason, notes = resolve_snapshot(
        tool_input.get("project_id"), cwd if isinstance(cwd, str) else "", query)
    text = read_snapshot(path) if path else ""
    age = snapshot_age_days(text) if text else None
    migration = read_quiet(migfile)

    # --- Rule 2: schema-first, one-time hold per session ---
    # Only when the hold can be recorded: a state dir that cannot be written
    # would otherwise hold every query of the session (fail open instead).
    if not catalog and marker and not os.path.exists(marker):
        write_quiet(marker, "warned\n")
        if os.path.exists(marker):
            remove_quiet(migfile)
            lines = []
            if migration:
                lines.append(
                    f"A migration was applied in this session (`{migration}`), so the "
                    "snapshot is behind prod until /schema-snapshot is re-run. Tables and "
                    "columns it created are already accepted by this guard.")
            if reason == "unmatched":
                lines.append(
                    f"No snapshot under {DEV_ROOT} declares project ref "
                    f"{tool_input.get('project_id')!r}, so table and column validation "
                    "is OFF for this project. Add docs/SCHEMA-PROD.md to its repo "
                    "(/schema-snapshot) to turn it on.")
            else:
                aged = f", {age} days old" if age is not None else ""
                lines.append(f"Snapshot: {path}{aged}.")
                if age is not None and age > SNAPSHOT_MAX_STALE_DAYS:
                    lines.append(
                        f"That is STALE (>{SNAPSHOT_MAX_STALE_DAYS}d) — a stale snapshot "
                        "caused wrong-column guesses in a recent session. Run "
                        "/schema-snapshot to refresh it.")
            lines += notes
            print(
                "HOLD (sql-guard, fires once per session): schema-first rule.\n"
                + "\n".join(f"- {n}" for n in lines)
                + "\nConfirm the schema for the tables you are about to touch: read the "
                "snapshot above, or run an information_schema.columns query (catalog-only "
                "queries always pass this guard). Guessed column names cost retries in "
                "10+ recent sessions.\nRe-run this exact query after checking; this guard "
                "will not fire again this session.",
                file=sys.stderr,
            )
            sys.exit(2)

    if not text:
        sys.exit(0)
    known = snapshot_tables(text)
    if not known:
        sys.exit(0)

    overlay = read_overlay(project_overlay_marker(marker, tool_input))
    columns = snapshot_columns(text)
    prose = strip_guess_sections(text)
    tokens = snapshot_tokens(prose)
    mentions = snapshot_mentions(prose, known)
    drift_tail = (
        "If it genuinely exists (snapshot drift), refresh via /schema-snapshot, point "
        "a `-- schema-repo: <repo or path>` comment at a fresher snapshot, or verify "
        "with information_schema.columns (catalog-only queries always pass this guard).")

    # --- Rule 3: per-query table validation ---
    # Skipped when the query also reads the catalog: it is consulting existence
    # (to_regclass, pg_class, information_schema.tables) and the tables it
    # names are often ones a migration made after the snapshot. Its columns on
    # snapshot tables are still checked (Rule 4), which is what catches e1d873ff.
    unknown = [] if catalog else [
        t for t in sorted(extract_tables(stripped))
        if t not in known and t not in tokens and t not in overlay["tables"]]
    if unknown:
        msgs = []
        for t in unknown:
            close = difflib.get_close_matches(t, known, n=3, cutoff=0.6)
            section = snapshot_section(text, close[0]) if close else ""
            hint = f" Did you mean: {', '.join(close)}?" if close else ""
            msgs.append(f"- '{t}' is not in {path}.{hint}")
            if section:
                msgs.append(f"  Closest match's snapshot section:\n{section}")
        print(with_notes(
            "BLOCKED (sql-guard v2): query references table(s) missing from "
            "the schema snapshot:\n" + "\n".join(msgs) + "\n" + drift_tail, notes),
            file=sys.stderr,
        )
        sys.exit(2)

    # --- Rule 4 (v3, scoped in v4): per-query column validation ---
    bad = validate_columns(stripped, known, columns, tokens, mentions, overlay)
    if bad:
        msgs = []
        for name, tbl, scoped in bad:
            real = sorted(columns.get(tbl) or ())
            close = difflib.get_close_matches(name, real, n=3, cutoff=0.6)
            hint = f" Did you mean: {', '.join(close)}?" if close else ""
            if scoped:
                elsewhere = sorted(t for t, cs in columns.items() if name in cs and t != tbl)
                where = ""
                if elsewhere:
                    more = f" and {len(elsewhere) - 4} more" if len(elsewhere) > 4 else ""
                    where = (f" ('{name}' is a column of {', '.join(elsewhere[:4])}{more}, "
                             f"not of {tbl}.)")
                msgs.append(f"- '{name}' is not a column of {tbl} in {path}.{hint}{where}")
            else:
                msgs.append(f"- '{name}' appears nowhere in {path}.{hint}")
            if real:
                msgs.append(f"  {tbl} columns per the snapshot: {', '.join(real)}")
        print(with_notes(
            "BLOCKED (sql-guard v4): query references column(s) the schema snapshot "
            "does not have on the table they are read from:\n" + "\n".join(msgs) + "\n"
            + drift_tail, notes),
            file=sys.stderr,
        )
        sys.exit(2)

    # --- Rule 5 (v4): non-public schemas the snapshot does not cover, once per
    # schema per session. Recorded before blocking; unrecordable = no hold.
    foreign = [] if catalog else foreign_relations(stripped, prose, overlay)
    if foreign and marker:
        ackfile = marker + ".schemas"
        acked = set(read_quiet(ackfile).split())
        fresh = [(sch, rel) for sch, rel in foreign if sch not in acked]
        if fresh:
            schemas = sorted({sch for sch, _ in fresh})
            write_quiet(ackfile, "\n".join(sorted(acked | set(schemas))) + "\n")
            if set(schemas) <= set(read_quiet(ackfile).split()):
                rels = ", ".join(f"`{rel}`" for _, rel in fresh)
                names = ", ".join(f"'{s}'" for s in schemas)
                print(with_notes(
                    f"HOLD (sql-guard, once per schema per session): {rels} is in schema "
                    f"{', '.join(f'`{s}`' for s in schemas)}, which the snapshot ({path}) "
                    "does not cover and which is not a standard Supabase schema. It exists "
                    "only if an extension (pg_cron, pg_net, ...) or a migration created it: "
                    "42P01 on cron.job is what a missing pg_cron looks like. Check "
                    "pg_extension or the repo first, e.g. SELECT extname FROM pg_extension, "
                    "or SELECT table_name FROM information_schema.tables WHERE table_schema "
                    f"IN ({names}) (catalog-only queries always pass this guard).\nRe-run "
                    "this exact query after checking; this hold will not fire again for "
                    "that schema this session.", notes),
                    file=sys.stderr,
                )
                sys.exit(2)

    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Fail open on any internal error. sys.exit raises SystemExit, a
        # BaseException, so the deliberate exits 0 and 2 pass through untouched.
        sys.exit(0)
