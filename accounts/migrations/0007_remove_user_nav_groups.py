"""The navigation no longer has collapsible groups"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("accounts", "0006_user_dashboard_project")]

    operations = [migrations.RemoveField(model_name="user", name="nav_groups")]
