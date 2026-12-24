"""Ready-made credential type for Windows hosts over WinRM. An existing custom type with the same name stays
unchanged"""

from django.db import migrations

FIELDS = [
    {"id": "user", "label": "User", "secret": False, "required": True, "help": "administrator, user@example.org"},
    {"id": "password", "label": "Password", "secret": True, "required": True, "help": ""},
]
VARS = {"ansible_user": "{{ user }}", "ansible_password": "{{ password }}"}


def create(apps, schema_editor):
    apps.get_model("credentials", "CredentialType").objects.get_or_create(
        name="Windows (WinRM)",
        defaults={
            "description": "ansible_user, ansible_password",
            "fields": FIELDS,
            "injectors": {"extra_vars": VARS},
            "fields_yaml": "- id: user\n  label: User\n  help: administrator, user@example.org\n"
            "- id: password\n  label: Password\n  secret: true\n",
            "injectors_yaml": "extra_vars:\n" + "".join(f'  {k}: "{v}"\n' for k, v in VARS.items()),
        },
    )


class Migration(migrations.Migration):
    dependencies = [("credentials", "0008_credentialtype_alter_credential_kind_and_more")]

    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
