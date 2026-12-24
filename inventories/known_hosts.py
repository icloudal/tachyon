"""Check of known_hosts lines (format according to sshd(8), section SSH_KNOWN_HOSTS FILE FORMAT)

Common mistake: the public user key (id_ed25519.pub) is pasted. It starts with the key type, a known_hosts line
starts with host names or an IP"""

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
                    "Line %(n)s: this is a public user key (e.g. from id_ed25519.pub), not a host key. A "
                    "known_hosts line starts with a host name or IP. Get the host key with “ssh-keyscan -t "
                    "ed25519 HOST” or here with “Scan host keys”"
                )
                % {"n": n}
            )
        elif len(fields) < 3:
            errors.append(_("Line %(n)s: expected “HOST KEYTYPE KEY”") % {"n": n})
        elif fields[1] not in KEY_TYPES:
            errors.append(_("Line %(n)s: unknown key type %(type)s") % {"n": n, "type": fields[1][:40]})
        elif not _key_ok(fields[2]):
            errors.append(_("Line %(n)s: key is not valid Base64") % {"n": n})
    if errors:
        raise ValidationError(errors)
