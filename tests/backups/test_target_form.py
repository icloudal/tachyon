"""Formular für Backup-Ziele: jede Art zeigt nur, was sie braucht"""

import pytest

from backups.forms import BackupTargetForm

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("kind,label", [("smb", "Passwort"), ("aws", "Secret Access Key"), ("azure", "SAS-URL")])
def test_secret_is_named_after_the_kind(kind, label):
    form = BackupTargetForm(initial={"kind": kind})
    assert str(form.fields["secret"].label).startswith(label)
    assert form["secret"].field.widget.input_type == "password"


def test_smb_needs_four_fields():
    form = BackupTargetForm({"kind": "smb", "keep": 30, "keep_months": 12})
    assert not form.is_valid()
    assert set(form.errors) == {"host", "share", "login", "secret"}
    shown = {f.name for f in form.main() if "smb" in f.field.widget.attrs.get("data-kinds", "smb").split()}
    assert shown == {"host", "share", "login", "secret"}


def test_private_key_error_sits_at_its_field():
    data = {"name": "a", "kind": "sftp", "host": "h", "login": "l", "keep": 1, "keep_months": 0}
    form = BackupTargetForm({**data, "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----\nx"})
    assert not form.is_valid() and set(form.errors) == {"private_key"}


def test_every_kind_has_steps():
    from backups.guide import STEPS, guides
    from backups.models import BackupTarget

    assert set(STEPS) == set(BackupTarget.Kind)
    assert [g["kind"] for g in guides("r2") if g["shown"]] == ["r2"]


def test_endpoint_copied_with_the_bucket():
    data = {"name": "a", "kind": "r2", "bucket": "tachyon-test", "access_key": "k", "secret": "s", "keep": 1}
    form = BackupTargetForm({**data, "keep_months": 0, "endpoint": "https://x.r2.cloudflarestorage.com/tachyon-test"})
    assert form.is_valid(), form.errors
    assert form.cleaned_data["endpoint"] == "https://x.r2.cloudflarestorage.com"
    form = BackupTargetForm({**data, "keep_months": 0, "endpoint": "https://x.r2.cloudflarestorage.com/anderer"})
    assert "endpoint" in form.errors


def test_name_comes_from_the_kind():
    data = {"kind": "r2", "bucket": "b", "access_key": "k", "secret": "s", "keep": 1, "keep_months": 0}
    names = []
    for _i in range(2):
        form = BackupTargetForm({**data, "endpoint": "https://x.r2.cloudflarestorage.com"})
        assert form.is_valid(), form.errors
        names.append(form.save().name)
    assert names == ["Cloudflare R2", "Cloudflare R2 2"]
