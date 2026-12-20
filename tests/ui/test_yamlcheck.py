import json

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.urls import reverse

from environments.models import validate_variables
from inventories.parse import InventoryError, parse_static
from playbooks.models import connection_var_problems, validate_extra_vars
from ui import yamlcheck

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(username="ana", password=PW)


def post(client, kind, text, fmt=""):
    return client.post(
        reverse("yaml_check"),
        data=json.dumps({"kind": kind, "text": text, "fmt": fmt}),
        content_type="application/json",
    )


# Prüfung selbst


def test_valid_yaml_has_no_problems():
    assert yamlcheck.check("extra_vars", "version: 2\nnamen: [a, b]\n") == []


def test_empty_is_ok():
    assert yamlcheck.check("extra_vars", "   \n") == []


def test_syntax_error_reports_line_and_column():
    problems = yamlcheck.check("extra_vars", "a: 1\nb: [1, 2\nc: 3\n")
    assert len(problems) == 1
    assert problems[0]["line"] == 3
    assert problems[0]["column"] >= 1
    assert "Zeile 3" in problems[0]["message"]


def test_tab_indentation_explained():
    problems = yamlcheck.check("extra_vars", "a:\n\tb: 1\n")
    assert problems[0]["line"] == 2
    assert "Tabulator" in problems[0]["message"]


def test_duplicate_key_reported():
    problems = yamlcheck.check("extra_vars", "a: 1\nb: 2\na: 3\n")
    assert problems[0]["line"] == 3
    assert "doppelt" in problems[0]["message"]
    assert problems[0]["level"] == "warning"


def test_extra_vars_must_be_mapping():
    problems = yamlcheck.check("extra_vars", "- a\n- b\n")
    assert problems and problems[0]["line"] is None


def test_plaintext_secret_reported():
    problems = yamlcheck.check("variables", "db_password: geheim\n")
    assert "db_password" in problems[0]["message"]


def test_survey_checked():
    assert yamlcheck.check("survey", "- var: ziel\n  label: Ziel\n  type: text\n") == []
    assert yamlcheck.check("survey", "- var: ansible_user\n  label: X\n  type: text\n")


def test_inventory_yaml_checked_without_running_ansible(settings):
    settings.TACHYON_INVENTORY_BINARY = "/nicht/vorhanden"
    assert yamlcheck.check("inventory", "all:\n  hosts:\n    web1:\n", fmt="yaml") == []
    assert yamlcheck.check("inventory", "plugin: aws_ec2\n", fmt="yaml")
    assert yamlcheck.check("inventory", "all:\n  vars:\n    ansible_host_key_checking: false\n", fmt="yaml")


def test_inventory_ini_not_checked_live():
    assert yamlcheck.check("inventory", "[web\nfoo", fmt="ini") == []


def test_unknown_kind():
    with pytest.raises(ValueError):
        yamlcheck.check("nope", "a: 1")


# Verbindungs-Variablen, die die Host-Key-Prüfung aushebeln


@pytest.mark.parametrize(
    "data",
    [
        {"ansible_host_key_checking": False},
        {"ANSIBLE_SSH_HOST_KEY_CHECKING": "no"},
        {"ansible_paramiko_host_key_checking": False},
        {"ansible_ssh_executable": "/opt/ssh"},
        {"ansible_ssh_common_args": "-o StrictHostKeyChecking=no"},
        {"ansible_ssh_extra_args": "-oUserKnownHostsFile=/dev/null"},
        {"ansible_ssh_args": "-o GlobalKnownHostsFile=/dev/null"},
        {"ansible_scp_extra_args": "-o knownhostscommand=/bin/true"},
        {"ansible_sftp_extra_args": "-o 'StrictHostKeyChecking accept-new'"},
    ],
)
def test_host_key_bypass_rejected(data):
    assert connection_var_problems(data) == [next(iter(data))]


def test_proxy_jump_allowed():
    assert connection_var_problems({"ansible_ssh_common_args": "-o ProxyJump=bastion.example.ch"}) == []
    assert connection_var_problems({"ansible_user": "deploy", "ansible_port": 2222}) == []


def test_validators_reject_host_key_bypass():
    with pytest.raises(ValidationError):
        validate_extra_vars("ansible_ssh_common_args: '-o StrictHostKeyChecking=no'\n")
    with pytest.raises(ValidationError):
        validate_variables("ansible_host_key_checking: false\n")
    validate_extra_vars("ansible_ssh_common_args: '-J bastion'\n")


def test_static_inventory_rejects_host_key_bypass():
    with pytest.raises(InventoryError, match="ansible_ssh_extra_args"):
        parse_static("[web]\nweb1 ansible_ssh_extra_args='-o StrictHostKeyChecking=no'\n", "ini")
    with pytest.raises(InventoryError, match="ansible_host_key_checking"):
        parse_static("[web]\nweb1\n[web:vars]\nansible_host_key_checking=False\n", "ini")


# Endpunkt


def test_endpoint_requires_login(client, db):
    r = post(client, "extra_vars", "a: 1")
    assert r.status_code == 302


def test_endpoint_ok_and_error(client, user):
    client.login(username="ana", password=PW)
    r = post(client, "extra_vars", "a: 1\n")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "problems": []}
    r = post(client, "extra_vars", "a: [1\n")
    body = r.json()
    assert body["ok"] is False
    assert body["problems"][0]["line"]


def test_endpoint_rejects_bad_requests(client, user):
    client.login(username="ana", password=PW)
    assert post(client, "nope", "a: 1").status_code == 400
    assert client.get(reverse("yaml_check")).status_code == 405
    assert client.post(reverse("yaml_check"), data="kein json", content_type="application/json").status_code == 400
    assert post(client, "extra_vars", "a: " + "x" * 300_000).status_code == 413


def test_endpoint_needs_csrf(user):
    from django.test import Client

    c = Client(enforce_csrf_checks=True)
    c.login(username="ana", password=PW)
    assert post(c, "extra_vars", "a: 1").status_code == 403


def test_forms_mark_yaml_fields():
    from environments.forms import EnvironmentForm
    from playbooks.forms import TemplateForm

    assert EnvironmentForm.base_fields["variables"].widget.attrs["data-yaml"] == "variables"
    assert TemplateForm.base_fields["extra_vars"].widget.attrs["data-yaml"] == "extra_vars"
    assert TemplateForm.base_fields["survey_spec"].widget.attrs["data-yaml"] == "survey"


def test_base_template_has_check_url(client, user):
    client.login(username="ana", password=PW)
    html = client.get("/").content.decode()
    assert f'data-yaml-check="{reverse("yaml_check")}"' in html
