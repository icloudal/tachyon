"""Anmeldung über OpenID Connect (Authorization Code Flow mit PKCE und Nonce, über Authlib)

Konten: eine Identität (Issuer + Subject) gehört fest zu einem Tachyon-Konto. Beim ersten Login wird nur dann
ein Konto angelegt, wenn TACHYON_OIDC_CREATE_USERS=true ist. Bestehende lokale Konten werden nie automatisch
übernommen, sonst könnte jemand mit passendem Namen beim Anbieter ein fremdes Konto übernehmen.
Den zweiten Faktor verlangt der Anbieter (z. B. Entra ID mit Conditional Access), nicht Tachyon
"""

from functools import lru_cache

from django.contrib.auth import get_user_model
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from sso.models import ExternalIdentity


class OidcError(Exception):
    """Anmeldung abgelehnt; die Meldung ist für die Person bestimmt"""


def config() -> dict | None:
    from systemconfig.runtime import get

    return get().oidc


@lru_cache(maxsize=1)
def _oauth(key: tuple):
    from authlib.integrations.django_client import OAuth

    cfg = config()
    oauth = OAuth()
    oauth.register(
        name="tachyon",
        server_metadata_url=cfg["metadata_url"],
        client_id=cfg["client_id"],
        client_secret=cfg["client_secret"],
        client_kwargs={"scope": cfg["scopes"], "code_challenge_method": "S256", "timeout": 10},
    )
    return oauth.create_client("tachyon")


def client():
    cfg = config()
    return _oauth((cfg["metadata_url"], cfg["client_id"], cfg["scopes"], cfg["client_secret"]))


def complete_claims(claims: dict, token: dict) -> dict:
    """Fehlt der Benutzername im ID-Token (z. B. ältere GitLab-Versionen), vom Userinfo-Endpunkt ergänzen.
    iss und sub kommen immer aus dem geprüften ID-Token; Userinfo zählt nur bei gleichem sub (OIDC Core 5.3.2)"""
    cfg = config()
    if claims.get(cfg["username_claim"]):
        return claims
    info = dict(client().userinfo(token=token) or {})
    if str(info.get("sub")) != str(claims.get("sub")):
        raise OidcError(_("Antwort des Anbieters unvollständig"))
    extra = {k: v for k, v in info.items() if k not in ("iss", "sub", "aud", "nonce", "exp", "iat")}
    return {**extra, **{k: v for k, v in claims.items() if v not in (None, "")}}


def _username(claims: dict, cfg: dict) -> str:
    raw = claims.get(cfg["username_claim"]) or claims.get("email") or ""
    name = str(raw).strip().lower()
    try:
        UnicodeUsernameValidator()(name)
    except ValidationError:
        name = ""
    if not name or len(name) > 150:
        raise OidcError(
            _("Der Anbieter liefert keinen gültigen Benutzernamen (%(claim)s)") % {"claim": cfg["username_claim"]}
        )
    return name


ENTRA_ISSUERS = ("https://login.microsoftonline.com/", "https://sts.windows.net/")


def _is_entra(issuer: str) -> bool:
    return issuer.startswith(ENTRA_ISSUERS)


def _check_domain(claims: dict, cfg: dict) -> None:
    domains = cfg["allowed_domains"]
    if not domains:
        return
    email = str(claims.get("email") or "").lower()
    # Nur bestätigte Adressen zählen; Entra ID liefert email_verified nicht, dort ist die UPN massgebend
    if claims.get("email_verified") is False:
        email = ""
    candidates = [email]
    # Den Benutzernamen als Nachweis nur bei Entra ID: dort vergibt die Organisation UPN/preferred_username.
    # Bei anderen Anbietern (z. B. Keycloak mit änderbarem Benutzernamen) könnte ihn die Person selbst setzen
    if _is_entra(str(claims.get("iss") or "")):
        candidates += [str(claims.get("upn") or "").lower(), str(claims.get(cfg["username_claim"]) or "").lower()]
    if not any("@" in c and c.rsplit("@", 1)[1] in domains for c in candidates):
        raise OidcError(_("Dieses Konto gehört nicht zu einer erlaubten Domain"))


def user_for_claims(claims: dict):
    """Tachyon-Konto zu den geprüften Claims aus dem ID-Token, legt es bei Bedarf an"""
    cfg = config()
    iss, sub = str(claims.get("iss") or ""), str(claims.get("sub") or "")
    if not iss or not sub:
        raise OidcError(_("Antwort des Anbieters unvollständig"))
    User = get_user_model()
    with transaction.atomic():
        ident = (
            ExternalIdentity.objects.select_for_update()
            .select_related("user")
            .filter(provider="oidc", issuer=iss, subject=sub)
            .first()
        )
        if ident is None:
            if not cfg["create_users"]:
                raise OidcError(_("Für dieses Konto gibt es in Tachyon keinen Zugang. Bitte die Administration fragen"))
            _check_domain(claims, cfg)
            username = _username(claims, cfg)
            if User.objects.filter(username__iexact=username).exists():
                raise OidcError(
                    _("Der Benutzername %(name)s ist in Tachyon schon vergeben. Bitte die Administration fragen")
                    % {"name": username}
                )
            user = User(
                username=username,
                email=str(claims.get("email") or "")[:254],
                display_name=str(claims.get("name") or "")[:150],
            )
            user.set_unusable_password()
            user.save()
            ident = ExternalIdentity.objects.create(user=user, provider="oidc", issuer=iss, subject=sub)
            created = True
        else:
            created = False
        user = ident.user
        if not user.is_active:
            raise OidcError(_("Dieses Konto ist gesperrt"))
        ident.last_login_at = timezone.now()
        ident.save(update_fields=["last_login_at"])
    from teams.sync import sync_user

    sync_user(user, claims.get(cfg.get("groups_claim", "groups")), "oidc")
    return user, created
