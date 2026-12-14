#!/usr/bin/env python3
"""Tests for install.sh and uninstall.sh. Every run uses a scratch HOME; your own is never touched.

Run: python3 tools/install.test.py
"""
import filecmp
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
passed = failed = 0
homes = []


def check(label, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("  PASS  " + label)
    else:
        failed += 1
        print(f"  FAIL  {label} {str(detail)[:600]}")


def home(files=None):
    h = os.path.realpath(tempfile.mkdtemp(prefix="setup-install-test-"))
    homes.append(h)
    for rel, text in (files or {}).items():
        p = os.path.join(h, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text if isinstance(text, str) else json.dumps(text))
    return h


def run(h, script, *args):
    return subprocess.run(["bash", os.path.join(ROOT, script), *args], env=dict(os.environ, HOME=h),
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)


def tree(h, skip=()):
    out = {}
    for root, dirs, names in os.walk(h):
        dirs[:] = [d for d in dirs if os.path.relpath(os.path.join(root, d), h) not in skip]
        for n in names:
            p = os.path.join(root, n)
            data = open(p, "rb").read()
            out[os.path.relpath(p, h)] = json.loads(data) if n.endswith(".json") else data
    return out


def load(h, rel):
    return json.load(open(os.path.join(h, rel)))


SET, TOP, MD = ".claude/settings.json", ".claude.json", ".claude/CLAUDE.md"

print("a clean machine")
h = home()
r = run(h, "install.sh")
check("installs with exit 0", r.returncode == 0, r.stderr)
check("CLAUDE.md is this repo's", filecmp.cmp(os.path.join(ROOT, "CLAUDE.md"), os.path.join(h, MD), shallow=False))
cmds = [x["command"] for es in load(h, SET)["hooks"].values() for e in es for x in e["hooks"]]
cmds.append(load(h, SET)["statusLine"]["command"])
missing = [c for c in cmds if not os.path.isfile(os.path.join(h, re.search(r'\$HOME/([^"]+)"', c).group(1)))]
check(f"every one of the {len(cmds)} wired commands has its file", not missing, missing)
wired = {os.path.basename(re.search(r'\$HOME/([^"]+)"', c).group(1)) for c in cmds}
shipped = {n for n in os.listdir(os.path.join(h, ".claude/hooks")) if ".test." not in n}
check("every shipped hook is wired", shipped <= wired, shipped - wired)
check("the maintainer tools stay out", not os.path.exists(os.path.join(h, ".claude/tools")))
check("no path of another machine", "/Users/" not in json.dumps(load(h, SET)) + json.dumps(load(h, TOP)))
check("the settings file is private to its owner", stat.S_IMODE(os.stat(os.path.join(h, SET)).st_mode) == 0o600)
before = tree(h)
run(h, "install.sh")
check("a second install changes nothing", tree(h) == before)
r = run(h, "uninstall.sh", "--yes")
left = [f for f in tree(h) if f != TOP]
check("uninstall leaves no file", r.returncode == 0 and not left, r.stderr or left)
check("and no MCP server", load(h, TOP) == {"mcpServers": {}}, load(h, TOP))

print("a machine with its own setup")
MINE = {
    MD: "my rules\n",
    ".claude/agents/qa-agent.md": "my qa\n",
    ".claude/skills/mine/SKILL.md": "mine\n",
    SET: {"model": "opus", "env": {"A": "b"}, "statusLine": {"type": "command", "command": "mine"},
          "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}]}},
    TOP: {"numStartups": 3, "mcpServers": {"playwright": {"command": "mine"}}},
}
h = home(MINE)
before = tree(h)
r = run(h, "install.sh")
s, top, md = load(h, SET), load(h, TOP), open(os.path.join(h, MD)).read()
check("installs with exit 0", r.returncode == 0, r.stderr)
check("keeps the user's CLAUDE.md and imports ours", md.startswith("my rules\n") and md.count("@~/.claude/CLAUDE.setup.md") == 1, md)
check("keeps model, env, status line and hooks", s["model"] == "opus" and s["env"] == {"A": "b"}
      and s["statusLine"]["command"] == "mine" and s["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "echo mine")
check("keeps the user's MCP server", top["mcpServers"]["playwright"] == {"command": "mine"} and top["numStartups"] == 3)
check("saves the file it replaced", open(os.path.join(h, ".claude/backups/claude-code-setup/original/agents/qa-agent.md")).read() == "my qa\n")
run(h, "install.sh")
check("a second install adds no second import", open(os.path.join(h, MD)).read() == md)
check("and does not overwrite the first copy", open(os.path.join(h, ".claude/backups/claude-code-setup/original/agents/qa-agent.md")).read() == "my qa\n")
run(h, "uninstall.sh", "--yes")
after = tree(h, skip=(".claude/backups",))
check("uninstall gives back exactly what was there", after == before,
      {k for k in set(after) | set(before) if after.get(k) != before.get(k)})

print("edits and updates")
h = home()
run(h, "install.sh")
with open(os.path.join(h, MD), "a") as f:
    f.write("- my lesson\n")
run(h, "install.sh")
check("a lesson added to CLAUDE.md survives an update", open(os.path.join(h, MD)).read().endswith("- my lesson\n"))
run(h, "uninstall.sh", "--yes")
check("and survives the uninstall", os.path.exists(os.path.join(h, MD)))
h = home()
run(h, "install.sh")
man = os.path.join(h, ".claude/claude-code-setup.manifest.json")
m = json.load(open(man))
m["files"]["commands/retired.md"] = "new"
json.dump(m, open(man, "w"))
open(os.path.join(h, ".claude/commands/retired.md"), "w").write("old")
run(h, "install.sh")
check("a file this version no longer ships is removed", not os.path.exists(os.path.join(h, ".claude/commands/retired.md")))

print("edits to installed files")
h = home()
run(h, "install.sh")
agent = os.path.join(h, ".claude/agents/qa-agent.md")
with open(agent) as f:
    edited_text = f.read().replace("model: fable", "model: opus") + "\nmy note\n"
with open(agent, "w") as f:
    f.write(edited_text)
run(h, "install.sh")
check("an update keeps a file the user edited", open(agent).read() == edited_text)
man = json.load(open(os.path.join(h, ".claude/claude-code-setup.manifest.json")))
man["hashes"]["agents/qa-agent.md"] = "0" * 64  # pretend the shipped version changed since
json.dump(man, open(os.path.join(h, ".claude/claude-code-setup.manifest.json"), "w"))
r = run(h, "install.sh")
check("and writes the new version beside it", os.path.exists(agent + ".setup-new") and ".setup-new" in r.stdout, r.stdout)
pending = agent + ".setup-new"
with open(pending, "a") as f:
    f.write("my merge notes\n")
mine_pending = open(pending).read()
run(h, "install.sh")
check("an update never overwrites a .setup-new the user changed", open(pending).read() == mine_pending)
run(h, "uninstall.sh", "--yes")
check("uninstall leaves the two files the user edited and nothing else of ours",
      sorted(f for f in tree(h) if f != TOP) == [".claude/agents/qa-agent.md", ".claude/agents/qa-agent.md.setup-new"],
      [f for f in tree(h) if f != TOP])

print("taking the new version")
h = home()
run(h, "install.sh")
agent = os.path.join(h, ".claude/agents/qa-agent.md")
open(agent, "a").write("my note\n")
r = run(h, "install.sh")
check("an edit with no new version prints no update", ".setup-new" not in r.stdout and not os.path.exists(agent + ".setup-new"), r.stdout)
shutil.copyfile(os.path.join(ROOT, "agents/qa-agent.md"), agent)  # the user goes back to the shipped file
run(h, "install.sh")
run(h, "uninstall.sh", "--yes")
check("a file that matches the shipped one again is removed on uninstall",
      [f for f in tree(h) if f != TOP] == [], [f for f in tree(h) if f != TOP])

print("a hook the user already had, the same as ours")
ours = json.load(open(os.path.join(ROOT, "hooks/settings.json")))
event, entry = next(iter(ours["hooks"].items()))
script = re.search(r'\$HOME/\.claude/([^"]+)"', entry[0]["hooks"][0]["command"]).group(1)
h = home({SET: {"hooks": {event: [entry[0]]}}, MD: "my rules", ".claude/" + script: open(os.path.join(ROOT, script)).read()})
before = tree(h)
run(h, "install.sh")
run(h, "uninstall.sh", "--yes")
after = {k: v for k, v in tree(h, skip=(".claude/backups",)).items() if k != TOP}
check("uninstall keeps it, and CLAUDE.md with no final newline comes back byte for byte", after == before,
      {k for k in set(after) | set(before) if after.get(k) != before.get(k)})
h = home()
os.makedirs(os.path.join(h, ".claude"))
open(os.path.join(h, MD), "wb").write(b"rule one\r\nrule two\r\n")
run(h, "install.sh")
run(h, "uninstall.sh", "--yes")
check("a CLAUDE.md with Windows line endings comes back byte for byte",
      open(os.path.join(h, MD), "rb").read() == b"rule one\r\nrule two\r\n")

print("every hook loads on this Python")
crashed = []
for n in sorted(os.listdir(os.path.join(ROOT, "hooks"))):
    if n.endswith(".py") and ".test." not in n:
        p = subprocess.run([sys.executable, os.path.join(ROOT, "hooks", n)], input='{"tool_name":"Bash","tool_input":{"command":"true"}}',
                           capture_output=True, text=True, env=dict(os.environ, HOME=home()))
        if "Traceback" in p.stderr:
            crashed.append(n + ": " + p.stderr.strip().splitlines()[-1])
check(f"no hook crashes on Python {sys.version_info[0]}.{sys.version_info[1]}", not crashed, crashed)

print("settings the user changed after the install")
h = home()
run(h, "install.sh")
s_ = load(h, SET)
s_["statusLine"] = {"type": "command", "command": "my own line"}
for es in s_["hooks"].values():
    for e in es:
        for x in e["hooks"]:
            x["timeout"] = 99  # the user tweaks every hook entry
json.dump(s_, open(os.path.join(h, SET), "w"))
top = load(h, TOP)
top["mcpServers"]["playwright"]["args"] = ["my", "args"]
json.dump(top, open(os.path.join(h, TOP), "w"))
r = run(h, "uninstall.sh", "--yes")
s_ = load(h, SET) if os.path.exists(os.path.join(h, SET)) else {}
check("uninstall keeps a status line the user changed", s_.get("statusLine", {}).get("command") == "my own line", s_)
check("and an MCP server the user changed", load(h, TOP)["mcpServers"].get("playwright", {}).get("args") == ["my", "args"])
kept = [x["command"] for es in s_.get("hooks", {}).values() for e in es for x in e["hooks"]]
dangling = [c for c in kept if not os.path.isfile(os.path.join(h, re.search(r'\$HOME/([^"]+)"', c).group(1)))]
check("and every hook entry the user changed still finds its script", kept and not dangling, dangling)

print("backups lost before the uninstall")
h = home({".claude/scripts/statusline.sh": "mine\n"})
run(h, "install.sh")
shutil.rmtree(os.path.join(h, ".claude/backups"))
r = run(h, "uninstall.sh", "--yes")
check("uninstall still finishes", r.returncode == 0 and not os.path.exists(os.path.join(h, ".claude/claude-code-setup.manifest.json")), r.stderr)
check("and no hook is left wired", not (os.path.exists(os.path.join(h, SET)) and load(h, SET).get("hooks")))

print("install, edit, uninstall, install again")
h = home({".claude/agents/qa-agent.md": "my qa\n"})
run(h, "install.sh")
open(os.path.join(h, ".claude/agents/qa-agent.md"), "a").write("edited\n")
run(h, "uninstall.sh", "--yes")
run(h, "install.sh")
check("the first backup is never overwritten",
      open(os.path.join(h, ".claude/backups/claude-code-setup/original/agents/qa-agent.md")).read() == "my qa\n")

print("a user command in one of our hook entries, and a changed status line")
h = home()
run(h, "install.sh")
s_ = load(h, SET)
s_["hooks"]["PreToolUse"][0]["hooks"].append({"type": "command", "command": "echo my guard"})
s_["statusLine"]["padding"] = 1  # changed, but still calls our script
json.dump(s_, open(os.path.join(h, SET), "w"))
run(h, "uninstall.sh", "--yes")
s_ = load(h, SET)
cmds = [x["command"] for es in s_.get("hooks", {}).values() for e in es for x in e["hooks"]]
check("the user's own command stays wired", "echo my guard" in cmds, cmds)
gone = [c for c in cmds + [s_["statusLine"]["command"]] if "$HOME/.claude/" in c
        and not os.path.isfile(os.path.join(h, re.search(r'\$HOME/([^"]+)"', c).group(1)))]
check("and every kept setting still finds its script", not gone, gone)

print("a file that cannot be put back")
h = home({MD: "my rules\n"})
run(h, "install.sh")
os.chmod(os.path.join(h, MD), 0o444)
r = run(h, "uninstall.sh", "--yes")
check("uninstall says it is not finished", r.returncode != 0 and "Not finished" in r.stderr, r.stderr)
check("and keeps its record", os.path.exists(os.path.join(h, ".claude/claude-code-setup.manifest.json")))
os.chmod(os.path.join(h, MD), 0o644)
r = run(h, "uninstall.sh", "--yes")
check("a second run finishes the job", r.returncode == 0 and open(os.path.join(h, MD)).read() == "my rules\n", r.stderr)

print("the user deletes their CLAUDE.md, then reinstalls")
h = home({MD: "my rules\n"})
run(h, "install.sh")
os.remove(os.path.join(h, MD))
r = run(h, "uninstall.sh", "--yes")
check("uninstall finishes without it", r.returncode == 0 and not os.path.exists(os.path.join(h, ".claude/claude-code-setup.manifest.json")), r.stderr)
run(h, "install.sh")
run(h, "uninstall.sh", "--yes")
check("and a later install and uninstall leave no CLAUDE.md of ours", not os.path.exists(os.path.join(h, MD)))

print("an upgrade that drops a hook")
h = home()
run(h, "install.sh")
mf = os.path.join(h, ".claude/claude-code-setup.manifest.json")
m = json.load(open(mf))
old = os.path.join(h, ".claude/hooks/old-guard.py")
open(old, "w").write("print()\n")
import hashlib
m["files"]["hooks/old-guard.py"] = "new"
m["hashes"]["hooks/old-guard.py"] = hashlib.sha256(open(old, "rb").read()).hexdigest()
entry = {"matcher": "Bash", "hooks": [{"type": "command", "command": 'python3 "$HOME/.claude/hooks/old-guard.py"'}]}
m["hooks"].append(["PreToolUse", entry])
json.dump(m, open(mf, "w"))
s_ = load(h, SET)
s_["hooks"]["PreToolUse"].append(entry)
json.dump(s_, open(os.path.join(h, SET), "w"))
run(h, "install.sh")
check("the dropped hook script is removed", not os.path.exists(old))
check("and its entry too", entry not in load(h, SET)["hooks"]["PreToolUse"])
h = home({MD: "my rules\n"})
run(h, "install.sh")
m = json.load(open(os.path.join(h, ".claude/claude-code-setup.manifest.json")))
old = os.path.join(h, ".claude/hooks/old-guard.py")
open(old, "w").write("print()\n")
m["files"]["hooks/old-guard.py"] = "new"
m["hashes"]["hooks/old-guard.py"] = hashlib.sha256(open(old, "rb").read()).hexdigest()
m["hooks"].append(["PreToolUse", entry])
m["import"] = False
json.dump(m, open(os.path.join(h, ".claude/claude-code-setup.manifest.json"), "w"))
s_ = load(h, SET)
s_["hooks"]["PreToolUse"].append(entry)
json.dump(s_, open(os.path.join(h, SET), "w"))
open(os.path.join(h, MD), "w").write("my rules\n")  # no import line, and read only: install stops there
os.chmod(os.path.join(h, MD), 0o444)
run(h, "install.sh")
os.chmod(os.path.join(h, MD), 0o644)
wired = entry in load(h, SET)["hooks"]["PreToolUse"]
check("an upgrade that stops halfway never leaves a hook calling a removed script", not wired or os.path.exists(old),
      (wired, os.path.exists(old)))

print("a retry after a failed restore")
h = home({".claude/agents/qa-agent.md": "my qa\n"})
run(h, "install.sh")
agents = os.path.join(h, ".claude/agents")
os.chmod(agents, 0o555)
r = run(h, "uninstall.sh", "--yes")
os.chmod(agents, 0o755)
other = os.path.join(agents, "brainstorm.md")  # a file the setup added, not one it replaced
open(other, "a").write("edited after the failure\n")
run(h, "uninstall.sh", "--yes")
check("the retry keeps an edit made after the failure",
      r.returncode != 0 and os.path.exists(other) and open(other).read().endswith("edited after the failure\n"), r.stderr)

print("a broken settings file")
h = home({SET: "{bad"})
r = run(h, "install.sh")
check("is refused before anything is copied", r.returncode != 0 and os.listdir(os.path.join(h, ".claude")) == ["settings.json"], r.stdout)

for h in homes:
    shutil.rmtree(h, ignore_errors=True)
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
