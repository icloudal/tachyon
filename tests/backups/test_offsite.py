"""Backup targets: retention, procedure, form and pages. S3 and Azure against a small HTTP storage, SFTP against a
server in the same process. SMB needs a real Samba and is only checked up to the form here"""

import base64
import os
import socket
import threading
import urllib.parse
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import paramiko
import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent
from backups import offsite, remote, service
from backups.models import BackupStatus, BackupTarget, problem_count
from notifications.models import Channel
from projects.models import Project

pytestmark = pytest.mark.django_db(transaction=True)
PW = "correct-horse-battery-staple-9"


@pytest.fixture(autouse=True)
def backup_dir(tmp_path, settings):
    settings.TACHYON_BACKUP_DIR = str(tmp_path / "backups")
    return tmp_path / "backups"


@pytest.fixture
def admin(client, django_user_model):
    user = django_user_model.objects.create_superuser(username="chef", password=PW)
    client.login(username="chef", password=PW)
    return user


class Fake:
    """Target in memory"""

    def __init__(self):
        self.files, self.fail, self.keep_all, self.short = {}, "", False, False

    def __call__(self, t, secret, tmp):
        if self.fail:
            raise remote.TargetError(self.fail)
        return self

    def put(self, path, name):
        self.files[name] = path.read_bytes()

    def size(self, name):
        return len(self.files[name]) - self.short

    def list(self):
        return {n: len(b) for n, b in self.files.items()}

    def get(self, name, dest):
        dest.write_bytes(self.files[name])

    def delete(self, name):
        if self.keep_all:
            raise PermissionError("no")
        del self.files[name]

    def close(self):
        pass


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setitem(remote.CLIENTS, BackupTarget.Kind.SMB, f)
    return f


def target(kind="smb", secret="secret-at-target", **kw):  # noqa: S107
    t = BackupTarget(name=kw.pop("name", "NAS"), kind=kind, **kw)
    t.set_secret(secret)
    t.save()
    return t


# Retention


def test_expired_keeps_last_and_monthly():
    days = [f"tachyon-2026{m:02d}{d:02d}-021700.tbk" for m in (9, 10, 11, 12) for d in range(1, 29)]
    gone = offsite.expired(days, keep=5, months=3)
    stay = sorted(set(days) - set(gone))
    assert stay == [
        "tachyon-20261028-021700.tbk",
        "tachyon-20261128-021700.tbk",
        *[f"tachyon-202612{d}-021700.tbk" for d in range(24, 29)],
    ]
    assert offsite.expired(days, keep=0, months=0) == []
    assert len(offsite.expired(days, keep=1, months=0)) == len(days) - 1


# Procedure


def test_copy_verifies_prunes_and_ignores_foreign_files(fake):
    fake.files = {"tachyon-20200101-000000.tbk": b"old", "important.xlsx": b"do not touch", "x.part": b"foreign"}
    fake.files["tachyon-20200101-000000.tbk.part"] = b"aborted"
    t = target(keep=1, keep_months=0)
    info = service.create("manual")
    assert offsite.copy(t, info)
    assert (
        set(fake.files) == {info.name, "important.xlsx", "x.part"} and fake.files[info.name] == info.path.read_bytes()
    )
    t.refresh_from_db()
    assert t.last_backup == info.name and t.last_ok_at and not t.last_error and not t.last_note
    assert AuditEvent.objects.filter(action="backup.copied", target="NAS").exists()


def test_incomplete_copy_is_a_failure(fake):
    fake.short = True
    t = target()
    assert not offsite.copy(t, service.create("manual"))
    t.refresh_from_db()
    assert "incomplete" in t.last_error and t.last_backup == ""


def test_target_without_delete_permission_still_counts_as_copied(fake):
    fake.files, fake.keep_all = {"tachyon-20200101-000000.tbk": b"old"}, True
    t = target(keep=1, keep_months=0)
    assert offsite.copy(t, service.create("manual"))
    t.refresh_from_db()
    assert not t.last_error and "not allowed" in t.last_note


def test_tick_creates_copies_and_catches_up(fake, monkeypatch):
    monkeypatch.setattr(service, "due", lambda: True)
    t = target()
    fake.fail = "Server off"
    info = offsite.tick()
    t.refresh_from_db()
    assert info and t.last_error == "Server off" and problem_count() == 1
    # The target is back: the next run copies later, but not immediately
    monkeypatch.setattr(service, "due", lambda: False)
    fake.fail = ""
    offsite.tick()
    assert not fake.files
    BackupTarget.objects.update(last_try_at=timezone.now() - timedelta(minutes=15))
    assert offsite.tick() is None
    assert set(fake.files) == {info.name} and problem_count() == 0
    # Everything copied: no further attempt
    fake.files.clear()
    BackupTarget.objects.update(last_try_at=None)
    offsite.tick()
    assert not fake.files


def test_cronjob_makes_the_backup_and_the_worker_does_not(settings, monkeypatch):
    """As in the Helm chart (configmap.yaml): values from there, then the command of the CronJob"""
    import re
    from pathlib import Path

    from django.core.management import call_command

    from backups.tasks import scheduled_backup
    from tachyon.config import _flag

    chart = Path(__file__).resolve().parents[2] / "deploy/helm/tachyon/templates"
    text = re.sub(r"{{- if not .*?{{- end }}", "", (chart / "configmap.yaml").read_text(), flags=re.S)
    env = dict(re.findall(r"^  (TACHYON_BACKUP_CRONJOB|TACHYON_BEAT_BACKUP): \"(\w+)\"", text, re.M))
    settings.TACHYON_BACKUP_CRONJOB = _flag(env, "TACHYON_BACKUP_CRONJOB", False)
    settings.TACHYON_BEAT_BACKUP = _flag(env, "TACHYON_BEAT_BACKUP", True)
    settings.TACHYON_BACKUP_TIME = "00:00"
    assert '"tachyon_backup", "--if-due"' in (chart / "postgres.yaml").read_text()
    assert scheduled_backup() == "" and not service.list_backups()
    call_command("tachyon_backup", "--if-due")
    assert len(service.list_backups()) == 1
    call_command("tachyon_backup", "--if-due")
    assert len(service.list_backups()) == 1


def test_chart_does_not_lock_settings_of_the_browser():
    """A value on the server locks the field in the web interface. The chart must not do that on its own"""
    import re
    from pathlib import Path

    import yaml

    from systemconfig.registry import ITEMS
    from tachyon.config import load
    from tests.test_settings import PROD

    chart = Path(__file__).resolve().parents[2] / "deploy/helm/tachyon"
    values = yaml.safe_load((chart / "values.yaml").read_text())
    keys = re.findall(
        r"^  (TACHYON_\w+): {{ \.Values\.([\w.]+)", (chart / "templates/configmap.yaml").read_text(), re.M
    )
    settable = {key: path for key, path in keys if key in ITEMS}
    assert len(settable) > 15
    for key, path in settable.items():
        value = values
        for part in path.split("."):
            value = value[part]
        assert value == "", f"{key} ({path}) locks the web interface"
    # Empty values mean "default" everywhere
    assert load({**PROD, **dict.fromkeys(settable, "")})["TACHYON_RUN_CPU_LIMIT"] == "1"


def test_icon_or_own_logo(settings, tmp_path):
    from backups.templatetags.backups import target_icon

    assert target_icon("aws")["logo"] == ""
    (tmp_path / "brand/targets").mkdir(parents=True)
    (tmp_path / "brand/targets/aws.png").write_bytes(b"x")
    settings.STATICFILES_DIRS = [tmp_path]
    from django.contrib.staticfiles import finders

    finders.get_finder.cache_clear()
    try:
        assert target_icon("aws")["logo"] == "brand/targets/aws.png" and target_icon("r2")["logo"] == ""
    finally:
        finders.get_finder.cache_clear()


def test_disabled_target_is_left_alone(fake):
    target(enabled=False)
    assert offsite.copy_all(service.create("manual")) == []
    offsite.catch_up()
    assert not fake.files


def _channel(**kw):
    project = Project.objects.create(name="P", slug="p")
    return Channel.objects.create(
        project=project, name="Operations", kind="email", recipients="ops@example.com", language="en", **kw
    )


def test_alert_once_per_day(fake):
    _channel(on_backup=True)
    fake.fail = "Server off"
    t, info = target(), service.create("manual")
    for _ in range(3):
        t.refresh_from_db()
        offsite.copy(t, info)
    assert len(mail.outbox) == 1
    assert mail.outbox[0].subject == "Tachyon: Backup not copied to “NAS”" and "Server off" in mail.outbox[0].body
    BackupTarget.objects.update(alerted_at=timezone.now() - timedelta(hours=25))
    t.refresh_from_db()
    offsite.copy(t, info)
    assert len(mail.outbox) == 2


def test_failed_backup_alerts_and_recovers(monkeypatch):
    _channel(on_backup=True)
    monkeypatch.setattr(service, "due", lambda: True)
    real = service.create

    def broken(*a, **k):
        raise service.BackupError("pg_dump broken")

    monkeypatch.setattr(service, "create", broken)
    for _ in range(2):
        with pytest.raises(service.BackupError):
            offsite.tick()
    assert len(mail.outbox) == 1 and "Automatic backup failed" in mail.outbox[0].subject
    assert problem_count() == 1 and BackupStatus.load().last_error == "pg_dump broken"
    monkeypatch.setattr(service, "create", real)
    offsite.tick()
    assert problem_count() == 0


def test_fetch_restores_file_and_rejects_foreign_content(fake, backup_dir):
    info = service.create("manual")
    data = info.path.read_bytes()
    t = target()
    offsite.copy(t, info)
    info.path.unlink()
    got = offsite.fetch(t, info.name)
    assert got.path.read_bytes() == data and (got.path.stat().st_mode & 0o777) == 0o600
    fake.files["tachyon-20260101-000000.tbk"] = b"not a backup"
    with pytest.raises(service.BackupError):
        offsite.fetch(t, "tachyon-20260101-000000.tbk")
    with pytest.raises(service.BackupError):
        offsite.fetch(t, "../../etc/passwd")
    assert sorted(p.name for p in backup_dir.iterdir()) == [info.name]


# Real protocols


class Store(BaseHTTPRequestHandler):
    """Just enough S3 and Azure: put, headers, get, delete, list"""

    def log_message(self, *a):
        pass

    def _reply(self, code, body=b"", **headers):
        self.send_response(code)
        headers.setdefault("Content_Length", str(len(body)))
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _handle(self):
        files, parts = self.server.files, urllib.parse.urlsplit(self.path)
        key, query = urllib.parse.unquote(parts.path), urllib.parse.parse_qs(parts.query)
        self.server.seen.append((self.command, self.path, self.headers.get("Authorization", "")))
        if self.command == "PUT":
            data = self.rfile.read(int(self.headers["Content-Length"]))
            assert b"aws-chunked" not in self.headers.get("Content-Encoding", "").encode()
            files[key] = data
            return self._reply(201 if "sig" in query else 200)
        if self.command == "DELETE":
            files.pop(key, None)
            return self._reply(202 if "sig" in query else 204)
        prefix = key.rstrip("/") + "/" + query.get("prefix", [""])[0]
        hits = [(k, len(v)) for k, v in files.items() if k.startswith(prefix)]
        cut = len(key.rstrip("/")) + 1
        if "comp" in query:
            row = "<Blob><Name>{}</Name><Properties><Content-Length>{}</Content-Length></Properties></Blob>"
            return self._reply(200, "".join(row.format(k[cut:], n) for k, n in hits).encode())
        if "list-type" in query:
            row = "<Contents><Key>{}</Key><Size>{}</Size></Contents>"
            rows = "".join(row.format(k[cut:], n) for k, n in hits)
            xml = f"<ListBucketResult><IsTruncated>false</IsTruncated>{rows}</ListBucketResult>"
            return self._reply(200, xml.encode(), Content_Type="application/xml")
        if key not in files:
            return self._reply(404)
        if self.command == "HEAD":
            return self._reply(200, Content_Length=str(len(files[key])))
        return self._reply(200, files[key])

    do_GET = do_PUT = do_HEAD = do_DELETE = _handle


@pytest.fixture
def store():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Store)
    server.files, server.seen = {}, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


def _roundtrip(t):
    info = service.create("manual")
    data = info.path.read_bytes()
    assert remote.check(t) == ""
    assert offsite.copy(t, info), BackupTarget.objects.get(pk=t.pk).last_error
    with remote.connect(t) as client:
        assert remote.backups_on(client) == {info.name: info.size}
    info.path.unlink()
    assert offsite.fetch(t, info.name).path.read_bytes() == data


def test_s3(store):
    url = f"http://127.0.0.1:{store.server_port}"
    _roundtrip(target("s3", endpoint=url, bucket="vault", access_key="AKIA", folder="a/b", region="eu-central-1"))
    assert all(k.startswith("/vault/a/b/tachyon-") for k in store.files)
    assert all("AWS4-HMAC-SHA256 Credential=AKIA/" in auth for _m, _p, auth in store.seen)
    assert not any("secret-at-target" in f"{p}{a}" for _m, p, a in store.seen)


def test_azure(store):
    sas = f"http://127.0.0.1:{store.server_port}/vault?sv=2024&sig=top-secret"
    t = target("azure", secret=sas, folder="a")
    _roundtrip(t)
    assert all(k.startswith("/vault/a/tachyon-") for k in store.files)
    store.files.clear()
    with pytest.raises(remote.TargetError) as err, remote.connect(t) as client:
        client.size("missing")
    assert "404" in str(err.value) and "top-secret" not in str(err.value)


class SshServer(paramiko.ServerInterface):
    def check_auth_password(self, username, password):
        good = (username, password) == ("backup", "secret-at-target")
        return paramiko.AUTH_SUCCESSFUL if good else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED


def _sftp_interface(root):
    def ok(fn):
        def run(*args):
            try:
                return fn(*args)
            except OSError as exc:
                return paramiko.SFTPServer.convert_errno(exc.errno)

        return run

    def attr(path):
        return paramiko.SFTPAttributes.from_stat(os.stat(path), os.path.basename(path))

    class Files(paramiko.SFTPServerInterface):
        def _p(self, path):
            return str(root) + self.canonicalize(path)

        def __getattribute__(self, name):
            value = super().__getattribute__(name)
            return ok(value) if name in ("stat", "open", "mkdir", "remove", "list_folder", "posix_rename") else value

        def stat(self, path):
            return attr(self._p(path))

        def mkdir(self, path, a):
            os.mkdir(self._p(path))
            return paramiko.SFTP_OK

        def remove(self, path):
            os.remove(self._p(path))
            return paramiko.SFTP_OK

        def posix_rename(self, old, new):
            os.replace(self._p(old), self._p(new))
            return paramiko.SFTP_OK

        def list_folder(self, path):
            return [attr(os.path.join(self._p(path), n)) for n in os.listdir(self._p(path))]

        def open(self, path, flags, a):
            fh = os.fdopen(os.open(self._p(path), flags, 0o600), "wb" if flags & os.O_WRONLY else "rb")
            handle = paramiko.SFTPHandle(flags)
            handle.readfile = handle.writefile = fh
            handle.stat = lambda: paramiko.SFTPAttributes.from_stat(os.fstat(fh.fileno()))
            return handle

    return Files


@pytest.fixture
def sshd(tmp_path):
    root = tmp_path / "nas"
    root.mkdir()
    key = paramiko.ECDSAKey.generate()
    listener = socket.create_server(("127.0.0.1", 0))
    sessions = []

    def serve():
        while True:
            try:
                sock, _addr = listener.accept()
            except OSError:
                return
            transport = paramiko.Transport(sock)
            sessions.append(transport)
            transport.add_server_key(key)
            transport.set_subsystem_handler("sftp", paramiko.SFTPServer, _sftp_interface(root))
            try:
                transport.start_server(server=SshServer())
            except (paramiko.SSHException, EOFError, OSError):
                continue

    threading.Thread(target=serve, daemon=True).start()
    yield listener.getsockname()[1], f"{key.get_name()} {key.get_base64()}", root
    listener.close()
    for s in sessions:
        s.close()


def test_sftp(sshd):
    port, host_key, root = sshd
    assert remote.fetch_host_key("127.0.0.1", port) == host_key
    t = target("sftp", host="127.0.0.1", port=port, login="backup", host_key=host_key, folder="/backups/tachyon")
    _roundtrip(t)
    assert [p.suffix for p in (root / "backups/tachyon").iterdir()] == [".tbk"]


def test_sftp_refuses_other_host_key_before_sending_the_password(sshd, monkeypatch):
    port, host_key, _root = sshd
    other = paramiko.ECDSAKey.generate()
    t = target("sftp", host="127.0.0.1", port=port, login="backup", host_key=f"{other.get_name()} {other.get_base64()}")
    sent = []
    monkeypatch.setattr(paramiko.Transport, "auth_password", lambda *a, **k: sent.append(a))
    with pytest.raises(remote.TargetError, match="host key"):
        remote.check(t)
    t.host_key = ""
    with pytest.raises(remote.TargetError, match="host key"):
        remote.check(t)
    assert not sent


def test_sftp_wrong_password(sshd):
    port, host_key, _root = sshd
    t = target("sftp", secret="wrong", host="127.0.0.1", port=port, login="backup", host_key=host_key)
    with pytest.raises(remote.TargetError, match="Sign-in refused"):
        remote.check(t)


# Pages

SMB = {"name": "NAS", "kind": "smb", "host": "nas.example.com", "share": "backup", "login": "target", "folder": "t",
       "keep": "30", "keep_months": "12", "enabled": "on"}  # fmt: skip


def test_only_admins(client, django_user_model):
    t = target()
    django_user_model.objects.create_user(username="ana", password=PW)
    client.login(username="ana", password=PW)
    for name in ("target_edit", "target_files"):
        assert client.get(reverse(f"backups:{name}", args=[t.pk])).status_code in (302, 403, 404)
    for name in ("target_delete", "target_check", "target_copy"):
        assert client.post(reverse(f"backups:{name}", args=[t.pk])).status_code in (302, 403, 404)
    assert BackupTarget.objects.count() == 1


def test_create_edit_and_secret_never_shown(client, admin, fake):
    r = client.post(reverse("backups:target_create"), {**SMB, "secret": " Password with edges "}, follow=True)
    t = BackupTarget.objects.get()
    assert r.status_code == 200 and "Connection to “NAS” works" in r.content.decode()
    assert t.reveal_secret() == " Password with edges " and b"Password with edges" not in bytes(t.ciphertext)
    page = client.get(reverse("backups:target_edit", args=[t.pk])).content.decode()
    assert "Password with edges" not in page
    # Without a new secret: changing the folder works, changing the server does not
    client.post(reverse("backups:target_edit", args=[t.pk]), {**SMB, "folder": "reload"})
    t.refresh_from_db()
    assert t.folder == "reload" and t.last_backup == "" and t.reveal_secret() == " Password with edges "
    r = client.post(reverse("backups:target_edit", args=[t.pk]), {**SMB, "host": "evil.example.com"})
    t.refresh_from_db()
    assert r.status_code == 200 and t.host == "nas.example.com"
    assert not AuditEvent.objects.filter(data__icontains="Password with edges").exists()


@pytest.mark.parametrize(
    "change,field",
    [
        ({"kind": "s3", "endpoint": "http://s3.example.com", "bucket": "b", "access_key": "a"}, "endpoint"),
        ({"kind": "s3", "endpoint": "https://s3.example.com/path", "bucket": "b", "access_key": "a"}, "endpoint"),
        ({"kind": "aws", "bucket": "b", "access_key": "a"}, "region"),
        ({"kind": "azure", "secret": "https://evil.example.com/c?sig=x"}, "secret"),
        ({"kind": "sftp", "secret": "-----BEGIN OPENSSH PRIVATE KEY-----\nx"}, "secret"),
        ({"kind": "sftp", "host_key": "nonsense"}, "host_key"),
        ({"folder": "../x"}, "folder"),
        ({"host": "a/b"}, "host"),
        ({"share": ""}, "share"),
    ],
)
def test_form_rejects(client, admin, settings, change, field):
    settings.TACHYON_ENV = "prod"
    r = client.post(reverse("backups:target_create"), {**SMB, "secret": "x", **change})
    assert r.status_code == 200 and field in r.context["form"].errors, r.context["form"].errors
    assert not BackupTarget.objects.exists()


def test_azure_url_is_shown_without_signature(client, admin, store):
    sas = f"http://127.0.0.1:{store.server_port}/vault?sv=2024&sig=top-secret"
    client.post(reverse("backups:target_create"), {**SMB, "kind": "azure", "secret": sas})
    page = client.get(reverse("backups:list")).content.decode()
    assert f"127.0.0.1:{store.server_port}/vault/t" in page and "top-secret" not in page


def test_manual_backup_copies_and_files_can_be_fetched(client, admin, fake):
    t = target()
    page = client.post(reverse("backups:create"), follow=True).content.decode()
    assert "Copied to “NAS”" in page and "Manual" in page
    name = next(iter(fake.files))
    service.delete(name)
    assert name in client.get(reverse("backups:target_files", args=[t.pk])).content.decode()
    client.post(reverse("backups:target_fetch", args=[t.pk, name]))
    assert service.get(name)
    copy_url = reverse("backups:target_copy", args=[t.pk])
    client.post(copy_url)
    count = len(fake.files)
    page = client.post(copy_url, follow=True).content.decode()
    assert "was already on “NAS”" in page and len(fake.files) == count
    t.refresh_from_db()
    assert t.stored == count
    page = client.get(reverse("backups:list")).content.decode()
    assert "Up to date" in page and copy_url not in page
    fake.fail = "Server off"
    assert "Server off" in client.get(reverse("backups:target_files", args=[t.pk])).content.decode()
    page = client.post(reverse("backups:target_copy", args=[t.pk]), follow=True).content.decode()
    assert "Not copied to “NAS”: Server off" in page and "1 problem with backups" in page
    client.post(reverse("backups:target_delete", args=[t.pk]))
    assert not BackupTarget.objects.exists() and fake.files


def test_backup_event_only_for_admins(client, admin, django_user_model):
    channel = _channel(on_backup=True, on_failure=False, on_drift=False, on_alert=False)
    url = reverse("notifications:edit", args=["p", channel.pk])
    assert 'name="on_backup"' in client.get(url).content.decode()
    owner = django_user_model.objects.create_user(username="ana", password=PW)
    channel.project.memberships.create(user=owner, role="owner")
    client.login(username="ana", password=PW)
    assert 'name="on_backup"' not in client.get(url).content.decode()
    data = {"name": "New", "kind": "email", "recipients": "a@example.com", "language": "de", "enabled": "on"}
    client.post(url, data)
    channel.refresh_from_db()
    assert channel.name == "New" and channel.on_backup


def test_metrics():
    from tachyon.metrics import collect

    target()
    service.create("manual")
    BackupTarget.objects.update(last_error="x")
    text = collect()
    assert "tachyon_backup_ok 1" in text and 'tachyon_backup_copy_ok{target="NAS"} 0' in text
    assert "tachyon_backup_last_success_seconds 0" not in text


def test_fingerprint_like_ssh_keygen():
    blob = base64.b64encode(b"x" * 40).decode()
    assert remote.fingerprint(f"ssh-ed25519 {blob}").startswith("SHA256:")
    assert remote.fingerprint("nonsense") == ""


def test_choose_where_the_backup_goes(client, admin, fake):
    for name in ("A", "B"):
        client.post(reverse("backups:target_create"), {**SMB, "name": name, "secret": "pw"})
    a, b = BackupTarget.objects.order_by("name")
    assert 'id="backup-dialog"' in client.get(reverse("backups:list")).content.decode()
    client.post(reverse("backups:create"), {"choose": "1", "to": [a.pk]})
    a.refresh_from_db()
    b.refresh_from_db()
    newest = service.list_backups()[0].name
    assert a.last_backup == newest and (b.last_backup, b.skipped) == ("", newest)
    assert "Left out" in client.get(reverse("backups:list")).content.decode()
    offsite.catch_up()  # the follow-up run respects the choice
    b.refresh_from_db()
    assert b.last_backup == ""
    offsite.copy_all(service.list_backups()[0])  # an automatic backup goes to all of them again
    b.refresh_from_db()
    assert (b.last_backup, b.skipped) == (newest, "")
