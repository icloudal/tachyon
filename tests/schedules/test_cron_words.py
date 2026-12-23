"""Zeitpläne in Worten und Vorschau der nächsten Termine"""

import pytest
from django.urls import reverse
from django.utils import translation

from schedules import plain
from schedules.cron import describe
from tests.schedules.conftest import PW


@pytest.mark.parametrize(
    ("expr", "words"),
    [
        ("0 3 * * *", "täglich um 03:00"),
        ("30 6 * * 1-5", "Mo–Fr um 06:30"),
        ("0 22 * * 0", "So um 22:00"),
        ("0 22 * * 7", "So um 22:00"),
        ("0 8 * * 1,4", "Mo, Do um 08:00"),
        ("0 4 1 * *", "am 1. jedes Monats um 04:00"),
        ("5 * * * *", "jede Stunde um :05"),
        ("*/15 * * * *", "alle 15 Minuten"),
        ("0 * * * *", "jede Stunde"),
        ("0 */6 * * *", "alle 6 Stunden"),
        ("*/7 * * * *", ""),  # nicht gleichmässig, darum lieber nichts sagen
        ("0 3 1 * 1", ""),
        ("0 3 * 2 *", ""),
        ("0 1-5 * * *", ""),
        ("kaputt", ""),
        ("99 3 * * *", ""),
    ],
)
def test_describe(expr, words):
    with translation.override("de"):
        assert describe(expr) == words


def test_preview(client, project):
    client.login(username="owner", password=PW)
    url = reverse("schedules:preview", args=[project.slug])
    html = client.get(url, {"rhythm": "daily", "time": "03:00"}).content.decode()
    assert "täglich um 03:00" in html and html.count("03:00") == 4
    assert "mindestens einen Tag" in client.get(url, {"rhythm": "weekly", "time": "03:00"}).content.decode()
    for bad in ({}, {"rhythm": "<b>"}, {"rhythm": "daily", "time": "x"}, {"rhythm": "keep"}, {"plan": "9" * 40}):
        r = client.get(url, bad)
        assert r.status_code == 200 and "<b>" not in r.content.decode() and "Nächste Termine" not in r.content.decode()
    page = client.get(reverse("schedules:create", args=[project.slug])).content.decode()
    assert url in page and "Cron" not in page


def test_preview_needs_edit_right(client, project, make_user):
    make_user("fremd")
    client.login(username="fremd", password=PW)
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
    """Ein alter Ausdruck, den das Formular nicht kennt, darf beim Bearbeiten nicht verloren gehen"""
    form = plain.RhythmForm({"rhythm": "keep"}, current="0 1-5 * 2 *")
    assert form.is_valid() and form.cron == "0 1-5 * 2 *"
    assert not plain.RhythmForm({"rhythm": "keep"}, current="0 3 * * *").is_valid()
    assert not plain.RhythmForm({"rhythm": "often", "interval": "* * * * *"}).is_valid()
    # Genau bekannte Ausdrücke lassen sich ohne Verlust zurückrechnen
    for expr in ("0 3 * * *", "0 3 * * 1-5", "0 22 * * 0", "0 4 1 * *", "0 */6 * * *"):
        assert plain.split(expr)["rhythm"] != "keep"
    assert plain.split("0 4 31 * *")["rhythm"] == plain.split("5 * * * *")["rhythm"] == "keep"
