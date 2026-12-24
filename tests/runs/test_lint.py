"""Check a repository with ansible-lint: in the runner, findings in the repository"""

import json

import pytest
from django.urls import reverse

from projects.models import Membership, Role
from repos.models import Repository
from runs import lint
from runs.models import Run
from runs.spec import build_spec
from runs.tasks import execute_run

from .conftest import PW

BAD = """
- hosts: all
  gather_facts: false
  roles: [missing]
- hosts: all
  gather_facts: false
  tasks:
    - shell: echo hello
"""


@pytest.mark.django_db(transaction=True)
def test_lint_job_stores_findings(local_template, client):
    t = local_template(BAD)
    run = lint.start_lint(t.project, t.repository, None, enqueue_fn=lambda r: None)
    assert execute_run(run.pk) == Run.Status.SUCCESS, (run.error, list(run.lines.values_list("text", flat=True)))
    run.refresh_from_db()
    repo = Repository.objects.get(pk=t.repository_id)
    res = repo.lint_result
    assert res["commit"] == run.commit and res["run"] == run.pk and res["total"] == len(res["items"]) > 0
    rules = {i["rule"] for i in res["items"]}
    assert any(r.startswith("syntax-check") for r in rules), rules
    assert all("tachyon-run-" not in i["text"] and not i["path"].startswith("/") for i in res["items"])
    assert not run.host_results.exists()
    client.login(username="owner", password=PW)
    html = client.get(reverse("repos:browse", args=["web", repo.pk])).content.decode()
    assert "syntax-check" in html and "https://docs.ansible.com/" in html
    page = client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    assert "nothing ran on the hosts" in page and "?file=" in page and "syntax-check" in page
    assert reverse("runs:detail", args=["web", run.pk]) in html
    Run.objects.all().delete()  # Retention: the result stays, the link to the job goes away
    assert client.get(reverse("repos:browse", args=["web", repo.pk])).status_code == 200


@pytest.fixture
def repo(project):
    return Repository.objects.create(
        project=project, name="r", url="https://gitlab.example.com/a.git", branch="main", lint_result={}
    )


@pytest.mark.django_db
def test_start_rights_no_second_job_and_rerun(client, project, repo, make_user, monkeypatch):
    queued = []
    monkeypatch.setattr("runs.views.enqueue", lambda r: queued.append(r.pk))
    url = reverse("runs:lint", args=["web", repo.pk])
    Membership.objects.create(project=project, user=make_user("visitor"), role=Role.GUEST)
    Membership.objects.create(project=project, user=make_user("op"), role=Role.RUNNER)
    client.login(username="visitor", password=PW)
    assert client.post(url).status_code == 403
    client.login(username="op", password=PW)
    assert client.get(url).status_code == 405
    client.post(url)
    client.post(url)
    run = Run.objects.get()
    assert queued == [run.pk] and run.lint_repo == repo.pk
    Run.objects.update(status="failed")
    client.post(reverse("runs:rerun", args=["web", run.pk]))
    assert Run.objects.count() == 2 and Run.objects.first().rerun_of_id == run.pk


@pytest.mark.django_db
def test_spec_has_no_host_credentials(repo):
    run = lint.start_lint(repo.project, repo, None, enqueue_fn=lambda r: None)
    spec = build_spec(run)
    assert set(spec) <= {"repo", "lint", "inventory", "timeout", "allow_file_repo", "lang"}
    repo.delete()
    with pytest.raises(ValueError, match="repository"):
        build_spec(run)


@pytest.mark.django_db
def test_findings_from_runner_are_checked(repo):
    run = lint.start_lint(repo.project, repo, None, enqueue_fn=lambda r: None)
    state = {}
    good = {"rule": "a", "path": "x.yml", "line": 3, "level": "boom", "text": "t" * 900, "url": "javascript:alert(1)"}
    for text in (json.dumps(good), "not json", "[]", '{"path": "x"}'):
        lint.add_finding(run, state, text)
    assert state["lint"] == [{**good, "level": "warning", "text": "t" * 300, "url": ""}]
    for _i in range(600):
        lint.add_finding(run, state, json.dumps(good))
    assert len(state["lint"]) == lint.MAX_FINDINGS and state["lint_total"] == 604
    normal = Run(project=repo.project, adhoc={})
    other = {}
    lint.add_finding(normal, other, json.dumps(good))
    assert other == {}
