import threading
import time

import pytest
from django.core.exceptions import ImproperlyConfigured

from runs.executors import LocalExecutor
from runs.models import Run
from runs.tasks import execute_run

OK = """
- hosts: all
  gather_facts: false
  tasks:
    - name: Datei schreiben
      ansible.builtin.copy:
        dest: "{{ target }}"
        content: "hallo\\n"
"""
SLOW = """
- hosts: all
  gather_facts: false
  tasks:
    - ansible.builtin.pause:
        seconds: 60
"""


def new_run(t, mode="run"):
    return Run.objects.create(
        project=t.project, template=t, template_name=t.name, inventory_name=t.inventory.name, mode=mode
    )


@pytest.mark.django_db(transaction=True)
def test_execute_success(local_template, tmp_path):
    t = local_template(OK)
    run = new_run(t)
    assert execute_run(run.pk) == Run.Status.SUCCESS
    run.refresh_from_db()
    assert len(run.commit) == 40
    assert run.stats["localhost"]["changed"] == 1
    assert run.host_states() == [("localhost", "changed")]
    assert run.line_count == run.lines.count() > 3
    assert (tmp_path / "out.txt").exists()
    assert run.started_at and run.finished_at


@pytest.mark.django_db(transaction=True)
def test_check_run(local_template, tmp_path):
    t = local_template(OK)
    run = new_run(t, "check")
    assert execute_run(run.pk) == Run.Status.SUCCESS
    assert not (tmp_path / "out.txt").exists()


@pytest.mark.django_db(transaction=True)
def test_failed_run(local_template):
    t = local_template("- hosts: all\n  gather_facts: false\n  tasks:\n    - ansible.builtin.fail:\n        msg: x\n")
    run = new_run(t)
    assert execute_run(run.pk) == Run.Status.FAILED


@pytest.mark.django_db(transaction=True)
def test_cancel_running(local_template):
    t = local_template(SLOW)
    run = new_run(t)
    result = {}
    th = threading.Thread(target=lambda: result.update(s=execute_run(run.pk)))
    th.start()
    deadline = time.time() + 30
    while time.time() < deadline and not Run.objects.get(pk=run.pk).lines.filter(text__contains="TASK").exists():
        time.sleep(0.3)
    Run.objects.filter(pk=run.pk).update(cancel_requested=True)
    th.join(timeout=30)
    assert not th.is_alive()
    assert result["s"] == Run.Status.CANCELED


@pytest.mark.django_db(transaction=True)
def test_cancel_before_start(local_template):
    t = local_template(OK)
    run = new_run(t)
    Run.objects.filter(pk=run.pk).update(cancel_requested=True)
    assert execute_run(run.pk) == Run.Status.CANCELED


@pytest.mark.django_db(transaction=True)
def test_run_only_once(local_template):
    t = local_template(OK)
    run = new_run(t)
    execute_run(run.pk)
    assert execute_run(run.pk) == Run.Status.SUCCESS
    assert Run.objects.get(pk=run.pk).lines.count() == Run.objects.get(pk=run.pk).line_count


def test_local_executor_forbidden_in_prod(settings):
    settings.TACHYON_ENV = "prod"
    with pytest.raises(ImproperlyConfigured):
        LocalExecutor()


def test_prod_config_requires_kubernetes_and_redis():
    from tachyon.config import load
    from tests.test_settings import PROD

    with pytest.raises(ImproperlyConfigured, match="kubernetes"):
        load({**PROD, "TACHYON_EXECUTOR": "local"})
    env = dict(PROD)
    del env["TACHYON_REDIS_URL"]
    with pytest.raises(ImproperlyConfigured, match="TACHYON_REDIS_URL"):
        load(env)


@pytest.mark.django_db(transaction=True)
def test_local_executor_finds_ansible_next_to_python(local_template, monkeypatch):
    # Worker ohne aktiviertes venv: ansible-playbook liegt neben dem Python-Interpreter
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    t = local_template(OK)
    assert execute_run(new_run(t).pk) == Run.Status.SUCCESS


@pytest.mark.django_db(transaction=True)
def test_execute_adhoc_end_to_end(local_template):
    """Ad-hoc-Jobs haben kein Template und dürfen trotzdem nicht als abgebrochen enden"""
    t = local_template(OK)
    run = Run.objects.create(
        project=t.project,
        template_name="Ad-hoc: ping",
        inventory=t.inventory,
        inventory_name=t.inventory.name,
        limit="all",
        mode="run",
        adhoc={"module": "ping", "args": "", "pattern": "all", "forks": 5, "verbosity": 0},
    )
    assert execute_run(run.pk) == Run.Status.SUCCESS
    run.refresh_from_db()
    assert run.host_states() == [("localhost", "ok")]
    assert run.host_results.get().state == "ok"


@pytest.mark.django_db(transaction=True)
def test_template_deleted_before_start_cancels(local_template):
    t = local_template(OK)
    run = new_run(t)
    t.delete()
    assert execute_run(run.pk) == Run.Status.CANCELED
