"""Sensitive actions only shortly after signing in: at an unlocked PC nobody should be able to create access, change
the second factor or take backups away"""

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
    return _("Please sign in again first: this only works up to %(n)s minutes after signing in") % {
        "n": RECENT_LOGIN // 60
    }


def fresh_login(back: str = "", *, always: bool = False, keep: tuple = ()):
    """Rejects the action if the sign-in is too old and returns to the page back (keep: values from the address it
    needs). The page itself (GET) stays visible, except with always. Without back: answers with JSON"""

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
    """Do not let people type what cannot be saved"""
    if not recent_login(request):
        for form in forms:
            for field in form.fields.values():
                field.disabled = True
