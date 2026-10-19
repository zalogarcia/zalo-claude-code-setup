#!/usr/bin/env python3
"""Behaviour suite for supabase-token-guard.

Run: python3 ~/.claude/hooks/supabase-token-guard.test.py
Must stay green: this is a PreToolUse hook on Bash, Write and Edit, and a
broken one either blocks the Supabase CLI and the login recipe every rig
uses, or lets the 2026-10-10 keychain read through.

The suite tests the hook that sits NEXT TO it. TOKEN_GUARD_HOOK=<path> points
it at another file, which is how the failing-first run against an
allow-everything stub was done.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.environ.get("TOKEN_GUARD_HOOK") or os.path.join(HERE, "supabase-token-guard.py")
BLOCK, WARN, ALLOW = "block", "warn", "allow"

# A throwaway git repo: `.git` is all the hook's walk-up looks for.
REPO = tempfile.mkdtemp(prefix="stg-repo-")
os.mkdir(os.path.join(REPO, ".git"))

passed = failed = 0


def run(payload):
    """Run the hook as Claude Code does. Returns (rc, stderr, context)."""
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    p = subprocess.run([sys.executable, HOOK], input=raw, capture_output=True, text=True)
    ctx = None
    if p.stdout.strip():
        try:
            ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
        except Exception:
            ctx = "<unparseable stdout> " + p.stdout
    return p.returncode, p.stderr, ctx


def bash(cmd, cwd="/tmp"):
    return {"session_id": "stg-test", "hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_input": {"command": cmd}, "cwd": cwd}


def write(path, content):
    return {"tool_name": "Write", "tool_input": {"file_path": path, "content": content}}


def edit(path, new, old="x"):
    return {"tool_name": "Edit", "tool_input": {"file_path": path, "old_string": old, "new_string": new}}


def check(label, payload, want, needle=None):
    global passed, failed
    rc, err, ctx = run(payload)
    got = BLOCK if rc == 2 else WARN if ctx else ALLOW
    ok = got == want and (needle is None or needle in (err or "") + (ctx or ""))
    if ok:
        passed += 1
        print(f"  PASS  {label}")
    else:
        failed += 1
        print(f"  FAIL  {label}: got {got}, wanted {want}"
              + (f", needle {needle!r} missing" if got == want else "") + f" | {(err or ctx or '')[:160]!r}")


# --- the shapes, built from the real run logs ------------------------------
KC = 'security find-generic-password -s "Supabase CLI" -a access-token -w'
DECODE = "sed 's/^go-keyring-base64://' | base64 -d"
REF = "abcdefghijklmnopqrst"
API = "https://api.supabase.com"
# 2026-10-10, /tmp/qa-sb/sbapi.mjs, the script this hook exists for.
INCIDENT = f'''// Read-only Supabase Management API helper. The access token is read from the
// Supabase CLI's keychain entry inside this process and never printed.
import {{ execFileSync }} from "node:child_process";
const REF = "{REF}";
const token = execFileSync("security", ["find-generic-password", "-w", "-s", "Supabase CLI", "-a", "access-token"], {{ encoding: "utf8" }}).trim();
if (!token) {{ console.error("no token"); process.exit(2); }}
const [mode, ...rest] = process.argv.slice(2);
const r = await fetch(`{API}/v1/projects/${{REF}}/database/query`, {{
  method: "POST",
  headers: {{ Authorization: `Bearer ${{token}}`, "Content-Type": "application/json" }},
  body: JSON.stringify({{ query: rest[0], read_only: true }}),
}});
console.log(await r.text());
'''
PY_KC = f'''import subprocess, base64, urllib.request
PROJECT = "{REF}"
def token():
    raw = subprocess.run(
        ["security", "find-generic-password", "-s", "Supabase CLI", "-a", "access-token", "-w"],
        capture_output=True, text=True, check=True).stdout.strip()
    return base64.b64decode(raw[len("go-keyring-base64:"):]).decode() if raw.startswith("go-keyring-base64:") else raw
req = urllib.request.Request(f"{API}/v1/projects/{{PROJECT}}/functions/stripe-billing/body", headers={{"Authorization": f"Bearer {{token()}}"}})
'''
# The login recipe memory records (delta-agents-dashboard-test-login.md), as bg75 ran it.
RECIPE_SH = (
    'cd /tmp/da-qa-1010 && SAT=$(python3 -c "import json;d=json.load(open(\'/Users/zalo/.claude/settings.local.json\'));'
    'e=d.get(\'env\',{});print(e.get(\'SUPABASE_ACCESS_TOKEN\') or \'\')") && [ -n "$SAT" ] && echo "access token loaded: yes"; '
    f'SECRET=$(curl -s -H "Authorization: Bearer $SAT" "{API}/v1/projects/{REF}/api-keys?reveal=true" | '
    'python3 -c "import json,sys;ks=json.load(sys.stdin);print(next((k[\'api_key\'] for k in ks if k.get(\'type\')==\'secret\'),\'\'))"); '
    f'curl -s -X POST -H "apikey: $SECRET" -H "Authorization: Bearer $SECRET" "https://{REF}.supabase.co/auth/v1/admin/generate_link" '
    '-d \'{"type":"magiclink","email":"admin@example.com"}\''
)
RECIPE_JS = f'''import fs from "node:fs";
const settings = JSON.parse(fs.readFileSync(process.env.HOME + "/.claude/settings.local.json", "utf8"));
const mgmt = settings.env.SUPABASE_ACCESS_TOKEN;
// 1. Keys of the auth project (never printed).
const keysRes = await fetch(
  `{API}/v1/projects/${{AUTH_REF}}/api-keys?reveal=true`,
  {{ headers: {{ Authorization: `Bearer ${{mgmt}}` }} }},
);
const secret = (await keysRes.json()).find((k) => k.type === "secret").api_key;
const link = await fetch(`https://${{AUTH_REF}}.supabase.co/auth/v1/admin/generate_link`, {{
  method: "POST", headers: {{ apikey: secret, Authorization: `Bearer ${{secret}}` }},
  body: JSON.stringify({{ type: "magiclink", email: ADMIN }}),
}});
'''
POOLER = '''cd ~/dev/delta-agents && node -e '
require("dotenv").config();
const { Client } = require("pg");
(async () => {
  const c = new Client({ connectionString: process.env.SUPABASE_SESSION_POOLER_URL });
  await c.connect();
  await c.query("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY");
  console.log("ro:", (await c.query("show transaction_read_only")).rows[0].transaction_read_only, "host ends in pooler.supabase.com");
  console.log((await c.query("select count(*) from auth.sessions")).rows[0]);
  await c.end();
})();'
'''
MGMT_TS = f'''export async function listBranches(ref: string, token: string) {{
  const res = await fetch(`{API}/v1/projects/${{ref}}/branches`, {{
    headers: {{ Authorization: `Bearer ${{token}}` }},
  }});
  return res.json();
}}
'''

# ---------------------------------------------------------------------------
print("rule 1, keychain: the command itself")
for label, cmd in (
    ("the read with -w", KC),
    ("the attribute probe, no -w (bg-1791681002087, 01:24Z)",
     'echo "--- keychain entry ---"; security find-generic-password -s "Supabase CLI" 2>&1 | grep -E \'svce|acct\' | head -5'),
    ("inside $( ), then decoded (bg12)", f'TOK=$({KC} 2>/dev/null | {DECODE}); [ -n "$TOK" ] && echo "token loaded"'),
    ("inside a header's $( ) (bg44)",
     f'curl -s -H "Authorization: Bearer $({KC} | {DECODE})" "{API}/v1/projects/{REF}/analytics/endpoints/logs?sql=select"'),
    ("the full path to security, by label", "/usr/bin/security find-generic-password -l 'Supabase CLI' -w"),
    ("a lowercase service name (bg5)", "security find-generic-password -s 'supabase' 2>&1 | grep -E '\"svce\"|\"acct\"'"),
    ("the service name in a variable", 'SVC="Supabase CLI"; security find-generic-password -s "$SVC" -w'),
    ("find-internet-password", "security find-internet-password -s supabase.com -w"),
    ("under bash -c", "bash -c 'security find-generic-password -s \"Supabase CLI\" -w'"),
    ("under a wrapper", f"timeout 20 {KC}"),
    ("after other commands", f"cd /tmp/x && ls; raw=$({KC.replace(' -a access-token', '')} 2>/dev/null); echo ${{#raw}}"),
    ("the service name through a loop variable", 'for s in "Supabase CLI"; do security find-generic-password -s "$s" -w; done'),
    ("the service name through xargs", 'echo "Supabase CLI" | xargs -I{} security find-generic-password -s {} -w'),
    ("under env", 'env FOO=1 security find-generic-password -s "Supabase CLI" -w'),
):
    check(label, bash(cmd), BLOCK, "keychain")

print("\nrule 1, keychain: in code that runs or is written to scratch")
for label, payload in (
    ("the incident, written with a heredoc (cat > /tmp/qa-sb/sbapi.mjs)",
     bash(f"mkdir -p /tmp/qa-sb && cat > /tmp/qa-sb/sbapi.mjs <<'EOF'\n{INCIDENT}EOF")),
    ("the incident, through the Write tool", write("/tmp/qa-sb/sbapi.mjs", INCIDENT)),
    ("the incident's token line alone, through Edit",
     edit("/tmp/qa-sb/sbapi.mjs", INCIDENT.splitlines()[4])),
    ("node -e (bg-1791681002087, 01:28Z)",
     bash('node -e \'const {execFileSync}=require("node:child_process"); const t=execFileSync("security",'
          '["find-generic-password","-w","-s","Supabase CLI","-a","access-token"],{encoding:"utf8"}).trim(); '
          'console.log("len="+t.length)\'')),
    ("python3 - <<EOF (bg83)", bash(f"python3 - <<'EOF'\n{PY_KC}EOF")),
    ("python3 -I - with arguments after the dash", bash(f"python3 -I - \"$D\" out <<'EOF'\n{PY_KC}EOF")),
    ("a Python script written to /tmp (bg83, /tmp/qa-pullfn.py)", bash(f"cat > /tmp/qa-pullfn.py <<'EOF'\n{PY_KC}EOF")),
    ("a shell helper written to /tmp (bg44, sb.sh)",
     bash("cat > /tmp/qa-1009/sb.sh <<'EOF'\nREF=x\nTOK=\"$(security find-generic-password -s 'Supabase CLI' -a access-token -w 2>/dev/null)\"\n"
          f'curl -s -H "Authorization: Bearer $TOK" "{API}/v1/projects/$REF/$2"\nEOF')),
    ("sed -i that puts the read into a script (bg44)",
     bash("sed -i '' \"s|^TOK=.*|TOK=\\\"\\$(security find-generic-password -s 'Supabase CLI' -a access-token -w 2>/dev/null)\\\"|\" /tmp/qa-1009/sb.sh")),
    ("cat <<EOF | node", bash(f"cat <<'EOF' | node --input-type=module\n{INCIDENT}EOF")),
    ("echo '...' | python3",
     bash("echo 'import subprocess; subprocess.run([\"security\",\"find-generic-password\",\"-s\",\"Supabase CLI\",\"-w\"])' | python3")),
    ("tee to a scratch script", bash(f"tee /tmp/rig/kc.mjs <<'EOF' >/dev/null\n{INCIDENT}EOF")),
    ("a keychain library, JS", bash('node -e \'const keytar=require("keytar"); keytar.getPassword("Supabase CLI","access-token").then(t=>use(t))\'')),
    ("a keychain library, Python", bash("python3 -c 'import keyring; t = keyring.get_password(\"Supabase CLI\", \"access-token\")'")),
    ("osascript running the read", bash("osascript -e 'do shell script \"security find-generic-password -s \\\"Supabase CLI\\\" -w\"'")),
    ("a script in a repo's scripts/ folder is still scratch for this rule", write(os.path.join(REPO, "scripts", "sbapi.mjs"), INCIDENT)),
    ("a repo root file", write(os.path.join(REPO, "sbapi.mjs"), INCIDENT)),
):
    check(label, payload, BLOCK, "keychain")

print("\nrule 2, token file")
for label, payload in (
    ("cat", bash("cat ~/.supabase/access-token")),
    ("cat inside a header (bg56)",
     bash(f'if [ -s "$HOME/.supabase/access-token" ]; then curl -s -H "Authorization: Bearer $(cat "$HOME/.supabase/access-token")" '
          f'"{API}/v1/projects/{REF}/functions"; fi')),
    ("a < redirect", bash("base64 < ~/.supabase/access-token")),
    ("$(< file), the shell's own read", bash('TOKEN=$(< ~/.supabase/access-token); echo ${#TOKEN}')),
    ("head with an absolute path", bash("head -c 8 /Users/zalo/.supabase/access-token")),
    ("cp to scratch", bash("cp ~/.supabase/access-token /tmp/t.txt")),
    ("grep with the file as an operand", bash("grep -c . ~/.supabase/access-token")),
    ("node -e readFileSync", bash('node -e \'const t=require("fs").readFileSync(require("os").homedir()+"/.supabase/access-token","utf8")\'')),
    ("python open + expanduser", bash("python3 -c 'import os; t=open(os.path.expanduser(\"~/.supabase/access-token\")).read()'")),
    ("a path join, in a script written to /tmp",
     write("/tmp/rig/tok.mjs", 'import os from "node:os"; import path from "node:path"; import fs from "node:fs";\n'
                               'const t = fs.readFileSync(path.join(os.homedir(), ".supabase", "access-token"), "utf8");\n')),
):
    check(label, payload, BLOCK, "token file")
for label, cmd in (
    ("ls of the folder", "ls -la ~/.supabase/ 2>&1 | head"),
    ("an existence test", '[ -s "$HOME/.supabase/access-token" ] && echo present || echo missing'),
    ("stat", "stat -f %z ~/.supabase/access-token"),
    ("a grep FOR the path", "grep -rn '\\.supabase/access-token' ~/.claude/hooks | head"),
    ("prose that names the path", 'echo "never read ~/.supabase/access-token from a rig"'),
):
    check(f"not a read: {label}", bash(cmd), ALLOW)

print("\nrule 3, Management API with an Authorization header")
for label, payload in (
    ("curl, SQL through database/query with the env token",
     bash(f'curl -s -X POST "{API}/v1/projects/{REF}/database/query" -H "Authorization: Bearer $SUPABASE_ACCESS_TOKEN" '
          '-H "Content-Type: application/json" -d \'{"query":"select 1","read_only":true}\'')),
    ("curl, the logs endpoint (bg14)",
     bash(f'curl -sS -G -o logs.json "{API}/v1/projects/{REF}/analytics/endpoints/logs.all" --data-urlencode "sql=select 1" '
          '-H "Authorization: Bearer $TOKEN"')),
    ("curl, a function body pull-back (bg4)",
     bash(f'curl -s -o /tmp/body.bin -H "Authorization: Bearer $TOK" "{API}/v1/projects/{REF}/functions/send-push/body"')),
    ("curl, the base URL in a variable of the same call",
     bash(f'B={API}/v1/projects/{REF}; curl -s -H "Authorization: Bearer $T" "$B/database/query" -d @q.json')),
    ("curl --oauth2-bearer", bash(f'curl -s --oauth2-bearer "$T" {API}/v1/projects')),
    ("wget --header", bash(f'wget -qO- --header="Authorization: Bearer $T" {API}/v1/projects/{REF}/functions')),
    ("httpie", bash(f'http GET {API}/v1/projects "Authorization:Bearer $T"')),
    ("node -e fetch",
     bash(f'node -e \'fetch("{API}/v1/projects/x/database/query",{{method:"POST",headers:{{Authorization:"Bearer "+process.env.SUPABASE_ACCESS_TOKEN}}}})\'')),
    ("python requests in a heredoc",
     bash(f"python3 - <<'EOF'\nimport os, requests\nr = requests.get(f\"{API}/v1/projects/{{REF}}/analytics/endpoints/logs.all\", "
          "headers={\"Authorization\": f\"Bearer {os.environ['SUPABASE_ACCESS_TOKEN']}\"})\nEOF")),
    ("http.client with the host alone",
     bash("python3 -c 'import http.client, os; c = http.client.HTTPSConnection(\"api.supabase.com\"); "
          "c.request(\"GET\", \"/v1/projects\", headers={\"Authorization\": \"Bearer \" + os.environ[\"SUPABASE_ACCESS_TOKEN\"]})'")),
    ("a helper written to /tmp with the env token", write("/tmp/rig/mgmt.mjs", MGMT_TS.replace("branches", "database/query"))),
    ("the api-keys endpoint with a write method, curl",
     bash(f'curl -s -X POST -H "Authorization: Bearer $T" "{API}/v1/projects/{REF}/api-keys" -d \'{{"name":"x"}}\'')),
    ("the api-keys endpoint with a write method, code",
     write("/tmp/rig/del.mjs", f'await fetch(`{API}/v1/projects/${{REF}}/api-keys/${{id}}`, {{ method: "DELETE", headers: {{ Authorization: `Bearer ${{t}}` }} }});\n')),
):
    check(label, payload, BLOCK, "Management API")

print("\nallowed: the login recipe, the CLI, the pooler, a project's own API")
for label, payload in (
    ("the recipe as one Bash command, with its later POST to <ref>.supabase.co (bg75)", bash(RECIPE_SH)),
    ("the recipe as a script through Write (bg75, /tmp/da-import-proof/shot.mjs)", write("/tmp/da-import-proof/shot.mjs", RECIPE_JS)),
    ("the recipe as a script through a heredoc", bash(f"cat > /tmp/da-ship-1006/login.mjs <<'EOF'\n{RECIPE_JS}EOF")),
    ("the recipe as a shell helper (bg-1791327387699, mint-link.sh)",
     write("/tmp/da-ship-1006/mint-link.sh",
           f'TOK=$(jq -r .env.SUPABASE_ACCESS_TOKEN ~/.claude/settings.local.json)\nSECRET=$(curl -sS "{API}/v1/projects/$REF/api-keys?reveal=true" '
           '-H "Authorization: Bearer $TOK" | jq -r \'.[] | select(.type=="secret") | .api_key\')\n')),
    ("supabase functions list", bash(f"supabase functions list --project-ref {REF}")),
    ("supabase functions deploy --use-api", bash(f"cd ~/dev/app && supabase functions deploy demo-chat --project-ref {REF} --no-verify-jwt --use-api")),
    ("supabase functions download", bash(f"supabase functions download demo-chat --project-ref {REF}")),
    ("supabase start", bash("supabase start")),
    ("the CLI under npx", bash(f"npx -y supabase@2.117.0 functions download ghl-snapshot-install --project-ref {REF} --use-api")),
    ("supabase projects list, piped", bash("supabase projects list 2>&1 | sed -E 's/[A-Za-z0-9]{20,}/<id>/g' | head -6")),
    ("the Delta read only pooler, node -e with pg", bash(POOLER)),
    ("the pooler host spelled out",
     bash("node -e 'const u=\"postgresql://postgres.x:\"+process.env.PW+\"@aws-0-us-east-1.pooler.supabase.com:5432/postgres\"; console.log(new URL(u).host)'")),
    ("a project's own REST API with its key",
     bash(f'curl -s "https://{REF}.supabase.co/rest/v1/user_profiles?select=id&limit=1" -H "apikey: $KEY" -H "Authorization: Bearer $KEY"')),
    ("a GoTrue admin listing with the .env key",
     bash(f'curl -s "https://{REF}.supabase.co/auth/v1/admin/users?per_page=1" -H "apikey: $SR" -H "Authorization: Bearer $SR"')),
    ("the public OpenAPI document, no header", bash(f"curl -s -o /tmp/openapi.json {API}/api/v1-json")),
    ("a reachability check, no header", bash(f'curl -s -o /dev/null -w "%{{http_code}}\\n" {API}/')),
    ("another keychain item", bash('security find-generic-password -s "Claude Code-credentials" -w | head -c 8')),
    ("another keychain item next to a Supabase CLI command",
     bash(f'security find-generic-password -s "Claude Code-credentials" -a zalo >/dev/null; supabase functions list --project-ref {REF}')),
):
    check(label, payload, ALLOW)

print("\nallowed: searches, prose and tooling that only names the route")
PROBE = ('import re\nfam = {\n "api.supabase.com": re.compile(r"api\\.supabase\\.com"),\n'
         ' "find-generic-password": re.compile(r"find-(?:generic|internet)-password"),\n'
         ' "Supabase CLI (keychain service name)": re.compile(r"(?i)supabase cli"),\n'
         ' "auth": re.compile(r"(?i)authorization|bearer"),\n}\n')
for label, payload in (
    ("grep for the keychain read", bash('grep -rn \'security find-generic-password -s "Supabase CLI"\' ~/.claude ~/dev/*/.claude/VERIFY.md | head')),
    ("grep -E with every route in the pattern",
     bash('grep -l -i -E "api\\.supabase\\.com|find-generic-password|\\.supabase/access-token|Management API" *.md | head -20')),
    ("rg for the API with a header", bash(f'rg -n "{API}.*Authorization: Bearer" ~/dev/delta-agents/scripts')),
    ("a commit message", bash('git commit -m "hooks: block security find-generic-password -s \'Supabase CLI\' and api.supabase.com with Authorization"')),
    ("a PR body", bash(f'gh pr create --title x --body "The verifier ran {KC} and curl -H Authorization {API}/v1/projects"')),
    ("echo without a redirect", bash(f'echo "do not run: {KC.replace(chr(34), chr(39))}"')),
    ("a brief handed to a script (its arguments are data)",
     bash(f'node ~/dev/claude-telegram-bridge/bg.mjs "Check why the verifier ran {KC.replace(chr(34), chr(39))} against {API}/v1 with an Authorization header"')),
    ("a brief written to a .md file with a heredoc",
     bash(f"cat > /tmp/brief-guard.md <<'EOF'\n# Brief\nThe route: `{KC}` then `curl -H \"Authorization: Bearer $TOK\" {API}/v1/projects/x/database/query`.\nEOF")),
    ("a memory note through Write", write("/Users/zalo/.claude/projects/-Users-zalo-dev/memory/note.md",
                                         f"Not a route: `{KC}` and the Management API ({API}) with an Authorization header.\n")),
    ("a JSON file", write("/tmp/x/payload.json", json.dumps({"cmd": KC, "url": API + "/v1/projects", "h": "Authorization: Bearer x"}))),
    ("an analysis script that holds the shapes as regexes", bash(f"cat > /tmp/tooling/probe.py <<'EOF'\n{PROBE}EOF")),
    ("the same script through Write", write("/tmp/tooling/probe.py", PROBE)),
    ("this hook's own suite", write(os.path.join(HERE, "supabase-token-guard.test.py"), INCIDENT)),
    ("this hook itself", edit(os.path.join(HERE, "supabase-token-guard.py"), INCIDENT)),
    ("a command with no Supabase in it", bash("security find-generic-password -s 'Some Other App' -w; curl -H 'Authorization: Bearer x' https://api.example.com/v1")),
    ("a Read call", {"tool_name": "Read", "tool_input": {"file_path": "/tmp/qa-sb/sbapi.mjs"}}),
    ("a script file run with the route as an argument", bash('python3 /tmp/x.py "security find-generic-password -s Supabase CLI"')),
):
    check(label, payload, ALLOW)

print("\nfile scope: warn in a repository's source, block in scratch")
for label, payload, want in (
    ("rule 3 in src/ of a repo", write(os.path.join(REPO, "src", "lib", "mgmt.ts"), MGMT_TS), WARN),
    ("rule 3 in scripts/ of a repo (delta-agents/scripts/seed-and-verify-demo.ts)",
     write(os.path.join(REPO, "scripts", "seed-and-verify-demo.ts"), MGMT_TS), WARN),
    ("rule 3 in a repo, written with a heredoc",
     bash(f"cat > {REPO}/scripts/branches.sh <<'EOF'\ncurl -s -H \"Authorization: Bearer $SUPABASE_ACCESS_TOKEN\" \"{API}/v1/projects/$REF/branches\"\nEOF"), WARN),
    ("rule 3 in a repo's tmp/ folder", write(os.path.join(REPO, "tmp", "mgmt.mjs"), MGMT_TS), BLOCK),
    ("rule 3 in a repo's .scratch/ folder", write(os.path.join(REPO, ".scratch", "x", "mgmt.mjs"), MGMT_TS), BLOCK),
    ("rule 3 outside any repo", write("/tmp/rig/mgmt.ts", MGMT_TS), BLOCK),
    ("rule 1 in src/ of a repo", write(os.path.join(REPO, "src", "keychain.ts"), INCIDENT), WARN),
    ("rule 1 in supabase/functions/ of a repo", write(os.path.join(REPO, "supabase", "functions", "x", "index.ts"), INCIDENT), WARN),
    ("rule 1 in tools/ of a repo", write(os.path.join(REPO, "tools", "kc.mjs"), INCIDENT), BLOCK),
    ("a .md file in a repo is not code", write(os.path.join(REPO, "docs", "routes.md"), INCIDENT), ALLOW),
):
    check(label, payload, want)

print("\nrobustness")
for label, raw in (
    ("empty stdin", ""),
    ("not JSON", "supabase {{{"),
    ("a JSON list", json.dumps(["supabase"])),
    ("tool_input is a string", json.dumps({"tool_name": "Bash", "tool_input": "security find-generic-password -s 'Supabase CLI'"})),
    ("no command", json.dumps({"tool_name": "Bash", "tool_input": {"description": "supabase"}})),
    ("an unbalanced quote in a command that names Supabase", json.dumps(bash("echo \"supabase 'unbalanced; ls"))),
):
    rc, err, ctx = run(raw)
    if rc == 0:
        passed += 1
        print(f"  PASS  fails open: {label}")
    else:
        failed += 1
        print(f"  FAIL  fails open: {label}: exit {rc} {err[:120]!r}")
t0 = time.time()
rc, _, _ = run(bash("echo supabase; " + "; ".join(f"echo line {i} 'supabase functions list'" for i in range(1500))))
dt = time.time() - t0
if rc == 0 and dt < 5:
    passed += 1
    print(f"  PASS  1,500 commands that name Supabase: {dt:.2f}s")
else:
    failed += 1
    print(f"  FAIL  1,500 commands that name Supabase: {dt:.2f}s, exit {rc}")

print("\nmessage hygiene")
rc, err, _ = run(write("/tmp/qa-sb/sbapi.mjs", INCIDENT))
route_lines = [l for l in err.splitlines() if l.startswith("  Delta Agents:") or l.startswith("  Operator Base:")]
for label, ok in (
    ("the block names both rules it found", rc == 2 and err.startswith("BLOCKED (supabase-token-guard): keychain, Management API.")),
    ("the approved routes are two lines, Delta then Operator Base",
     len(route_lines) == 2 and route_lines[0].startswith("  Delta Agents:") and route_lines[1].startswith("  Operator Base:")),
    ("the Delta line names the read only pooler from the repo .env",
     len(route_lines) == 2 and "read only session pooler" in route_lines[0] and ".env" in route_lines[0]),
    ("the Operator Base line sends the check back to a session with the MCP, said in the verifier block",
     len(route_lines) == 2 and "main session or the bg worker" in route_lines[1] and "Supabase MCP" in route_lines[1]
     and "verifier block" in route_lines[1]),
    ("the message says a VERIFY.md that names the route is out of date", "VERIFY.md" in err and "out of date" in err),
    # verifier, 2026-10-10: a prose edit of a .md through an inline Python
    # heredoc is read as code and blocked, so the message says what to use
    ("the message tells a prose edit that quotes the route to use the Edit tool",
     "use the Edit tool" in err and "is read as code" in err),
    ("in code the header is said to be in the same text, not on the same call",
     "with an Authorization header in the same text" in err),
    ("the message has no em or en dashes", rc == 2 and "\u2014" not in err and "\u2013" not in err),
    ("the message holds no token shaped text", "sbp_" not in err and "eyJ" not in err),
):
    if ok:
        passed += 1
        print(f"  PASS  {label}")
    else:
        failed += 1
        print(f"  FAIL  {label}")

shutil.rmtree(REPO, ignore_errors=True)
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
