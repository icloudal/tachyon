"""Sign-in through OpenID Connect (authorization code flow with PKCE and nonce, through Authlib)

Accounts: an identity (issuer + subject) belongs permanently to one Tachyon account. At the first sign-in an account
is only created if TACHYON_OIDC_CREATE_USERS=true. Existing local accounts are never taken over automatically,
otherwise someone with a matching name at the provider could take over an account of someone else. The provider asks
for the second factor (e.g. Entra ID with Conditional Access), not Tachyon"""

from functools import lru_cache

from django.contrib.auth import get_user_model
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from sso.models import ExternalIdentity


class OidcError(Exception):
    """Sign-in rejected; the message is meant for the person"""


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
    """If the username is missing in the ID token (e.g. older GitLab versions), add it from the userinfo endpoint. iss
    and sub always come from the verified ID token; userinfo only counts with the same sub (OIDC Core 5.3.2)"""
    cfg = config()
    if claims.get(cfg["username_claim"]):
        return claims
    info = dict(client().userinfo(token=token) or {})
    if str(info.get("sub")) != str(claims.get("sub")):
        raise OidcError(_("Incomplete response from the provider"))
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
        raise OidcError(_("The provider does not send a valid username (%(claim)s)") % {"claim": cfg["username_claim"]})
    return name


ENTRA_ISSUERS = ("https://login.microsoftonline.com/", "https://sts.windows.net/")


def _is_entra(issuer: str) -> bool:
    return issuer.startswith(ENTRA_ISSUERS)


def _check_domain(claims: dict, cfg: dict) -> None:
    domains = cfg["allowed_domains"]
    if not domains:
        return
    email = str(claims.get("email") or "").lower()
    # Only verified addresses count; Entra ID does not send email_verified, there the UPN decides
    if claims.get("email_verified") is False:
        email = ""
    candidates = [email]
    # The username as proof only for Entra ID: there the organization assigns UPN/preferred_username. With other
    # providers (e.g. Keycloak with a changeable username) the person could set it themselves
    if _is_entra(str(claims.get("iss") or "")):
        candidates += [str(claims.get("upn") or "").lower(), str(claims.get(cfg["username_claim"]) or "").lower()]
    if not any("@" in c and c.rsplit("@", 1)[1] in domains for c in candidates):
        raise OidcError(_("This account does not belong to an allowed domain"))


def user_for_claims(claims: dict):
    """Tachyon account for the verified claims from the ID token, creates it if necessary"""
    cfg = config()
    iss, sub = str(claims.get("iss") or ""), str(claims.get("sub") or "")
    if not iss or not sub:
        raise OidcError(_("Incomplete response from the provider"))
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
                raise OidcError(_("This account has no access to Tachyon. Please ask an administrator"))
            _check_domain(claims, cfg)
            username = _username(claims, cfg)
            if User.objects.filter(username__iexact=username).exists():
                raise OidcError(
                    _("The username %(name)s is already taken in Tachyon. Please ask an administrator")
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
            raise OidcError(_("This account is locked"))
        ident.last_login_at = timezone.now()
        ident.save(update_fields=["last_login_at"])
    from teams.sync import sync_user

    sync_user(user, claims.get(cfg.get("groups_claim", "groups")), "oidc")
    return user, created
