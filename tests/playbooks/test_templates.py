import pytest
from django.urls import reverse

from audit.models import AuditEvent
from credentials.models import Credential, Kind
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository

from .conftest import PW


@pytest.fixture
def setup(project, make_user):
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="[web]\nw1\n")
    key = Credential(project=project, name="key", kind=Kind.PASSWORD)
    key.set_secret("x" * 16)
    key.save()
    vault = Credential(project=project, name="vault", kind=Kind.VAULT_PASSWORD)
    vault.set_secret("v" * 16)
    vault.save()
    return u, repo, inv, key, vault


def data(repo, inv, **kw):
    d = {
        "name": "Certificates",
        "description": "",
        "repository": repo.pk,
        "playbook": "site.yml",
        "inventory": inv.pk,
        "ssh_credential": "",
        "vault_credential": "",
        "become_credential": "",
        "extra_vars": "",
        "limit": "",
        "tags": "",
        "timeout_seconds": 3600,
        "forks": 5,
        "verbosity": 0,
    }
    d.update(kw)
    return d


def post(client, d):
    return client.post(reverse("playbooks:create", args=["web"]), d)


def test_create(client, setup):
    u, repo, inv, _, vault = setup
    client.login(username=u.username, password=PW)
    r = post(
        client,
        data(
            repo,
            inv,
            vault_credential=vault.pk,
            extra_vars="version: 2\nfeatures: [a, b]\n",
            limit="web-0*",
            tags="certs,nginx",
        ),
    )
    assert r.status_code == 302
    t = Template.objects.get()
    assert t.extra_vars_dict() == {"version": 2, "features": ["a", "b"]}
    assert AuditEvent.objects.filter(action="template.create").exists()


@pytest.mark.parametrize("pb", ["/etc/passwd", "../x.yml", "a/../../b.yml", "-x.yml", "site.txt", ""])
def test_playbook_path(client, setup, pb):
    u, repo, inv, *_ = setup
    client.login(username=u.username, password=PW)
    assert post(client, data(repo, inv, playbook=pb)).status_code == 200
    assert not Template.objects.exists()


@pytest.mark.parametrize(
    "ev",
    [
        "- a\n- b\n",
        "!!python/object/apply:os.system ['id']\n",
        "a: !!python/name:os.system\n",
        "x: [\n",
        "just a string\n",
    ],
)
def test_extra_vars_must_be_safe_mapping(client, setup, ev):
    u, repo, inv, *_ = setup
    client.login(username=u.username, password=PW)
    assert post(client, data(repo, inv, extra_vars=ev)).status_code == 200
    assert not Template.objects.exists()


@pytest.mark.parametrize(
    ("field", "value"), [("limit", "web;rm -rf /"), ("limit", "-x"), ("tags", "a b"), ("tags", "--x")]
)
def test_limit_tags_chars(client, setup, field, value):
    u, repo, inv, *_ = setup
    client.login(username=u.username, password=PW)
    assert post(client, data(repo, inv, **{field: value})).status_code == 200


def test_wrong_credential_kind(client, setup):
    u, repo, inv, key, vault = setup
    client.login(username=u.username, password=PW)
    assert post(client, data(repo, inv, vault_credential=key.pk)).status_code == 200
    assert post(client, data(repo, inv, ssh_credential=vault.pk)).status_code == 200
    assert not Template.objects.exists()


def test_objects_from_other_project_rejected(client, setup):
    u, repo, inv, *_ = setup
    other = Project.objects.create(name="B", slug="b")
    r2 = Repository.objects.create(project=other, name="r", url="https://gitlab.example.com/b.git", branch="main")
    client.login(username=u.username, password=PW)
    assert post(client, data(r2, inv)).status_code == 200
    assert not Template.objects.exists()


def test_runner_cannot_edit_but_sees(client, project, setup, make_user):
    _, repo, inv, *_ = setup
    Template.objects.create(project=project, name="t", repository=repo, playbook="site.yml", inventory=inv)
    x = make_user("x")
    Membership.objects.create(project=project, user=x, role=Role.RUNNER)
    client.login(username="x", password=PW)
    assert client.get(reverse("playbooks:list", args=["web"])).status_code == 200
    assert client.get(reverse("playbooks:create", args=["web"])).status_code == 403


@pytest.mark.parametrize(
    "ev,key",
    [
        ("db_password: secret123", "db_password"),
        ("ansible_become_password: x", "ansible_become_password"),
        ("api:\n  token: abc123", "api.token"),
        ("services:\n  - name: a\n    client_secret: s3cr3t", "services[0].client_secret"),
        ("aws_secret_access_key: AKIAxyz", "aws_secret_access_key"),
        ("github_api_key: ghp_xyz", "github_api_key"),
    ],
)
def test_extra_vars_reject_secrets(client, setup, ev, key):
    u, repo, inv, *_ = setup
    client.login(username=u.username, password=PW)
    r = post(client, data(repo, inv, extra_vars=ev))
    assert r.status_code == 200
    assert key in r.content.decode()
    assert "Credential" in r.content.decode()
    assert not Template.objects.exists()


@pytest.mark.parametrize(
    "ev",
    [
        "db_password: '{{ vault_db_password }}'",
        "password_length: 16",
        "password_policy: strict",
        "bypass_cache: true",
        "token_url: https://login.example.org/token",
        "cache_key: v2",
        "db_password: ''",
    ],
)
def test_extra_vars_allow_non_secrets(client, setup, ev):
    u, repo, inv, *_ = setup
    client.login(username=u.username, password=PW)
    assert post(client, data(repo, inv, extra_vars=ev)).status_code == 302


def test_template_options_saved_and_in_spec(client, setup):
    from runs.spec import build_spec

    u, repo, inv, *_ = setup
    client.login(username=u.username, password=PW)
    r = post(
        client,
        data(repo, inv, become="on", become_user="postgres", skip_tags="slow", forks="20", verbosity="2", diff="on"),
    )
    assert r.status_code == 302
    t = Template.objects.get()
    assert (t.become, t.become_user, t.skip_tags, t.forks, t.verbosity, t.diff) == (
        True,
        "postgres",
        "slow",
        20,
        2,
        True,
    )
    from runs.models import Run

    run = Run.objects.create(project=t.project, template=t, template_name=t.name, mode="run")
    spec = build_spec(run)
    assert spec["become"] is True and spec["become_user"] == "postgres" and spec["forks"] == 20
    assert spec["verbosity"] == 2 and spec["diff"] is True and spec["skip_tags"] == "slow"


@pytest.mark.parametrize("field,value", [("forks", "0"), ("forks", "101"), ("verbosity", "5"), ("become_user", "-x")])
def test_template_options_validated(client, setup, field, value):
    u, repo, inv, *_ = setup
    client.login(username=u.username, password=PW)
    assert post(client, data(repo, inv, **{field: value})).status_code == 200
    assert not Template.objects.exists()
