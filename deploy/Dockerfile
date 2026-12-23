# Tachyon Web und Worker (ein Image, zwei Startbefehle)

# Stufe 1: Wheels bauen. python-ldap gibt es nur als Quellpaket, dafür Compiler und OpenLDAP-Header.
# Die Hashes aus requirements.txt werden hier beim Herunterladen geprüft
FROM python:3.15-slim-trixie AS wheels
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc libc6-dev libldap-dev libsasl2-dev \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip wheel --require-hashes --wheel-dir /wheels -r requirements.txt

# Stufe 2: Laufzeit ohne Compiler, nur die geprüften Wheels
FROM python:3.15-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends git openssh-client postgresql-client libldap2 libsasl2-2 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --create-home --home-dir /home/tachyon tachyon

WORKDIR /app
COPY --from=wheels /wheels /tmp/wheels
RUN pip install --no-index --no-deps /tmp/wheels/*.whl && rm -rf /tmp/wheels
COPY --chown=10001:10001 . .
# Statische Dateien zur Bauzeit sammeln (Platzhalter-Werte nur für diesen Schritt)
RUN TACHYON_ENV=dev DJANGO_SECRET_KEY=build-only-$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n') \
    DB_NAME=x DB_USER=x DB_PASSWORD=x DB_HOST=x \
    TACHYON_ENCRYPTION_KEYS=k1:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA= \
    python manage.py collectstatic --noinput -v0 \
 && rm -rf tests .venv .superpowers

USER 10001
EXPOSE 8000
# ASGI über Uvicorn-Worker: normale Seiten und WebSocket für die Live-Ausgabe
CMD ["gunicorn", "tachyon.asgi:application", "-k", "tachyon.workers.TachyonWorker", "--bind", "0.0.0.0:8000", \
     "--workers", "3", "--timeout", "60", "--access-logfile", "-"]
