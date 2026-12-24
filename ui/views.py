import json
from importlib import metadata

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_GET, require_POST

from tachyon.branding import GUIDE_URL
from ui import nav, yamlcheck
from ui.context import current_project


@login_required
@require_POST
def onboarding_hide(request):
    request.user.onboarding_hidden = request.POST.get("zeigen") != "1"
    request.user.save(update_fields=["onboarding_hidden"])
    return redirect("home")


@login_required
@require_GET
def search_page(request):
    from ui.search import MIN_LENGTH, PER_GROUP, Hit, search

    query = request.GET.get("q", "").strip()[:100]
    groups = search(request.user, query)
    if len(query) >= MIN_LENGTH:
        pages = nav.find(request, current_project(request), query)[:PER_GROUP]
        if pages:
            groups.insert(0, (_("Seiten"), "sidebar", [Hit(p.name, area, p.url, "") for p, area in pages], False))
    # Kurze Liste unter dem Suchfeld, während man tippt
    page = "ui/_quick.html" if request.GET.get("kurz") == "1" else "ui/search.html"
    return render(
        request,
        page,
        {"query": query, "groups": groups, "too_short": 0 < len(query) < MIN_LENGTH, "min_length": MIN_LENGTH},
    )


@login_required
@require_GET
def help_page(request):
    return render(request, "ui/help.html", {"guide_url": GUIDE_URL})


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
