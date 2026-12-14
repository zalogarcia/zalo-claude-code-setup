#!/usr/bin/env bash
# Install this setup into ~/.claude. Safe to run again: it updates its own files and keeps yours.
#   ./install.sh            agents, commands, skills, rules, hooks, MCP servers
#   ./install.sh --no-mcp   leave the MCP server list alone
#   ./install.sh --xbar     also the clipboard snippets for the xbar menu bar app (macOS)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

missing=()
for tool in python3 jq git; do
  command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
if [ "${#missing[@]}" -gt 0 ]; then
  echo "Missing: ${missing[*]}" >&2
  echo "  macOS:  brew install ${missing[*]}" >&2
  echo "  Debian: sudo apt install ${missing[*]}" >&2
  exit 1
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "Python 3.9 or newer is needed." >&2; exit 1; }

note() { command -v "$1" >/dev/null 2>&1 || echo "Optional: $1 is not installed. $2"; }
note node "The Playwright browser server and some skills need it (https://nodejs.org)."
note gitleaks "The secret scan on commit is off without it (brew install gitleaks)."
note prettier "Code formatting on save is off without it (npm install -g prettier)."
note ruff "Python formatting on save is off without it (pip install ruff)."

exec python3 installer.py install "$@"
