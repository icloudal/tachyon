"""Django settings of Tachyon (values come from tachyon.config)"""

import os
from pathlib import Path

from tachyon.config import load

BASE_DIR = Path(__file__).resolve().parent.parent

globals().update(load(os.environ))

INSTALLED_APPS = [
    "django.forms",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts",
    "mfa",
    "audit",
    "projects",
    "secretstores",
    "credentials",
    "environments",
    "api",
    "schedules",
    "notifications",
    "sso",
    "repos",
    "inventories",
    "playbooks",
    "runs",
    "hosts",
    "workflows",
    "systemconfig",
    "webhooks",
    "teams",
    "backups",
    "components",
    "dashboards",
    "board",
    "ui",
]

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "login"

MIDDLEWARE = [
    "tachyon.streaming.AsyncStreamingMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "csp.middleware.CSPMiddleware",
    "ui.middleware.PermissionsPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.language.UserLanguageMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "ui.middleware.RejectNulMiddleware",
    "ui.feedback.FeedbackMiddleware",
    "mfa.middleware.RequireSecondFactorMiddleware",
    "ui.middleware.OldProjectNameMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "tachyon.urls"
WSGI_APPLICATION = "tachyon.wsgi.application"
ASGI_APPLICATION = "tachyon.asgi.application"

FORM_RENDERER = "tachyon.forms_renderer.TachyonFormRenderer"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "ui.context.branding_context",
                "ui.context.current_project",
                "ui.context.nav_state",
            ],
        },
    },
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# English is the language of the source texts, the others come from locale/<code>/LC_MESSAGES/django.po
LANGUAGE_CODE = "en"
# For people whose browser asks for none of the languages, and for the API
FALLBACK_LANGUAGE = "en"
LANGUAGES = [
    ("de", "Deutsch"),
    ("en", "English"),
    ("es", "Español"),
    ("fr", "Français"),
    ("it", "Italiano"),
    ("pt-br", "Português (Brasil)"),
    ("zh-hans", "中文（简体）"),
    ("ja", "日本語"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
LANGUAGE_COOKIE_NAME = "tachyon_lang"
LANGUAGE_COOKIE_SECURE = globals()["TACHYON_ENV"] == "prod"
LANGUAGE_COOKIE_HTTPONLY = True
LANGUAGE_COOKIE_SAMESITE = "Lax"
LANGUAGE_COOKIE_AGE = 365 * 24 * 3600
TIME_ZONE = "Europe/Zurich"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "static_collected"
try:
    STATIC_ROOT.mkdir(exist_ok=True)  # already present in the image (collectstatic)
except OSError:
    pass
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # In production with checksums in the file name (collectstatic in the image), otherwise simple
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        if globals()["TACHYON_ENV"] == "prod"
        else "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Logs: console and, if a folder is configured, a rotating file (10 MB, at most 10 old files)
LOG_FILE_BYTES = 10 * 1024 * 1024
LOG_FILE_COUNT = 10
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    # These libraries report every step of a connection. Tachyon shows errors itself, as a short message at the
    # target
    "loggers": {n: {"level": "CRITICAL"} for n in ("paramiko", "smbprotocol", "smbclient", "spnego", "botocore")},
}
if globals().get("TACHYON_LOG_DIR"):
    os.makedirs(TACHYON_LOG_DIR, mode=0o700, exist_ok=True)  # noqa: F821 (from config.load)
    LOGGING["handlers"]["file"] = {
        "class": "logging.handlers.RotatingFileHandler",
        "filename": os.path.join(TACHYON_LOG_DIR, "tachyon.log"),  # noqa: F821
        "maxBytes": LOG_FILE_BYTES,
        "backupCount": LOG_FILE_COUNT,
        "encoding": "utf-8",
        "formatter": "plain",
    }
    LOGGING["root"]["handlers"].append("file")

# Content Security Policy: only own files, no inline code, no foreign hosts
from csp.constants import NONE, SELF  # noqa: E402

CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": [SELF],
        "script-src": [SELF],
        "style-src": [SELF],
        "img-src": [SELF, "data:"],
        "font-src": [SELF],
        "connect-src": [SELF],
        "frame-ancestors": [NONE],
        "form-action": [SELF],
        "base-uri": [NONE],
        "object-src": [NONE],
    }
}

# Sign-in: local accounts, optionally also LDAP/Active Directory (both with Tachyon MFA). The LDAP backend is always
# registered and does nothing as long as LDAP is not set up (settings)
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend", "sso.ldap.LdapBackend"]

# Queue (Celery with Redis) and running of the runs
CELERY_BROKER_URL = globals()["TACHYON_REDIS_URL"] or "memory://"
# Two queues: "celery" only holds jobs, everything else (schedules, notifications, alerts, clean-up) goes to "tasks" and
# has its own worker. Otherwise a long job would hold up the schedules and messages
JOB_QUEUE = "celery"
CELERY_TASK_DEFAULT_QUEUE = "tasks"
CELERY_TASK_ROUTES = {"tachyon.execute_run": {"queue": JOB_QUEUE}}
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
# Automatic daily backup (Celery Beat, in the worker with -B or as its own process)
from celery.schedules import crontab  # noqa: E402

CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    # Schedules of the job templates: check every minute what is due
    "schedules-every-minute": {"task": "schedules.tick", "schedule": crontab(), "options": {"expires": 50}},
    # Reject approvals in workflows after the deadline
    "approvals-every-minute": {"task": "workflows.expire", "schedule": crontab(), "options": {"expires": 50}},
    # End jobs without a heartbeat, queue lost entries again
    "lost-jobs-every-minute": {"task": "runs.reap", "schedule": crontab(), "options": {"expires": 50}},
    "alerts-every-5-minutes": {
        "task": "dashboards.alerts",
        "schedule": crontab(minute="*/5"),
        "options": {"expires": 240},
    },
    # Delete old jobs and output (Settings › Jobs, default: never)
    "old-jobs-daily": {"task": "runs.cleanup", "schedule": crontab(hour=3, minute=37)},
    # Update the hosts of the inventories from repositories
    "inventory-hosts": {"task": "inventories.hosts", "schedule": crontab(minute="11,41"), "options": {"expires": 900}},
    "components-daily": {"task": "components.scan", "schedule": crontab(hour=6, minute=41)},
}
# The task itself decides whether the daily backup runs (setting "Daily backup"). Checks every 15 minutes whether
# the configured time has been reached (Settings › Backups)
CELERY_BEAT_SCHEDULE["backup-daily"] = {
    "task": "backups.scheduled",
    "schedule": crontab(minute="*/15"),
    "options": {"expires": 600},
}
