"""Job-Template-Formular: Karten statt zugeklappter Abschnitte, alle Felder sichtbar, Fehler beim Feld"""

import re

import pytest
from django.urls import reverse
from django.utils import translation

from environments.models import Environment
from playbooks.forms import TemplateForm
from playbooks.models import Template

from .conftest import PW
from .test_templates import data, post, setup  # noqa: F401


@pytest.fixture(autouse=True)
def german():
    with translation.override("de"):
        yield


def cards(html):
    """{Schlüssel: Feldnamen} der Karten des Formulars"""
    parts = re.split(r'<section class="card edit-card" data-section="(\w+)"', html[: html.index('id="pick-dialog"')])
    found = zip(parts[1::2], parts[2::2], strict=True)
    return {k: re.findall(r'<(?:input|select|textarea)[^>]* name="(\w+)"', body) for k, body in found}


@pytest.fixture
def template(project, setup):  # noqa: F811
    _, repo, inv, *_rest = setup
    return Template.objects.create(project=project, name="t", repository=repo, playbook="site.yml", inventory=inv)


@pytest.mark.parametrize("existing", [False, True])
def test_cards_show_everything(client, setup, template, existing):  # noqa: F811
    client.login(username=setup[0].username, password=PW)
    url = (
        reverse("playbooks:edit", args=["web", template.pk]) if existing else reverse("playbooks:create", args=["web"])
    )
    html = client.get(url).content.decode()
    found = cards(html)
    assert list(found) == ["what", "where", "run", "vars", "options", "prompts", "info"]
    assert found["what"][0] == "platform"  # die erste Frage
    assert {"inventory", "limit", "login_credential", "vault_credential"} <= set(found["where"])
    assert "<details" not in html[html.index("tpl-form") : html.index('id="pick-dialog"')]


def test_choices_without_entries_are_not_shown(client, setup, project):  # noqa: F811
    """Eine Auswahl, in der es nur «Keine» gibt, verwirrt bloss"""
    from credentials.models import Credential, Kind

    client.login(username=setup[0].username, password=PW)
    url = reverse("playbooks:create", args=["web"])
    Credential.objects.filter(kind=Kind.VAULT_PASSWORD).delete()
    html = client.get(url).content.decode()
    for name in ("vault_credential", "galaxy_credential", "extra_credentials"):
        assert f'name="{name}"' not in html
    Credential.objects.create(project=project, name="v", kind=Kind.VAULT_PASSWORD)
    assert 'name="vault_credential"' in client.get(url).content.decode()
    # Windows braucht eine Anmeldung: das Feld bleibt und sagt, dass noch keine da ist
    assert "Noch keine im Projekt" in html


def test_every_field_is_in_a_card():
    spec = (*TemplateForm.MAIN, *TemplateForm.SIDE)
    in_sections = [n for _key, _title, _help, names in spec for n in names]
    assert sorted(in_sections) == sorted([*TemplateForm.Meta.fields, "login_credential"])


def test_all_fields_are_saved(client, project, setup):  # noqa: F811
    u, repo, inv, password, vault = setup
    env = Environment.objects.create(project=project, name="prod-env")
    client.login(username=u.username, password=PW)
    values = {
        "labels": "linux, wartung",
        "description": "Text",
        "become": "on",
        "become_user": "deploy",
        "become_credential": password.pk,
        "vault_credential": vault.pk,
        "environment": env.pk,
        "extra_vars": "a: 1",
        "limit": "web",
        "tags": "audit",
        "skip_tags": "slow",
        "forks": 7,
        "verbosity": 2,
        "timeout_seconds": 600,
        "require_check_hours": 4,
        "diff": "on",
        "store_facts": "on",
        "ask_limit": "on",
        "survey_spec": "- var: ziel\n  label: Ziel\n",
    }
    assert post(client, data(repo, inv, **values)).status_code == 302
    t = Template.objects.get()
    assert (t.labels, t.description, t.become_user) == ("linux, wartung", "Text", "deploy")
    assert (t.become_credential, t.vault_credential, t.environment) == (password, vault, env)
    assert (t.extra_vars, t.limit, t.tags, t.skip_tags) == ("a: 1", "web", "audit", "slow")
    assert (t.forks, t.verbosity, t.timeout_seconds, t.require_check_hours) == (7, 2, 600, 4)
    assert t.become and t.diff and t.store_facts and t.ask_limit
    assert not t.install_requirements and not t.allow_concurrent  # nicht angehakt
    assert "var: ziel" in t.survey_spec


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("timeout_seconds", 5),
        ("tags", "a b"),
        ("extra_vars", "x: ["),
        ("become_user", "-x"),
        ("vault_credential", 99999),
        ("survey_spec", "x: ["),
        ("labels", "a" * 400),
    ],
)
def test_error_is_shown_at_the_field(client, setup, field, value):  # noqa: F811
    u, repo, inv, *_ = setup
    client.login(username=u.username, password=PW)
    r = post(client, data(repo, inv, **{field: value}))
    assert r.status_code == 200
    assert field in r.context["form"].errors
    html = r.content.decode()
    row = html[html.index(f'class="fld fld-{field}"') :]
    assert "errorlist" in row[: row.index(f'name="{field}"')]


def test_callback_card(client, setup, template):  # noqa: F811
    client.login(username=setup[0].username, password=PW)
    url = reverse("playbooks:edit", args=["web", template.pk])
    assert "callback-url" not in client.get(url).content.decode()
    template.new_callback_key()
    template.save()
    assert str(template.callback_uid) in client.get(url).content.decode()
