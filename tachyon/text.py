"""Hilfen für Text aus Formularen"""

import json

from django.utils.translation import gettext


def to_lf(value: str) -> str:
    """Browser senden Textfelder mit CRLF (HTML-Standard), SSH und Ansible erwarten LF"""
    return (value or "").replace("\r\n", "\n").replace("\r", "\n")


def in_use(name: str, exc) -> str:
    """Meldung zu einem ProtectedError: was das Löschen verhindert, mit höchstens drei Namen"""
    users = sorted({str(o) for o in exc.protected_objects})
    shown = ", ".join(users[:3]) + (" …" if len(users) > 3 else "")
    return gettext("«%(name)s» wird noch verwendet von: %(users)s") % {"name": name, "users": shown}


def json_body(request):
    """JSON aus einer Anfrage, ValueError wenn ungültig. NUL kann PostgreSQL nicht speichern"""
    if b"\\u0000" in request.body:
        raise ValueError("NUL")
    return json.loads(request.body or b"{}")
