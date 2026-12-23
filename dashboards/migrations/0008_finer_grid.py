"""Raster doppelt so fein: 24 statt 12 Spalten und halb so hohe Zeilen. Gespeicherte Dashboards sehen gleich aus"""

from django.db import migrations

KEYS = ("x", "y", "w", "h")


def _scale(apps, change):
    for board in apps.get_model("dashboards", "Dashboard").objects.all():
        layout = board.layout if isinstance(board.layout, list) else []
        for item in layout:
            for key in KEYS if isinstance(item, dict) else ():
                if type(item.get(key)) is int:
                    item[key] = change(item[key])
        if layout:
            board.save(update_fields=["layout"])


def finer(apps, schema_editor):
    _scale(apps, lambda v: v * 2)


def coarser(apps, schema_editor):
    _scale(apps, lambda v: v // 2)


class Migration(migrations.Migration):
    dependencies = [("dashboards", "0007_donut_legend")]
    operations = [migrations.RunPython(finer, coarser)]
