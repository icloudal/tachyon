"""Symbol eines Projekts: Anfangsbuchstaben, eines aus der Auswahl oder ein eigenes Bild

Das Bild verkleinert der Browser auf ein kleines PNG (static/js/tachyon.js). Hier wird nur geprüft, was ankommt: so
braucht Tachyon keine Bildbibliothek und öffnet keine fremden Formate."""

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
KEEP = (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND")  # ohne Metadaten wie Ort oder Programm


def read_image(text: str) -> bytes:
    """Geprüftes PNG aus dem Formular, ohne Metadaten"""
    try:
        if not text.startswith(PREFIX) or len(text) > MAX_BYTES * 4 // 3 + len(PREFIX) + 4:
            raise ValueError
        return _clean(base64.b64decode(text[len(PREFIX) :], validate=True))
    except (ValueError, binascii.Error, struct.error) as exc:
        raise ValidationError(_("Das Bild konnte nicht gelesen werden")) from exc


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
    """Wert für Project.icon. Ändert sich mit dem Bild, darum darf der Browser es behalten"""
    return "img-" + hashlib.sha256(png).hexdigest()[:12]
