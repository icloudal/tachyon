"""End to end: variables and environment variables from the environment arrive in the playbook"""

import pytest

from environments.models import Environment
from runs.models import Run
from runs.tasks import execute_run

PLAYBOOK = """
- hosts: all
  gather_facts: false
  tasks:
    - ansible.builtin.copy:
        dest: "{{ target }}"
        content: "{{ stage }} {{ ntp }} {{ lookup('ansible.builtin.env', 'MY_PROXY') }}\\n"
"""


@pytest.mark.django_db(transaction=True)
def test_environment_reaches_playbook(local_template, tmp_path):
    t = local_template(PLAYBOOK)
    t.environment = Environment.objects.create(
        project=t.project, name="Prod", variables="stage: prod\nntp: env\n", env_vars="MY_PROXY=http://p:3128\n"
    )
    t.extra_vars += "ntp: template\n"
    t.save()
    run = Run.objects.create(project=t.project, template=t, template_name=t.name, mode="run")
    assert execute_run(run.pk) == Run.Status.SUCCESS
    assert (tmp_path / "out.txt").read_text() == "prod template http://p:3128\n"


ROLE_TASKS = """
- ansible.builtin.copy:
    dest: "{{ target }}"
    content: "{{ fw_default }}\\n"
"""


@pytest.mark.django_db(transaction=True)
def test_role_template_runs(local_template, tmp_path):
    """Job template with "Run role" through the Celery task and LocalExecutor"""
    import subprocess

    t = local_template("- hosts: all\n  tasks: []\n")
    work = tmp_path / "work"
    (work / "roles/firewall/tasks").mkdir(parents=True)
    (work / "roles/firewall/defaults").mkdir(parents=True)
    (work / "roles/firewall/tasks/audit.yml").write_text(ROLE_TASKS)
    (work / "roles/firewall/defaults/main.yml").write_text("fw_default: ok-from-role\n")
    subprocess.run(["git", "-C", str(work), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(work), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "r"], check=True
    )
    subprocess.run(["git", "-C", str(work), "push", "-q", str(tmp_path / "bare.git"), "main"], check=True)
    t.kind, t.playbook, t.role_path, t.role_tasks = "role", "", "roles/firewall", "audit"
    t.save()
    run = Run.objects.create(project=t.project, template=t, template_name=t.name, mode="run")
    assert execute_run(run.pk) == Run.Status.SUCCESS
    assert (tmp_path / "out.txt").read_text() == "ok-from-role\n"
