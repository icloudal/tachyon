"""Rauchtest in einer laufenden Installation: Projekt anlegen, Job starten, Ausgabe prüfen, Backup und Restore

    python manage.py shell -c "$(cat deploy/ci/smoke.py)"

Umgebung: SMOKE_URL (Git-Adresse dieses Repositorys), SMOKE_BRANCH, SMOKE_TOKEN (optional). Legt Testdaten an und
spielt ein Backup ein: nur in einer Wegwerf-Installation verwenden"""

import os
import secrets
import time

from django.contrib.auth import get_user_model
from django.core.management import call_command

from backups import service
from credentials.models import Credential, Kind
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Project
from repos.models import Repository
from runs.lint import start_lint
from runs.models import Run
from runs.service import start_run
from systemconfig import runtime
from systemconfig.models import ConfigValue

user = get_user_model().objects.create_superuser("smoke", password=secrets.token_urlsafe(24))
project = Project.objects.create(name="Smoke", slug="smoke")
token = None
if os.environ.get("SMOKE_TOKEN"):
    token = Credential(project=project, name="git", kind=Kind.TOKEN)
    token.set_secret(os.environ["SMOKE_TOKEN"])
    token.save()
repo = Repository.objects.create(
    project=project, name="self", url=os.environ["SMOKE_URL"], branch=os.environ["SMOKE_BRANCH"], credential=token
)
inventory = Inventory.objects.create(
    project=project, name="pod", kind="static", fmt="ini", content="localhost ansible_connection=local\n"
)
template = Template.objects.create(
    project=project,
    name="smoke",
    repository=repo,
    playbook="deploy/ci/smoke.yml",
    inventory=inventory,
    extra_vars="smoke_value: '4711'",
    install_requirements=False,
)


def wait(run, seconds=420):
    end = time.time() + seconds
    while time.time() < end:
        run.refresh_from_db()
        if run.is_final:
            return run
        time.sleep(2)
    raise SystemExit(f"Job #{run.pk} nicht fertig, Status {run.status}")


run = wait(start_run(template, "run", user))
output = "\n".join(run.lines.values_list("text", flat=True))
print(output)
if run.status != Run.Status.SUCCESS or "tachyon-smoke 4711" not in output:
    raise SystemExit(f"Job fehlgeschlagen: {run.status} {run.error}")
if run.heartbeat_at is None or len(run.commit) < 40:
    raise SystemExit("Lebenszeichen oder Commit fehlt")
if output.count("tachyon-smoke 4711") != 1:
    raise SystemExit("Ausgabe doppelt")

if len(run.timeline) < 4:
    raise SystemExit("Zeiten pro Task fehlen")

lint = wait(start_lint(project, repo, user), 900)
repo.refresh_from_db()
if lint.status != Run.Status.SUCCESS or repo.lint_result.get("commit") != lint.commit:
    raise SystemExit(f"ansible-lint fehlgeschlagen: {lint.status} {lint.error}")
print("ansible-lint:", repo.lint_result["total"], "Befunde")

# So ruft es der CronJob auf, mit denselben Umgebungsvariablen. Er muss ein Backup erstellen
ConfigValue.objects.update_or_create(key="TACHYON_BACKUP_TIME", defaults={"value": "00:00"})
runtime.clear()
call_command("tachyon_backup", "--if-due")
if not service.list_backups():
    raise SystemExit("Der CronJob erstellt kein Backup")
name = service.list_backups()[0].name
Project.objects.create(name="Nach dem Backup", slug="danach")
call_command("tachyon_restore", name, "--yes")
if Project.objects.filter(slug="danach").exists() or not Run.objects.filter(pk=run.pk, status="success").exists():
    raise SystemExit("Restore hat nicht den Stand des Backups hergestellt")
if token and Credential.objects.get(name="git").reveal() != os.environ["SMOKE_TOKEN"]:
    raise SystemExit("Credential nach dem Restore nicht lesbar")
print("SMOKE OK")
