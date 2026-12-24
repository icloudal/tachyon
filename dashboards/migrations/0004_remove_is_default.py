from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("dashboards", "0003_copy_home")]
    operations = [
        migrations.RemoveConstraint(
            model_name="dashboard",
            name="one_default_dashboard_per_user",
        ),
        migrations.RemoveField(
            model_name="dashboard",
            name="is_default",
        ),
    ]
