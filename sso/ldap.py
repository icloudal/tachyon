"""Anmeldung gegen LDAP oder Active Directory (python-ldap auf OpenLDAP-Basis, nur über TLS)

Ablauf: mit dem Dienstkonto den Benutzer suchen (genau ein Treffer, optional Mitglied einer Gruppe), dann mit
seinem DN und Passwort binden. Danach verlangt Tachyon wie bei lokalen Konten den zweiten Faktor.
Konten werden beim ersten Login angelegt und über eine stabile ID (objectGUID bzw. entryUUID) verknüpft;
ein bestehendes lokales Konto mit gleichem Namen wird nie übernommen
"""

import logging
import uuid

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from sso.models import ExternalIdentity

log = logging.getLogger(__name__)
CONNECT_TIMEOUT = 5
RECEIVE_TIMEOUT = 10


class LdapUnavailable(Exception):
    pass


def config() -> dict | None:
    from systemconfig.runtime import get

    return get().ldap


def _open():
    """Neue Verbindung mit Zertifikatsprüfung (python-ldap/OpenLDAP), noch nicht gebunden"""
    import ldap

    cfg = config()
    conn = ldap.initialize(cfg["url"])
    conn.set_option(ldap.OPT_PROTOCOL_VERSION, 3)
    conn.set_option(ldap.OPT_REFERRALS, 0)
    conn.set_option(ldap.OPT_NETWORK_TIMEOUT, CONNECT_TIMEOUT)
    conn.set_option(ldap.OPT_TIMEOUT, RECEIVE_TIMEOUT)
    conn.set_option(ldap.OPT_X_TLS_REQUIRE_CERT, ldap.OPT_X_TLS_DEMAND)
    if cfg["ca_file"]:
        conn.set_option(ldap.OPT_X_TLS_CACERTFILE, cfg["ca_file"])
    conn.set_option(ldap.OPT_X_TLS_NEWCTX, 0)  # muss die letzte TLS-Option sein
    if cfg["starttls"]:
        conn.start_tls_s()
    return conn


def _connect(user: str, password: str):
    """Gebundene Verbindung oder None bei falschen Zugangsdaten. LdapUnavailable bei Netzwerk- oder TLS-Fehlern"""
    import ldap

    if not password:
        return None  # sonst «unauthenticated bind», den viele Server als Erfolg melden
    try:
        conn = _open()
        conn.simple_bind_s(user, password)
        return conn
    except (ldap.INVALID_CREDENTIALS, ldap.INVALID_DN_SYNTAX, ldap.UNWILLING_TO_PERFORM):
        return None
    except ldap.LDAPError as exc:
        raise LdapUnavailable(f"{type(exc).__name__}: {exc}") from exc


def _filter(username: str) -> str:
    from ldap.filter import escape_filter_chars

    cfg = config()
    flt = cfg["user_filter"].replace("{username}", escape_filter_chars(username))
    if cfg["required_group"]:
        flt = f"(&{flt}({cfg['group_rule']}={escape_filter_chars(cfg['required_group'])}))"
    return flt


def _first(attrs: dict, name: str) -> bytes | None:
    for key, values in attrs.items():
        if key.lower() == name.lower() and values:
            return values[0]
    return None


def _text(value: bytes | None) -> str:
    return value.decode("utf-8", "replace").strip() if value else ""


def _stable_id(attrs: dict, name: str, dn: str) -> str:
    value = _first(attrs, name)
    if value is not None and len(value) == 16:
        return str(uuid.UUID(bytes_le=value))  # objectGUID (AD) ist binär, little endian
    if value:
        return _text(value).strip("{}").lower()
    return dn.lower()


def find_user(username: str) -> dict | None:
    """Sucht mit dem Dienstkonto genau einen Benutzer. None, wenn keiner (oder mehrere) passt"""
    import ldap

    cfg = config()
    conn = _connect(cfg["bind_dn"], cfg["bind_password"])
    if conn is None:
        raise LdapUnavailable("Dienstkonto abgelehnt (TACHYON_LDAP_BIND_DN)")
    try:
        attrlist = [cfg["username_attr"], cfg["id_attr"], "mail", "displayName", "memberOf"]
        result = conn.search_ext_s(cfg["user_base"], ldap.SCOPE_SUBTREE, _filter(username), attrlist, sizelimit=2)
    except ldap.SIZELIMIT_EXCEEDED:
        return None
    except ldap.LDAPError as exc:
        raise LdapUnavailable(f"{type(exc).__name__}: {exc}") from exc
    finally:
        conn.unbind_s()
    entries = [(dn, attrs) for dn, attrs in result if dn]  # ohne Referrals
    if len(entries) != 1:
        return None
    dn, attrs = entries[0]
    return {
        "dn": dn,
        "username": _text(_first(attrs, cfg["username_attr"])) or username,
        "id": _stable_id(attrs, cfg["id_attr"], dn),
        "email": _text(_first(attrs, "mail")),
        "name": _text(_first(attrs, "displayName")),
        # Direkte Gruppen (DN), für den Abgleich der Teams
        "groups": [_text(g) for g in attrs.get("memberOf", [])],
    }


def check_password(dn: str, password: str) -> bool:
    conn = _connect(dn, password)
    if conn is None:
        return False
    conn.unbind_s()
    return True


def user_for_entry(info: dict):
    cfg = config()
    User = get_user_model()
    issuer = cfg["url"].lower()
    username = info["username"].strip().lower()
    try:
        UnicodeUsernameValidator()(username)
    except ValidationError:
        log.warning("LDAP-Benutzername ungültig: %r", username)
        return None
    with transaction.atomic():
        ident = (
            ExternalIdentity.objects.select_for_update()
            .select_related("user")
            .filter(provider="ldap", issuer=issuer, subject=info["id"])
            .first()
        )
        if ident is None:
            if User.objects.filter(username__iexact=username).exists():
                log.warning("LDAP-Login %s abgelehnt: lokales Konto mit gleichem Namen", username)
                return None
            user = User(username=username, email=info["email"][:254], display_name=info["name"][:150])
            user.set_unusable_password()
            user.save()
            ident = ExternalIdentity.objects.create(user=user, provider="ldap", issuer=issuer, subject=info["id"])
        ident.last_login_at = timezone.now()
        ident.save(update_fields=["last_login_at"])
    return ident.user


class LdapBackend(ModelBackend):
    """Prüft Benutzername und Passwort im Verzeichnis; Sperre und zweiter Faktor wie bei lokalen Konten"""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if config() is None or not username or not password:
            # Leeres Passwort wäre bei vielen Servern ein «unauthenticated bind» und gälte als Erfolg
            return None
        try:
            info = find_user(username.strip())
            if info is None or not check_password(info["dn"], password):
                return None
        except LdapUnavailable as exc:
            log.error("LDAP nicht erreichbar: %s", exc)
            return None
        user = user_for_entry(info)
        if user is None or not self.user_can_authenticate(user):
            return None
        from teams.sync import sync_user

        sync_user(user, info.get("groups", []), "ldap")
        return user
