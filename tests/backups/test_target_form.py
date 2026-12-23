"""Formular für Backup-Ziele: jede Art zeigt nur, was sie braucht"""

import pytest

from backups.forms import BackupTargetForm

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("kind,label", [("smb", "Passwort"), ("aws", "Secret Access Key"), ("azure", "SAS-URL")])
def test_secret_is_named_after_the_kind(kind, label):
    form = BackupTargetForm(initial={"kind": kind})
    assert str(form.fields["secret"].label).startswith(label)
    assert form["secret"].field.widget.input_type == "password"


def test_smb_needs_five_fields():
    form = BackupTargetForm({"kind": "smb", "keep": 30, "keep_months": 12})
    assert not form.is_valid()
    assert set(form.errors) == {"name", "host", "share", "login", "secret"}
    shown = {f.name for f in form.main() if "smb" in f.field.widget.attrs.get("data-kinds", "smb").split()}
    assert shown == {"name", "host", "share", "login", "secret"}


def test_private_key_error_sits_at_its_field():
    data = {"name": "a", "kind": "sftp", "host": "h", "login": "l", "keep": 1, "keep_months": 0}
    form = BackupTargetForm({**data, "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----\nx"})
    assert not form.is_valid() and set(form.errors) == {"private_key"}
