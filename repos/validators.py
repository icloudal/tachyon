"""Prüfung von Git-Adressen

Erlaubt sind nur https:// und SSH (ssh://... oder git@host:pfad). Alles, was git als Option oder als
Transport-Helfer deuten könnte (file://, ext::, führendes «-», Leerzeichen, Zugangsdaten in der URL), wird abgelehnt
"""

import re
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from systemconfig import runtime

_HOST = r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?"
_SCP = re.compile(rf"^(?P<user>[A-Za-z0-9._-]+)@(?P<host>{_HOST}):(?P<path>[A-Za-z0-9._~/%-]+)$")
_PATH = re.compile(r"^/[A-Za-z0-9._~/%-]+$")
_BRANCH = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)[A-Za-z0-9._/-]{1,200}(?<![./])$")


def _fail(msg: str):
    raise ValidationError(msg)


def git_host(url: str) -> str:
    m = _SCP.match(url)
    if m:
        return m.group("host").lower()
    return (urlsplit(url).hostname or "").lower()


def validate_git_url(url: str) -> None:
    url = url or ""
    if not url or url != url.strip() or any(c.isspace() for c in url) or url.startswith("-"):
        _fail(_("Ungültige Git-Adresse"))
    m = _SCP.match(url)
    if m:
        if m.group("user").startswith("-") or m.group("path").startswith("-"):
            _fail(_("Ungültige Git-Adresse"))
    else:
        parts = urlsplit(url)
        if parts.scheme not in ("https", "ssh"):
            _fail(_("Nur https:// oder SSH-Adressen sind erlaubt"))
        if not parts.hostname or not re.fullmatch(_HOST, parts.hostname) or parts.hostname.startswith("-"):
            _fail(_("Ungültiger Host in der Git-Adresse"))
        if parts.password or (parts.scheme == "https" and parts.username):
            _fail(_("Credentials gehören nicht in die URL, bitte als Credential anlegen"))
        if not _PATH.match(parts.path or "") or parts.query or parts.fragment:
            _fail(_("Ungültiger Pfad in der Git-Adresse"))
    allowed = [h.lower() for h in runtime.get().git_allowed_hosts]
    if allowed and git_host(url) not in allowed:
        _fail(_("Host %(host)s ist nicht freigegeben") % {"host": git_host(url)})


def is_ssh_url(url: str) -> bool:
    return bool(_SCP.match(url)) or urlsplit(url).scheme == "ssh"


def validate_branch(name: str) -> None:
    if not _BRANCH.match(name or ""):
        _fail(_("Ungültiger Branch-Name"))
