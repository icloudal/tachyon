import logging

from django.contrib.auth import login
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from audit.record import record
from sso import oidc

log = logging.getLogger(__name__)
NEXT = "sso_next"
ERROR = "sso_error"
# In der Sitzung: so angemeldet, z. B. «oidc». Dann verlangt Tachyon keinen eigenen zweiten Faktor
AUTH_VIA = "auth_via"


def _safe(request, url: str) -> str:
    ok = url and url_has_allowed_host_and_scheme(url, {request.get_host()}, require_https=request.is_secure())
    return url if ok else reverse("home")


def _fail(request, message: str, *, detail: str = ""):
    request.session[ERROR] = message
    record("login.oidc_failed", data={"reason": (detail or message)[:300]}, request=request)
    return redirect("login")


@never_cache
@require_GET
def oidc_login(request):
    if oidc.config() is None:
        return redirect("login")
    request.session[NEXT] = _safe(request, request.GET.get("next", ""))
    try:
        return oidc.client().authorize_redirect(request, request.build_absolute_uri(reverse("sso:oidc_callback")))
    except Exception as exc:  # noqa: BLE001 (Anbieter nicht erreichbar, Metadaten ungültig)
        log.warning("OIDC-Anmeldung nicht möglich: %s", exc)
        return _fail(request, _("Der Anmeldedienst ist nicht erreichbar"), detail=f"{type(exc).__name__}: {exc}")


@never_cache
@require_GET
def oidc_callback(request):
    if oidc.config() is None:
        return redirect("login")
    if request.GET.get("error"):
        return _fail(request, _("Anmeldung abgebrochen"), detail=request.GET.get("error", "")[:100])
    try:
        token = oidc.client().authorize_access_token(request)
        claims = dict(token.get("userinfo") or {})
        if not claims:
            raise oidc.OidcError(_("Antwort des Anbieters unvollständig"))
        claims = oidc.complete_claims(claims, token)
        user, created = oidc.user_for_claims(claims)
    except oidc.OidcError as exc:
        return _fail(request, str(exc))
    except Exception as exc:  # noqa: BLE001 (ungültiger State, Signatur, Nonce oder Netzwerkfehler)
        log.warning("OIDC-Rückmeldung abgelehnt: %s", exc)
        return _fail(request, _("Anmeldung fehlgeschlagen"), detail=f"{type(exc).__name__}: {exc}")
    next_url = request.session.pop(NEXT, "")
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session[AUTH_VIA] = "oidc"
    record(
        "login.oidc",
        actor=user,
        target=user.get_username(),
        data={"issuer": claims.get("iss", ""), "created": created},
        request=request,
    )
    return redirect(_safe(request, next_url))
