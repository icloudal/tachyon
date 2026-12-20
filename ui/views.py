import json
from importlib import metadata

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_GET, require_POST

from projects.permissions import visible_projects
from runs.models import Run
from ui import dashboard, onboarding, timerange, yamlcheck

RANGE_KEYS = ("zeitraum", "von", "bis")
SESSION_RANGE = "tachyon_range"


def pick_range(request):
    """Zeitraum aus der Adresse, sonst der zuletzt gewählte aus der Sitzung; nur gültige werden gemerkt"""
    params = {k: request.GET[k] for k in RANGE_KEYS if k in request.GET}
    if not params:
        params = request.session.get(SESSION_RANGE) or {}
    rng, error = timerange.resolve(params)
    if not error:
        request.session[SESSION_RANGE] = {k: str(v)[:16] for k, v in params.items() if k in RANGE_KEYS}
    return rng, error


@login_required
def home(request):
    projects = visible_projects(request.user)
    may_create = request.user.is_active and (request.user.is_staff or request.user.is_superuser)
    rng, range_error = pick_range(request)
    data = dashboard.build(Run.objects.filter(project__in=projects), rng)
    return render(
        request,
        "ui/home.html",
        {
            "projects": projects[:12],
            "project_count": projects.count(),
            "may_create": may_create,
            "d": data,
            "rng": rng,
            "range_error": range_error,
            # bei Fehlern die Eingabe stehen lassen, damit sie korrigiert werden kann (Template escapt)
            "range_input": {k: request.GET.get(k, "")[:16] for k in ("von", "bis")} if range_error else None,
            "presets": timerange.PRESETS,
            "today": timezone.localdate(),
            "onboarding": onboarding.context(request.user),
        },
    )


@login_required
@require_POST
def onboarding_hide(request):
    request.user.onboarding_hidden = request.POST.get("zeigen") != "1"
    request.user.save(update_fields=["onboarding_hidden"])
    return redirect("home")


@login_required
@require_GET
def help_page(request):
    return render(request, "ui/help.html", {})


# Lizenzen laut Paket-Metadaten (PyPI), Versionen werden live gelesen
COMPONENTS = [
    ("Django", "Django", "BSD-3-Clause", gettext_lazy("Web-Framework")),
    ("htmx", None, "0BSD", gettext_lazy("Live-Aktualisierung im Browser, lokal ausgeliefert")),
    (
        "cryptography",
        "cryptography",
        gettext_lazy("Apache-2.0 oder BSD-3-Clause"),
        gettext_lazy("Verschlüsselung der Credentials"),
    ),
    ("psycopg", "psycopg", "LGPL-3.0", gettext_lazy("PostgreSQL-Anbindung")),
    ("Celery", "celery", "BSD-3-Clause", gettext_lazy("Job-Queue")),
    ("Redis-Client (redis-py)", "redis", "MIT", gettext_lazy("Verbindung zu Redis")),
    ("ansible-core", "ansible-core", "GPL-3.0-or-later", gettext_lazy("Ausführung der Playbooks")),
    ("Gunicorn", "gunicorn", "MIT", gettext_lazy("Webserver")),
    ("WhiteNoise", "whitenoise", "MIT", gettext_lazy("Auslieferung von CSS, JavaScript und Bildern")),
    ("django-csp", "django-csp", "BSD", gettext_lazy("Content Security Policy")),
    ("argon2-cffi", "argon2-cffi", "MIT", gettext_lazy("Passwort-Hashes")),
    ("pyotp", "pyotp", "MIT", gettext_lazy("TOTP (RFC 6238)")),
    ("segno", "segno", "BSD", gettext_lazy("QR-Code für den Authenticator")),
    ("PyYAML", "PyYAML", "MIT", gettext_lazy("YAML lesen")),
    ("kubernetes", "kubernetes", "Apache-2.0", gettext_lazy("Jobs als Kubernetes-Jobs")),
]


def _version(dist):
    if dist is None:
        return "2.0.11"
    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return _("nicht installiert")


@login_required
def info(request):
    rows = [{"name": n, "version": _version(d), "license": lic, "purpose": p} for n, d, lic, p in COMPONENTS]
    return render(request, "ui/info.html", {"components": rows})


YAML_CHECK_MAX = 256 * 1024


@login_required
@require_POST
def yaml_check(request):
    """Prüft ein YAML-Feld während der Eingabe. Antwort: {"ok": bool, "problems": [{line, column, message, level}]}"""
    if len(request.body) > YAML_CHECK_MAX:
        return JsonResponse({"error": _("Text zu lang")}, status=413)
    try:
        body = json.loads(request.body)
        kind, text, fmt = str(body["kind"]), str(body.get("text") or ""), str(body.get("fmt") or "")
        problems = yamlcheck.check(kind, text, fmt)
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"error": _("Ungültige Anfrage")}, status=400)
    ok = not any(p["level"] == "error" for p in problems)
    return JsonResponse({"ok": ok, "problems": problems})
