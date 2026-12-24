"""Custom credential types: definition, creating a credential, feeding it into the job"""

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from credentials import custom
from credentials.models import Credential, CredentialType, Kind

from .conftest import PW

FIELDS = "- id: url\n  label: API-URL\n- id: token\n  label: API-Token\n  secret: true\n"
INJ = 'env:\n  FORTI_TOKEN: "{{ token }}"\nextra_vars:\n  forti_url: "{{ url }}"\n  forti_auth: "Bearer {{ token }}"\n'


@pytest.fixture
def admin(make_user):
    return make_user("admin", is_superuser=True, is_staff=True)


@pytest.fixture
def ctype(db):
    fields = custom.parse_fields(FIELDS)
    return CredentialType.objects.create(
        name="Fortinet",
        fields_yaml=FIELDS,
        injectors_yaml=INJ,
        fields=fields,
        injectors=custom.parse_injectors(INJ, fields),
    )


# Definition


@pytest.mark.parametrize(
    "fields,error",
    [
        ("{}", "list"),
        ("- id: Url\n", "Field ID"),
        ("- id: a\n- id: a\n", "twice"),
        ("- id: a\n  secret: ja\n", "true or false"),
        ("- id: a\n  color: red\n", "allowed"),
    ],
)
def test_fields_rejected(fields, error):
    with pytest.raises(ValidationError, match=error):
        custom.parse_fields(fields)


@pytest.mark.parametrize(
    "inj",
    [
        "env:\n  PATH: '{{ token }}'\n",
        "env:\n  LD_PRELOAD: '{{ token }}'\n",
        "env:\n  ANSIBLE_CALLBACK_PLUGINS: '{{ token }}'\n",
        "extra_vars:\n  ansible_ssh_common_args: '{{ token }}'\n",
        "extra_vars:\n  x: '{{ missing }}'\n",
        "extra_vars:\n  x: '{{ token | upper }}'\n",
        "extra_vars:\n  x: '{% if 1 %}a{% endif %}'\n",
        "other: {}\n",
    ],
)
def test_injectors_rejected(inj):
    with pytest.raises(ValidationError):
        custom.parse_injectors(inj, custom.parse_fields(FIELDS))


def test_inject_renders_and_masks(ctype):
    env, extra, secrets = custom.inject(ctype, {"url": "https://fw", "token": "secret"})
    assert env == {"FORTI_TOKEN": "secret"}
    assert extra == {"forti_url": "https://fw", "forti_auth": "Bearer secret"}
    assert secrets == ["secret"]


# Admin pages


def test_type_pages_admin_only(client, admin, project):
    client.login(username="owner", password=PW)
    assert client.get(reverse("credtypes:list")).status_code == 403
    client.login(username="admin", password=PW)
    r = client.post(
        reverse("credtypes:create"),
        {"name": "Fortinet", "fields_yaml": FIELDS, "injectors_yaml": INJ, "description": ""},
    )
    assert r.status_code == 302
    t = CredentialType.objects.get(name="Fortinet")
    assert [f["id"] for f in t.fields] == ["url", "token"] and "FORTI_TOKEN" in t.injectors["env"]
    assert "Fortinet" in client.get(reverse("credtypes:list")).content.decode()


# Credential of a custom type


def test_create_custom_credential_secret_encrypted(client, project, ctype):
    client.login(username="owner", password=PW)
    url = reverse("credentials:create", args=["web"])
    assert "Fortinet" in client.get(url).content.decode()
    r = client.post(f"{url}?type={ctype.pk}", {"name": "fw-prod", "f_url": "https://fw", "f_token": "secret"})
    assert r.status_code == 302
    c = Credential.objects.get()
    assert c.kind == Kind.CUSTOM and c.params == {"url": "https://fw"}
    assert b"secret" not in bytes(c.ciphertext)
    assert c.custom_values() == {"url": "https://fw", "token": "secret"}
    # Editing without a token keeps it
    r = client.post(
        reverse("credentials:edit", args=["web", c.pk]), {"name": "fw-prod", "f_url": "https://fw2", "f_token": ""}
    )
    c.refresh_from_db()
    assert c.custom_values() == {"url": "https://fw2", "token": "secret"}
    html = client.get(reverse("credentials:edit", args=["web", c.pk])).content.decode()
    assert "secret" not in html


def test_required_field(client, project, ctype):
    client.login(username="owner", password=PW)
    r = client.post(reverse("credentials:create", args=["web"]) + f"?type={ctype.pk}", {"name": "x", "f_url": ""})
    assert r.status_code == 200 and "Required field" in r.content.decode()


def test_spec_injects_values(project, ctype):
    import json

    from inventories.models import Inventory
    from playbooks.models import Template
    from repos.models import Repository
    from runs.models import Run
    from runs.spec import build_spec

    c = Credential(project=project, name="fw", kind=Kind.CUSTOM, credential_type=ctype, params={"url": "https://fw"})
    c.set_secret(json.dumps({"token": "secret"}))
    c.save()
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git")
    inv = Inventory.objects.create(project=project, name="i", kind="static", fmt="ini", content="x\n")
    t = Template.objects.create(project=project, name="T", repository=repo, playbook="site.yml", inventory=inv)
    t.extra_credentials.add(c)
    run = Run.objects.create(project=project, template=t, template_name="T", mode="check", status="queued")
    spec = build_spec(run)
    assert spec["env"]["FORTI_TOKEN"] == "secret"
    assert spec["credential_vars"]["forti_url"] == "https://fw"
    assert "secret" in spec["secrets"]


def test_type_in_use_cannot_be_deleted(client, admin, project, ctype):
    Credential.objects.create(project=project, name="fw", kind=Kind.CUSTOM, credential_type=ctype)
    client.login(username="admin", password=PW)
    client.post(reverse("credtypes:delete", args=[ctype.pk]))
    assert CredentialType.objects.filter(pk=ctype.pk).exists()


def test_windows_type_is_ready(db):
    from credentials.custom import inject, parse_fields, parse_injectors

    t = CredentialType.objects.get(name="Windows (WinRM)")
    assert t.fields == parse_fields(t.fields_yaml) and t.injectors == parse_injectors(t.injectors_yaml, t.fields)
    _env, variables, secrets = inject(t, {"user": "IT", "password": "V3ry-secret"})
    assert variables == {"ansible_user": "IT", "ansible_password": "V3ry-secret"} and secrets == ["V3ry-secret"]


def test_custom_types_are_in_the_kind_list(client, admin, project, ctype):
    client.login(username="admin", password=PW)
    url = reverse("credentials:create", args=["web"])
    assert f'<option value="type-{ctype.pk}">{ctype.name}</option>' in client.get(url).content.decode()
    client.post(url, {"name": "x", "kind": f"type-{ctype.pk}", "secret": "secret"})
    assert not Credential.objects.exists()


def test_help_of_a_field_is_text_not_html(client, ctype, project):
    client.login(username="owner", password=PW)
    ctype.fields[0]["help"] = "<img src=x onerror=alert(1)>"
    ctype.save()
    html = client.get(reverse("credentials:create", args=["web"]) + f"?type={ctype.pk}").content.decode()
    assert "<img src=x" not in html and "&lt;img src=x" in html


def test_type_can_be_changed_while_creating(client, ctype, project):
    client.login(username="owner", password=PW)
    url = reverse("credentials:create", args=["web"])
    page = client.get(f"{url}?type={ctype.pk}&name=fw&description=x").content.decode()
    assert f'<option value="type-{ctype.pk}" selected>' in page and '<option value="ssh_key">' in page
    assert 'value="fw"' in page
    page = client.get(f"{url}?type=ssh_key&name=fw").content.decode()
    assert '<option value="ssh_key" selected>' in page and 'value="fw"' in page
