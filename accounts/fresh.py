"""Heikle Aktionen nur kurz nach der Anmeldung: an einem offenen PC soll niemand Zugänge anlegen, den zweiten Faktor
ändern oder Backups mitnehmen können"""

import time
from functools import wraps

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils.translation import gettext as _

AUTH_AT = "auth_at"
RECENT_LOGIN = 15 * 60


def recent_login(request) -> bool:
    return time.time() - float(request.session.get(AUTH_AT, 0)) < RECENT_LOGIN


def message() -> str:
    return _("Bitte zuerst neu anmelden: das geht nur bis %(n)s Minuten nach der Anmeldung") % {"n": RECENT_LOGIN // 60}


def fresh_login(back: str = "", *, always: bool = False, keep: tuple = ()):
    """Lehnt die Aktion ab, wenn die Anmeldung zu alt ist, und geht auf die Seite back zurück (keep: Werte aus der
    Adresse, die sie braucht). Die Seite selbst (GET) bleibt sichtbar, ausser mit always. Ohne back: Antwort als JSON"""

    def decorate(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if recent_login(request) or (request.method in ("GET", "HEAD") and not always):
                return view(request, *args, **kwargs)
            if not back:
                return JsonResponse({"error": message()}, status=403)
            messages.error(request, message())
            return redirect(back, **{k: kwargs[k] for k in keep if k in kwargs})

        return wrapper

    return decorate


def lock(request, *forms) -> None:
    """Nichts eintippen lassen, was sich nicht speichern lässt"""
    if not recent_login(request):
        for form in forms:
            for field in form.fields.values():
                field.disabled = True
