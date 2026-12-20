"""Ältere Job-Templates, deren «Playbook» eine Task-Datei einer Rolle ist (roles/<r>/tasks/<datei>.yml), auf
«Rolle ausführen» umstellen. Ansible würde die Datei sonst als Playbook lesen und mit «… is not a valid attribute
for a Play» abbrechen."""

from django.db import migrations

from playbooks.models import as_role


def convert(apps, schema_editor):
    Template = apps.get_model("playbooks", "Template")
    for t in Template.objects.filter(kind="playbook"):
        role = as_role(t.playbook)
        if role:
            t.kind, (t.role_path, t.role_tasks), t.playbook = "role", role, ""
            t.save(update_fields=["kind", "role_path", "role_tasks", "playbook"])


class Migration(migrations.Migration):
    dependencies = [("playbooks", "0008_template_galaxy_credential_template_labels")]
    operations = [migrations.RunPython(convert, migrations.RunPython.noop)]
