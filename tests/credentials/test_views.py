import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from django.urls import reverse

from audit.models import AuditEvent
from credentials.models import Credential, Kind
from projects.models import Membership, Role

from .conftest import PW


def ssh_key(passphrase: bytes | None = None) -> str:
    k = ed25519.Ed25519PrivateKey.generate()
    enc = serialization.BestAvailableEncryption(passphrase) if passphrase else serialization.NoEncryption()
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, enc).decode()


@pytest.fixture
def manager(project, make_user):
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    return u


def login(client, u):
    assert client.login(username=u.username, password=PW)


def create(client, **data):
    return client.post(reverse("credentials:create", args=["web"]), data)


def test_create_password_encrypted(client, project, manager):
    login(client, manager)
    r = create(client, name="db", kind="password", secret="Supergeheim-123")
    assert r.status_code == 302
    c = Credential.objects.get(project=project, name="db")
    assert b"Supergeheim-123" not in bytes(c.ciphertext)
    assert c.reveal() == "Supergeheim-123"
    ev = AuditEvent.objects.get(action="credential.create")
    assert "Supergeheim" not in str(ev.data)


def test_secret_never_rendered(client, project, manager):
    login(client, manager)
    create(client, name="db", kind="password", secret="Supergeheim-123")
    c = Credential.objects.get(name="db")
    for url in (reverse("credentials:list", args=["web"]), reverse("credentials:edit", args=["web", c.pk])):
        assert "Supergeheim-123" not in client.get(url).content.decode()


def test_edit_with_empty_secret_keeps_old(client, project, manager):
    login(client, manager)
    create(client, name="db", kind="password", secret="Supergeheim-123")
    c = Credential.objects.get(name="db")
    r = client.post(reverse("credentials:edit", args=["web", c.pk]), {"name": "db2", "kind": "password", "secret": ""})
    assert r.status_code == 302
    c.refresh_from_db()
    assert c.name == "db2"
    assert c.reveal() == "Supergeheim-123"


def test_edit_with_new_secret_replaces(client, project, manager):
    login(client, manager)
    create(client, name="db", kind="password", secret="Supergeheim-123")
    c = Credential.objects.get(name="db")
    client.post(
        reverse("credentials:edit", args=["web", c.pk]), {"name": "db", "kind": "password", "secret": "Neu-Neu-Neu-456"}
    )
    c.refresh_from_db()
    assert c.reveal() == "Neu-Neu-Neu-456"


def test_create_requires_secret(client, project, manager):
    login(client, manager)
    r = create(client, name="db", kind="password", secret="")
    assert r.status_code == 200
    assert not Credential.objects.exists()


def test_runner_cannot_create(client, project, make_user):
    u = make_user("runner")
    Membership.objects.create(project=project, user=u, role=Role.RUNNER)
    login(client, u)
    assert create(client, name="db", kind="password", secret="x" * 12).status_code == 403
    assert client.get(reverse("credentials:list", args=["web"])).status_code == 200


def test_non_member_404(client, project, make_user):
    login(client, make_user("fremd"))
    assert client.get(reverse("credentials:list", args=["web"])).status_code == 404


def test_ssh_key_valid(client, project, manager):
    login(client, manager)
    assert create(client, name="deploy", kind="ssh_key", secret=ssh_key()).status_code == 302


def test_ssh_key_invalid_or_with_passphrase(client, project, manager):
    login(client, manager)
    r = create(client, name="k", kind="ssh_key", secret="kein schlüssel")
    assert "Kein gültiger privater SSH-Key" in r.content.decode()
    r = create(client, name="k", kind="ssh_key", secret=ssh_key(b"passphrase"))
    assert "Passwortgeschützte SSH-Schlüssel werden nicht unterstützt" in r.content.decode()
    assert not Credential.objects.exists()


def test_delete_post_only_and_audited(client, project, manager):
    login(client, manager)
    create(client, name="db", kind="password", secret="Supergeheim-123")
    c = Credential.objects.get(name="db")
    url = reverse("credentials:delete", args=["web", c.pk])
    assert client.get(url).status_code == 405
    assert client.post(url).status_code == 302
    assert not Credential.objects.exists()
    assert AuditEvent.objects.filter(action="credential.delete").exists()


def test_other_project_credential_404(client, project, manager, make_user):
    from projects.models import Project

    other = Project.objects.create(name="Andere", slug="andere")
    Membership.objects.create(project=other, user=manager, role=Role.MANAGER)
    c = Credential(project=other, name="x", kind=Kind.TOKEN)
    c.set_secret("tok-123456789")
    c.save()
    login(client, manager)
    assert client.get(reverse("credentials:edit", args=["web", c.pk])).status_code == 404


def test_ciphertext_bound_to_project(project, make_user):
    from cryptography.exceptions import InvalidTag

    from projects.models import Project

    c = Credential(project=project, name="x", kind=Kind.TOKEN)
    c.set_secret("tok-123456789")
    c.save()
    c.project = Project.objects.create(name="B", slug="b")
    with pytest.raises(InvalidTag):
        c.reveal()


def test_ssh_key_from_browser_textarea_stored_with_lf(client, project, manager):
    # Browser senden Textfelder mit CRLF, OpenSSH liest solche Schlüssel nicht («error in libcrypto»)
    login(client, manager)
    key = ssh_key().replace("\n", "\r\n")
    assert create(client, name="deploy", kind="ssh_key", secret=key).status_code == 302
    stored = Credential.objects.get(name="deploy").reveal()
    assert "\r" not in stored
    assert stored.endswith("-----END OPENSSH PRIVATE KEY-----\n")


def test_ssh_key_with_remote_user(client, project, manager):
    login(client, manager)
    r = create(
        client, name="root-key", kind="ssh_key", username="root", secret=ssh_key(), description="Zugang als root"
    )
    assert r.status_code == 302
    c = Credential.objects.get(name="root-key")
    assert c.username == "root" and c.description == "Zugang als root"
    html = client.get(reverse("credentials:list", args=["web"])).content.decode()
    assert "Zugang als root" in html and '<span class="mono">root</span>' in html


@pytest.mark.parametrize("bad", ["-oProxyCommand=x", "ro ot", "a" * 65, "root;id", "$(id)"])
def test_remote_user_rejected(client, project, manager, bad):
    login(client, manager)
    r = create(client, name="k", kind="ssh_key", username=bad, secret=ssh_key())
    assert r.status_code == 200 and not Credential.objects.filter(name="k").exists()


@pytest.mark.parametrize("ok", ["root", "ansible", "svc.deploy", "admin@corp.example", "Administrator", "user_01"])
def test_remote_user_accepted(client, project, manager, ok):
    login(client, manager)
    assert create(client, name="k", kind="ssh_key", username=ok, secret=ssh_key()).status_code == 302


def test_username_dropped_for_other_kinds(client, project, manager):
    login(client, manager)
    create(client, name="v", kind="vault_password", username="root", secret="geheim-1234")
    assert Credential.objects.get(name="v").username == ""
