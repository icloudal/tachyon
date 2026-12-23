# Tachyon web and worker (one image, two start commands)

# Stage 1: build wheels. python-ldap only exists as a source package, hence the compiler and the OpenLDAP headers.
# The hashes from requirements.txt are checked here during the download
FROM python:3.13-slim-trixie AS wheels
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc libc6-dev libldap-dev libsasl2-dev \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip wheel --require-hashes --wheel-dir /wheels -r requirements.txt

# Stage 2: runtime without a compiler, only the checked wheels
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
# Collect the static files as in production, with the index of file names (staticfiles.json). Tachyon does not start
# without it, so "check" runs with the same values. All values are placeholders for this step only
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
# ASGI with Uvicorn workers: normal pages and WebSocket for the live output
CMD ["gunicorn", "tachyon.asgi:application", "-k", "tachyon.workers.TachyonWorker", "--bind", "0.0.0.0:8000", \
     "--workers", "3", "--timeout", "60", "--access-logfile", "-"]
