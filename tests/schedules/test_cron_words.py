"""Zeitpläne in Worten und Vorschau der nächsten Termine"""

import pytest
from django.urls import reverse
from django.utils import translation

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
    html = client.get(url, {"cron": "0 3 * * *"}).content.decode()
    assert "täglich um 03:00" in html and html.count("03:00") == 4
    assert "genau 5 Felder" in client.get(url, {"cron": "0 3 *"}).content.decode()
    assert client.get(url, {"cron": ""}).content.decode().strip() == ""
    assert client.get(url, {"cron": "<b>1 2 3 4"}).content.decode().count("<b>1") == 0
    page = client.get(reverse("schedules:create", args=[project.slug])).content.decode()
    assert 'data-cron="0 3 * * *"' in page and url in page


def test_preview_needs_edit_right(client, project, make_user):
    make_user("fremd")
    client.login(username="fremd", password=PW)
    assert client.get(reverse("schedules:preview", args=[project.slug]), {"cron": "0 3 * * *"}).status_code == 404
