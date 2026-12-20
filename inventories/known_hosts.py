"""Prüfung von known_hosts-Zeilen (Format laut sshd(8), Abschnitt SSH_KNOWN_HOSTS FILE FORMAT)

Häufiger Fehler: der öffentliche Benutzer-Schlüssel (id_ed25519.pub) wird eingefügt. Der beginnt mit dem Schlüsseltyp,
eine known_hosts-Zeile dagegen mit Hostnamen oder IP
"""

import base64
import binascii

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

KEY_TYPES = {
    "ssh-ed25519",
    "ssh-rsa",
    "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com",
    "sk-ecdsa-sha2-nistp256@openssh.com",
    "ssh-dss",
}
MARKERS = {"@cert-authority", "@revoked"}


def _key_ok(blob: str) -> bool:
    try:
        base64.b64decode(blob, validate=True)
    except (binascii.Error, ValueError):
        return False
    return True


def validate_known_hosts(text: str) -> None:
    errors = []
    for n, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if fields[0] in MARKERS:
            fields = fields[1:]
        if fields and fields[0] in KEY_TYPES:
            errors.append(
                _(
                    "Zeile %(n)s: das ist ein öffentlicher Benutzer-Schlüssel (z. B. aus id_ed25519.pub), kein "
                    "Host-Key. Eine known_hosts-Zeile beginnt mit Hostname oder IP. Host-Key holen mit "
                    "«ssh-keyscan -t ed25519 HOST» oder hier mit «SSH-Host-Keys scannen»"
                )
                % {"n": n}
            )
        elif len(fields) < 3:
            errors.append(_("Zeile %(n)s: erwartet «HOST SCHLÜSSELTYP SCHLÜSSEL»") % {"n": n})
        elif fields[1] not in KEY_TYPES:
            errors.append(_("Zeile %(n)s: unbekannter Schlüsseltyp %(type)s") % {"n": n, "type": fields[1][:40]})
        elif not _key_ok(fields[2]):
            errors.append(_("Zeile %(n)s: Schlüssel ist kein gültiges Base64") % {"n": n})
    if errors:
        raise ValidationError(errors)
