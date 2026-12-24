from django.db import migrations


def copy_home(apps, schema_editor):
    """The previous default dashboard becomes the home page of the person"""
    Dashboard = apps.get_model("dashboards", "Dashboard")
    Home = apps.get_model("dashboards", "HomeDashboard")
    for board in Dashboard.objects.filter(is_default=True):
        Home.objects.get_or_create(user_id=board.user_id, defaults={"board": board})


class Migration(migrations.Migration):
    dependencies = [("dashboards", "0002_alert_homedashboard_and_more")]
    operations = [migrations.RunPython(copy_home, migrations.RunPython.noop)]
