"""Compare two jobs"""

import pytest
from django.urls import reverse

from projects.models import Membership, Project, Role
from runs import compare
from runs.models import Run, RunLine

from .conftest import PW
from .test_views import make_run, tpl  # noqa: F401

pytestmark = pytest.mark.django_db
STAR = " " + "*" * 40


def output(run, *lines, stats=None, **kw):
    run.lines.all().delete()
    RunLine.objects.bulk_create(RunLine(run=run, n=i, text=t) for i, t in enumerate(lines, 1))
    Run.objects.filter(pk=run.pk).update(stats=stats or {}, **kw)
    run.refresh_from_db()
    return run


@pytest.fixture
def pair(tpl):  # noqa: F811
    a = output(
        make_run(tpl, status="success"), "PLAY [x]" + STAR, "TASK [Facts]" + STAR, "ok: [h1]", "ok: [h2]",
        "TASK [Copy]" + STAR, "ok: [h1]", "ok: [h2]", "TASK [Old]" + STAR, "ok: [h1]", "PLAY RECAP" + STAR, "ok: 5",
        stats={"h1": {"ok": 3}, "h2": {"ok": 2}}, commit="a" * 40, launch_vars={"version": "1"},
    )  # fmt: skip
    b = output(
        make_run(tpl, status="failed"), "PLAY [x]" + STAR, "TASK [Facts]" + STAR, "ok: [h1]", "ok: [h2]",
        "TASK [Copy]" + STAR, "changed: [h1]", 'fatal: [h2]: FAILED! => {"msg": "x"}', "TASK [New]" + STAR,
        "fatal: [h1]: FAILED!", "...ignoring",
        stats={"h1": {"ok": 3, "changed": 1}, "h2": {"failed": 1}}, commit="b" * 40, launch_vars={"version": "2"},
        launch_secret=b"secret",
    )  # fmt: skip
    return a, b


def test_tasks_and_difference(pair):
    a, b = (compare.tasks_of(r) for r in pair)
    assert [t["name"] for t in a] == ["TASK [Facts]", "TASK [Copy]", "TASK [Old]"]
    assert (b[1]["changed"], b[1]["failed"], b[2]["failed"]) == (1, 1, 0)
    rows = compare.compare_tasks(a, b)
    assert [(r["name"], r["diff"]) for r in rows] == [
        ("TASK [Facts]", False),
        ("TASK [Copy]", True),
        ("TASK [Old]", True),
        ("TASK [New]", True),
    ]


def test_default_is_last_success_before(client, pair, tpl):  # noqa: F811
    a, b = pair
    make_run(tpl, status="success")  # later: does not count
    check = make_run(tpl, status="success")
    Run.objects.filter(pk=check.pk).update(mode="check")
    assert compare.previous_good(b) == a and compare.previous_good(a) is None
    client.login(username="owner", password=PW)
    url = reverse("runs:compare", args=["web", b.pk])
    html = client.get(url).content.decode()
    assert "TASK [Copy]" in html and "TASK [Facts]" not in html and "version=1" in html and "version=2" in html
    assert "aaaaaaaa" in html and "bbbbbbbb" in html
    assert "TASK [Facts]" in client.get(url + f"?other={a.pk}&all=1").content.decode()
    assert client.get(reverse("runs:compare", args=["web", a.pk])).status_code == 200
    assert url in client.get(reverse("runs:detail", args=["web", b.pk])).content.decode()


def test_rights_and_foreign_jobs(client, pair, tpl, make_user):  # noqa: F811
    other = Project.objects.create(name="B", slug="b")
    foreign = Run.objects.create(project=other, template_name="X", mode="run", status="success")
    Membership.objects.create(project=tpl.project, user=make_user("visitor"), role=Role.GUEST)
    client.login(username="visitor", password=PW)
    url = reverse("runs:compare", args=["web", pair[1].pk])
    assert "version=1" not in client.get(url).content.decode()  # Start values for editors only
    assert client.get(url + f"?other={foreign.pk}").status_code == 404
    assert client.get(url + "?other=x").status_code == 404
