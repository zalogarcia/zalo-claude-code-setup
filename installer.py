#!/usr/bin/env python3
"""Install or remove this setup in ~/.claude. Called by install.sh and uninstall.sh.

  python3 installer.py install [--xbar] [--no-mcp]
  python3 installer.py uninstall

Rules it keeps:
- Every file it replaces is copied first to ~/.claude/backups/claude-code-setup/original/, once,
  so a second install never overwrites your first copy.
- Your CLAUDE.md is never replaced. When you already have one, the setup's file is installed as
  ~/.claude/CLAUDE.setup.md and one import line is added to yours.
- Hooks are merged into settings.json and MCP servers into ~/.claude.json. What you have stays.
- A file you edited after it was installed is never overwritten or removed: an update writes the
  new version beside it as <name>.setup-new, and uninstall leaves your edited copy in place.
- Everything it did is written to ~/.claude/claude-code-setup.manifest.json: each file with the
  hash it was installed with, and each hook entry it added. Uninstall reads that file and touches
  nothing else.

Python 3.9 standard library only.
"""
import hashlib
import json
import os
import shutil
import sys

SRC = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
CLAUDE = os.path.join(HOME, ".claude")
CLAUDE_JSON = os.path.join(HOME, ".claude.json")
SETTINGS = os.path.join(CLAUDE, "settings.json")
MANIFEST = os.path.join(CLAUDE, "claude-code-setup.manifest.json")
ORIGINAL = os.path.join(CLAUDE, "backups", "claude-code-setup", "original")
XBAR = os.path.join(HOME, "Library", "Application Support", "xbar", "plugins")
IMPORT_LINE = "@~/.claude/CLAUDE.setup.md"
FOLDERS = ["agents", "commands", "rules", "rules-ref", "brief-sections", "skills", "workflows",
           "hooks", "scripts", "memory"]
FILES = ["META_RULE.md", "QUIRKS.md"]


def read_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except ValueError:
        sys.exit(f"ERROR: {path} is not valid JSON. Fix it, then run this again. It was not changed.")


def write_json(path, data):
    """Write through a temp file, and keep the mode of a file that is already there."""
    path = os.path.realpath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = os.stat(path).st_mode & 0o777 if os.path.exists(path) else 0o600
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def source_files():
    """Every file to copy, as a path that is the same in this repo and under ~/.claude."""
    out = list(FILES)
    for folder in FOLDERS:
        for root, dirs, names in os.walk(os.path.join(SRC, folder)):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for n in sorted(names):
                rel = os.path.relpath(os.path.join(root, n), SRC)
                if n != ".DS_Store" and rel != os.path.join("hooks", "settings.json"):
                    out.append(rel)
    return out


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def edited(man, key, dest):
    """True when the file on disk is not the one this setup installed there."""
    known = man.setdefault("hashes", {}).get(key)
    return known is not None and os.path.isfile(dest) and digest(dest) != known


def drop_pending(man, key, dest):
    """Remove a <name>.setup-new this setup wrote, unless the user changed it since."""
    known, pending = man.setdefault("pending", {}).pop(key, None), dest + ".setup-new"
    if known is not None and os.path.isfile(pending) and digest(pending) == known:
        os.remove(pending)


def same(a, b):
    with open(a, "rb") as x, open(b, "rb") as y:
        return x.read() == y.read()


def dest_of(key):
    return os.path.join(XBAR, key[len("xbar/"):]) if key.startswith("xbar/") else os.path.join(CLAUDE, key)


def place(man, src, key):
    """Copy src to its place. Remember whether that was a new file or replaced one of the user's."""
    dest = dest_of(key)
    if os.path.lexists(dest) and not os.path.isfile(dest):
        print(f"  skipped {dest}: something that is not a file is there")
        return
    if key not in man["files"]:
        if not os.path.exists(dest):
            man["files"][key] = "new"
        elif same(src, dest):
            return  # already there and identical: not ours to remove later
        else:
            keep, n = os.path.join(ORIGINAL, key), 1
            while os.path.exists(keep) and not same(dest, keep):  # never overwrite an older backup
                keep, n = os.path.join(ORIGINAL, key) + f".{n}", n + 1
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            shutil.copy2(dest, keep)
            man.setdefault("backups", {})[key] = keep
            man["files"][key] = "replaced"
    elif edited(man, key, dest):
        if same(src, dest):  # the user took the new version: it is ours again
            man["hashes"][key] = digest(dest)
            drop_pending(man, key, dest)
        elif digest(src) != man["hashes"][key]:  # the shipped file changed since it was installed
            pending, known = dest + ".setup-new", man.setdefault("pending", {}).get(key)
            if os.path.exists(pending) and (known is None or digest(pending) != known):
                print(f"  kept your {pending}; the newest version was not written")
            else:
                shutil.copyfile(src, pending)
                man["pending"][key] = digest(pending)
                print(f"  kept your edited {dest}; the new version is {pending}")
        return
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copyfile(src, dest)
    shutil.copymode(src, dest)
    man["hashes"][key] = digest(dest)
    drop_pending(man, key, dest)


def restore(man, key, commands=()):
    """Run `_restore`; if it fails, put every record of the file back, so a rerun can finish."""
    saved = {part: dict(man.get(part, {})) for part in ("files", "hashes", "pending", "backups")}
    try:
        _restore(man, key, commands)
    except OSError:
        for part, value in saved.items():
            man[part] = value
        raise


def _restore(man, key, commands=()):
    """Undo one `place`: remove a new file, or put the user's own file back.

    A new file that a remaining setting still calls (a hook entry or status line the user
    changed, so it was kept) is kept too: a setting that points at a missing script blocks."""
    dest, state = dest_of(key), man["files"].pop(key)
    if state == "new" and any(("/.claude/" + key) in c for c in commands):
        man.setdefault("hashes", {}).pop(key, None)
        drop_pending(man, key, dest)
        print(f"  kept {dest}: a setting you kept still calls it")
        return
    is_edited = edited(man, key, dest)
    man.setdefault("hashes", {}).pop(key, None)
    drop_pending(man, key, dest)
    if is_edited:
        note = " (the file it replaced is in ~/.claude/backups/claude-code-setup/original/)" if state == "replaced" else ""
        print(f"  kept {dest}: you edited it{note}")
        return
    if state == "replaced":
        keep = man.setdefault("backups", {}).pop(key, os.path.join(ORIGINAL, key))
        if not os.path.isfile(keep):
            print(f"  left {dest} as it is: its backup {keep} is gone")
            return
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(keep, dest)
        return
    if os.path.isfile(dest):
        os.remove(dest)
    folder = os.path.dirname(dest)
    while folder.startswith(CLAUDE + os.sep) and os.path.isdir(folder) and not os.listdir(folder):
        os.rmdir(folder)
        folder = os.path.dirname(folder)


def commands_of(entry):
    return {h.get("command", "") for h in entry.get("hooks", [])}


def our_settings():
    with open(os.path.join(SRC, "hooks", "settings.json"), encoding="utf-8") as f:
        return json.load(f)


def install_settings(man):
    ours, mine = our_settings(), read_json(SETTINGS, {})
    hooks, added = mine.setdefault("hooks", {}), 0
    record = man.setdefault("hooks", [])
    # An entry an older version added and this one no longer ships: take it out again.
    for event, entry in [r for r in record if r[1] not in ours["hooks"].get(r[0], [])]:
        if entry in hooks.get(event, []):
            hooks[event].remove(entry)
        record.remove([event, entry])
    for event in [e for e in hooks if not hooks[e]]:
        del hooks[event]
    for event, entries in ours["hooks"].items():
        have = hooks.setdefault(event, [])
        for e in entries:
            if any(h.get("matcher", "") == e.get("matcher", "") and commands_of(e) <= commands_of(h) for h in have):
                continue
            have.append(e)
            record.append([event, e])
            added += 1
        if not have:
            del hooks[event]
    if "statusLine" not in mine:
        mine["statusLine"] = ours["statusLine"]
        man["statusLine"] = ours["statusLine"]  # the exact value, so uninstall can tell it is still ours
    write_json(SETTINGS, mine)
    print(f"  hooks: {added} entries added to the settings file, yours kept")


def install_mcp(man):
    with open(os.path.join(SRC, "mcp", "mcp-servers.json"), encoding="utf-8") as f:
        ours = json.load(f)
    conf = read_json(CLAUDE_JSON, {})
    have = conf.setdefault("mcpServers", {})
    for name, server in ours.items():
        if name in have:
            print(f"  MCP server {name}: you have one, kept")
            continue
        have[name] = server
        man["mcp"].append(name)
        man.setdefault("mcp_servers", {})[name] = server
        print(f"  MCP server {name}: added")
    write_json(CLAUDE_JSON, conf)


def read_text(path):
    """Read a file with its line endings as they are, so an undo gives back the same bytes."""
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def install_claude_md(man):
    src, dest = os.path.join(SRC, "CLAUDE.md"), os.path.join(CLAUDE, "CLAUDE.md")
    if not os.path.exists(dest):
        place(man, src, "CLAUDE.md")
        man["claude_md"] = read_text(src)
        man["import"] = False  # nothing of the user's to add a line to
        print("  CLAUDE.md: installed")
        return
    text = read_text(dest)
    if text == man.get("claude_md"):  # the copy we installed, never edited: update it in place
        place(man, src, "CLAUDE.md")
        man["claude_md"] = read_text(src)
        print("  CLAUDE.md: updated")
        return
    place(man, src, "CLAUDE.setup.md")
    if man["files"].get("CLAUDE.md") == "new":  # ours, and the user added to it: it is theirs now
        print("  CLAUDE.md: you edited it, so it is kept. The new version is ~/.claude/CLAUDE.setup.md")
        return
    if IMPORT_LINE not in text.splitlines():
        nl = "\r\n" if "\r\n" in text else "\n"
        suffix = ("" if not text or text.endswith("\n") else nl) + nl + IMPORT_LINE + nl
        with open(dest, "a", encoding="utf-8", newline="") as f:
            f.write(suffix)
        man["import"] = suffix
    print("  CLAUDE.md: yours is kept, with one line that imports CLAUDE.setup.md")


def install(args):
    for path in (SETTINGS, CLAUDE_JSON):
        read_json(path, {})  # stop on a broken file before anything is copied
    os.makedirs(CLAUDE, exist_ok=True)
    man = read_json(MANIFEST, {"files": {}, "hashes": {}, "hooks": [], "mcp": [], "import": False,
                               "statusLine": False})
    files = source_files()
    print("Copying files to ~/.claude")
    try:
        for rel in files:
            place(man, os.path.join(SRC, rel), rel)
        # Settings before files, as in uninstall: the hook entries this version drops are gone
        # from the settings before any script they call is removed.
        install_settings(man)
        # A file an older version installed and this one no longer ships
        keep = set(files) | {"CLAUDE.md", "CLAUDE.setup.md"}
        commands = config_commands()
        for key in [k for k in man["files"] if k not in keep and not k.startswith("xbar/")]:
            try:
                restore(man, key, commands)
            except OSError as err:
                print(f"  could not remove {dest_of(key)} ({err.strerror}); it stays on the record")
        install_claude_md(man)
        if "--no-mcp" not in args:
            install_mcp(man)
        if "--xbar" in args and os.path.isdir(XBAR):
            base = os.path.join(SRC, "xbar", "plugins")
            for root, _, names in os.walk(base):
                for n in names:
                    path = os.path.join(root, n)
                    place(man, path, "xbar/" + os.path.relpath(path, base))
            print("  xbar: clipboard snippets installed")
        elif "--xbar" in args:
            print("  xbar: its plugin folder is not on this machine, skipped (https://xbarapp.com)")
    finally:
        write_json(MANIFEST, man)  # also after an error, so uninstall can undo a half install

    def count(folder, suffix):
        return sum(1 for f in files if f.startswith(folder + os.sep) and f.endswith(suffix))

    skills = len({f.split(os.sep)[1] for f in files if f.startswith("skills" + os.sep)})
    hooks = sum(1 for f in files if f.startswith("hooks" + os.sep) and ".test." not in f)
    print(f"""
Installed:
  {count("agents", ".md")} agents, {count("commands", ".md")} commands, {skills} skills, {count("workflows", ".js")} workflows
  {count("rules", ".md")} rules that load in every session, {count("rules-ref", ".md")} on demand
  {hooks} hooks

Next:
  1. Restart Claude Code.
  2. Run /mcp to sign in to Supabase, or remove that server if you do not use it.
  3. Open a project and say: set up this repo for Claude

To remove it all again: ./uninstall.sh""")


def remove_config(man):
    """Take out the hook entries, status line and MCP servers this setup added, while they are
    still exactly what it added. Runs before any file is touched, so a stop halfway never
    leaves a hook wired to a deleted script."""
    if os.path.exists(SETTINGS):
        mine = read_json(SETTINGS, {})
        hooks = mine.get("hooks", {})
        for event, entry in man.get("hooks", []):
            if entry in hooks.get(event, []):
                hooks[event].remove(entry)
                if not hooks[event]:
                    del hooks[event]
        man["hooks"] = []
        if not hooks:
            mine.pop("hooks", None)
        if man.get("statusLine") and mine.get("statusLine") == man["statusLine"]:
            mine.pop("statusLine", None)
        elif man.get("statusLine"):
            print("  status line: you changed it, so it stays")
        man["statusLine"] = False
        if mine:
            write_json(SETTINGS, mine)
        else:
            os.remove(SETTINGS)
    if man.get("mcp") and os.path.exists(CLAUDE_JSON):
        conf = read_json(CLAUDE_JSON, {})
        servers = conf.get("mcpServers", {})
        for name in man["mcp"]:
            if name in servers and servers[name] == man.get("mcp_servers", {}).get(name):
                del servers[name]
            elif name in servers:
                print(f"  MCP server {name}: you changed it, so it stays")
        write_json(CLAUDE_JSON, conf)
    man["mcp"], man["mcp_servers"] = [], {}


def config_commands():
    """Every command the settings still run (hooks and status line), to keep the files they call."""
    mine = read_json(SETTINGS, {}) if os.path.exists(SETTINGS) else {}
    out = [c for es in mine.get("hooks", {}).values() for e in es for c in commands_of(e)]
    status = mine.get("statusLine")
    if isinstance(status, dict):
        out.append(status.get("command", ""))
    return out


def uninstall():
    if not os.path.exists(MANIFEST):
        sys.exit("Nothing to remove: ~/.claude/claude-code-setup.manifest.json is not there.")
    man = read_json(MANIFEST, {})
    claude_md = os.path.join(CLAUDE, "CLAUDE.md")
    text = read_text(claude_md) if os.path.exists(claude_md) else None
    failed = []
    ours_md = "CLAUDE.md" in man["files"]  # then this run restores or removes it: never write it after
    try:
        remove_config(man)  # first, so no setting of ours is left calling a removed script
        commands = config_commands()
        if man["files"].get("CLAUDE.md") == "new" and text is not None and text != man.get("claude_md"):
            man["files"].pop("CLAUDE.md")
            man.get("hashes", {}).pop("CLAUDE.md", None)
            print("  CLAUDE.md: you edited it, so it stays")
        for key in list(man["files"]):
            try:
                restore(man, key, commands)
            except OSError as err:  # its record stays, so the next run tries again
                failed.append(f"{dest_of(key)} ({err.strerror})")
        suffix = man.get("import")
        if suffix and (text is None or ours_md):
            man["import"] = False  # the file is gone, or it is ours: no line of ours to take out
        elif suffix:
            if isinstance(suffix, str) and text.endswith(suffix):
                text = text[: -len(suffix)]
            else:  # the user wrote after our line: take out only the line itself
                text = "".join(l for l in text.splitlines(True) if l.strip() != IMPORT_LINE)
            try:
                with open(claude_md, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
                man["import"] = False
            except OSError as err:
                failed.append(f"{claude_md} ({err.strerror})")
    finally:
        done = not failed and not man["files"] and not man.get("import")
        if done:
            os.remove(MANIFEST)
        else:  # stopped or failed halfway: keep what is left, so running uninstall again finishes
            write_json(MANIFEST, man)
    if failed:
        sys.exit("Not finished. Fix these, then run ./uninstall.sh again:\n  " + "\n  ".join(failed))
    print("Removed. The files you had before are back. Restart Claude Code.")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "install":
        install(sys.argv[2:])
    elif mode == "uninstall":
        uninstall()
    else:
        sys.exit(__doc__)
