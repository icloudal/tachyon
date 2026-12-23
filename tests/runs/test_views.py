import re

import pytest
from django.urls import reverse

from audit.models import AuditEvent
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Role
from repos.models import Repository
from runs.models import Run, RunLine

from .conftest import PW


@pytest.fixture
def tpl(project):
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="[w]\nx\n")
    return Template.objects.create(project=project, name="T", repository=repo, playbook="site.yml", inventory=inv)


@pytest.fixture
def runner_user(project, make_user):
    u = make_user("runner")
    Membership.objects.create(project=project, user=u, role=Role.RUNNER)
    return u


def test_start_creates_run_and_enqueues(client, tpl, runner_user, monkeypatch):
    queued = []
    monkeypatch.setattr("runs.views.enqueue", lambda r: queued.append(r.pk))
    client.login(username="runner", password=PW)
    r = client.post(reverse("runs:start", args=["web", tpl.pk]), {"mode": "check"})
    run = Run.objects.get()
    assert r.status_code == 302 and r["Location"] == reverse("runs:detail", args=["web", run.pk])
    assert queued == [run.pk]
    assert run.mode == "check" and run.created_by == runner_user
    assert AuditEvent.objects.filter(action="run.start").exists()


def test_start_rights_and_method(client, project, tpl, make_user, monkeypatch):
    monkeypatch.setattr("runs.views.enqueue", lambda r: None)
    g = make_user("gast")
    Membership.objects.create(project=project, user=g, role=Role.GUEST)
    client.login(username="gast", password=PW)
    assert client.get(reverse("runs:start", args=["web", tpl.pk])).status_code == 405
    assert client.post(reverse("runs:start", args=["web", tpl.pk]), {"mode": "run"}).status_code == 403
    assert not Run.objects.exists()


def test_bad_mode_404(client, tpl, runner_user, monkeypatch):
    monkeypatch.setattr("runs.views.enqueue", lambda r: None)
    client.login(username="runner", password=PW)
    assert client.post(reverse("runs:start", args=["web", tpl.pk]), {"mode": "rm"}).status_code == 404


def make_run(tpl, n=3, status=Run.Status.RUNNING):
    run = Run.objects.create(project=tpl.project, template=tpl, template_name="T", mode="run", status=status)
    for i in range(1, n + 1):
        RunLine.objects.create(run=run, n=i, text=f"Zeile {i} <script>alert(1)</script>")
    Run.objects.filter(pk=run.pk).update(line_count=n)
    run.refresh_from_db()
    return run


def test_lines_endpoint_only_new_and_escaped(client, tpl, runner_user):
    run = make_run(tpl)
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:lines", args=["web", run.pk]) + "?nach=2").content.decode()
    assert "Zeile 3" in html and "Zeile 2 " not in html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "nach=3" in html


def test_lines_stop_polling_when_finished(client, tpl, runner_user):
    run = make_run(tpl, status=Run.Status.SUCCESS)
    client.login(username="runner", password=PW)
    r = client.get(reverse("runs:lines", args=["web", run.pk]) + "?nach=3")
    assert "hx-trigger" not in r.content.decode()
    assert r["HX-Trigger"] == "run-finished"


def test_detail_and_list(client, tpl, runner_user):
    run = make_run(tpl)
    client.login(username="runner", password=PW)
    assert "Zeile 1" in client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    html = client.get(reverse("runs:list", args=["web"]) + "?status=laufend").content.decode()
    assert reverse("runs:detail", args=["web", run.pk]) in html


def test_cancel(client, tpl, runner_user):
    run = make_run(tpl)
    client.login(username="runner", password=PW)
    url = reverse("runs:cancel", args=["web", run.pk])
    assert client.get(url).status_code == 405
    client.post(url)
    run.refresh_from_db()
    assert run.cancel_requested
    assert AuditEvent.objects.filter(action="run.cancel").exists()


def test_non_member_404(client, tpl, make_user):
    run = make_run(tpl)
    make_user("fremd")
    client.login(username="fremd", password=PW)
    assert client.get(reverse("runs:detail", args=["web", run.pk])).status_code == 404
    assert client.get(reverse("runs:lines", args=["web", run.pk])).status_code == 404


def test_status_poll_updates_commit(client, tpl, runner_user):
    # Die Seite öffnet sich vor dem Klonen, der Commit muss über die Statusabfrage nachkommen
    run = make_run(tpl)
    client.login(username="runner", password=PW)
    detail = client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    assert 'id="run-commit"' in detail and "hx-swap-oob" not in detail
    Run.objects.filter(pk=run.pk).update(commit="4ce587cc9ca6b5c457dd704daff00864d5698342")
    html = client.get(reverse("runs:status", args=["web", run.pk])).content.decode()
    assert 'id="run-commit"' in html and 'hx-swap-oob="true"' in html and "4ce587cc" in html


def test_list_filters_show_labels(client, tpl, runner_user):
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:list", args=["web"])).content.decode()
    for label in (">Alle<", ">Laufend<", ">Fehler<", ">Erfolgreich<", ">Heute<", ">7 Tage<", ">30 Tage<", ">Immer<"):
        assert label in html
    assert "Run.Status" not in html and ">None<" not in html


def test_failed_before_clone_shows_no_commit(client, tpl, runner_user):
    run = make_run(tpl)
    Run.objects.filter(pk=run.pk).update(status=Run.Status.ERROR)
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    assert "wird geklont" not in html and "nicht geklont" in html


def test_rerun_creates_linked_run_keeps_old(client, tpl, runner_user, monkeypatch):
    queued = []
    monkeypatch.setattr("runs.views.enqueue", lambda r: queued.append(r.pk))
    old = make_run(tpl)
    Run.objects.filter(pk=old.pk).update(status=Run.Status.FAILED, mode=Run.Mode.CHECK, limit="web-01")
    client.login(username="runner", password=PW)
    url = reverse("runs:rerun", args=["web", old.pk])
    assert client.get(url).status_code == 405
    r = client.post(url)
    new = Run.objects.exclude(pk=old.pk).get()
    assert r.status_code == 302 and r["Location"] == reverse("runs:detail", args=["web", new.pk])
    assert new.rerun_of_id == old.pk and new.mode == Run.Mode.CHECK and new.limit == "web-01"
    assert new.status == Run.Status.QUEUED and queued == [new.pk]
    old.refresh_from_db()
    assert old.status == Run.Status.FAILED
    assert AuditEvent.objects.filter(action="run.rerun", target=str(new.pk)).exists()
    html = client.get(reverse("runs:detail", args=["web", new.pk])).content.decode()
    assert f"Rerun von Job #{old.pk}" in html
    html = client.get(reverse("runs:detail", args=["web", old.pk])).content.decode()
    assert reverse("runs:detail", args=["web", new.pk]) in html


def test_rerun_only_when_final_and_allowed(client, tpl, runner_user, make_user, monkeypatch):
    monkeypatch.setattr("runs.views.enqueue", lambda r: None)
    running = make_run(tpl)
    client.login(username="runner", password=PW)
    client.post(reverse("runs:rerun", args=["web", running.pk]))
    assert Run.objects.count() == 1
    gast = make_user("gast")
    Membership.objects.create(project=tpl.project, user=gast, role=Role.GUEST)
    Run.objects.filter(pk=running.pk).update(status=Run.Status.FAILED)
    client.login(username="gast", password=PW)
    assert client.post(reverse("runs:rerun", args=["web", running.pk])).status_code == 403
    assert Run.objects.count() == 1


def test_unreachable_hint_shown(client, tpl, runner_user):
    run = make_run(tpl)
    Run.objects.filter(pk=run.pk).update(status=Run.Status.FAILED)
    RunLine.objects.create(run=run, n=4, text="Host key verification failed.")
    RunLine.objects.create(run=run, n=5, text="ansible@10.0.0.1: Permission denied (publickey).")
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    assert "Host key verification failed" in html and "Permission denied (publickey)" in html


def test_template_with_plaintext_secret_does_not_start(client, tpl, runner_user, monkeypatch):
    queued = []
    monkeypatch.setattr("runs.views.enqueue", lambda r: queued.append(r.pk))
    Template.objects.filter(pk=tpl.pk).update(extra_vars="db_password: Alt-Klartext-99\n")
    client.login(username="runner", password=PW)
    r = client.post(reverse("runs:start", args=["web", tpl.pk]), {"mode": "run"}, follow=True)
    assert not Run.objects.exists() and queued == []
    html = r.content.decode()
    assert "db_password" in html and "Alt-Klartext-99" not in html


def test_rerun_blocked_when_template_has_plaintext_secret(client, tpl, runner_user, monkeypatch):
    queued = []
    monkeypatch.setattr("runs.views.enqueue", lambda r: queued.append(r.pk))
    old = make_run(tpl)
    Run.objects.filter(pk=old.pk).update(status=Run.Status.FAILED)
    Template.objects.filter(pk=tpl.pk).update(extra_vars="api_token: Alt-Klartext-99\n")
    client.login(username="runner", password=PW)
    r = client.post(reverse("runs:rerun", args=["web", old.pk]), follow=True)
    assert Run.objects.count() == 1 and queued == []
    assert "api_token" in r.content.decode()


def test_status_icon_in_facts_strip_and_live_updated(client, tpl, runner_user):
    run = make_run(tpl)
    client.login(username="runner", password=PW)
    detail = client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    strip = detail.split('class="card facts-strip"', 1)[1].split("</section>", 1)[0]
    assert 'id="run-state"' in strip and "st-pill st-run" in strip and "<span>Läuft</span>" in strip
    head = detail.split('class="page-head run-head"', 1)[1].split("</div>\n<section", 1)[0]
    assert "pill" not in head
    Run.objects.filter(pk=run.pk).update(status=Run.Status.FAILED)
    html = client.get(reverse("runs:status", args=["web", run.pk])).content.decode()
    state = html.split('id="run-state"', 1)[1].split(">", 1)[0]
    assert 'hx-swap-oob="true"' in html.split('id="run-state"', 1)[0].rsplit("<", 1)[1] + state
    assert "<span>Fehlgeschlagen</span>" in html


def _forms(html):
    import re

    return re.findall(r"<form\b[^>]*>.*?</form>", html, flags=re.S)


def test_one_start_button_with_check_mode_preselected(client, tpl, runner_user):
    client.login(username="runner", password=PW)
    html = client.get(reverse("playbooks:list", args=["web"])).content.decode()
    assert html.count(f'data-start="{reverse("runs:start", args=["web", tpl.pk])}"') == 1
    dialog = html[html.index('id="start-dialog"') :]
    assert re.findall(r'name="mode" value="(\w+)"( checked)?', dialog[: dialog.index("</dialog>")]) == [
        ("check", " checked"),
        ("run", ""),
    ]


def test_stop_and_apply_rerun_need_confirmation(client, tpl, runner_user):
    client.login(username="runner", password=PW)
    run = make_run(tpl)
    html = client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    stop = next(f for f in _forms(html) if '/abbrechen"' in f)
    assert "data-confirm=" in stop
    Run.objects.filter(pk=run.pk).update(status=Run.Status.FAILED)
    html = client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    rerun = next(f for f in _forms(html) if '/wiederholen"' in f)
    assert "data-confirm=" in rerun


def test_confirm_dialog_in_layout(client, tpl, runner_user):
    client.login(username="runner", password=PW)
    html = client.get(reverse("playbooks:list", args=["web"])).content.decode()
    assert '<dialog id="confirm-dialog"' in html and 'aria-labelledby="confirm-title"' in html


def test_host_column_scales_with_many_hosts(client, tpl, runner_user):
    stats = {f"web-{i:02d}": {"ok": 3} for i in range(45)}
    stats.update({f"db-{i}": {"failed": 1} for i in range(3)})
    stats.update({"lb-1": {"changed": 2}, "lb-2": {"unreachable": 1}})
    Run.objects.create(
        project=tpl.project, template=tpl, template_name="Viele", mode="run", status=Run.Status.FAILED, stats=stats
    )
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:list", args=["web"]) + "?zeitraum=immer").content.decode()
    row = html.split("Viele", 1)[1].split("</tr>", 1)[0]
    assert row.count("<rect") == 4 and 'class="h-' not in row
    assert "50 Hosts: 45 ok, 1 changed, 3 failed, 1 unreachable" in row
    assert ">50<" in row


def test_failed_jobs_badge_mark_as_read(client, project, make_user):
    from datetime import timedelta

    from django.utils import timezone

    from projects.models import Membership, Role
    from runs.models import Run

    u = make_user("leser")
    Membership.objects.create(project=project, user=u, role=Role.GUEST)
    Run.objects.create(project=project, template_name="A", mode="run", status="failed")
    client.login(username="leser", password=PW)
    url = reverse("runs:list", args=["web"])
    r = client.get(url)
    assert r.context["nav_failed_jobs"] == 1 and "als gelesen markieren" in r.content.decode()
    r = client.post(reverse("runs:failed_seen", args=["web"]), follow=True)
    assert r.context["nav_failed_jobs"] == 0 and "als gelesen markieren" not in r.content.decode()
    # ein neuer Fehler zählt wieder
    later = Run.objects.create(project=project, template_name="B", mode="run", status="error")
    Run.objects.filter(pk=later.pk).update(created_at=timezone.now() + timedelta(seconds=5))
    assert client.get(url).context["nav_failed_jobs"] == 1


def _host(run, host, state):
    from hosts.models import HostResult

    HostResult.objects.create(run=run, project=run.project, host=host, state=state, mode=run.mode)


def test_rerun_failed_hosts_only(client, tpl, runner_user, monkeypatch):
    monkeypatch.setattr("runs.views.enqueue", lambda r: None)
    old = make_run(tpl)
    Run.objects.filter(pk=old.pk).update(status=Run.Status.FAILED, mode=Run.Mode.RUN, limit="all")
    _host(old, "web-01", "ok")
    _host(old, "web-02", "failed")
    _host(old, "db-01", "unreachable")
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:detail", args=["web", old.pk])).content.decode()
    assert 'name="nur" value="fehler"' in html
    r = client.post(reverse("runs:rerun", args=["web", old.pk]), {"nur": "fehler"})
    new = Run.objects.exclude(pk=old.pk).get()
    assert r.status_code == 302
    assert new.limit == "db-01,web-02" and new.rerun_of_id == old.pk and new.mode == Run.Mode.RUN


def test_rerun_failed_hosts_needs_failures(client, tpl, runner_user, monkeypatch):
    monkeypatch.setattr("runs.views.enqueue", lambda r: None)
    old = make_run(tpl)
    Run.objects.filter(pk=old.pk).update(status=Run.Status.SUCCESS)
    _host(old, "web-01", "ok")
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:detail", args=["web", old.pk])).content.decode()
    assert 'value="fehler"' not in html
    client.post(reverse("runs:rerun", args=["web", old.pk]), {"nur": "fehler"})
    assert Run.objects.count() == 1


def test_download_output(client, tpl, runner_user, make_user):
    run = make_run(tpl, n=0)
    RunLine.objects.create(run=run, n=1, text="PLAY [all]")
    RunLine.objects.create(run=run, n=2, text="ok: [web-01]")
    client.login(username="runner", password=PW)
    r = client.get(reverse("runs:download", args=["web", run.pk]))
    assert r.status_code == 200
    assert r["Content-Type"].startswith("text/plain")
    assert f"job-{run.pk}.txt" in r["Content-Disposition"]
    assert b"".join(r.streaming_content).decode() == "PLAY [all]\nok: [web-01]\n"
    html = client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    assert reverse("runs:download", args=["web", run.pk]) in html
    make_user("fremd")
    client.logout()
    client.login(username="fremd", password=PW)
    assert client.get(reverse("runs:download", args=["web", run.pk])).status_code == 404


def test_detail_shows_only_last_lines(client, tpl, runner_user, monkeypatch):
    monkeypatch.setattr("runs.views.DETAIL_LINES", 5)
    run = make_run(tpl, n=0)
    RunLine.objects.bulk_create([RunLine(run=run, n=i, text=f"zeile {i}") for i in range(1, 13)])
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    assert "zeile 12" in html and "zeile 8<" in html and "zeile 7<" not in html
    assert 'data-hidden="7"' in html and 'data-max="5"' in html


def test_log_can_be_enlarged(client, tpl, runner_user):
    run = make_run(tpl)
    client.login(username="runner", password=PW)
    html = client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()
    assert 'id="log-max"' in html and "#maximize" in html
