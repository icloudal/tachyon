#!/usr/bin/env bash
# Tachyon zum Ausprobieren auf dem eigenen PC (WSL mit Ubuntu oder Debian)
# Nur für Tests: läuft im Entwicklungsmodus, nur auf 127.0.0.1, nie für das Team oder das Netz
# Aufruf aus dem Projektordner: bash scripts/wsl-start.sh
# Danach im Windows-Browser: http://localhost:8000
set -euo pipefail
cd "$(dirname "$0")/.."

case "$PWD" in
  /mnt/*)
    echo "Bitte nicht unter /mnt/c starten (Windows-Laufwerk, Dateirechte greifen dort nicht)"
    echo "Zuerst kopieren: cp -r \"$PWD\" ~/tachyon && cd ~/tachyon"
    exit 1
    ;;
esac

CONF="$HOME/.config/tachyon"
ENV_FILE="$CONF/env"
PY="${PYTHON:-python3}"

# Läuft Tachyon schon, z. B. in einem anderen Fenster? Dann zuerst beenden, sonst ist der Port 8000 belegt
ours() { pgrep -u "$(id -u)" -f 'gunicorn tachyon\.asgi:application|celery -A tachyon worker' || true; }
port_used() { (exec 3<>/dev/tcp/127.0.0.1/8000) 2>/dev/null; }
if [ -n "$(ours)" ]; then
  answer=j
  if [ -t 0 ]; then read -r -p "Tachyon läuft schon. Beenden und neu starten? [J/n] " answer; fi
  case "$answer" in
    [nN]*) echo "Nichts geändert. Tachyon läuft weiter: http://localhost:8000"; exit 0 ;;
  esac
  # shellcheck disable=SC2046
  kill $(ours) 2>/dev/null || true
  for ((i = 0; i < 600; i++)); do
    [ -n "$(ours)" ] || break
    [ "$i" -ne 20 ] || echo "   Warte, bis laufende Jobs fertig sind (abbrechen mit Strg+C)"
    sleep 0.5
  done
  if [ -n "$(ours)" ]; then echo "Tachyon liess sich nicht beenden. In PowerShell hilft: wsl --shutdown"; exit 1; fi
fi
if port_used; then
  echo "Der Port 8000 ist von einem anderen Programm belegt. Es kann auch in einer anderen WSL-Distribution laufen"
  echo "Nachsehen: sudo ss -ltnp 'sport = :8000'"
  exit 1
fi

echo "1/6 Pakete prüfen"
need=()
# gcc, python3-dev, libldap-dev und libsasl2-dev: python-ldap wird beim Installieren kompiliert
for pkg in python3 python3-venv python3-dev gcc libldap-dev libsasl2-dev postgresql redis-server git git-lfs openssh-client; do
  dpkg -s "$pkg" >/dev/null 2>&1 || need+=("$pkg")
done
if [ ${#need[@]} -gt 0 ]; then
  sudo apt-get update
  sudo apt-get install -y "${need[@]}"
fi

if ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 13) else 1)' 2>/dev/null; then
  echo "Tachyon braucht Python 3.13 oder neuer (ansible-core 2.22), gefunden: $("$PY" --version 2>&1 || echo "kein Python")"
  echo "Am einfachsten Debian 13 in WSL verwenden (PowerShell): wsl --install -d Debian"
  exit 1
fi

echo "2/6 PostgreSQL und Redis starten"
# Ohne «service»: WSL-Debian hat je nach Einstellung systemd oder nicht
read -r PGVER PGCLUSTER _ PGSTATUS _ < <(pg_lsclusters -h | head -n 1)
if [ "$PGSTATUS" != "online" ]; then
  sudo pg_ctlcluster "$PGVER" "$PGCLUSTER" start
fi
if ! redis-cli -h 127.0.0.1 ping >/dev/null 2>&1; then
  if [ -d /run/systemd/system ]; then
    sudo systemctl start redis-server
  else
    sudo -u redis redis-server /etc/redis/redis.conf --daemonize yes --pidfile /var/lib/redis/redis-server.pid
  fi
  sleep 1
  redis-cli -h 127.0.0.1 ping >/dev/null
fi

echo "3/6 Einstellungen und Datenbank"
umask 077
mkdir -p "$CONF"
if [ ! -f "$ENV_FILE" ]; then
  DBPW="$("$PY" -c 'import secrets; print(secrets.token_urlsafe(24))')"
  cat > "$ENV_FILE" <<EOF
TACHYON_ENV=dev
DJANGO_SECRET_KEY=$("$PY" -c 'import secrets; print(secrets.token_urlsafe(64))')
DB_NAME=tachyon
DB_USER=tachyon
DB_PASSWORD=$DBPW
DB_HOST=127.0.0.1
TACHYON_ENCRYPTION_KEYS=k1:$("$PY" -c 'import base64, os; print(base64.b64encode(os.urandom(32)).decode())')
TACHYON_REDIS_URL=redis://127.0.0.1:6379/0
TACHYON_EXECUTOR=local
EOF
  sudo -u postgres psql -q -v ON_ERROR_STOP=1 -v pw="$DBPW" <<'SQL'
SELECT 'CREATE ROLE tachyon LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'tachyon') \gexec
ALTER ROLE tachyon PASSWORD :'pw';
SELECT 'CREATE DATABASE tachyon OWNER tachyon' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'tachyon') \gexec
SQL
  echo "   Einstellungen gespeichert in $ENV_FILE (nur für dich lesbar, enthält den Schlüssel der Zugangsdaten)"
fi
set -a; . "$ENV_FILE"; set +a

echo "4/6 Python-Umgebung"
if [ ! -x .venv/bin/python ]; then
  "$PY" -m venv .venv
fi
.venv/bin/pip install -q --require-hashes -r requirements.txt
.venv/bin/pip install -q --require-hashes -r requirements-runner.txt

# Programme aus der Python-Umgebung (ansible-inventory, ansible-playbook) für Webserver und Worker auffindbar
export PATH="$PWD/.venv/bin:$PATH"

echo "5/6 Datenbank einrichten"
.venv/bin/python manage.py migrate -v0
if ! .venv/bin/python manage.py shell -c "from django.contrib.auth import get_user_model as g; raise SystemExit(0 if g().objects.filter(is_superuser=True).exists() else 1)" 2>/dev/null; then
  echo "   Ersten Administrator anlegen:"
  if [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
    .venv/bin/python manage.py createsuperuser --noinput
  else
    .venv/bin/python manage.py createsuperuser
  fi
fi

echo "6/6 Starten (beenden mit Strg+C)"
# -B: Zeitplan im Worker (tägliches Backup 02:17). Zustand außerhalb des Code-Ordners
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/tachyon"
mkdir -p "$STATE_DIR" && chmod 700 "$STATE_DIR"
.venv/bin/celery -A tachyon worker -B --schedule "$STATE_DIR/celerybeat-schedule" --concurrency 2 --loglevel WARNING &
WORKER=$!
trap 'kill "$WORKER" 2>/dev/null; wait "$WORKER" 2>/dev/null' EXIT
echo
echo "   Tachyon läuft: http://localhost:8000"
echo
.venv/bin/gunicorn tachyon.asgi:application -k tachyon.workers.TachyonWorker --bind 127.0.0.1:8000 --workers 2
