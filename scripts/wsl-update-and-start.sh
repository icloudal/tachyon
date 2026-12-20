#!/usr/bin/env bash
# Holt den aktuellen Stand aus dem Windows-Ordner nach ~/tachyon (WSL) und startet Tachyon
# Aufruf in WSL: bash /mnt/c/Users/<name>/Downloads/Tachyon/scripts/wsl-update-and-start.sh
# Die Python-Umgebung (.venv) und die Einstellungen (~/.config/tachyon) bleiben erhalten
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
DST="$HOME/tachyon"

case "$SRC" in
  /mnt/*) ;;
  *) echo "Dieses Skript wird aus dem Windows-Ordner gestartet (/mnt/c/...), nicht aus $SRC"; exit 1 ;;
esac
[ -f "$SRC/manage.py" ] || { echo "In $SRC liegt kein Tachyon"; exit 1; }

if ! command -v rsync >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y rsync
fi

echo "Aktualisiere $DST aus $SRC"
mkdir -p "$DST"
# --delete entfernt Dateien, die es im Windows-Ordner nicht mehr gibt; ausgeschlossene Pfade bleiben unberührt
rsync -rt --delete \
  --exclude '.venv/' --exclude 'static_collected/' --exclude '__pycache__/' \
  --exclude '.pytest_cache/' --exclude '.ruff_cache/' --exclude 'dump.rdb' --exclude '.env' \
  "$SRC"/ "$DST"/

# Kurzbefehl «tachyon» einmalig anlegen, damit der Start künftig nur noch ein Wort ist
if [ -f "$HOME/.bashrc" ] && ! grep -q "^alias tachyon=" "$HOME/.bashrc"; then
  printf '\n# Tachyon: Stand aus Windows holen und starten\nalias tachyon=%q\n' \
    "bash $(printf '%q' "$SRC/scripts/wsl-update-and-start.sh")" >> "$HOME/.bashrc"
  echo "Kurzbefehl angelegt: in einem neuen Debian-Fenster startest du Tachyon künftig mit «tachyon»"
fi

exec bash "$DST/scripts/wsl-start.sh"
