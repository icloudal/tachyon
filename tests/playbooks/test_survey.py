"""Survey und «Prompt on launch»"""

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from audit.models import AuditEvent
from inventories.models import Inventory
from playbooks.models import Template
from playbooks.survey import parse_survey, resolve
from projects.models import Membership, Role
from repos.models import Repository
from runs.models import Run
from runs.spec import build_spec

from .conftest import PW

SURVEY = """
- var: zielumgebung
  label: Umgebung
  type: choice
  choices: [test, prod]
  default: test
  required: true
- var: anzahl
  type: integer
  min: 1
  max: 10
- var: db_password
  type: password
  required: true
- var: features
  type: multichoice
  choices: [a, b, c]
- var: neustart
  type: boolean
"""


@pytest.fixture
def setup(project, make_user, monkeypatch):
    monkeypatch.setattr("runs.views.enqueue", lambda run: None)
    monkeypatch.setattr("runs.service.enqueue", lambda run: None)
    op = make_user("op")
    Membership.objects.create(project=project, user=op, role=Role.RUNNER)
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="w1\nw2\n")
    inv2 = Inventory.objects.create(project=project, name="test", kind="static", fmt="ini", content="t1\n")
    t = Template.objects.create(
        project=project,
        name="Deploy",
        repository=repo,
        playbook="site.yml",
        inventory=inv,
        survey_spec=SURVEY,
        ask_limit=True,
        ask_inventory=True,
        ask_tags=True,
        extra_vars="zielumgebung: alt\nx: 1",
    )
    return op, t, inv2


@pytest.mark.parametrize(
    "text,msg",
    [
        ("nicht: liste", "Liste"),
        ("- var: 1abc", "Variablennamen"),
        ("- var: ansible_ssh_common_args", "ansible_"),
        ("- var: a\n- var: a", "doppelt"),
        ("- var: a\n  type: date", "Typ"),
        ("- var: a\n  type: choice", "choices"),
        ("- var: a\n  type: password\n  default: x", "Standardwert"),
        ("- var: a\n  type: integer\n  default: abc", "Standardwert"),
        ("- var: a\n  foo: 1", "unbekannte"),
    ],
)
def test_parse_errors(text, msg):
    with pytest.raises(ValidationError, match=msg):
        parse_survey(text)


def test_template_model_rejects_bad_survey(setup):
    _, t, _ = setup
    t.survey_spec = "- var: ansible_x"
    with pytest.raises(ValidationError):
        t.full_clean()


def test_resolve_defaults_required_and_jinja(setup):
    _, t, inv2 = setup
    with pytest.raises(ValidationError, match="Pflicht"):
        resolve(t, {})
    launch = resolve(t, {"vars": {"db_password": "geh{{eim", "anzahl": "3", "features": ["a", "c"], "neustart": "on"}})
    assert launch.vars == {"zielumgebung": "test", "anzahl": 3, "features": ["a", "c"], "neustart": True}
    assert launch.secret_vars == {"db_password": "geh{{eim"}
    from playbooks.survey import _clean_value

    with pytest.raises(ValidationError, match="Jinja"):
        _clean_value({"type": "text", "min": None, "max": None}, "{{ 7*7 }}")
    with pytest.raises(ValidationError):
        resolve(t, {"vars": {"db_password": "x", "anzahl": 99}})
    with pytest.raises(ValidationError, match="Auswahl"):
        resolve(t, {"vars": {"db_password": "x", "zielumgebung": "staging"}})
    with pytest.raises(ValidationError, match="Inventory"):
        resolve(t, {"vars": {"db_password": "x"}, "inventory": 999999})


def test_launch_form_creates_run_and_spec(client, setup):
    op, t, inv2 = setup
    client.login(username="op", password=PW)
    r = client.post(reverse("runs:start", args=["web", t.pk]), {"mode": "check"})
    assert r.status_code == 302 and "start-formular" in r["Location"]
    page = client.get(r["Location"]).content.decode()
    assert "Umgebung" in page and 'type="password"' in page
    r = client.post(
        reverse("runs:launch", args=["web", t.pk]),
        {
            "mode": "run",
            "v_zielumgebung": "prod",
            "v_anzahl": "4",
            "v_db_password": "S3cret!",
            "v_features": ["b"],
            "limit": "w1",
            "tags": "deploy",
            "skip_tags": "",
            "inventory": inv2.pk,
        },
    )
    assert r.status_code == 302, r.content.decode()[:2000]
    run = Run.objects.get()
    assert run.mode == "run" and run.limit == "w1" and run.tags == "deploy" and run.inventory == inv2
    assert run.inventory_name == "test" and run.launch_vars["zielumgebung"] == "prod"
    assert "db_password" not in run.launch_vars and b"S3cret" not in bytes(run.launch_secret)
    spec = build_spec(run)
    assert spec["limit"] == "w1" and spec["tags"] == "deploy" and spec["inventory"]["content"] == "t1\n"
    assert spec["unsafe_vars"]["db_password"] == "S3cret!" and spec["unsafe_vars"]["zielumgebung"] == "prod"
    ev = AuditEvent.objects.get(action="run.start")
    assert "S3cret" not in str(ev.data) and ev.data["hidden_vars"] == ["db_password"]


def test_launch_form_errors_stay_on_page(client, setup):
    op, t, _ = setup
    client.login(username="op", password=PW)
    r = client.post(reverse("runs:launch", args=["web", t.pk]), {"mode": "check", "v_zielumgebung": "test"})
    assert r.status_code == 200 and not Run.objects.exists()


def test_rerun_keeps_answers_and_secret(client, setup, project):
    op, t, inv2 = setup
    client.login(username="op", password=PW)
    client.post(
        reverse("runs:launch", args=["web", t.pk]),
        {"mode": "check", "v_zielumgebung": "prod", "v_db_password": "pw1", "limit": "w2", "inventory": inv2.pk},
    )
    old = Run.objects.get()
    Run.objects.filter(pk=old.pk).update(status="success")
    client.post(reverse("runs:rerun", args=["web", old.pk]))
    new = Run.objects.exclude(pk=old.pk).get()
    assert new.limit == "w2" and new.inventory == inv2 and new.rerun_of == old
    assert new.secret_vars() == {"db_password": "pw1"} and new.launch_vars["zielumgebung"] == "prod"


def test_unsafe_yaml_blocks_jinja():
    from runner.job import unsafe_yaml

    text = unsafe_yaml({"a": "{{ lookup('pipe', 'id') }}", "n": 2, "l": ["x"]})
    assert "a: !unsafe \"{{ lookup('pipe', 'id') }}\"" in text and "n: 2" in text
    with pytest.raises(Exception, match="Variablenname"):
        unsafe_yaml({"ansible_host": "x"})


def test_api_start_with_answers(client, setup):
    from api.models import ApiToken

    op, t, _ = setup
    _, raw = ApiToken.issue(op, name="ci")
    h = {"HTTP_AUTHORIZATION": f"Bearer {raw}"}
    url = reverse("api:start", args=["web", t.pk])
    assert client.post(url, {"mode": "check"}, content_type="application/json", **h).status_code == 400
    r = client.post(
        url, {"mode": "check", "vars": {"db_password": "x"}, "limit": "w1"}, content_type="application/json", **h
    )
    assert r.status_code == 201 and r.json()["vars"]["zielumgebung"] == "test"
    assert Run.objects.get().limit == "w1"


def test_schedule_skips_required_without_default(setup):
    from django.utils import timezone

    from schedules.models import Schedule
    from schedules.tasks import tick

    _, t, _ = setup
    s = Schedule.objects.create(project=t.project, template=t, cron="* * * * *", mode="check")
    Schedule.objects.filter(pk=s.pk).update(next_run_at=timezone.now() - timezone.timedelta(minutes=1))
    assert tick() == 0
    assert AuditEvent.objects.filter(action="schedule.skipped").exists()
