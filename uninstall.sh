#!/usr/bin/env bash
# Remove what install.sh added and put back every file it replaced.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
if [ "${1:-}" != "--yes" ]; then
  read -r -p "Remove this setup from ~/.claude and restore your own files? [y/N] " answer
  case "$answer" in [Yy]*) ;; *) echo "Nothing changed."; exit 0 ;; esac
fi
exec python3 installer.py uninstall
