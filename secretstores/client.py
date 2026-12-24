"""Read secrets from external vaults (only while a job runs, never stored or shown)

- HashiCorp Vault / OpenBao, KV engine version 2: GET /v1/<mount>/data/<path>, sign-in with token or AppRole
  (https://openbao.org/api-docs/secret/kv/kv-v2/)
- Azure Key Vault: GET https://NAME.vault.azure.net/secrets/<name>[/<version>]?api-version=7.4 with a token from the
  client credentials flow of Microsoft Entra ID
  (https://learn.microsoft.com/rest/api/keyvault/secrets/get-secret/get-secret)"""

import re

import requests
from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _

from secretstores.models import SecretStore

TIMEOUT = (5, 10)
AZURE_API_VERSION = "7.4"
AZURE_LOGIN = "https://login.microsoftonline.com"
VAULT_PATH = re.compile(r"^[A-Za-z0-9_.@-]+(/[A-Za-z0-9_.@-]+)*$")
AZURE_NAME = re.compile(r"^[0-9A-Za-z-]{1,127}(/[0-9a-f]{32})?$")


class SecretStoreError(Exception):
    """Reading failed. The message never contains a secret value"""


def validate_ref(kind: str, ref: str) -> None:
    ref = (ref or "").strip()
    if kind == SecretStore.Kind.VAULT:
        path, sep, key = ref.partition("#")
        if not sep or not key or not VAULT_PATH.match(path) or ".." in path.split("/"):
            raise SecretStoreError(_("Format: path/to/secret#key, e.g. tachyon/web/ssh#private_key"))
    elif not AZURE_NAME.match(ref):
        raise SecretStoreError(_("Format: name of the secret, optionally /version, e.g. web-ssh-key"))


def _session() -> requests.Session:
    s = requests.Session()
    s.verify = settings.TACHYON_SECRET_STORE_CA_FILE or True
    s.trust_env = False  # no proxy variables of the environment, no .netrc
    return s


def _call(session, method: str, url: str, what: str, **kw) -> dict:
    try:
        r = session.request(method, url, timeout=TIMEOUT, allow_redirects=False, **kw)
    except requests.RequestException as exc:
        raise SecretStoreError(f"{what}: {type(exc).__name__}") from exc
    if r.status_code in (401, 403):
        raise SecretStoreError(_("%(what)s: permission denied (HTTP %(code)s)") % {"what": what, "code": r.status_code})
    if r.status_code == 404:
        raise SecretStoreError(_("%(what)s: not found") % {"what": what})
    if r.status_code >= 300:
        raise SecretStoreError(f"{what}: HTTP {r.status_code}")
    try:
        return r.json() if r.content else {}
    except ValueError as exc:
        raise SecretStoreError(_("%(what)s: no valid JSON response") % {"what": what}) from exc


# --- Vault / OpenBao -------------------------------------------------------------------------------------------


def _vault_headers(store: SecretStore, token: str = "") -> dict:
    h = {"X-Vault-Request": "true"}
    if token:
        h["X-Vault-Token"] = token
    if store.namespace:
        h["X-Vault-Namespace"] = store.namespace
    return h


def _vault_login(session, store: SecretStore) -> tuple[str, bool]:
    """Token and whether it should be revoked afterwards (AppRole only)"""
    if store.auth == SecretStore.Auth.TOKEN:
        return store.reveal_secret(), False
    data = _call(
        session,
        "POST",
        f"{store.address}/v1/auth/approle/login",
        "Vault-Login",
        json={"role_id": store.role_id, "secret_id": store.reveal_secret()},
        headers=_vault_headers(store),
    )
    token = (data.get("auth") or {}).get("client_token")
    if not token:
        raise SecretStoreError(_("%(what)s: no token received") % {"what": "Vault"})
    return token, True


def _vault_revoke(session, store: SecretStore, token: str) -> None:
    try:
        session.post(
            f"{store.address}/v1/auth/token/revoke-self",
            headers=_vault_headers(store, token),
            timeout=TIMEOUT,
            allow_redirects=False,
        )
    except requests.RequestException:
        pass  # expires after its TTL anyway


def _vault_read(store: SecretStore, ref: str) -> str:
    path, _sep, key = ref.strip().partition("#")
    mount = store.mount.strip("/") or "secret"
    with _session() as s:
        token, revoke = _vault_login(s, store)
        try:
            data = _call(
                s, "GET", f"{store.address}/v1/{mount}/data/{path}", "Vault", headers=_vault_headers(store, token)
            )
        finally:
            if revoke:
                _vault_revoke(s, store, token)
    values = ((data.get("data") or {}).get("data")) or {}
    if key not in values or values[key] is None:
        raise SecretStoreError(_("Key %(key)s is missing in %(path)s") % {"key": key, "path": path})
    return str(values[key])


def _vault_check(store: SecretStore) -> None:
    with _session() as s:
        token, revoke = _vault_login(s, store)
        try:
            _call(s, "GET", f"{store.address}/v1/auth/token/lookup-self", "Vault", headers=_vault_headers(store, token))
        finally:
            if revoke:
                _vault_revoke(s, store, token)


# --- Azure Key Vault -------------------------------------------------------------------------------------------


def _azure_token(session, store: SecretStore) -> str:
    data = _call(
        session,
        "POST",
        f"{AZURE_LOGIN}/{store.tenant_id}/oauth2/v2.0/token",
        "Entra-ID-Login",
        data={
            "grant_type": "client_credentials",
            "client_id": store.client_id,
            "client_secret": store.reveal_secret(),
            "scope": "https://vault.azure.net/.default",
        },
    )
    token = data.get("access_token")
    if not token:
        raise SecretStoreError(_("%(what)s: no token received") % {"what": "Entra ID"})
    return token


def _azure_read(store: SecretStore, ref: str) -> str:
    with _session() as s:
        token = _azure_token(s, store)
        data = _call(
            s,
            "GET",
            f"{store.address}/secrets/{ref.strip()}",
            "Key Vault",
            params={"api-version": AZURE_API_VERSION},
            headers={"Authorization": f"Bearer {token}"},
        )
    if data.get("value") is None:
        raise SecretStoreError(_("Secret %(name)s has no value") % {"name": ref})
    return str(data["value"])


def _azure_check(store: SecretStore) -> None:
    with _session() as s:
        _azure_token(s, store)


# --- public ----------------------------------------------------------------------------------------------------


def read(store: SecretStore, ref: str) -> str:
    validate_ref(store.kind, ref)
    if store.kind == SecretStore.Kind.VAULT:
        return _vault_read(store, ref)
    return _azure_read(store, ref)


def check(store: SecretStore) -> bool:
    """Tests the sign-in and remembers the result"""
    try:
        (_vault_check if store.kind == SecretStore.Kind.VAULT else _azure_check)(store)
        error = ""
    except SecretStoreError as exc:
        error = str(exc)
    SecretStore.objects.filter(pk=store.pk).update(last_check_at=timezone.now(), last_check_error=error[:500])
    return not error
