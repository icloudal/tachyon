"""Ergebnisse pro Host für bestehende Jobs nachtragen"""

from django.db import migrations

from hosts.results import parse


def backfill(apps, schema_editor):
    Run = apps.get_model("runs", "Run")
    HostResult = apps.get_model("hosts", "HostResult")
    batch = []
    for run in Run.objects.exclude(stats={}).only("pk", "project_id", "mode", "finished_at", "stats").iterator(2000):
        for host, state, counts in parse(run.stats):
            batch.append(
                HostResult(
                    run_id=run.pk,
                    project_id=run.project_id,
                    host=host,
                    state=state,
                    mode=run.mode,
                    finished_at=run.finished_at,
                    **counts,
                )
            )
        if len(batch) >= 2000:
            HostResult.objects.bulk_create(batch, ignore_conflicts=True)
            batch = []
    HostResult.objects.bulk_create(batch, ignore_conflicts=True)


class Migration(migrations.Migration):
    dependencies = [("hosts", "0001_initial")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
