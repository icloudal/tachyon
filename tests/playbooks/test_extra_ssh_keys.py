"""Weitere SSH-Keys: Formular speichert sie, Spezifikation enthält sie, Kopie übernimmt sie, Löschen ist gesperrt"""

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from django.urls import reverse

from credentials.models import Credential, Kind
from playbooks.models import Template
from repos.models import Repository
from runs.models import Run
from runs.spec import build_spec

from .conftest import PW
from .test_templates import data, post, setup  # noqa: F401


@pytest.fixture
def keys(project):
    out = []
    for i in range(6):
        c = Credential(project=project, name=f"key{i}", kind=Kind.SSH_KEY, username="alex" if i else "root")
        pem = Ed25519PrivateKey.generate().private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption())
        c.set_secret(pem.decode())
        c.save()
        out.append(c)
    return out


def test_form_saves_and_spec_contains_extra_keys(client, setup, keys):  # noqa: F811
    u, repo, inv, *_rest = setup
    client.login(username=u.username, password=PW)
    pks = [k.pk for k in keys]
    r = post(client, data(repo, inv, name="K", ssh_credential=pks[0], extra_ssh_credentials=pks[:3]))
    assert r.status_code == 302
    t = Template.objects.get(name="K")
    assert set(t.extra_ssh_credentials.values_list("pk", flat=True)) == set(pks[1:3])  # Haupt-Key nicht doppelt
    spec = build_spec(Run.objects.create(project=t.project, template=t, template_name="K", mode="check"))
    assert spec["ssh_key"] == keys[0].reveal() and spec["ssh_keys_extra"] == [keys[1].reveal(), keys[2].reveal()]
    assert spec["remote_user"] == "root"


def test_form_limits(client, setup, keys):  # noqa: F811
    u, repo, inv, *_rest = setup
    client.login(username=u.username, password=PW)
    pks = [k.pk for k in keys]
    html = post(client, data(repo, inv, name="A", extra_ssh_credentials=pks[1:2])).content.decode()
    assert "Bitte zuerst den SSH-Key" in html
    html = post(client, data(repo, inv, name="A", ssh_credential=pks[0], extra_ssh_credentials=pks[1:])).content
    assert "Höchstens 4 weitere SSH-Keys" in html.decode()


def test_copy_keeps_extra_keys_and_resets_callback(client, setup, project, keys):  # noqa: F811
    u, repo, inv, *_rest = setup
    t = Template.objects.create(
        project=project, name="K", repository=repo, playbook="site.yml", inventory=inv, ssh_credential=keys[0]
    )
    t.extra_ssh_credentials.set(keys[1:3])
    t.new_callback_key()
    t.save()
    client.login(username=u.username, password=PW)
    assert client.post(reverse("playbooks:copy", args=["web", t.pk])).status_code == 302
    copy = Template.objects.exclude(pk=t.pk).get(name__startswith="K")
    assert copy.extra_ssh_credentials.count() == 2
    assert copy.callback_uid is None and copy.callback_key_hash == ""


def test_used_extra_key_cannot_be_deleted(client, setup, project, keys):  # noqa: F811
    u, repo, inv, *_rest = setup
    t = Template.objects.create(
        project=project, name="K", repository=repo, playbook="site.yml", inventory=inv, ssh_credential=keys[0]
    )
    t.extra_ssh_credentials.set([keys[1]])
    client.login(username=u.username, password=PW)
    client.post(reverse("credentials:delete", args=["web", keys[1].pk]))
    assert Credential.objects.filter(pk=keys[1].pk).exists()
    client.post(reverse("credentials:delete", args=["web", keys[2].pk]))
    assert not Credential.objects.filter(pk=keys[2].pk).exists()


def test_repository_options_reach_the_runner(setup, project):  # noqa: F811
    _u, _repo, inv, *_rest = setup
    repo = Repository.objects.create(
        project=project, name="s", url="https://git.example.org/a.git", submodules=True, lfs=True
    )
    t = Template.objects.create(project=project, name="S", repository=repo, playbook="site.yml", inventory=inv)
    spec = build_spec(Run.objects.create(project=project, template=t, template_name="S", mode="check"))
    assert spec["repo"]["submodules"] is True and spec["repo"]["lfs"] is True
