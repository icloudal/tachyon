import base64
import json
import time

import segno
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from accounts import throttle
from accounts.admin_views import admin_required
from accounts.client_ip import client_ip, login_context
from accounts.forms import LOCKED, PasswordChangeForm
from accounts.fresh import fresh_login
from audit.record import record
from credentials import crypto
from mfa import service
from mfa.models import SecurityKey, TotpDevice
from tachyon.branding import APP_NAME

PENDING = "mfa_pending"
PENDING_MAX_AGE = 300
WRONG_CODE = gettext_lazy("Code ungültig oder schon verwendet")


def start_pending(request, user, next_url: str) -> None:
    """Nach korrektem Passwort: noch nicht anmelden, nur merken, wer den zweiten Faktor bestätigen muss"""
    request.session.cycle_key()
    request.session[PENDING] = {"uid": user.pk, "ts": time.time(), "next": next_url, "backend": user.backend}


def _pending(request):
    data = request.session.get(PENDING)
    if not data or time.time() - data.get("ts", 0) > PENDING_MAX_AGE:
        request.session.pop(PENDING, None)
        return None
    return data


def _safe_next(request, url: str) -> str:
    if url and url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return url
    return resolve_url(settings.LOGIN_REDIRECT_URL)


def _mfa_key(username: str) -> str:
    """Eigener Zähler für den zweiten Faktor: eine erneute Passwort-Anmeldung setzt ihn nicht zurück"""
    return "mfa:" + username


@never_cache
@sensitive_post_parameters("code")
@require_http_methods(["GET", "POST"])
def verify(request):
    # login.js schickt den Code im Hintergrund und zeigt das Ergebnis an, ohne die Seite neu zu laden
    quiet = "application/json" in request.headers.get("Accept", "")
    data = _pending(request)
    user = get_user_model().objects.filter(pk=data["uid"], is_active=True).first() if data else None
    if user is None:
        request.session.pop(PENDING, None)
        return JsonResponse({"redirect": reverse("login")}) if quiet else redirect("login")
    error = None
    if request.method == "POST":
        ip = client_ip(request)
        username = user.get_username()
        if not throttle.acquire(_mfa_key(username), ip):
            error = LOCKED
        else:
            code = request.POST.get("code", "")
            factor = None
            if service.verify_totp(user, code):
                factor = "totp"
            elif service.use_recovery_code(user, code):
                factor = "recovery_code"
            if factor:
                request.session.pop(PENDING, None)
                throttle.succeeded(_mfa_key(username), ip)
                login(request, user, backend=data["backend"])
                record("login.mfa", actor=user, target=username, data={"factor": factor}, request=request)
                if factor == "recovery_code":
                    left = service.remaining_recovery_codes(user)
                    messages.warning(request, _("Recovery-Code verwendet, noch %(n)s übrig") % {"n": left})
                target = _safe_next(request, data.get("next", ""))
                return JsonResponse({"redirect": target}) if quiet else redirect(target)
            record("login.mfa_failed", actor=user, target=username, request=request)
            error = WRONG_CODE
    if quiet and error:
        return JsonResponse({"error": str(error)}, status=400)
    return render(
        request,
        "mfa/verify.html",
        {
            "error": error,
            "username": user.get_username(),
            "has_totp": service.has_totp(user),
            "has_keys": SecurityKey.objects.filter(user=user).exists(),
            **login_context(request),
        },
    )


KEY_REG = "mfa_key_reg"
KEY_AUTH = "mfa_key_auth"
KEY_CHALLENGE_MAX_AGE = 120
KEY_NAME_MAX = 64
KEY_FAILED = gettext_lazy("Security-Key nicht akzeptiert")


def _json_body(request) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _store_challenge(request, slot: str, challenge: bytes) -> None:
    request.session[slot] = {"c": bytes_to_base64url(challenge), "ts": time.time()}


def _take_challenge(request, slot: str) -> bytes | None:
    """Jede Challenge gilt genau einmal und nur kurz"""
    data = request.session.pop(slot, None)
    if not data or time.time() - data.get("ts", 0) > KEY_CHALLENGE_MAX_AGE:
        return None
    return base64url_to_bytes(data["c"])


def _options_response(options_json: str) -> HttpResponse:
    r = HttpResponse(options_json, content_type="application/json")
    r["Cache-Control"] = "no-store"
    return r


def _fail(message: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"error": message}, status=status)


@never_cache
@login_required
@fresh_login()
@require_POST
def key_options(request):
    try:
        options_json, challenge = service.key_registration_options(request.user)
    except service.KeyRejected as exc:
        return _fail(str(exc))
    _store_challenge(request, KEY_REG, challenge)
    return _options_response(options_json)


@never_cache
@login_required
@fresh_login()
@require_POST
def key_register(request):
    data = _json_body(request)
    challenge = _take_challenge(request, KEY_REG)
    if challenge is None:
        return _fail(_("Registrierung abgelaufen, bitte erneut starten"))
    name = data.get("name") if isinstance(data.get("name"), str) else ""
    name = " ".join(name.split()) or "Security-Key"
    if len(name) > KEY_NAME_MAX:
        return _fail(_("Name höchstens %(n)s Zeichen") % {"n": KEY_NAME_MAX})
    first = not service.has_factor(request.user)
    try:
        key = service.register_key(request.user, data.get("credential"), challenge, name)
    except service.KeyRejected as exc:
        return _fail(str(exc))
    record(
        "mfa.key_added",
        actor=request.user,
        target=request.user.get_username(),
        data={"name": key.name, "aaguid": key.aaguid},
        request=request,
    )
    if first:
        stash_codes(request, service.new_recovery_codes(request.user), _("Security-Key registriert"))
        return JsonResponse({"redirect": resolve_url("mfa:recovery_show")})
    messages.success(request, _("Security-Key «%(name)s» registriert") % {"name": key.name})
    return JsonResponse({"redirect": resolve_url("mfa:setup")})


@login_required
@fresh_login("mfa:setup")
@require_POST
def key_remove(request, pk):
    key = get_object_or_404(SecurityKey, pk=pk, user=request.user)
    if settings.TACHYON_MFA_REQUIRED and service.factor_count(request.user) <= 1:
        messages.error(request, _("MFA ist Pflicht. Registriere zuerst einen weiteren Faktor, dann entferne diesen"))
        return redirect("mfa:setup")
    service.remove_key(request.user, key.pk)
    record(
        "mfa.key_removed",
        actor=request.user,
        target=request.user.get_username(),
        data={"name": key.name},
        request=request,
    )
    messages.success(request, _("Security-Key «%(name)s» entfernt") % {"name": key.name})
    return redirect("mfa:setup")


def _pending_user(request):
    data = _pending(request)
    user = get_user_model().objects.filter(pk=data["uid"], is_active=True).first() if data else None
    return data, user


@never_cache
@require_POST
def verify_key_options(request):
    data, user = _pending_user(request)
    if user is None:
        return _fail(_("Anmeldung abgelaufen, bitte neu anmelden"))
    if throttle.is_locked(_mfa_key(user.get_username()), client_ip(request)):
        return _fail(LOCKED, 429)
    result = service.key_authentication_options(user)
    if result is None:
        return _fail(_("Für dieses Konto ist kein Security-Key registriert"))
    options_json, challenge = result
    _store_challenge(request, KEY_AUTH, challenge)
    return _options_response(options_json)


@never_cache
@require_POST
def verify_key(request):
    data, user = _pending_user(request)
    if user is None:
        return _fail(_("Anmeldung abgelaufen, bitte neu anmelden"))
    ip = client_ip(request)
    username = user.get_username()
    if not throttle.acquire(_mfa_key(username), ip):
        return _fail(LOCKED, 429)
    challenge = _take_challenge(request, KEY_AUTH)
    key = service.verify_key(user, _json_body(request).get("credential"), challenge) if challenge else None
    if key is None:
        record("login.mfa_failed", actor=user, target=username, data={"factor": "security_key"}, request=request)
        return _fail(KEY_FAILED)
    request.session.pop(PENDING, None)
    throttle.succeeded(_mfa_key(username), ip)
    login(request, user, backend=data["backend"])
    record(
        "login.mfa", actor=user, target=username, data={"factor": "security_key", "device": key.name}, request=request
    )
    return JsonResponse({"redirect": _safe_next(request, data.get("next", ""))})


@never_cache
@login_required
@require_GET
def setup(request):
    return _setup_page(request)


def _setup_page(request, password_form=None, status=200):
    user = request.user
    return render(
        request,
        "mfa/setup.html",
        {
            "status": service.status(user),
            "logins": _logins(user),
            # Bei Single Sign-on und LDAP liegt das Passwort beim Anmeldedienst
            "password_form": (password_form or PasswordChangeForm(user=user)) if user.has_usable_password() else None,
        },
        status=status,
    )


@sensitive_post_parameters("current", "password1", "password2")
@login_required
@require_POST
def password_change(request):
    """Eigenes Passwort ändern. Andere Sitzungen dieses Kontos werden dadurch abgemeldet"""
    user = request.user
    if not user.has_usable_password():
        raise Http404
    form = PasswordChangeForm(request.POST, user=user, ip=client_ip(request))
    if not form.is_valid():
        return _setup_page(request, form, status=400)
    user.set_password(form.cleaned_data["password1"])
    user.save(update_fields=["password"])
    update_session_auth_hash(request, user)
    record("user.password_change", actor=user, target=user.get_username(), request=request)
    messages.success(request, _("Passwort geändert. Andere Anmeldungen dieses Kontos sind beendet"))
    return redirect("mfa:setup")


LOGINS = 10


def _logins(user) -> list[dict]:
    """Letzte Anmeldungen dieses Kontos aus dem Prüfprotokoll, damit fremde Zugriffe auffallen"""
    from audit.models import AuditEvent

    names = {
        "totp": _("Authenticator"),
        "recovery_code": _("Recovery-Code"),
        "security_key": _("Security-Key"),
    }
    rows = AuditEvent.objects.filter(
        actor_id=user.pk, action__in=["login.mfa", "login.mfa_failed", "login.oidc"]
    ).order_by("-created_at", "-id")[:LOGINS]
    out = []
    for e in rows:
        how = _("Single Sign-on") if e.action == "login.oidc" else names.get(e.data.get("factor"), "")
        if device := e.data.get("device"):
            how = f"{how}: {device}"
        out.append({"at": e.created_at, "how": how, "ip": e.ip, "ok": e.action != "login.mfa_failed"})
    return out


def _totp_page(request, secret: str, error=None):
    uri = service.provisioning_uri(request.user, secret)
    qr = segno.make(uri, error="m").svg_inline(scale=5, dark="#1b1b1b")
    grouped = " ".join(secret[i : i + 4] for i in range(0, len(secret), 4))
    return render(request, "mfa/totp_setup.html", {"qr": qr, "secret": grouped, "error": error})


CODES = "mfa_codes"


def _aad(user) -> bytes:
    return f"recovery-session:{user.pk}".encode()


def stash_codes(request, codes: list[str], title: str) -> None:
    """Codes bis zum Herunterladen oder Drucken verschlüsselt in der Sitzung halten, nie im Klartext"""
    key_id, blob = crypto.encrypt(json.dumps(codes).encode(), aad=_aad(request.user))
    request.session[CODES] = {"k": key_id, "c": base64.b64encode(blob).decode(), "t": title, "saved": False}


def _stashed(request):
    data = request.session.get(CODES)
    if not data:
        return None, None
    codes = json.loads(crypto.decrypt(data["k"], base64.b64decode(data["c"]), aad=_aad(request.user)))
    return codes, data


@never_cache
@login_required
@require_GET
def recovery_show(request):
    codes, data = _stashed(request)
    if codes is None:
        return redirect("mfa:setup")
    r = render(request, "mfa/recovery_codes.html", {"codes": codes, "title": data["t"], "saved": data["saved"]})
    r["Cache-Control"] = "no-store"
    return r


@never_cache
@login_required
@require_GET
def recovery_download(request):
    codes, data = _stashed(request)
    if codes is None:
        return redirect("mfa:setup")
    data["saved"] = True
    request.session[CODES] = data
    lines = [
        _("%(app)s Recovery-Codes für %(user)s") % {"app": APP_NAME, "user": request.user.get_username()},
        _("Erstellt am %(when)s") % {"when": f"{timezone.localtime():%d.%m.%Y %H:%M}"},
        _("Jeder Code gilt einmal. Sicher aufbewahren, zum Beispiel im Passwort-Manager"),
        "",
        *codes,
        "",
    ]
    r = HttpResponse("\r\n".join(lines), content_type="text/plain; charset=utf-8")
    r["Content-Disposition"] = f'attachment; filename="tachyon-recovery-codes-{request.user.pk}.txt"'
    r["Cache-Control"] = "no-store"
    return r


@login_required
@require_POST
def recovery_ack(request):
    codes, data = _stashed(request)
    if codes is None:
        return redirect("mfa:setup")
    if not (data["saved"] or request.POST.get("printed") == "1"):
        messages.error(request, _("Lade die Codes zuerst herunter oder drucke sie aus"))
        return redirect("mfa:recovery_show")
    request.session.pop(CODES, None)
    record("mfa.recovery_saved", actor=request.user, target=request.user.get_username(), request=request)
    return redirect(resolve_url(settings.LOGIN_REDIRECT_URL))


@never_cache
@login_required
@fresh_login("mfa:setup")
@require_POST
def totp_start(request):
    return _totp_page(request, service.start_totp(request.user))


@never_cache
@sensitive_post_parameters("code")
@login_required
@fresh_login("mfa:setup")
@require_POST
def totp_confirm(request):
    if service.confirm_totp(request.user, request.POST.get("code", "")):
        stash_codes(request, service.new_recovery_codes(request.user), _("Authenticator registriert"))
        record("mfa.totp_enabled", actor=request.user, target=request.user.get_username(), request=request)
        return redirect("mfa:recovery_show")
    dev = TotpDevice.objects.filter(user=request.user).first()
    if dev is None or not dev.pending_ciphertext:
        return redirect("mfa:setup")
    return _totp_page(request, dev.pending_secret(), error=WRONG_CODE)


@login_required
@fresh_login("mfa:setup")
@require_POST
def recovery_regenerate(request):
    stash_codes(request, service.new_recovery_codes(request.user), _("Neue Recovery-Codes"))
    record("mfa.recovery_regenerated", actor=request.user, target=request.user.get_username(), request=request)
    return redirect("mfa:recovery_show")


@login_required
@fresh_login("mfa:setup")
@require_POST
def totp_remove(request):
    if settings.TACHYON_MFA_REQUIRED and service.factor_count(request.user) <= 1:
        messages.error(request, _("MFA ist Pflicht. Registriere einen neuen Authenticator, statt ihn zu entfernen"))
        return redirect("mfa:setup")
    service.remove_totp(request.user)
    record("mfa.totp_removed", actor=request.user, target=request.user.get_username(), request=request)
    return redirect("mfa:setup")


@admin_required
@fresh_login("accounts:user_edit", keep=("pk",))
@require_POST
def admin_reset(request, pk):
    target = get_object_or_404(get_user_model(), pk=pk)
    service.reset_factors(target)
    record("mfa.reset", actor=request.user, target=target.get_username(), request=request)
    messages.success(
        request,
        _("MFA von %(user)s zurückgesetzt, bei der nächsten Anmeldung neu registrieren")
        % {"user": target.get_username()},
    )
    return redirect("accounts:user_edit", pk=target.pk)
