"""Encryption of credentials with AES-256-GCM

Keys come from TACHYON_ENCRYPTION_KEYS ("id:base64,id2:base64"), never from the database. The first key encrypts,
all of them decrypt (rotation). Storage: 12 bytes nonce + ciphertext with tag. The AAD binds the ciphertext to
exactly one record, copying it to another record fails"""

import base64
import binascii
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext

NONCE_BYTES = 12


class CredentialKeyError(Exception):
    pass


def parse_keys(raw: str) -> dict[str, bytes]:
    keys: dict[str, bytes] = {}
    for part in [p.strip() for p in (raw or "").split(",") if p.strip()]:
        kid, sep, b64 = part.partition(":")
        if not sep or not kid.strip():
            raise ImproperlyConfigured("TACHYON_ENCRYPTION_KEYS: expected format id:base64")
        try:
            key = base64.b64decode(b64.strip(), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ImproperlyConfigured(f"TACHYON_ENCRYPTION_KEYS: key {kid} is not Base64") from exc
        if len(key) != 32:
            raise ImproperlyConfigured(f"TACHYON_ENCRYPTION_KEYS: key {kid} must be 32 bytes long")
        if kid in keys:
            raise ImproperlyConfigured(f"TACHYON_ENCRYPTION_KEYS: duplicate key {kid}")
        keys[kid.strip()] = key
    if not keys:
        raise ImproperlyConfigured("TACHYON_ENCRYPTION_KEYS: no key given")
    return keys


def _keys() -> dict[str, bytes]:
    from django.conf import settings

    return parse_keys(settings.TACHYON_ENCRYPTION_KEYS)


def encrypt(plaintext: bytes, *, aad: bytes) -> tuple[str, bytes]:
    keys = _keys()
    kid = next(iter(keys))
    nonce = os.urandom(NONCE_BYTES)
    return kid, nonce + AESGCM(keys[kid]).encrypt(nonce, plaintext, aad)


def decrypt(key_id: str, blob: bytes, *, aad: bytes) -> bytes:
    keys = _keys()
    if key_id not in keys:
        raise CredentialKeyError(gettext("Key %(kid)s is missing in TACHYON_ENCRYPTION_KEYS") % {"kid": key_id})
    blob = bytes(blob)
    return AESGCM(keys[key_id]).decrypt(blob[:NONCE_BYTES], blob[NONCE_BYTES:], aad)
