---
name: schema-snapshot
description: 'Dump a Supabase production public schema (tables, columns, types, nullability, defaults, FKs, RLS flags, views) through the Supabase MCP and rewrite docs/SCHEMA-PROD.md with a generated-at header. Use after applying any migration, when the snapshot is more than 7 days old, when a prod SQL query fails on a column or table name, or when the user asks to "refresh the schema snapshot". Prevents schema guessing in ad-hoc SQL, and feeds the sql-guard hook.'
---

Refresh `docs/SCHEMA-PROD.md` from the live production database, so ad-hoc SQL never guesses a column name again. The `sql-guard.py` hook reads this file to check table and column names before a query runs.

## When to invoke

- Right after any migration is applied (`mcp__supabase__apply_migration`, `supabase db push`).
- The `Generated:` line in `docs/SCHEMA-PROD.md` is more than 7 days old.
- A prod query failed with `column ... does not exist` or `relation ... does not exist`.
- The user asks to refresh the schema snapshot.

Skip for local databases (`supabase start`) and branches: this snapshot documents **prod** only.

> **The project ref:** set `PROD_PROJECT_REF` in the `env` block of your local Claude settings, and write `$PROD_PROJECT_REF` in the file header. Fallback: `mcp__supabase__list_projects`, then ask the user which project. Keep the literal ref out of committed files.

## Preflight: transport check

Run `SELECT 1` through `mcp__supabase__execute_sql` first. **If `SELECT 1` fails, the MCP transport is down: back off and report. Do NOT rewrite queries to "fix" them.**

## Two read paths

1. **The helper.** From a project that has `pg` installed, with a read only connection string in `SUPABASE_DB_URL`:
   `node ~/.claude/skills/schema-snapshot/dump-catalog.cjs <dir>` runs the five queries below and writes `columns_raw.json`, `fks.json`, `rls_raw.json`, `parents.json` and `views.json` into `<dir>`.
2. **The MCP.** Run the queries below through `mcp__supabase__execute_sql` and save each result, unchanged, as a JSON array under the same five file names.

## The queries (run all five; 1, 2, 3 and 5 are independent: run in parallel)

All via `mcp__supabase__execute_sql` with `project_id: $PROD_PROJECT_REF`.

**Query 1: leaf-table columns** (one aggregated row per table keeps output small):

```sql
SELECT c.table_name,
       string_agg(
         c.column_name || '|' ||
         (CASE WHEN c.data_type IN ('USER-DEFINED','ARRAY') THEN c.udt_name ELSE c.data_type END) ||
         (CASE WHEN c.character_maximum_length IS NOT NULL THEN '(' || c.character_maximum_length || ')' ELSE '' END) || '|' ||
         c.is_nullable || '|' ||
         COALESCE(c.column_default, ''),
         E'\n' ORDER BY c.ordinal_position
       ) AS cols
FROM information_schema.columns c
JOIN pg_class pc ON pc.relname = c.table_name
JOIN pg_namespace pn ON pn.oid = pc.relnamespace AND pn.nspname = 'public'
WHERE c.table_schema = 'public' AND pc.relkind = 'r'
GROUP BY c.table_name
ORDER BY c.table_name;
```

**Query 2: foreign keys** (via `pg_constraint`, `conparentid = 0` dedupes partition copies):

```sql
SELECT conrelid::regclass::text AS table_name, pg_get_constraintdef(oid) AS fk_def
FROM pg_constraint
WHERE contype = 'f' AND connamespace = 'public'::regnamespace
  AND conparentid = 0
ORDER BY conrelid::regclass::text, conname;
```

**Query 3: RLS flags:**

```sql
SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled, c.relforcerowsecurity AS rls_forced
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind = 'r'
ORDER BY c.relname;
```

**Query 4: partitioned parents** (Query 1's `relkind='r'` misses partitioned parents):

```sql
SELECT c.relname AS table_name, c.relkind, c.relrowsecurity AS rls_enabled, c.relforcerowsecurity AS rls_forced,
       string_agg(a.attname || '|' || format_type(a.atttypid, a.atttypmod) || '|' || (CASE WHEN a.attnotnull THEN 'NO' ELSE 'YES' END) || '|' || COALESCE(pg_get_expr(d.adbin, d.adrelid), ''), E'\n' ORDER BY a.attnum) AS cols
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
WHERE n.nspname = 'public' AND c.relkind = 'p'
GROUP BY c.relname, c.relkind, c.relrowsecurity, c.relforcerowsecurity
ORDER BY c.relname;
```

**Query 5: views** (the same query as `dump-catalog.cjs` Q5; `render_schema.py` needs its result as `views.json`, `[]` when there are none):

```sql
SELECT c.relname AS view_name, string_agg(a.attname || '|' || format_type(a.atttypid, a.atttypmod), E'\n' ORDER BY a.attnum) AS cols, pg_get_viewdef(c.oid, true) AS def, (SELECT coalesce(bool_or(o LIKE 'security_invoker=%true%'), false) FROM unnest(c.reloptions) o) AS security_invoker
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
WHERE n.nspname = 'public' AND c.relkind = 'v' GROUP BY c.relname, c.oid, c.reloptions ORDER BY c.relname;
```

## Rendering

Never copy dozens of tables into Markdown by hand. Render them:

```bash
python3 ~/.claude/skills/schema-snapshot/render_schema.py <dir> docs/SCHEMA-PROD.md
# -> Wrote docs/SCHEMA-PROD.md: <N> tables, <M> FKs, <V> view(s)
```

The script rewrites the whole file and carries two hand-written sections over from the current one:

- **Known drift vs migrations:** columns that exist in prod and in no migration file. Add one when the refresh reveals it.
- **Common wrong guesses:** a small table of names people guess and the real name. Add a row each time a guess costs a query.

It collapses monthly partitions (`<parent>_2026_01`, `<parent>_default`) into their parent.

## Verify (show the evidence in the same turn)

- N and M are at or near the counts in the previous header. A sudden large drop means a query returned partial data: investigate.
- `grep -c '^### ' docs/SCHEMA-PROD.md` equals N + V.
- One recently migrated table shows its new column.

## Anti-patterns

- ❌ An `information_schema` join for FKs: it fans out across partitions and blows the MCP result cap. Use `pg_constraint` with `conparentid = 0` (Query 2).
- ❌ Editing table sections in place. Regenerate the whole file.
- ❌ Running the dump against a Supabase **branch** and labelling it prod.
- ❌ Rewriting queries when `SELECT 1` already failed.

## Edge cases

- **The output exceeds the MCP result cap:** split Query 1 with `WHERE c.table_name < 'm'` and `>= 'm'`, and merge the JSON.
- **Materialized views** are not covered.
