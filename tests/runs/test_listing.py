"""Jobliste: Suche und gespeicherte Filter"""

import pytest
from django.urls import reverse

from hosts.models import store
from projects.models import Membership, Role
from runs.models import Run, SavedFilter

from .conftest import PW
from .test_views import make_run, tpl  # noqa: F401

pytestmark = pytest.mark.django_db


def pks(client, query=""):
    r = client.get(reverse("runs:list", args=["web"]) + query)
    assert r.status_code == 200
    return {x.pk for x in r.context["runs"]}


def test_search_fields(client, tpl):  # noqa: F811
    a, b = make_run(tpl, status="success"), make_run(tpl, status="failed")
    Run.objects.filter(pk=a.pk).update(
        template_name="Patches", inventory_name="Prod", mode="check", stats={"web01": {"ok": 1}}
    )
    Run.objects.filter(pk=b.pk).update(template_name="Firewall", inventory_name="Test", mode="run", created_by=None)
    Run.objects.filter(pk=a.pk).update(created_by=tpl.project.created_by)
    a.refresh_from_db()
    store(a)
    client.login(username="owner", password=PW)
    assert pks(client) == {a.pk, b.pk}
    for q, want in {
        "?tq=patch": {a.pk}, "?iq=test": {b.pk}, "?hq=web0": {a.pk}, "?mode=run": {b.pk}, f"?uq={tpl.project.created_by.username[:3]}": {a.pk},
        "?tq=patch&status=fehler": set(), "?tq=%20&mode=evil&status=x&zeitraum=y": {a.pk, b.pk},
    }.items():  # fmt: skip
        assert pks(client, q) == want, q


def test_saved_filters_are_personal(client, tpl, make_user):  # noqa: F811
    Membership.objects.create(project=tpl.project, user=make_user("gast"), role=Role.GUEST)
    save, url = reverse("runs:filter_save", args=["web"]), reverse("runs:list", args=["web"])
    client.login(username="owner", password=PW)
    r = client.post(save, {"name": "Prod kaputt", "query": "status=fehler&iq=Prod&zeitraum=7-tage&evil=1"})
    f = SavedFilter.objects.get()
    assert f.query == "status=fehler&iq=Prod" and r.url == url + "?status=fehler&iq=Prod"
    client.post(save, {"name": "Prod kaputt", "query": "status=fehler"})
    client.post(save, {"name": "", "query": "status=fehler"})
    client.post(save, {"name": "nichts", "query": "zeitraum=7-tage"})
    assert [x.query for x in SavedFilter.objects.all()] == ["status=fehler"]
    html = client.get(url + "?status=fehler").content.decode()
    assert "Prod kaputt" in html and 'class="save-filter"' not in html  # schon gespeichert
    client.login(username="gast", password=PW)
    assert "Prod kaputt" not in client.get(url).content.decode()
    delete = reverse("runs:filter_delete", args=["web", SavedFilter.objects.get().pk])
    assert client.post(delete).status_code == 404
    client.login(username="owner", password=PW)
    client.post(delete)
    assert not SavedFilter.objects.exists()


def test_limit(client, tpl):  # noqa: F811
    client.login(username="owner", password=PW)
    for i in range(22):
        client.post(reverse("runs:filter_save", args=["web"]), {"name": f"F{i}", "query": f"tq={i}x"})
    assert SavedFilter.objects.count() == 20
