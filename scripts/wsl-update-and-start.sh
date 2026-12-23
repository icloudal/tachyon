#!/usr/bin/env bash
# Copies the current state from the Windows folder to ~/tachyon (WSL) and starts Tachyon
# Run in WSL: bash /mnt/c/Users/<name>/Downloads/Tachyon/scripts/wsl-update-and-start.sh
# The Python environment (.venv) and the settings (~/.config/tachyon) are kept
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
DST="$HOME/tachyon"

case "$SRC" in
  /mnt/*) ;;
  *) echo "This script is started from the Windows folder (/mnt/c/...), not from $SRC"; exit 1 ;;
esac
[ -f "$SRC/manage.py" ] || { echo "There is no Tachyon in $SRC"; exit 1; }

if ! command -v rsync >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y rsync
fi

echo "Updating $DST from $SRC"
mkdir -p "$DST"
# --delete removes files that no longer exist in the Windows folder; excluded paths are not touched
rsync -rt --delete \
  --exclude '.venv/' --exclude 'static_collected/' --exclude '__pycache__/' \
  --exclude '.pytest_cache/' --exclude '.ruff_cache/' --exclude 'dump.rdb' --exclude '.env' \
  "$SRC"/ "$DST"/

# Create the command "tachyon" once, so that one word is enough from then on
if [ -f "$HOME/.bashrc" ] && ! grep -q "^alias tachyon=" "$HOME/.bashrc"; then
  printf '\n# Tachyon: copy the state from Windows and start\nalias tachyon=%q\n' \
    "bash $(printf '%q' "$SRC/scripts/wsl-update-and-start.sh")" >> "$HOME/.bashrc"
  echo "Command created: in a new Debian window, start Tachyon with: tachyon"
fi

exec bash "$DST/scripts/wsl-start.sh"
