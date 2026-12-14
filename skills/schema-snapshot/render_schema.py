#!/usr/bin/env python3
"""Render docs/SCHEMA-PROD.md from the five catalog dumps of the schema-snapshot skill.

  python3 render_schema.py <dir> <out> [--ref <project ref or $VAR>]

<dir> holds columns_raw.json, fks.json, rls_raw.json, parents.json and views.json.
An existing <out> keeps its "Known drift vs migrations" and "Common wrong guesses"
sections: those are written by hand and carried over on every refresh.
"""
import datetime
import json
import os
import re
import sys

args = [a for a in sys.argv[1:]]
ref = "$PROD_PROJECT_REF"
if "--ref" in args:
    i = args.index("--ref")
    ref = args[i + 1]
    del args[i:i + 2]
if len(args) != 2:
    sys.exit(__doc__)
src, out = args


def load(name):
    with open(os.path.join(src, name)) as f:
        return json.load(f)


cols_raw, fks, rls_raw = load("columns_raw.json"), load("fks.json"), load("rls_raw.json")
parents, views = load("parents.json"), load("views.json")


def short(t):
    t = t.replace("character varying", "varchar")
    t = t.replace("timestamp with time zone", "timestamptz").replace("timestamp without time zone", "timestamp")
    t = re.sub(r"^character\((\d+)\)", r"char(\1)", t)
    return re.sub(r"^_(\w+)$", r"\1[]", t)


def parent_of(table):
    """The partitioned parent of a leaf named <parent>_<digits or default>, or None."""
    for p in parents:
        if re.match(re.escape(p["table_name"]) + r"_(p?\d[\d_]*|default)$", table):
            return p["table_name"]
    return None


def split_cols(text):
    return [line.split("|", 3) for line in text.split("\n")]


tables, leaves = {}, {}
for r in cols_raw:
    parent = parent_of(r["table_name"])
    if parent:
        leaves.setdefault(parent, []).append(r["table_name"])
    else:
        tables[r["table_name"]] = split_cols(r["cols"])
rls = {r["table_name"]: (r["rls_enabled"], r["rls_forced"]) for r in rls_raw}
for p in parents:
    tables[p["table_name"]] = split_cols(p["cols"])
    rls[p["table_name"]] = (p["rls_enabled"], p["rls_forced"])
fk_by = {}
for f in fks:
    fk_by.setdefault(f["table_name"], []).append(f["fk_def"])


def mdtable(rows, headers):
    rows = [[str(x) for x in r] for r in rows]
    w = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    line = lambda r: "| " + " | ".join(r[i].ljust(w[i]) for i in range(len(headers))) + " |"
    return "\n".join([line(headers), line(["-" * n for n in w])] + [line(r) for r in rows])


def kept_section(title, default):
    """The hand-written section `title` of the current file, so a refresh never drops it."""
    try:
        text = open(out).read()
    except OSError:
        text = ""
    m = re.search(r"^## " + re.escape(title) + r".*?(?=^## |^---$)", text, re.M | re.S)
    return (m.group(0).rstrip() if m else f"## {title}\n\n{default}") + "\n"


now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
doc = [
    "# SCHEMA-PROD, Production Database Snapshot\n",
    f"> **Generated:** {now}",
    f"> **Source:** Supabase prod project `{ref}`, `public` schema",
    "> **How:** the `schema-snapshot` skill. Re-run it to refresh.",
    "> **Refresh when:** after ANY migration, or when this snapshot is more than 7 days old.\n",
    f"{len(tables)} tables, {len(views)} views, {len(fks)} foreign keys. Read this file BEFORE you write ad-hoc SQL.",
    "`null` shows `NO` for NOT NULL. RLS forced = applies even to the table owner.\n",
    kept_section("Known drift vs migrations", "- None known."),
    kept_section("Common wrong guesses", "| You guessed | Reality |\n| --- | --- |"),
    "---\n",
    "## Tables\n",
]
for n in sorted(tables):
    doc.append(f"### `{n}`\n")
    if n in leaves:
        doc.append(f"_Partitioned ({len(leaves[n])} partitions). Query THIS parent, never a leaf._\n")
    enabled, forced = rls.get(n, (False, False))
    doc.append("_RLS: " + ("disabled" if not enabled else "enabled (forced)" if forced else "enabled (not forced)") + "_\n")
    doc.append(mdtable([[f"`{c[0]}`", short(c[1]), c[2], f"`{c[3]}`" if c[3] else ""] for c in tables[n]],
                       ["column", "type", "null", "default"]) + "\n")
    if n in fk_by:
        doc.append("FKs:\n")
        doc.extend(f"- `{f}`" for f in fk_by[n])
        doc.append("")
if views:
    doc.append("## Views\n")
    doc.append("A view reads its base tables as its OWNER, and so skips the caller's RLS, unless it sets `security_invoker=true`.\n")
for v in views:
    doc.append(f"### `{v['view_name']}`\n")
    doc.append("_`security_invoker=true`_\n" if v["security_invoker"] else "_No `security_invoker`: this view bypasses the caller's RLS._\n")
    doc.append(mdtable([[f"`{l.split('|')[0]}`", short(l.split("|")[1])] for l in v["cols"].split("\n")], ["column", "type"]) + "\n")
doc.append("---\n\n_Generated file. Refresh it with the `schema-snapshot` skill; edit only the drift and wrong guesses sections._\n")
with open(out, "w") as f:
    f.write("\n".join(doc))
print(f"Wrote {out}: {len(tables)} tables, {len(fks)} FKs, {len(views)} view(s)")
