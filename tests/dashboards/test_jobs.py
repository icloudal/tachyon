"""Klick ins Diagramm: die Liste zeigt genau die Jobs, die das Diagramm gezählt hat"""

from datetime import timedelta
from urllib.parse import parse_qsl, urlsplit

import pytest
from django.http import QueryDict
from django.urls import reverse

from dashboards import jobs, query
from projects.models import Project
from runs.models import Run
from tests.runs.conftest import PW, make_user, project  # noqa: F401
from tests.runs.test_views import tpl  # noqa: F401
from ui import timerange

from .test_query import job

pytestmark = pytest.mark.django_db


def listed(user, url):
    path = urlsplit(url)
    assert path.path == reverse("dashboards:jobs")
    params = QueryDict(mutable=True)
    params.update(dict(parse_qsl(path.query)))
    return jobs.select(user, jobs.read(params)).count()


@pytest.fixture
def data(tpl):  # noqa: F811
    for i in range(12):
        job(
            tpl, f"T{i % 3}", "failed" if i % 4 == 0 else "success", ago=timedelta(hours=1 + 11 * i),
            mode="check" if i % 2 else "run", created_by=tpl.project.created_by if i % 3 else None,
            stats={"h1": {"ok": 1, "changed": i % 2}, f"h{i % 2 + 2}": {"failed": int(i % 4 == 0), "ok": 1}},
        )  # fmt: skip
    return tpl


@pytest.mark.parametrize("group", [g for g in query.GROUPS if g])
@pytest.mark.parametrize("metric", ["jobs", "failed"])
def test_ranking_links_match_values(data, group, metric):
    owner = data.project.created_by
    rng = timerange.resolve({"zeitraum": "7"})[0]
    opts = query.clean_opts({"visual": "ranking", "metric": metric, "group": group})
    c = query.build([data.project], rng, opts)["c"]
    assert c["rows"]
    for row in c["rows"]:
        assert listed(owner, row["url"]) == int(row["value"]), row


def test_time_heatmap_timeline_and_number_links(data):
    owner = data.project.created_by
    rng = timerange.resolve({"zeitraum": "7"})[0]

    def build(**opts):
        return query.build([data.project], rng, query.clean_opts(opts), data.project_id)

    bars = build(visual="bars", metric="jobs", mode="check")["c"]
    total = 0
    for col in bars["cols"]:
        value = col["tip"].split("\n")[1].removeprefix("Jobs: ")
        shown = int(value) if value.isdigit() else 0
        assert listed(owner, col["url"]) == shown
        total += shown
    assert total == 6
    heat = build(visual="heatmap", metric="failed")["c"]
    cells = [k for r in heat["rows"] for k in r["cells"] if k["url"]]
    assert sum(listed(owner, k["url"]) for k in cells) == 3
    number = build(visual="number", metric="jobs", template="t1", host="h1")
    assert listed(owner, number["c"]["url"]) == int(number["c"]["value"]) == 4
    timeline = build(visual="timeline", group="template")["c"]
    assert sum(listed(owner, k["url"]) for r in timeline["rows"] for k in r["cells"] if k["url"]) == 12


def test_page_filters_rights_and_csv(client, data):
    secret = Project.objects.create(name="Geheim", slug="geheim")
    Run.objects.create(project=secret, template_name="Fremd", mode="run", status="failed")
    Run.objects.filter(template_name="T0").update(template_name="=cmd()")
    client.login(username="owner", password=PW)
    url = reverse("dashboards:jobs")
    html = client.get(url).content.decode()
    assert "Fremd" not in html and "T1" in html
    html = client.get(url + "?template=T1&status=success&user=-&project=999999&h=99&from=x").content.decode()
    assert "Filter entfernen" in html
    assert "Fremd" not in client.get(url + f"?project={secret.pk}").content.decode()
    r = client.get(url + "?mode=run&format=csv")
    lines = b"".join(r.streaming_content).decode("utf-8-sig").splitlines()
    assert len(lines) == 7 and "'=cmd()" in "\n".join(lines) and "attachment" in r["Content-Disposition"]


def test_chart_csv(client, data):
    client.login(username="owner", password=PW)
    rng = timerange.resolve({"zeitraum": "7"})[0]
    base = {"from": int(rng.start.timestamp()), "to": int(rng.end.timestamp()) + 1}
    url = reverse("dashboards:csv")
    r = client.get(url, {**base, "opts": '{"visual": "ranking", "metric": "jobs", "group": "template"}'})
    lines = b"".join(r.streaming_content).decode("utf-8-sig").splitlines()
    assert lines[0] == "Job-Template,Jobs" and sorted(lines[1:]) == ["T0,4", "T1,4", "T2,4"]
    for visual in query.VISUALS:
        r = client.get(url, {**base, "opts": f'{{"visual": "{visual}", "group": "template"}}'})
        assert len(b"".join(r.streaming_content).splitlines()) > 1, visual
    assert client.get(url, {"from": "5", "to": "1"}).status_code == 400
    assert client.get(url).status_code == 400
