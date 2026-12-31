#!/bin/bash
# Remove Deskdoer: disconnects your AI apps, then moves the app and its files to the Bin.
#
#   scripts/uninstall.sh                 keeps your settings, saved passwords and activity list
#   scripts/uninstall.sh --everything    removes those too
#
# The menu does the same: Settings → Remove Deskdoer.
set -euo pipefail
case "${1:-}" in
  ""|--everything) ;;
  *) sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
for py in "$HOME/Library/Application Support/deskdoer/runtime/bin/python" "$(cd "$(dirname "$0")/.." && pwd)/.venv/bin/python"; do
  if [ -x "$py" ]; then
    cd /
    exec "$py" -m deskdoer.uninstall "$@"
  fi
done
echo "Deskdoer isn't installed for this user."
