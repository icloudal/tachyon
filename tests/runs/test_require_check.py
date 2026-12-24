"""Apply only after a successful check mode run"""

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from runs.models import Run
from runs.service import start_run

from .conftest import PW
from .test_views import runner_user, tpl  # noqa: F401


@pytest.fixture(autouse=True)
def no_queue(monkeypatch):
    monkeypatch.setattr("runs.service.enqueue", lambda r: None)
    monkeypatch.setattr("runs.views.enqueue", lambda r: None)


@pytest.fixture
def gated(tpl):  # noqa: F811
    tpl.require_check_hours = 24
    tpl.save()
    return tpl


def check_run(tpl, status="success", hours_ago=0, **kw):  # noqa: F811
    t = timezone.now() - timedelta(hours=hours_ago)
    return Run.objects.create(
        project=tpl.project,
        template=tpl,
        template_name=tpl.name,
        inventory=tpl.inventory,
        launched=True,
        mode="check",
        status=status,
        started_at=t,
        finished_at=t,
        **kw,
    )


def test_apply_blocked_without_check(gated, runner_user):  # noqa: F811
    with pytest.raises(ValidationError, match="check mode"):
        start_run(gated, "run", runner_user)
    assert start_run(gated, "check", runner_user).mode == "check"


def test_apply_allowed_after_successful_check(gated, runner_user):  # noqa: F811
    check_run(gated)
    assert start_run(gated, "run", runner_user).mode == "run"


@pytest.mark.parametrize("status,hours_ago", [("failed", 1), ("success", 30)])
def test_failed_or_old_check_does_not_count(gated, runner_user, status, hours_ago):  # noqa: F811
    check_run(gated, status, hours_ago)
    with pytest.raises(ValidationError):
        start_run(gated, "run", runner_user)


def test_change_to_template_needs_new_check(gated, runner_user):  # noqa: F811
    check_run(gated)
    gated.description = "changed"
    gated.save()
    with pytest.raises(ValidationError):
        start_run(gated, "run", runner_user)


def test_off_by_default(tpl, runner_user):  # noqa: F811
    assert start_run(tpl, "run", runner_user).mode == "run"


def test_list_shows_lock(client, gated, runner_user):  # noqa: F811
    client.login(username="runner", password=PW)
    html = client.get(reverse("playbooks:list", args=["web"])).content.decode()
    assert " data-locked aria-label" in html
    check_run(gated)
    html = client.get(reverse("playbooks:list", args=["web"])).content.decode()
    assert " data-locked aria-label" not in html


def test_view_shows_error(client, gated, runner_user):  # noqa: F811
    client.login(username="runner", password=PW)
    r = client.post(reverse("runs:start", args=["web", gated.pk]), {"mode": "run"}, follow=True)
    assert "Check mode" in r.content.decode() and Run.objects.count() == 0


def test_check_must_match_launch_values(gated, runner_user):  # noqa: F811
    """A check with other start values (e.g. tags that match nothing) does not release Apply"""
    check_run(gated, tags="does_not_exist")
    with pytest.raises(ValidationError):
        start_run(gated, "run", runner_user)
    check_run(gated, limit="web-01")
    with pytest.raises(ValidationError):
        start_run(gated, "run", runner_user)


def test_check_started_before_change_does_not_count(gated, runner_user):  # noqa: F811
    check = check_run(gated)
    Run.objects.filter(pk=check.pk).update(started_at=gated.updated_at - timedelta(seconds=5))
    with pytest.raises(ValidationError):
        start_run(gated, "run", runner_user)


def test_apply_pinned_to_checked_commit(gated, runner_user):  # noqa: F811
    from runs.spec import build_spec

    check_run(gated, commit="a" * 40)
    run = start_run(gated, "run", runner_user)
    assert build_spec(run)["repo"]["expect_commit"] == "a" * 40
    # Template changed after the start: Apply is not run
    gated.description = "reload"
    gated.save()
    run.refresh_from_db()
    with pytest.raises(ValueError, match="changed"):
        build_spec(run)
