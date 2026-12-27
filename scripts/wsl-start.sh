#!/usr/bin/env bash
# Try Tachyon on your own computer (Debian 13, also in WSL)
# Only for testing: runs in development mode, only on 127.0.0.1, never for the team or the network
# Run from the project folder: bash scripts/wsl-start.sh
# Then open in the browser: http://localhost:8000
set -euo pipefail
cd "$(dirname "$0")/.."

case "$PWD" in
  /mnt/*)
    echo "Please do not start below /mnt/c (Windows drive, file permissions do not work there)"
    echo "Copy it first: cp -r \"$PWD\" ~/tachyon && cd ~/tachyon"
    exit 1
    ;;
esac

CONF="$HOME/.config/tachyon"
ENV_FILE="$CONF/env"
PY="${PYTHON:-python3}"

# Is Tachyon already running, e.g. in another window? Stop it first, otherwise port 8000 is in use
ours() { pgrep -u "$(id -u)" -f 'gunicorn tachyon\.asgi:application|celery -A tachyon worker' || true; }
port_used() { (exec 3<>/dev/tcp/127.0.0.1/8000) 2>/dev/null; }
if [ -n "$(ours)" ]; then
  answer=y
  if [ -t 0 ]; then read -r -p "Tachyon is already running. Stop and start again? [Y/n] " answer; fi
  case "$answer" in
    [nN]*) echo "Nothing changed. Tachyon keeps running: http://localhost:8000"; exit 0 ;;
  esac
  # shellcheck disable=SC2046
  kill $(ours) 2>/dev/null || true
  for ((i = 0; i < 600; i++)); do
    [ -n "$(ours)" ] || break
    [ "$i" -ne 20 ] || echo "   Waiting for running jobs to finish (Ctrl+C to cancel)"
    sleep 0.5
  done
  if [ -n "$(ours)" ]; then echo "Tachyon could not be stopped. In PowerShell this helps: wsl --shutdown"; exit 1; fi
fi
if port_used; then
  echo "Port 8000 is used by another program. It may also run in another WSL distribution"
  echo "Look it up: sudo ss -ltnp 'sport = :8000'"
  exit 1
fi

echo "1/6 Check packages"
need=()
# gcc, python3-dev, libldap-dev and libsasl2-dev: python-ldap is compiled during installation
for pkg in python3 python3-venv python3-dev gcc libldap-dev libsasl2-dev postgresql redis-server git git-lfs openssh-client; do
  dpkg -s "$pkg" >/dev/null 2>&1 || need+=("$pkg")
done
if [ ${#need[@]} -gt 0 ]; then
  sudo apt-get update
  sudo apt-get install -y "${need[@]}"
fi

if ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 13) else 1)' 2>/dev/null; then
  echo "Tachyon needs Python 3.13 or later (ansible-core 2.22), found: $("$PY" --version 2>&1 || echo "no Python")"
  echo "The easiest way is Debian 13 in WSL (PowerShell): wsl --install -d Debian"
  exit 1
fi

echo "2/6 Start PostgreSQL and Redis"
# Without "service": Debian in WSL has systemd or not, depending on its settings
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

echo "3/6 Settings and database"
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
  echo "   Settings saved in $ENV_FILE (readable only by you, contains the key of the credentials)"
fi
set -a; . "$ENV_FILE"; set +a

echo "4/6 Python environment"
if [ ! -x .venv/bin/python ]; then
  "$PY" -m venv .venv
fi
.venv/bin/pip install -q --require-hashes -r requirements.txt
.venv/bin/pip install -q --require-hashes -r requirements-runner.txt

# Programs of the Python environment (ansible-inventory, ansible-playbook) for web server and worker
export PATH="$PWD/.venv/bin:$PATH"

echo "5/6 Set up the database"
.venv/bin/python manage.py migrate -v0
if ! .venv/bin/python manage.py shell -v0 -c "from django.contrib.auth import get_user_model as g; raise SystemExit(0 if g().objects.filter(is_superuser=True).exists() else 1)" 2>/dev/null; then
  echo "   Create the first administrator:"
  if [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
    .venv/bin/python manage.py createsuperuser --noinput
  else
    .venv/bin/python manage.py createsuperuser
  fi
fi

echo "6/6 Start (Ctrl+C to stop)"
# One worker for jobs, one for everything else (-B: with the clock for schedules). State outside the code folder
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/tachyon"
mkdir -p "$STATE_DIR" && chmod 700 "$STATE_DIR"
.venv/bin/celery -A tachyon worker -n jobs@%h -Q celery --concurrency 2 --loglevel WARNING &
WORKER=$!
.venv/bin/celery -A tachyon worker -n tasks@%h -Q tasks -B --schedule "$STATE_DIR/celerybeat-schedule" --concurrency 1 --loglevel WARNING &
TASKS=$!
trap 'kill "$WORKER" "$TASKS" 2>/dev/null; wait "$WORKER" "$TASKS" 2>/dev/null' EXIT
echo
echo "   Tachyon is running: http://localhost:8000"
echo
.venv/bin/gunicorn tachyon.asgi:application -k tachyon.workers.TachyonWorker --bind 127.0.0.1:8000 --workers 2
