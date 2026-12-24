"""Helpers for text from forms"""

import json

from django.utils.translation import gettext


def to_lf(value: str) -> str:
    """Browsers send text fields with CRLF (HTML standard), SSH and Ansible expect LF"""
    return (value or "").replace("\r\n", "\n").replace("\r", "\n")


def in_use(name: str, exc) -> str:
    """Message for a ProtectedError: what prevents the deletion, with at most three names"""
    users = sorted({str(o) for o in exc.protected_objects})
    shown = ", ".join(users[:3]) + (" …" if len(users) > 3 else "")
    return gettext("“%(name)s” is still used by: %(users)s") % {"name": name, "users": shown}


def json_body(request):
    """JSON from a request, ValueError if invalid. PostgreSQL cannot store NUL"""
    if b"\\u0000" in request.body:
        raise ValueError("NUL")
    return json.loads(request.body or b"{}")
