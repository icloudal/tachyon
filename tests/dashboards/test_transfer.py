"""Share dashboards as a file"""

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from dashboards.models import Dashboard
from dashboards.widgets import clean_layout
from projects.models import Project
from tests.runs.conftest import PW, make_user, project  # noqa: F401
from tests.runs.test_views import tpl  # noqa: F401

pytestmark = pytest.mark.django_db
LOAD = "dashboards:load"


def send(client, data):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    return client.post(reverse(LOAD), {"file": SimpleUploadedFile("d.json", raw)})


@pytest.fixture
def board(tpl):  # noqa: F811
    layout = [
        {"type": "note", "text": "Hello <b>"},
        {
            "type": "chart",
            "w": 7,
            "h": 6,
            "project": tpl.project_id,
            "opts": {"visual": "line", "metric": "avg", "color": "3"},
        },
    ]
    return Dashboard.objects.create(
        user=tpl.project.created_by, name="Zurich office", layout=clean_layout(json.dumps(layout)), color="5", slide=60
    )


def test_round_trip(client, board, tpl):  # noqa: F811
    client.login(username="owner", password=PW)
    r = client.get(reverse("dashboards:export", args=[board.pk]))
    assert "tachyon-zurich-office-" in r["Content-Disposition"] and r["Content-Type"] == "application/json"
    data = json.loads(r.content)
    assert data["widgets"][1]["project"] == "web" and str(tpl.project_id) not in str(data["widgets"][1]["project"])
    page = send(client, r.content)
    assert page.status_code == 200 and Dashboard.objects.count() == 1  # only saved in the editor
    html = page.content.decode()
    assert 'value="Zurich office 2"' in html and "col-5" in html and "Hello &lt;b&gt;" in html
    assert page.context["widgets"][1]["project"] == tpl.project_id and page.context["widgets"][1]["w"] == 7
    assert page.context["form"].initial["slide"] == 60


def test_foreign_project_and_rights(client, board, make_user):  # noqa: F811
    secret = Project.objects.create(name="Secret", slug="secret")
    Dashboard.objects.filter(pk=board.pk).update(layout=[{"type": "rate", "w": 3, "h": 5, "project": secret.pk}])
    make_user("foreign")
    client.login(username="foreign", password=PW)
    assert client.get(reverse("dashboards:export", args=[board.pk])).status_code == 404
    client.login(username="owner", password=PW)
    out = client.get(reverse("dashboards:export", args=[board.pk])).content.decode()
    assert "secret" not in out
    for slug in ("secret", "gibtsnicht"):
        data = {"type": "tachyon-dashboard", "version": 1, "name": "X", "widgets": [{"type": "rate", "project": slug}]}
        page = send(client, data)
        assert page.context["widgets"][0]["project"] is None and "Secret" not in page.content.decode()
        assert "project unknown here: 1." in page.content.decode()


@pytest.mark.parametrize(
    "data",
    [
        b"not json", b"\xff\xfe\x00", b"[]", b"{}", b"[" * 100_000,
        {"type": "tachyon-dashboard", "version": 3, "widgets": []},
        {"type": "tachyon-dashboard", "version": 1, "widgets": {}},
        {"type": "tachyon-dashboard", "version": 1, "widgets": [{"type": "evil"}]},
        {"type": "tachyon-dashboard", "version": 1, "widgets": ["x"]},
        {"type": "tachyon-dashboard", "version": 1, "widgets": [{"type": "note"}] * 25},
        b" " * (256 * 1024 + 1),
    ],
)  # fmt: skip
def test_bad_files(client, tpl, data):  # noqa: F811
    client.login(username="owner", password=PW)
    r = send(client, data)
    assert r.status_code == 422 and 'role="alert"' in r.content.decode()


def test_strange_settings_are_ignored(client, tpl):  # noqa: F811
    client.login(username="owner", password=PW)
    data = {
        "type": "tachyon-dashboard", "version": 1, "name": ["x"], "color": "99", "slide": True, "refresh": {}, "period": 7,
        "widgets": [],
    }  # fmt: skip
    r = send(client, data)
    assert r.status_code == 200 and set(r.context["form"].initial) >= {"name"} and "col-1" in r.content.decode()
    assert "color" not in transfer_keys(r) and "slide" not in transfer_keys(r)
    assert client.post(reverse(LOAD)).status_code == 422


def transfer_keys(response):
    return {k for k, v in response.context["form"].initial.items() if v in ("9", True, {})}


def test_file_from_the_coarse_grid(client, tpl):  # noqa: F811
    """Files from the time with 12 columns: everything twice as fine, the dashboard looks the same"""
    client.login(username="owner", password=PW)
    old = [{"type": "note", "w": 4, "h": 4, "x": 8, "y": 3}, {"type": "note", "w": "4", "h": True}]
    page = send(client, {"type": "tachyon-dashboard", "version": 1, "name": "Old", "widgets": old[:1]})
    w = page.context["widgets"][0]
    assert (w["w"], w["h"], w["col"], w["row"]) == (8, 8, 16, 6)
    assert send(client, {"type": "tachyon-dashboard", "version": 1, "name": "Old", "widgets": old}).status_code == 200


def test_migration_to_the_fine_grid(tpl):  # noqa: F811
    from importlib import import_module

    from django.apps import apps

    step = import_module("dashboards.migrations.0008_finer_grid")
    layout = [{"type": "note", "w": 4, "h": 5, "x": 8, "y": None}, "broken", {"type": "rate"}]
    b = Dashboard.objects.create(user=tpl.project.created_by, name="A", layout=layout)
    step.finer(apps, None)
    b.refresh_from_db()
    assert b.layout[0] == {"type": "note", "w": 8, "h": 10, "x": 16, "y": None} and b.layout[1:] == layout[1:]
    step.coarser(apps, None)
    b.refresh_from_db()
    assert b.layout == layout
