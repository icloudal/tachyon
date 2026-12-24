"""For the ring the legend setting now has an effect. Before, the legend was always on the right, even with "Bottom" """

from django.db import migrations


def keep_right(apps, schema_editor):
    for board in apps.get_model("dashboards", "Dashboard").objects.all():
        changed = False
        for item in board.layout if isinstance(board.layout, list) else []:
            opts = item.get("opts") if isinstance(item, dict) else None
            if isinstance(opts, dict) and opts.get("visual") == "donut" and opts.get("legend") == "bottom":
                opts["legend"] = "right"
                changed = True
        if changed:
            board.save(update_fields=["layout"])


class Migration(migrations.Migration):
    dependencies = [("dashboards", "0006_more_colors")]
    operations = [migrations.RunPython(keep_right, migrations.RunPython.noop)]
