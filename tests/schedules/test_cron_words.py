"""Schedules in words and preview of the next dates"""

import pytest
from django.urls import reverse
from django.utils import translation

from schedules import plain
from schedules.cron import describe
from tests.schedules.conftest import PW


@pytest.mark.parametrize(
    ("expr", "words"),
    [
        ("0 3 * * *", "daily at 03:00"),
        ("30 6 * * 1-5", "Mon–Fri at 06:30"),
        ("0 22 * * 0", "Sun at 22:00"),
        ("0 22 * * 7", "Sun at 22:00"),
        ("0 8 * * 1,4", "Mon, Thu at 08:00"),
        ("0 4 1 * *", "day 1 of every month at 04:00"),
        ("5 * * * *", "every hour at :05"),
        ("*/15 * * * *", "every 15 minutes"),
        ("0 * * * *", "every hour"),
        ("0 */6 * * *", "every 6 hours"),
        ("*/7 * * * *", ""),  # not even, so better say nothing
        ("0 3 1 * 1", ""),
        ("0 3 * 2 *", ""),
        ("0 1-5 * * *", ""),
        ("broken", ""),
        ("99 3 * * *", ""),
    ],
)
def test_describe(expr, words):
    with translation.override("en"):
        assert describe(expr) == words


def test_preview(client, project):
    client.login(username="owner", password=PW)
    url = reverse("schedules:preview", args=[project.slug])
    html = client.get(url, {"rhythm": "daily", "time": "03:00"}).content.decode()
    assert "daily at 03:00" in html and html.count("03:00") == 4
    assert "at least one day" in client.get(url, {"rhythm": "weekly", "time": "03:00"}).content.decode()
    for bad in ({}, {"rhythm": "<b>"}, {"rhythm": "daily", "time": "x"}, {"rhythm": "keep"}, {"plan": "9" * 40}):
        r = client.get(url, bad)
        assert r.status_code == 200 and "<b>" not in r.content.decode() and "Next runs" not in r.content.decode()
    page = client.get(reverse("schedules:create", args=[project.slug])).content.decode()
    assert url in page and "Cron" not in page


def test_preview_needs_edit_right(client, project, make_user):
    make_user("foreign")
    client.login(username="foreign", password=PW)
    url = reverse("schedules:preview", args=[project.slug])
    assert client.get(url, {"rhythm": "daily", "time": "03:00"}).status_code == 404


@pytest.mark.parametrize(
    ("data", "expr"),
    [
        ({"rhythm": "daily", "time": "03:05"}, "5 3 * * *"),
        ({"rhythm": "weekly", "time": "22:00", "weekdays": ["0", "4", "6"]}, "0 22 * * 0,1,5"),
        ({"rhythm": "weekly", "time": "22:00", "weekdays": [str(n) for n in range(7)]}, "0 22 * * *"),
        ({"rhythm": "monthly", "time": "04:00", "day": "15"}, "0 4 15 * *"),
        ({"rhythm": "often", "interval": "*/15 * * * *"}, "*/15 * * * *"),
    ],
)
def test_form_to_expression_and_back(data, expr):
    form = plain.RhythmForm(data)
    assert form.is_valid(), form.errors
    assert form.cron == expr
    again = plain.split(expr)
    assert again["rhythm"] == ("daily" if len(data.get("weekdays", "")) == 7 else data["rhythm"])


def test_unusual_expression_is_kept():
    """An old expression that the form does not know must not get lost when editing"""
    form = plain.RhythmForm({"rhythm": "keep"}, current="0 1-5 * 2 *")
    assert form.is_valid() and form.cron == "0 1-5 * 2 *"
    assert not plain.RhythmForm({"rhythm": "keep"}, current="0 3 * * *").is_valid()
    assert not plain.RhythmForm({"rhythm": "often", "interval": "* * * * *"}).is_valid()
    # Expressions that are known exactly can be converted back without loss
    for expr in ("0 3 * * *", "0 3 * * 1-5", "0 22 * * 0", "0 4 1 * *", "0 */6 * * *"):
        assert plain.split(expr)["rhythm"] != "keep"
    assert plain.split("0 4 31 * *")["rhythm"] == plain.split("5 * * * *")["rhythm"] == "keep"
