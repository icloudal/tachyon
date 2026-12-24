"""Icon of a project: initials, one from the selection or an own picture

The browser reduces the picture to a small PNG (static/js/tachyon.js). Here only what arrives is checked: that way
Tachyon needs no image library and opens no foreign formats."""

import base64
import binascii
import hashlib
import struct
import zlib

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

SYMBOLS = (
    *("terminal", "window", "server", "monitor", "database", "network"),
    *("cloud", "globe", "shield", "lock", "box", "git"),
)
PREFIX = "data:image/png;base64,"
MAX_BYTES, MAX_SIDE = 200 * 1024, 256
SIGNATURE = b"\x89PNG\r\n\x1a\n"
KEEP = (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND")  # without metadata such as location or program


def read_image(text: str) -> bytes:
    """Checked PNG from the form, without metadata"""
    try:
        if not text.startswith(PREFIX) or len(text) > MAX_BYTES * 4 // 3 + len(PREFIX) + 4:
            raise ValueError
        return _clean(base64.b64decode(text[len(PREFIX) :], validate=True))
    except (ValueError, binascii.Error, struct.error) as exc:
        raise ValidationError(_("The picture could not be read")) from exc


def _clean(raw: bytes) -> bytes:
    if not raw.startswith(SIGNATURE):
        raise ValueError
    out, at, names = [SIGNATURE], len(SIGNATURE), []
    while at < len(raw) and (not names or names[-1] != b"IEND"):
        size, name = struct.unpack(">I4s", raw[at : at + 8])
        end = at + 12 + size
        body = raw[at + 8 : end - 4]
        if end > len(raw) or struct.unpack(">I", raw[end - 4 : end])[0] != zlib.crc32(name + body):
            raise ValueError
        if name in KEEP:
            out.append(raw[at:end])
            names.append(name)
        at = end
    if len(names) < 3 or names[0] != b"IHDR" or names[-1] != b"IEND" or b"IDAT" not in names:
        raise ValueError
    if not all(0 < side <= MAX_SIDE for side in struct.unpack(">II", out[1][8:16])):
        raise ValueError
    return b"".join(out)


def key(png: bytes) -> str:
    """Value for Project.icon. Changes with the picture, so the browser may keep it"""
    return "img-" + hashlib.sha256(png).hexdigest()[:12]
