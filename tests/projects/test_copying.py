"""Copy to another project: dependencies come along, nothing is overwritten, secrets stay protected"""

import re

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from django.urls import reverse

from audit.models import AuditEvent
from credentials.models import Credential, Kind
from environments.models import Environment
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository

from .conftest import PW


def ssh_key():
    return (
        ed25519.Ed25519PrivateKey.generate()
        .private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption())
        .decode()
    )


def secret(project, name, value, kind=Kind.TOKEN):
    c = Credential(project=project, name=name, kind=kind, username="git")
    c.set_secret(value)
    c.save()
    return c


@pytest.fixture
def world(client, project, make_user):
    owner = project.created_by
    target = Project.objects.create(name="Windows", slug="windows")
    Membership.objects.create(project=target, user=owner, role=Role.OWNER)
    token = secret(project, "git-token", "secret-123")
    key = secret(project, "ssh", ssh_key(), Kind.SSH_KEY)
    api = secret(project, "api", "x")
    repo = Repository.objects.create(
        project=project, name="Ansible", url="https://git.example.com/a.git", credential=token, check_ok=True
    )
    inv = Inventory.objects.create(project=project, name="Prod", content="[web]\nw1\n", host_names=["w1"])
    env = Environment.objects.create(project=project, name="Prod", variables="a: 1")
    tpl = Template.objects.create(
        project=project,
        name="Updates",
        repository=repo,
        inventory=inv,
        environment=env,
        ssh_credential=key,
        playbook="site.yml",
        tags="all,reboot",
    )
    tpl.extra_credentials.add(api)
    tpl.new_callback_key()
    tpl.save()
    client.login(username="owner", password=PW)
    return target, tpl


URL = "/projects/web/copy"


def show(client, *objs, **data):
    from projects.copying import key_of

    return client.get(URL, {"target": "windows", "pick": [key_of(o) for o in objs], **data})


def fields(r):
    """Hidden fields of the preview, the way the browser sends them"""
    out = {}
    for name, value in re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', r.content.decode()):
        if name != "csrfmiddlewaretoken":
            out.setdefault(name, []).append(value.replace("&#x27;", "'").replace("&amp;", "&"))
    return out


def copy(client, *objs, **more):
    return client.post(URL, {**fields(show(client, *objs)), "kind": "template", **more})


def test_template_brings_everything_it_needs(client, world, project):
    target, tpl = world
    r = show(client, tpl)
    assert "Copy 7 entries" in r.content.decode() and not target.templates.exists()  # preview only
    r = copy(client, tpl)
    assert r.status_code == 302 and r.url == reverse("playbooks:list", args=["windows"])
    new = target.templates.get()
    assert (new.name, new.playbook, new.tags) == ("Updates", "site.yml", "all,reboot")
    assert new.callback_key_hash == "" and new.callback_uid is None
    parts = [new.repository, new.inventory, new.environment, new.ssh_credential, *new.extra_credentials.all()]
    assert {p.project for p in [*parts, new.repository.credential]} == {target}
    assert new.repository.check_ok is None and new.inventory.host_names == ["w1"]
    # Secrets: same content, own record, own encryption
    old, mine = project.credentials.get(name="git-token"), target.credentials.get(name="git-token")
    assert mine.reveal() == "secret-123" == old.reveal()
    assert mine.uid != old.uid and bytes(mine.ciphertext) != bytes(old.ciphertext)
    assert new.ssh_credential.reveal() == tpl.ssh_credential.reveal()
    # Audit log in both projects, without the secret
    events = AuditEvent.objects.filter(action="project.copy")
    assert {e.project_id for e in events} == {project.pk, target.pk}
    assert "secret-123" not in str([e.data for e in events]) and "Credentials: git-token" in events[0].data["items"]


def test_existing_entries_are_used_or_renamed_never_overwritten(client, world):
    target, tpl = world
    mine = Inventory.objects.create(project=target, name="Prod", content="[web]\ndifferent\n")
    copy(client, tpl)
    assert target.templates.get().inventory == mine and target.inventories.count() == 1
    # A second time: everything exists, nothing to do
    assert "disabled" in show(client, tpl).content.decode()
    # On request under a new name; what the copy needs is already there
    r = client.post(URL, {**fields(show(client, tpl)), f"mode-template-{tpl.pk}": "copy", "show": "1"})
    assert "Updates (copy)" in r.content.decode() and target.templates.count() == 1
    client.post(URL, {**fields(r), f"mode-template-{tpl.pk}": "copy"})
    assert set(target.templates.values_list("name", flat=True)) == {"Updates", "Updates (copy)"}
    assert target.repositories.count() == 1 and target.credentials.count() == 3


def test_changes_since_the_preview_are_shown_first(client, world):
    target, tpl = world
    data = fields(show(client, tpl))
    Inventory.objects.create(project=target, name="Prod", content="[web]\ndifferent\n")
    r = client.post(URL, data)
    assert r.status_code == 200 and "please check again" in r.content.decode()
    assert not target.templates.exists()


def test_credential_of_another_kind_does_not_replace(client, world, project):
    target, tpl = world
    secret(target, "ssh", "password", Kind.PASSWORD)
    copy(client, tpl)
    assert target.templates.get().ssh_credential.name == "ssh (copy)"


def test_only_owners_copy_credentials(client, world, project):
    target, tpl = world
    Membership.objects.filter(project=target, user=project.created_by).update(role=Role.MANAGER)
    html = show(client, tpl).content.decode()
    assert "Only an Owner of both projects" in html and "Stays empty: ssh" in html
    copy(client, tpl)
    new = target.templates.get()
    assert new.ssh_credential is None and new.repository.credential is None and not target.credentials.exists()
    r = copy(client, project.credentials.get(name="git-token"))
    assert r.status_code == 200 and not target.credentials.exists()
    button = "Copy to another project"
    assert button not in client.get(reverse("credentials:list", args=[project.slug])).content.decode()
    assert button in client.get(reverse("inventories:list", args=[project.slug])).content.decode()


@pytest.mark.parametrize("role", [None, Role.GUEST, Role.RUNNER])
def test_target_needs_edit_rights(client, world, project, role):
    target, tpl = world
    Membership.objects.filter(project=target).delete()
    if role:
        Membership.objects.create(project=target, user=project.created_by, role=role)
    r = client.post(URL, {"target": "windows", "pick": f"template-{tpl.pk}", "seen": "x"})
    assert "Windows" not in r.content.decode() and not target.templates.exists()
    assert "?kind=template" not in client.get(reverse("playbooks:list", args=["web"])).content.decode()


def test_source_needs_edit_rights(client, world, project, make_user):
    target, tpl = world
    user = make_user("visitor")
    Membership.objects.create(project=project, user=user, role=Role.RUNNER)
    Membership.objects.create(project=target, user=user, role=Role.OWNER)
    client.login(username="visitor", password=PW)
    assert show(client, tpl).status_code == 403


def test_items_of_other_projects_are_ignored(client, world):
    target, tpl = world
    foreign = secret(Project.objects.create(name="Foreign", slug="foreign"), "foreign-token", "x")
    html = show(client, foreign).content.decode()
    assert "foreign-token" not in html and "at least one entry" in html


def test_secret_store_must_be_released_for_the_target(client, world, project):
    from secretstores.models import SecretStore

    target, _tpl = world
    store = SecretStore.objects.create(name="Vault", kind=SecretStore.Kind.VAULT)
    store.projects.add(project)
    c = Credential.objects.create(project=project, name="ext", kind=Kind.TOKEN, store=store, external_ref="a/b#c")
    assert "is not released" in show(client, c).content.decode()
    store.projects.add(target)
    copy(client, c)
    assert target.credentials.get(name="ext").external_ref == "a/b#c"


def test_combined_inventory_brings_its_sources(client, world, project):
    target, _tpl = world
    both = Inventory.objects.create(project=project, name="All", kind="combined")
    both.sources.add(project.inventories.get(name="Prod"))
    copy(client, both)
    assert [s.project for s in target.inventories.get(name="All").sources.all()] == [target]


def test_unreadable_secret_copies_nothing(client, world, project):
    target, tpl = world
    Credential.objects.filter(name="git-token").update(key_id="gone")
    r = copy(client, tpl)
    assert r.status_code == 200 and "nothing was copied" in r.content.decode()
    assert not target.templates.exists() and not target.credentials.exists() and not target.inventories.exists()


def test_audit_log_shows_the_copy(client, world, project, admin_client):
    """The entry is called "items": in the template it must not be confused with dict.items"""
    target, tpl = world
    copy(client, tpl)
    html = admin_client.get(reverse("audit:list")).content.decode()
    assert "project.copy" in html and f"to={target.slug}" in html and f": {tpl.name}" in html
