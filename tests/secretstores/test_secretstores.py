"""External secrets: HashiCorp Vault / OpenBao (KV v2) and Azure Key Vault"""

import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from django.urls import reverse

from audit.models import AuditEvent
from credentials.models import Credential
from projects.models import Membership, Role
from secretstores import client
from secretstores.models import SecretStore

from .conftest import PW

VAULT = "https://vault.example.com:8200"
AZURE = "https://tachyon-kv.vault.azure.net"


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self.content = json.dumps(data or {}).encode()

    def json(self):
        return json.loads(self.content)


@pytest.fixture
def http(monkeypatch):
    """Simulates Vault and Azure; remembers every request"""
    calls = []
    routes = {}

    def request(self, method, url, **kw):
        calls.append({"method": method, "url": url, **kw})
        for (m, u), resp in routes.items():
            if m == method and url == u:
                return resp(kw) if callable(resp) else resp
        return Resp(404)

    def post(self, url, **kw):
        return request(self, "POST", url, **kw)

    monkeypatch.setattr("requests.Session.request", request)
    monkeypatch.setattr("requests.Session.post", post)
    return {"calls": calls, "routes": routes}


@pytest.fixture
def vault_store(project):
    s = SecretStore(name="Vault", kind="vault", address=VAULT, auth="token", mount="kv", namespace="team-a")
    s.set_secret("hvs.root-token")
    s.save()
    s.projects.add(project)
    return s


@pytest.fixture
def azure_store(project):
    s = SecretStore(name="KV", kind="azure", address=AZURE, auth="client_secret", tenant_id="t1", client_id="c1")
    s.set_secret("azure-client-secret")
    s.save()
    s.projects.add(project)
    return s


def kv(data):
    return Resp(200, {"data": {"data": data, "metadata": {"version": 3}}})


@pytest.mark.parametrize(
    "kind,ref,ok",
    [
        ("vault", "tachyon/web/ssh#private_key", True),
        ("vault", "tachyon/web/ssh", False),
        ("vault", "../sys/raw#x", False),
        ("vault", "a/../b#x", False),
        ("vault", "/abs#x", False),
        ("azure", "web-ssh-key", True),
        ("azure", "web-ssh-key/0123456789abcdef0123456789abcdef", True),
        ("azure", "../keys/x", False),
        ("azure", "name with space", False),
    ],
)
def test_validate_ref(kind, ref, ok):
    if ok:
        client.validate_ref(kind, ref)
    else:
        with pytest.raises(client.SecretStoreError):
            client.validate_ref(kind, ref)


def test_vault_token_read(vault_store, http):
    http["routes"][("GET", f"{VAULT}/v1/kv/data/tachyon/db")] = kv({"password": "s3cr3t"})
    assert client.read(vault_store, "tachyon/db#password") == "s3cr3t"
    c = http["calls"][0]
    assert c["headers"]["X-Vault-Token"] == "hvs.root-token" and c["headers"]["X-Vault-Namespace"] == "team-a"
    assert c["allow_redirects"] is False and c["timeout"]
    with pytest.raises(client.SecretStoreError, match="missing"):
        client.read(vault_store, "tachyon/db#user")


def test_vault_errors_do_not_leak(vault_store, http):
    http["routes"][("GET", f"{VAULT}/v1/kv/data/x")] = Resp(403, {"errors": ["permission denied"]})
    with pytest.raises(client.SecretStoreError, match="permission") as exc:
        client.read(vault_store, "x#k")
    assert "hvs." not in str(exc.value)
    with pytest.raises(client.SecretStoreError, match="not found"):
        client.read(vault_store, "y#k")


def test_vault_approle_login_and_revoke(vault_store, http):
    vault_store.auth = "approle"
    vault_store.role_id = "role-1"
    vault_store.set_secret("secret-id-1")
    vault_store.save()
    http["routes"][("POST", f"{VAULT}/v1/auth/approle/login")] = Resp(200, {"auth": {"client_token": "hvs.short"}})
    http["routes"][("GET", f"{VAULT}/v1/kv/data/app")] = kv({"k": "v"})
    assert client.read(vault_store, "app#k") == "v"
    login, read, revoke = http["calls"]
    assert login["json"] == {"role_id": "role-1", "secret_id": "secret-id-1"}
    assert read["headers"]["X-Vault-Token"] == "hvs.short"
    assert revoke["url"].endswith("/v1/auth/token/revoke-self")


def test_azure_read(azure_store, http):
    login = "https://login.microsoftonline.com/t1/oauth2/v2.0/token"
    http["routes"][("POST", login)] = Resp(200, {"access_token": "eyJ.az"})
    http["routes"][("GET", f"{AZURE}/secrets/web-db")] = Resp(200, {"value": "pw-from-kv", "id": "x"})
    assert client.read(azure_store, "web-db") == "pw-from-kv"
    tok, get = http["calls"]
    assert tok["data"]["scope"] == "https://vault.azure.net/.default"
    assert tok["data"]["client_secret"] == "azure-client-secret"
    assert get["headers"]["Authorization"] == "Bearer eyJ.az" and get["params"] == {"api-version": "7.4"}


def test_credential_reveal_and_project_release(project, vault_store, http, make_user):
    http["routes"][("GET", f"{VAULT}/v1/kv/data/web/become")] = kv({"pw": "sudo-pw"})
    cred = Credential.objects.create(
        project=project, name="sudo", kind="password", store=vault_store, external_ref="web/become#pw"
    )
    assert cred.reveal() == "sudo-pw" and not cred.key_id
    vault_store.projects.clear()
    with pytest.raises(client.SecretStoreError, match="not enabled"):
        Credential.objects.get(pk=cred.pk).reveal()


def test_external_ssh_key_is_validated(project, vault_store, http):
    key = (
        ed25519.Ed25519PrivateKey.generate()
        .private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption())
        .decode()
    )
    http["routes"][("GET", f"{VAULT}/v1/kv/data/ssh")] = kv({"key": key.replace("\n", "\r\n").strip()})
    cred = Credential.objects.create(
        project=project, name="ssh", kind="ssh_key", store=vault_store, external_ref="ssh#key"
    )
    value = cred.reveal()
    assert "\r" not in value and value.endswith("\n")
    http["routes"][("GET", f"{VAULT}/v1/kv/data/bad")] = kv({"key": "not a key"})
    cred.external_ref = "bad#key"
    with pytest.raises(Exception):  # noqa: B017 (ValidationError of the SSH key)
        cred.reveal()


@pytest.fixture
def manager(project, make_user):
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    return u


def test_credential_form_with_store(client, project, manager, vault_store):
    client.login(username="mgr", password=PW)
    url = reverse("credentials:create", args=["web"])
    base = {"name": "db", "kind": "password", "store": vault_store.pk}
    assert client.post(url, {**base, "external_ref": "without-key"}).status_code == 200
    assert client.post(url, {**base, "external_ref": "web/db#pw", "secret": "twice"}).status_code == 200
    assert client.post(url, {**base, "external_ref": "web/db#pw"}).status_code == 302
    c = Credential.objects.get()
    assert c.store == vault_store and c.external_ref == "web/db#pw" and not c.key_id
    ev = AuditEvent.objects.get(action="credential.create")
    assert ev.data["store"] == "Vault"
    # Back to local: the secret is then required
    edit = reverse("credentials:edit", args=["web", c.pk])
    assert client.post(edit, {"name": "db", "kind": "password", "store": ""}).status_code == 200
    assert client.post(edit, {"name": "db", "kind": "password", "store": "", "secret": "local"}).status_code == 302
    c.refresh_from_db()
    assert c.store is None and c.reveal() == "local"


def test_form_offers_only_released_stores(client, project, manager, vault_store):
    other = SecretStore(name="Foreign", kind="vault", address="https://vault2.example.com", auth="token")
    other.set_secret("t")
    other.save()
    client.login(username="mgr", password=PW)
    r = client.post(
        reverse("credentials:create", args=["web"]),
        {"name": "x", "kind": "password", "store": other.pk, "external_ref": "a#b"},
    )
    assert r.status_code == 200 and not Credential.objects.exists()


@pytest.fixture
def admin(make_user):
    return make_user("admin", is_superuser=True, is_staff=True)


def test_admin_only(client, manager):
    client.login(username="mgr", password=PW)
    assert client.get(reverse("secretstores:list")).status_code == 404


def test_create_store_secret_encrypted(client, admin, project):
    client.login(username="admin", password=PW)
    r = client.post(
        reverse("secretstores:create"),
        {
            "name": "Bao",
            "kind": "vault",
            "address": "https://bao.example.com/",
            "auth": "approle",
            "mount": "secret",
            "role_id": "r1",
            "secret": "confidential-secret-id",
            "projects": [project.pk],
        },
    )
    assert r.status_code == 302, r.content.decode()
    s = SecretStore.objects.get()
    assert s.address == "https://bao.example.com" and s.reveal_secret() == "confidential-secret-id"
    assert b"confidential" not in bytes(s.ciphertext) and list(s.projects.all()) == [project]
    ev = AuditEvent.objects.get(action="secretstore.create")
    assert "confidential" not in json.dumps(ev.data)
    assert "confidential-secret-id" not in client.get(reverse("secretstores:edit", args=[s.pk])).content.decode()


@pytest.mark.parametrize(
    "kind,address",
    [
        ("vault", "http://vault.example.com"),
        ("azure", "https://evil.example.com"),
        ("vault", "https://u:p@vault.example.com"),
    ],
)
def test_address_rules(client, admin, kind, address):
    client.login(username="admin", password=PW)
    r = client.post(
        reverse("secretstores:create"),
        {
            "name": "x",
            "kind": kind,
            "address": address,
            "auth": "token",
            "tenant_id": "t",
            "client_id": "c",
            "secret": "s",
        },
    )
    assert r.status_code == 200 and not SecretStore.objects.exists()


def test_delete_protected_and_check(client, admin, project, vault_store, http):
    Credential.objects.create(project=project, name="c", kind="password", store=vault_store, external_ref="a#b")
    client.login(username="admin", password=PW)
    r = client.post(reverse("secretstores:delete", args=[vault_store.pk]), follow=True)
    assert SecretStore.objects.filter(pk=vault_store.pk).exists() and "still used by credentials" in r.content.decode()
    http["routes"][("GET", f"{VAULT}/v1/auth/token/lookup-self")] = Resp(200, {"data": {"ttl": 3600}})
    client.post(reverse("secretstores:check", args=[vault_store.pk]))
    vault_store.refresh_from_db()
    assert vault_store.last_check_at and vault_store.last_check_error == ""


def test_credential_delete_in_use_no_500(client, project, manager):
    from inventories.models import Inventory
    from playbooks.models import Template
    from repos.models import Repository

    cred = Credential(project=project, name="k", kind="password")
    cred.set_secret("x")
    cred.save()
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="i", kind="static", fmt="ini", content="h\n")
    Template.objects.create(
        project=project, name="t", repository=repo, playbook="s.yml", inventory=inv, become_credential=cred
    )
    client.login(username="mgr", password=PW)
    r = client.post(reverse("credentials:delete", args=["web", cred.pk]), follow=True)
    assert r.status_code == 200 and Credential.objects.filter(pk=cred.pk).exists()
