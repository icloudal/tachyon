"""Job-Template-Formular: zugeklappte Abschnitte senden alles, zeigen Abweichungen und öffnen sich bei Fehlern"""

import re

import pytest
from django.urls import reverse
from django.utils import translation

from environments.models import Environment
from playbooks.forms import TemplateForm
from playbooks.models import Template

from .conftest import PW
from .test_extra_ssh_keys import keys  # noqa: F401
from .test_templates import data, post, setup  # noqa: F401


@pytest.fixture(autouse=True)
def german():
    with translation.override("de"):
        yield


def folds(html):
    """{Schlüssel: (offen, Zusammenfassung)} der zugeklappten Abschnitte"""
    found = re.findall(
        r'<details class="form-section form-fold wide" data-section="(\w+)"( open)?>.*?'
        r'<span class="fold-summary[^>]*>(.*?)</span></summary>',
        html,
        re.S,
    )
    return {key: (bool(is_open), text) for key, is_open, text in found}


def visible_part(html):
    """Formular ohne den Inhalt der zugeklappten Abschnitte"""
    form = html[html.index('<form method="post" class="form sectioned"') :]
    return re.sub(r"<details.*?</details>", "", form[: form.index("</form>")], flags=re.S)


@pytest.fixture
def template(project, setup):  # noqa: F811
    _, repo, inv, *_rest = setup
    return Template.objects.create(project=project, name="t", repository=repo, playbook="site.yml", inventory=inv)


@pytest.mark.parametrize("existing", [False, True])
def test_only_needed_fields_visible(client, setup, template, existing):  # noqa: F811
    client.login(username=setup[0].username, password=PW)
    url = (
        reverse("playbooks:edit", args=["web", template.pk]) if existing else reverse("playbooks:create", args=["web"])
    )
    html = client.get(url).content.decode()
    state = folds(html)
    assert set(state) == {"access", "vars", "options", "prompts", "info"}
    assert not any(is_open for is_open, _text in state.values())
    names = set(re.findall(r'<(?:input|select|textarea)[^>]* name="(\w+)"', visible_part(html)))
    assert names - {"csrfmiddlewaretoken", "neu"} == {
        *("name", "repository", "kind", "playbook", "role_path", "role_tasks", "inventory", "ssh_credential"),
        "platform",
        "limit",
        "login_credential",
    }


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


def test_every_field_is_in_a_section(project):
    in_sections = [n for _key, _title, _help, names in TemplateForm.SECTIONS for n in names]
    assert sorted(in_sections) == sorted([*TemplateForm.Meta.fields, "login_credential"])


def test_folded_fields_are_saved(client, project, setup):  # noqa: F811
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
    ("key", "field", "value"),
    [
        ("options", "timeout_seconds", 5),
        ("options", "tags", "a b"),
        ("vars", "extra_vars", "x: ["),
        ("access", "become_user", "-x"),
        ("access", "vault_credential", 99999),
        ("prompts", "survey_spec", "x: ["),
        ("info", "labels", "a" * 400),
    ],
)
def test_fold_with_error_is_open(client, setup, key, field, value):  # noqa: F811
    u, repo, inv, *_ = setup
    client.login(username=u.username, password=PW)
    r = post(client, data(repo, inv, **{field: value}))
    assert r.status_code == 200
    assert field in r.context["form"].errors
    assert [k for k, (is_open, _text) in folds(r.content.decode()).items() if is_open] == [key]


def test_summary_shows_deviations(client, setup, template, keys):  # noqa: F811
    u, _repo, _inv, _password, vault = setup
    url = reverse("playbooks:edit", args=["web", template.pk])
    client.login(username=u.username, password=PW)
    state = folds(client.get(url).content.decode())
    assert {k: text for k, (_open, text) in state.items()} == {
        "access": "Standardwerte",
        "vars": "Keine",
        "options": "Standardwerte",
        "prompts": "Nichts, der Job startet direkt",
        "info": "Keine",
    }
    Template.objects.filter(pk=template.pk).update(
        vault_credential=vault,
        become=True,
        tags="audit",
        verbosity=1,
        install_requirements=False,
        extra_vars="geheim_nicht_zeigen: 1",
        ask_tags=True,
        survey_spec="- var: ziel\n",
        labels="linux",
        description="Lange Beschreibung",
    )
    template.extra_ssh_credentials.set(keys[1:3])
    state = folds(client.get(url).content.decode())
    assert {k: text for k, (_open, text) in state.items()} == {
        "access": "Vault-Passwort: vault · Weitere SSH-Keys: key1, key2 · Become (sudo)",
        "vars": "Zusätzliche Variablen",
        "options": "Tags: audit · Verbosity: -v · Abhängigkeiten installieren: aus",
        "prompts": "Tags · Survey",
        "info": "Labels: linux · Beschreibung",
    }
    assert not any(is_open for is_open, _text in state.values())


def test_summary_is_escaped(client, setup, template):  # noqa: F811
    Template.objects.filter(pk=template.pk).update(labels="<b>x</b>")
    client.login(username=setup[0].username, password=PW)
    html = client.get(reverse("playbooks:edit", args=["web", template.pk])).content.decode()
    assert folds(html)["info"][1] == "Labels: &lt;b&gt;x&lt;/b&gt;"


def test_callback_folded_while_off(client, setup, template):  # noqa: F811
    client.login(username=setup[0].username, password=PW)
    url = reverse("playbooks:edit", args=["web", template.pk])
    assert '<details class="form-fold">' in client.get(url).content.decode()
    template.new_callback_key()
    template.save()
    html = client.get(url).content.decode()
    assert '<details class="form-fold" open>' in html
    assert str(template.callback_uid) in html
