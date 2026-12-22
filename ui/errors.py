"""Fehlerseiten im Aussehen der App. Sie brauchen weder Datenbank noch Anmeldung und erscheinen auch bei Störungen"""

from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.utils.translation import gettext as _


def _page(request, status: int, title: str, text: str, retry: str = "") -> HttpResponse:
    if request.path.startswith("/api/"):
        return JsonResponse({"error": title}, status=status)
    theme = request.COOKIES.get("tachyon_theme")
    theme = theme if theme in ("dark", "light") else ""
    context = {"theme": theme, "title": title, "text": text, "code_number": status, "retry": retry}
    return HttpResponse(render_to_string("error.html", context), status=status)


def bad_request(request, exception=None):
    return _page(request, 400, _("Ungültige Anfrage"), _("Der Browser hat etwas geschickt, das Tachyon nicht versteht"))


def forbidden(request, exception=None):
    return _page(
        request,
        403,
        _("Kein Zugriff"),
        _("Dein Konto darf das nicht. Frage eine Person mit Admin-Rechten oder den Owner"),
    )


def not_found(request, exception=None):
    text = _("Die Seite gibt es nicht mehr, oder du bist nicht Mitglied des Projekts")
    return _page(request, 404, _("Nicht gefunden"), text)


def server_error(request):
    text = _("Tachyon hat einen Fehler gemacht. Einzelheiten stehen im Log des Servers")
    return _page(
        request, 500, _("Etwas ist schiefgelaufen"), text, retry=request.path if request.method == "GET" else ""
    )


def csrf_failure(request, reason=""):
    text = _(
        "Das Formular war zu lange offen, oder du hast dich in einem anderen Tab neu angemeldet. Lade die Seite neu"
    )
    return _page(request, 403, _("Seite abgelaufen"), text, retry=request.path)
