"""Verbindung zu den Backup-Zielen: S3 (AWS, R2, kompatible), Azure Blob, SFTP und SMB

Jede Klasse kann vier Dinge: ablegen, auflisten, holen und löschen. Dateien, die nicht wie ein Tachyon-Backup heissen,
werden nie aufgelistet und nie gelöscht. Hochgeladen wird unter einem vorläufigen Namen (SFTP, SMB), damit am Ziel nie
eine halbe Datei wie ein fertiges Backup aussieht
"""

import base64
import contextlib
import hashlib
import io
import posixpath
import re
import socket
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from django.conf import settings
from django.utils.translation import gettext as _

from backups.models import BackupTarget
from backups.service import NAME_RE

CONNECT = 15
TRANSFER = 300
CHUNK = 1024 * 1024
CHECK_NAME = "tachyon-check.tmp"


class TargetError(Exception):
    pass


class S3:
    def __init__(self, t: BackupTarget, secret: str, tmp: Path):
        import boto3
        from botocore.config import Config

        verify: str | bool = True
        if t.ca_pem:
            ca = tmp / "ca.pem"
            ca.write_text(t.ca_pem, encoding="utf-8")
            verify = str(ca)
        aws = t.kind == BackupTarget.Kind.AWS
        # Nicht jeder kompatible Speicher versteht die neuen Prüfsummen von AWS
        sums = "when_supported" if aws else "when_required"
        self.s3 = boto3.session.Session().client(
            "s3",
            endpoint_url=None if aws else t.endpoint,
            region_name=t.region or ("auto" if t.kind == BackupTarget.Kind.R2 else "us-east-1"),
            aws_access_key_id=t.access_key,
            aws_secret_access_key=secret,
            verify=verify,
            config=Config(
                signature_version="s3v4",
                connect_timeout=CONNECT,
                read_timeout=60,
                retries={"max_attempts": 3},
                request_checksum_calculation=sums,
                response_checksum_validation=sums,
                s3={"addressing_style": "virtual" if aws else "path"},
            ),
        )
        self.bucket, self.prefix = t.bucket, t.folder.strip("/") + "/" if t.folder.strip("/") else ""

    def put(self, path: Path, name: str) -> None:
        from boto3.s3.transfer import TransferConfig

        self.s3.upload_file(str(path), self.bucket, self.prefix + name, Config=TransferConfig(use_threads=False))

    def size(self, name: str) -> int:
        return self.s3.head_object(Bucket=self.bucket, Key=self.prefix + name)["ContentLength"]

    def list(self) -> dict[str, int]:
        pages = self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=self.prefix + "tachyon-")
        return {o["Key"][len(self.prefix) :]: o["Size"] for p in pages for o in p.get("Contents", [])}

    def get(self, name: str, dest: Path) -> None:
        body = self.s3.get_object(Bucket=self.bucket, Key=self.prefix + name)["Body"]
        with dest.open("wb") as fh:
            for chunk in body.iter_chunks(CHUNK):
                fh.write(chunk)

    def delete(self, name: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=self.prefix + name)

    def close(self) -> None:
        self.s3.close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Azure:
    """Azure Blob Storage mit einer SAS-URL des Containers. Die URL ist das Geheimnis, sie steht nie in Meldungen"""

    def __init__(self, t: BackupTarget, secret: str, tmp: Path):
        validate_sas(secret)
        parts = urllib.parse.urlsplit(secret)
        self.base, self.sas = f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}", parts.query
        self.prefix = t.folder.strip("/") + "/" if t.folder.strip("/") else ""
        self.opener = urllib.request.build_opener(_NoRedirect)

    def _call(self, method: str, name: str = "", query: str = "", data=None, headers=None):
        url = self.base + ("/" + urllib.parse.quote(self.prefix + name) if name else "")
        req = urllib.request.Request(  # noqa: S310 (Schema geprüft in validate_sas)
            f"{url}?{query}{'&' if query else ''}{self.sas}",
            data=data,
            method=method,
            headers={"x-ms-version": "2024-11-04", **(headers or {})},
        )
        try:
            return self.opener.open(req, timeout=TRANSFER)  # nosec B310
        except urllib.error.HTTPError as exc:
            code = exc.headers.get("x-ms-error-code") or exc.reason
            raise TargetError(f"Azure: HTTP {exc.code} {code}") from None

    def put(self, path: Path, name: str) -> None:
        with path.open("rb") as fh:
            size = path.stat().st_size
            head = {
                "x-ms-blob-type": "BlockBlob",
                "Content-Length": str(size),
                "Content-Type": "application/octet-stream",
            }
            self._call("PUT", name, data=fh, headers=head).close()

    def size(self, name: str) -> int:
        with self._call("HEAD", name) as resp:
            return int(resp.headers["Content-Length"])

    def list(self) -> dict[str, int]:
        out, marker = {}, ""
        while True:
            query = {"restype": "container", "comp": "list", "prefix": self.prefix + "tachyon-", "marker": marker}
            with self._call("GET", query=urllib.parse.urlencode(query)) as resp:
                xml = resp.read(20 * CHUNK).decode()
            for blob in re.findall(r"<Blob>.*?</Blob>", xml, re.S):
                name = re.search(r"<Name>([^<]*)</Name>", blob)
                size = re.search(r"<Content-Length>(\d+)</Content-Length>", blob)
                if name and size:
                    out[name[1][len(self.prefix) :]] = int(size[1])
            more = re.search(r"<NextMarker>([^<]+)</NextMarker>", xml)
            if not more:
                return out
            marker = more[1]

    def get(self, name: str, dest: Path) -> None:
        with self._call("GET", name) as resp, dest.open("wb") as fh:
            while chunk := resp.read(CHUNK):
                fh.write(chunk)

    def delete(self, name: str) -> None:
        self._call("DELETE", name).close()

    def close(self) -> None:
        pass


def validate_sas(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    local = settings.TACHYON_ENV != "prod" and parts.hostname in ("localhost", "127.0.0.1")
    if not local and (parts.scheme != "https" or not re.search(r"\.blob\.core\.[a-z.]+$", parts.hostname or "")):
        raise TargetError(_("SAS-URL wie https://KONTO.blob.core.windows.net/CONTAINER?sv=…"))
    if not parts.path.strip("/") or "sig=" not in parts.query:
        raise TargetError(_("SAS-URL wie https://KONTO.blob.core.windows.net/CONTAINER?sv=…"))


def _ssh(host: str, port: int, key_type: str = ""):
    import paramiko

    transport = paramiko.Transport(socket.create_connection((host, port), CONNECT))
    transport.banner_timeout = transport.auth_timeout = CONNECT
    if key_type:
        # Nur den hinterlegten Schlüsseltyp verlangen, sonst schickt der Server vielleicht einen anderen
        types = ("rsa-sha2-512", "rsa-sha2-256") if key_type == "ssh-rsa" else (key_type,)
        transport.get_security_options().key_types = types
    try:
        transport.start_client(timeout=CONNECT)
    except BaseException:
        transport.close()
        raise
    return transport


def fetch_host_key(host: str, port: int | None) -> str:
    """Host-Key des Servers, wie er ihn beim Verbinden zeigt. Zum ersten Speichern, der Fingerprint wird angezeigt"""
    try:
        transport = _ssh(host, port or 22)
    except Exception as exc:  # noqa: BLE001
        raise TargetError(_text(exc)) from exc
    try:
        key = transport.get_remote_server_key()
        return f"{key.get_name()} {key.get_base64()}"
    finally:
        transport.close()


def fingerprint(host_key: str) -> str:
    """Wie ssh-keygen -l. Leer, wenn der Text kein Schlüssel ist"""
    parts = host_key.split()
    try:
        blob = base64.b64decode(parts[1], validate=True)
    except (IndexError, ValueError):
        return ""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def load_private_key(text: str):
    import paramiko

    text = text.replace("\r\n", "\n").strip() + "\n"
    for cls in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
        try:
            return cls.from_private_key(io.StringIO(text))
        except paramiko.PasswordRequiredException:
            raise TargetError(_("Schlüssel mit Passphrase werden nicht unterstützt")) from None
        except Exception:  # noqa: BLE001, S112  # nosec B112 (anderer Schlüsseltyp)
            continue
    raise TargetError(_("Privater SSH-Schlüssel nicht lesbar"))


class SFTP:
    def __init__(self, t: BackupTarget, secret: str, tmp: Path):
        import paramiko

        want = t.host_key.split()[:2]
        if len(want) != 2:
            raise TargetError(_("Kein SSH-Host-Key hinterlegt"))
        self.ssh = _ssh(t.host, t.port or 22, want[0])
        try:
            got = self.ssh.get_remote_server_key()
            if [got.get_name(), got.get_base64()] != want:
                raise TargetError(_("Der SSH-Host-Key des Servers hat sich geändert, Verbindung abgebrochen"))
            if "PRIVATE KEY-----" in secret:
                self.ssh.auth_publickey(t.login, load_private_key(secret))
            else:
                self.ssh.auth_password(t.login, secret)
            self.sftp = paramiko.SFTPClient.from_transport(self.ssh)
            self.sftp.get_channel().settimeout(TRANSFER)
            self.dir = t.folder.rstrip("/") or ("/" if t.folder.startswith("/") else ".")
            self._mkdirs()
        except BaseException:
            self.ssh.close()
            raise

    def _mkdirs(self) -> None:
        done = "/" if self.dir.startswith("/") else ""
        for part in [p for p in self.dir.split("/") if p and p != "."]:
            done = posixpath.join(done, part)
            try:
                self.sftp.stat(done)
            except FileNotFoundError:
                self.sftp.mkdir(done, 0o700)

    def _p(self, name: str) -> str:
        return posixpath.join(self.dir, name)

    def put(self, path: Path, name: str) -> None:
        self.sftp.put(str(path), self._p(name + ".part"))
        try:
            self.sftp.posix_rename(self._p(name + ".part"), self._p(name))
        except OSError:  # Server ohne diese Erweiterung: vorhandene Datei zuerst entfernen
            with contextlib.suppress(OSError):
                self.sftp.remove(self._p(name))
            self.sftp.rename(self._p(name + ".part"), self._p(name))

    def size(self, name: str) -> int:
        return self.sftp.stat(self._p(name)).st_size or 0

    def list(self) -> dict[str, int]:
        return {a.filename: a.st_size or 0 for a in self.sftp.listdir_attr(self.dir)}

    def get(self, name: str, dest: Path) -> None:
        self.sftp.get(self._p(name), str(dest))

    def delete(self, name: str) -> None:
        self.sftp.remove(self._p(name))

    def close(self) -> None:
        self.ssh.close()


class SMB:
    def __init__(self, t: BackupTarget, secret: str, tmp: Path):
        import smbclient

        self.c = smbclient
        self.cache: dict = {}
        self.kw = {"port": t.port or 445, "connection_cache": self.cache}
        smbclient.register_session(t.host, username=t.login, password=secret, connection_timeout=CONNECT, **self.kw)
        self.dir = "\\\\" + "\\".join([t.host, t.share, *[p for p in t.folder.replace("\\", "/").split("/") if p]])
        try:
            if t.folder.strip("/\\"):
                smbclient.makedirs(self.dir, exist_ok=True, **self.kw)
        except BaseException:
            self.close()
            raise

    def _p(self, name: str) -> str:
        return f"{self.dir}\\{name}"

    def put(self, path: Path, name: str) -> None:
        with path.open("rb") as src, self.c.open_file(self._p(name + ".part"), mode="wb", **self.kw) as dst:
            while chunk := src.read(CHUNK):
                dst.write(chunk)
        self.c.replace(self._p(name + ".part"), self._p(name), **self.kw)

    def size(self, name: str) -> int:
        return self.c.stat(self._p(name), **self.kw).st_size

    def list(self) -> dict[str, int]:
        found = self.c.scandir(self.dir, search_pattern="tachyon-*", **self.kw)
        return {e.name: e.smb_info.end_of_file for e in found if e.is_file()}

    def get(self, name: str, dest: Path) -> None:
        with self.c.open_file(self._p(name), mode="rb", **self.kw) as src, dest.open("wb") as fh:
            while chunk := src.read(CHUNK):
                fh.write(chunk)

    def delete(self, name: str) -> None:
        self.c.remove(self._p(name), **self.kw)

    def close(self) -> None:
        self.c.reset_connection_cache(fail_on_error=False, connection_cache=self.cache)


CLIENTS = {
    BackupTarget.Kind.AWS: S3, BackupTarget.Kind.R2: S3, BackupTarget.Kind.S3: S3,
    BackupTarget.Kind.AZURE: Azure, BackupTarget.Kind.SFTP: SFTP, BackupTarget.Kind.SMB: SMB,
}  # fmt: skip


def _text(exc: Exception) -> str:
    """Kurze Meldung für Oberfläche und Benachrichtigung"""
    if isinstance(exc, TargetError):
        return str(exc)
    if isinstance(exc, (TimeoutError, socket.gaierror, ConnectionRefusedError)):
        return _("Server nicht erreichbar: %(err)s") % {"err": exc.strerror or type(exc).__name__}
    kind = type(exc).__name__
    if kind in ("LogonFailure", "AuthenticationException", "BadAuthenticationType"):
        return _("Anmeldung abgelehnt: Benutzer, Passwort oder Schlüssel stimmt nicht")
    if kind in ("EndpointConnectionError", "ConnectTimeoutError") or "Failed to connect" in str(exc):
        return _("Server nicht erreichbar: %(err)s") % {"err": str(exc)[:200]}
    code = getattr(exc.__context__ or exc, "response", None) or getattr(exc, "response", None)
    if isinstance(code, dict) and "Error" in code:  # botocore: kurze Meldung ohne Pfade
        return "S3: {Code} {Message}".format_map({"Code": "", "Message": "", **code["Error"]})[:400]
    reason = getattr(exc, "reason", None)
    return f"{type(exc).__name__}: {reason or exc}".strip()[:400]


@contextlib.contextmanager
def connect(t: BackupTarget):
    """Verbindung zum Ziel. Jeder Fehler der Bibliotheken wird zu TargetError mit kurzer Meldung"""
    try:
        with tempfile.TemporaryDirectory(prefix="tachyon-target-") as tmp:
            client = CLIENTS[BackupTarget.Kind(t.kind)](t, t.reveal_secret(), Path(tmp))
            try:
                yield client
            finally:
                with contextlib.suppress(Exception):
                    client.close()
    except TargetError:
        raise
    except Exception as exc:  # noqa: BLE001 (vier Bibliotheken mit je eigenen Fehlern)
        raise TargetError(_text(exc)) from exc


def backups_on(client) -> dict[str, int]:
    """Nur Tachyon-Backups, die neusten zuerst"""
    return dict(sorted(((n, s) for n, s in client.list().items() if NAME_RE.fullmatch(n)), reverse=True))


def remove_leftovers(client, newest: str) -> None:
    """Halbe Dateien von abgebrochenen Übertragungen (SFTP, SMB), aber nie eine, die gerade erst entsteht"""
    for name in client.list():
        if name.endswith(".part") and NAME_RE.fullmatch(name[:-5]) and name[:-5] < newest:
            client.delete(name)


def check(t: BackupTarget) -> str:
    """Schreibt, liest und löscht eine kleine Datei. Rückgabe: Hinweis, wenn nur das Löschen nicht erlaubt ist"""
    with connect(t) as client, tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "a"
        src.write_bytes(b"tachyon")
        client.put(src, CHECK_NAME)
        if client.size(CHECK_NAME) != 7:
            raise TargetError(_("Die Datei kam unvollständig an"))
        client.list()
        client.get(CHECK_NAME, Path(tmp) / "b")
        if (Path(tmp) / "b").read_bytes() != b"tachyon":
            raise TargetError(_("Die Datei kam unvollständig an"))
        try:
            client.delete(CHECK_NAME)
        except Exception:  # noqa: BLE001
            return _("Löschen ist am Ziel nicht erlaubt, alte Backups bleiben dort liegen")
    return ""
