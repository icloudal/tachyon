# Tachyon Web und Worker (ein Image, zwei Startbefehle)

# Stufe 1: Wheels bauen. python-ldap gibt es nur als Quellpaket, dafür Compiler und OpenLDAP-Header.
# Die Hashes aus requirements.txt werden hier beim Herunterladen geprüft
FROM python:3.13-slim-trixie AS wheels
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc libc6-dev libldap-dev libsasl2-dev \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip wheel --require-hashes --wheel-dir /wheels -r requirements.txt

# Stufe 2: Laufzeit ohne Compiler, nur die geprüften Wheels
FROM python:3.13-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends git openssh-client postgresql-client libldap2 libsasl2-2 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --create-home --home-dir /home/tachyon tachyon

WORKDIR /app
COPY --from=wheels /wheels /tmp/wheels
RUN pip install --no-index --no-deps /tmp/wheels/*.whl && rm -rf /tmp/wheels
COPY --chown=10001:10001 . .
# Statische Dateien wie in Produktion sammeln, mit dem Verzeichnis der Dateinamen (staticfiles.json). Ohne dieses startet
# Tachyon nicht, darum prüft «check» gleich mit denselben Werten. Alle Werte sind Platzhalter nur für diesen Schritt
RUN export TACHYON_ENV=prod TACHYON_EXECUTOR=kubernetes TACHYON_REDIS_URL=redis://x:6379/0 HOME=/tmp \
    DJANGO_SECRET_KEY=build-only-$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n') \
    DB_NAME=x DB_USER=x DB_PASSWORD=x DB_HOST=x TACHYON_RUNNER_IMAGE=x:x TACHYON_RUN_NAMESPACE=x \
    TACHYON_ALLOWED_HOSTS=build.invalid TACHYON_CSRF_TRUSTED_ORIGINS=https://build.invalid TACHYON_BASE_URL=https://build.invalid \
    TACHYON_ENCRYPTION_KEYS=k1:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA= \
 && python manage.py collectstatic --noinput -v0 \
 && python manage.py check \
 && rm -rf tests .venv .superpowers

USER 10001
EXPOSE 8000
# ASGI über Uvicorn-Worker: normale Seiten und WebSocket für die Live-Ausgabe
CMD ["gunicorn", "tachyon.asgi:application", "-k", "tachyon.workers.TachyonWorker", "--bind", "0.0.0.0:8000", \
     "--workers", "3", "--timeout", "60", "--access-logfile", "-"]
