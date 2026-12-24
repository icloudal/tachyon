"""Start with options: variables, environment, verbosity, forks, diff, become, time limit"""

import pytest
from django.urls import reverse

from environments.models import Environment
from projects.models import Membership, Role
from runs.models import Run
from runs.service import answers_of, start_run
from runs.spec import build_spec

from .conftest import PW
from .test_views import runner_user, tpl  # noqa: F401


@pytest.fixture
def editor(project, make_user):
    u = make_user("editor")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    return u


@pytest.fixture(autouse=True)
def no_queue(monkeypatch):
    monkeypatch.setattr("runs.views.enqueue", lambda r: None)
    monkeypatch.setattr("runs.service.enqueue", lambda r: None)


def test_options_only_when_asked(tpl, runner_user):  # noqa: F811
    answers = {"options": {"verbosity": 3}, "extra_vars": "a: 1"}
    run = start_run(tpl, "check", runner_user, answers=answers)
    assert run.options == {}
    tpl.ask_options = tpl.ask_variables = True
    tpl.save()
    run = start_run(tpl, "check", runner_user, answers=answers)
    assert run.options == {"verbosity": 3, "extra_vars": {"a": 1}}


def test_full_allows_everything_and_spec_uses_it(tpl, editor, project):  # noqa: F811
    env = Environment.objects.create(project=project, name="Prod", variables="level: prod")
    answers = {
        "options": {"verbosity": 2, "forks": 20, "diff": True, "become": True, "timeout_seconds": 600},
        "environment": env.pk,
        "extra_vars": {"version": "2.1"},
        "limit": "web-01",
    }
    run = start_run(tpl, "run", editor, answers=answers, full=True)
    assert run.environment_name == "Prod" and run.limit == "web-01"
    spec = build_spec(run)
    assert spec["verbosity"] == 2 and spec["forks"] == 20 and spec["diff"] and spec["become"]
    assert spec["timeout"] == 600
    # Start variables as "unsafe" (no Jinja), environment variables normal
    assert spec["extra_vars"]["level"] == "prod" and spec["unsafe_vars"]["version"] == "2.1"
    # A rerun takes over everything
    again = start_run(tpl, "run", editor, answers=answers_of(run), rerun_of=run)
    assert again.options == run.options and again.environment_name == "Prod"


@pytest.mark.parametrize(
    "answers",
    [
        {"options": {"forks": 0}},
        {"options": {"verbosity": 9}},
        {"options": {"timeout_seconds": 5}},
        {"environment": 999999},
        {"extra_vars": "- list"},
        {"extra_vars": "db_password: secret"},
        {"extra_vars": {"ansible_ssh_common_args": "-o StrictHostKeyChecking=no"}},
    ],
)
def test_invalid_rejected(tpl, editor, answers):  # noqa: F811
    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError):
        start_run(tpl, "check", editor, answers=answers, full=True)


def test_launch_form_full_for_editor(client, tpl, editor):  # noqa: F811
    client.login(username="editor", password=PW)
    url = reverse("runs:launch", args=["web", tpl.pk])
    html = client.get(url).content.decode()
    for name in ("limit", "extra_vars", "verbosity", "forks", "environment"):
        assert f'name="{name}"' in html
    r = client.post(
        url,
        {
            "mode": "check",
            "inventory": tpl.inventory_id,
            "limit": "web-01",
            "extra_vars": "x: 1",
            "verbosity": "1",
            "forks": "5",
            "timeout_seconds": "3600",
        },
    )
    assert r.status_code == 302, r.context["form"].errors
    run = Run.objects.get()
    assert run.limit == "web-01" and run.options == {"verbosity": 1, "extra_vars": {"x": 1}}


def test_launch_form_limited_for_runner(client, tpl, runner_user):  # noqa: F811
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:launch", args=["web", tpl.pk])).content.decode()
    assert 'name="extra_vars"' not in html and 'name="verbosity"' not in html
    html = client.get(reverse("playbooks:list", args=["web"])).content.decode()
    assert "data-start=" in html and "data-options" not in html


def test_editor_sees_options_button(client, tpl, editor):  # noqa: F811
    client.login(username="editor", password=PW)
    html = client.get(reverse("playbooks:list", args=["web"])).content.decode()
    assert "data-options" in html


def test_api_options(client, tpl, editor):  # noqa: F811
    from api.models import ApiToken

    _, raw = ApiToken.issue(editor, name="ci")
    r = client.post(
        reverse("api:start", args=["web", tpl.pk]),
        data={"mode": "check", "options": {"verbosity": 4}, "extra_vars": {"release": "1.2"}},
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )
    assert r.status_code == 201, r.content
    assert Run.objects.get().options == {"verbosity": 4, "extra_vars": {"release": "1.2"}}


def test_runner_launch_vars_are_data_not_code(tpl, runner_user):  # noqa: F811
    """Without edit permission: Jinja is not evaluated, ansible_* is blocked"""
    from django.core.exceptions import ValidationError

    tpl.ask_variables = True
    tpl.save()
    jinja = "{{ lookup('pipe', 'id') }}"
    run = start_run(tpl, "check", runner_user, answers={"extra_vars": {"x": jinja, "n": {"k": [jinja]}}})
    spec = build_spec(run)
    assert "x" not in spec["extra_vars"] and spec["unsafe_vars"]["x"] == jinja
    for bad in ({"ansible_connection": "local"}, {"ANSIBLE_become_exe": "x"}, {"a-b": 1}):
        with pytest.raises(ValidationError):
            start_run(tpl, "check", runner_user, answers={"extra_vars": bad})


def test_editor_may_set_ansible_vars(tpl, editor):  # noqa: F811
    run = start_run(
        tpl, "check", editor, answers={"extra_vars": {"ansible_python_interpreter": "/usr/bin/python3"}}, full=True
    )
    assert build_spec(run)["extra_vars"]["ansible_python_interpreter"] == "/usr/bin/python3"


def test_password_answers_are_masked(tpl, runner_user):  # noqa: F811
    tpl.survey_spec = "- var: pw\n  type: password\n  required: true\n"
    tpl.save()
    run = start_run(tpl, "check", runner_user, answers={"vars": {"pw": "Secret-1234"}})
    assert "Secret-1234" in build_spec(run)["secrets"]


def test_template_with_prompt_leads_to_the_questions(client, tpl, editor):  # noqa: F811
    """With questions at the start: the start button leads directly to the page with the questions, the mode is there
    too"""
    from django.urls import reverse

    tpl.ask_limit = True
    tpl.save()
    client.force_login(editor)
    html = client.get(reverse("playbooks:list", args=["web"])).content.decode()
    launch = reverse("runs:launch", args=["web", tpl.pk])
    assert f'href="{launch}"' in html and "data-start=" not in html
    form = client.get(launch + "?mode=run").content.decode().split("<main", 1)[1]
    assert 'name="mode" value="run"' in form and 'type="radio"' not in form and "Start with apply" in form
    free = client.get(launch).content.decode().split("<main", 1)[1]  # "With options": mode can be chosen
    assert 'type="radio" name="mode" value="check" checked' in free
