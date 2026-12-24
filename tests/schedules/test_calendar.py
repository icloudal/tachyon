"""Week and month view of the schedules"""

from datetime import date, datetime, time, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from projects.models import Membership, Role
from schedules import calendar
from schedules.cron import Cron
from schedules.models import Schedule, Window
from tests.runs.conftest import PW, make_user, project  # noqa: F401
from tests.runs.test_views import tpl  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def now(monkeypatch):
    """Wednesday, 23 December 2026, 12:00"""
    at = timezone.make_aware(datetime(2026, 12, 23, 12))
    monkeypatch.setattr("django.utils.timezone.now", lambda: at)
    return at


def test_times_on_a_day():
    clock = [t.strftime("%H:%M") for t in Cron.parse("0,30 3 * * 1-5").times_on(date(2026, 12, 25))]
    assert clock == ["03:00", "03:30"] and Cron.parse("0 3 * * 1-5").times_on(date(2026, 12, 26)) == []


def test_week_is_never_in_the_past(now):
    first = date(2026, 12, 21)
    assert calendar.monday() == calendar.monday("nonsense") == calendar.monday("2020-01-01") == first
    assert calendar.monday("2026-12-31") == date(2026, 12, 28)
    assert calendar.monday("2999-01-01") == first + timedelta(weeks=52) and calendar.monday("9999-12-31").year == 2027


def test_week(now, project, tpl):  # noqa: F811
    other = type(tpl).objects.get(pk=tpl.pk)
    other.pk, other.name = None, "Second"
    other.save()
    for template, cron, mode in (
        (tpl, "0 3 * * 1-5", "check"),
        (other, "0 3 * * 4", "run"),
        (other, "0 9 * * 4", "run"),
        (other, "*/30 * * * *", "check"),
    ):
        Schedule.objects.create(project=project, template=template, cron=cron, mode=mode)
    Schedule.objects.create(project=project, template=tpl, cron="0 5 * * *", enabled=False)
    Window.objects.create(project=project, name="Office", weekdays=[3], start_time=time(7), end_time=time(18))
    w = calendar.week(project, date(2026, 12, 21))
    assert [r.get("hour", r.get("gap")) for r in w["rows"]] == [3, (4, 9), 9]
    three, nine = w["rows"][0]["cells"], w["rows"][2]["cells"]
    assert [len(c["events"]) for c in three] == [1, 1, 1, 2, 1, 0, 0]
    assert all(e["together"] for e in three[3]["events"]) and not three[4]["events"][0]["together"]
    assert three[2]["events"][0]["past"] and not three[3]["events"][0]["past"]
    assert nine[3]["events"][0]["blocked"].name == "Office" and nine[3]["block"] == "Office" and not nine[4]["block"]
    assert [d[0]["many"] for d in w["always"]] == [48] * 7
    assert w["previous"] is None and w["next"] == date(2026, 12, 28)


def test_page(client, project, tpl):  # noqa: F811
    Schedule.objects.create(project=project, template=tpl, cron="0 3 * * *", mode="check")
    Membership.objects.create(project=project, user=make(project, "visitor"), role=Role.GUEST)
    assert client.login(username="visitor", password=PW)
    url = reverse("schedules:week", args=["web"])
    page = client.get(url).content.decode()
    assert tpl.name in page and "/schedules/1/" not in page and 'class="cal"' in page
    assert client.get(url + "?start=" + "9" * 50).status_code == 200


def test_month_limits(now):
    this = date(2026, 12, 1)
    assert calendar.first_of_month() == calendar.first_of_month("x") == calendar.first_of_month("2020-05") == this
    assert calendar.first_of_month("2027-02") == date(2027, 2, 1)
    assert calendar.first_of_month("2999-01") == date(2027, 12, 1)


def test_month(client, now, project, tpl):  # noqa: F811
    for cron in ("0 0 1 * *", "0 3 15 1 *", "1 3 15 1 *", "2 3 15 1 *", "3 3 15 1 *", "4 3 15 1 *"):
        Schedule.objects.create(project=project, template=tpl, cron=cron, mode="run")
    m = calendar.month(project, date(2027, 1, 1))
    cells = [c for w in m["weeks"] for c in w]
    assert len(cells) == 35 and cells[0]["date"] == date(2026, 12, 28) and cells[0]["other"]
    assert [c["date"].day for c in cells if c["events"] and not c["other"]] == [1, 15]
    full = next(c for c in cells if c["date"] == date(2027, 1, 15))
    assert len(full["shown"]) == 3 and full["more"] == 2 and m["count"] == 6
    assert m["previous"] == date(2026, 12, 1) and m["next"] == date(2027, 2, 1)
    assert calendar.month(project, date(2026, 12, 1))["previous"] is None
    assert calendar.month(project, date(2027, 12, 1))["next"] is None
    Schedule.objects.create(project=project, template=tpl, cron="0 5 * * *", mode="check")
    assert calendar.month(project, date(2026, 12, 1))["agenda"][0]["date"] == date(2026, 12, 23)
    Membership.objects.create(project=project, user=make(project, "visitor"), role=Role.GUEST)
    assert client.login(username="visitor", password=PW)
    page = client.get(reverse("schedules:month", args=["web"]) + "?start=2027-01").content.decode()
    assert "January 2027" in page and "3 more" in page and "/schedules/1/" not in page


def make(project, name):  # noqa: F811
    from django.contrib.auth import get_user_model

    return get_user_model().objects.create_user(username=name, password=PW)
