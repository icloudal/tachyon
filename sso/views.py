import logging
import time

from django.contrib.auth import login
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from accounts.fresh import AUTH_AT
from audit.record import record
from sso import oidc

log = logging.getLogger(__name__)
NEXT = "sso_next"
ERROR = "sso_error"
# In the session: signed in this way, e.g. "oidc". Then Tachyon does not ask for its own second factor
AUTH_VIA = "auth_via"
FRESH = "sso_fresh"


def _safe(request, url: str) -> str:
    ok = url and url_has_allowed_host_and_scheme(url, {request.get_host()}, require_https=request.is_secure())
    return url if ok else reverse("home")


def _fail(request, message: str, *, detail: str = ""):
    request.session[ERROR] = message
    record("login.oidc_failed", data={"reason": (detail or message)[:300]}, request=request)
    return redirect("login")


def _signed_in_at(auth_time, asked_again: bool) -> float:
    """When the person really entered password or factor at the provider. If the provider does not say (Entra ID), the
    sign-in only counts as fresh if Tachyon asked for a new entry"""
    now = time.time()
    if isinstance(auth_time, int | float) and not isinstance(auth_time, bool):
        return min(float(auth_time), now)
    return now if asked_again else 0.0


@never_cache
@require_GET
def oidc_login(request):
    if oidc.config() is None:
        return redirect("login")
    request.session[NEXT] = _safe(request, request.GET.get("next", ""))
    # For sensitive actions: the provider should ask for the password again instead of silently redirecting
    fresh = "fresh" in request.GET
    request.session[FRESH] = fresh
    extra = {"prompt": "login", "max_age": "0"} if fresh else {}
    try:
        url = request.build_absolute_uri(reverse("sso:oidc_callback"))
        return oidc.client().authorize_redirect(request, url, **extra)
    except Exception as exc:  # noqa: BLE001 (provider unreachable, metadata invalid)
        log.warning("OIDC sign-in not possible: %s", exc)
        return _fail(request, _("The sign-in service cannot be reached"), detail=f"{type(exc).__name__}: {exc}")


@never_cache
@require_GET
def oidc_callback(request):
    if oidc.config() is None:
        return redirect("login")
    if request.GET.get("error"):
        return _fail(request, _("Sign-in canceled"), detail=request.GET.get("error", "")[:100])
    try:
        token = oidc.client().authorize_access_token(request)
        claims = dict(token.get("userinfo") or {})
        if not claims:
            raise oidc.OidcError(_("Incomplete response from the provider"))
        auth_time = claims.get("auth_time")
        claims = oidc.complete_claims(claims, token)
        user, created = oidc.user_for_claims(claims)
    except oidc.OidcError as exc:
        return _fail(request, str(exc))
    except Exception as exc:  # noqa: BLE001 (invalid state, signature, nonce or network error)
        log.warning("OIDC response refused: %s", exc)
        return _fail(request, _("Sign-in failed"), detail=f"{type(exc).__name__}: {exc}")
    next_url, asked_again = request.session.pop(NEXT, ""), request.session.pop(FRESH, False)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session[AUTH_VIA] = "oidc"
    request.session[AUTH_AT] = _signed_in_at(auth_time, asked_again)
    record(
        "login.oidc",
        actor=user,
        target=user.get_username(),
        data={"issuer": claims.get("iss", ""), "created": created},
        request=request,
    )
    return redirect(_safe(request, next_url))
