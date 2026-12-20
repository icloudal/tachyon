import base64

import pytest
from cryptography.exceptions import InvalidTag
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings

from credentials.crypto import CredentialKeyError, decrypt, encrypt, parse_keys


def keys(*pairs):
    return ",".join(f"{i}:{base64.b64encode(bytes([b]) * 32).decode()}" for i, b in pairs)


def test_roundtrip():
    kid, blob = encrypt(b"geheim", aad=b"credential:1:1")
    assert kid == "k1"
    assert b"geheim" not in blob
    assert decrypt(kid, blob, aad=b"credential:1:1") == b"geheim"


def test_nonce_differs():
    assert encrypt(b"x", aad=b"a")[1] != encrypt(b"x", aad=b"a")[1]


def test_other_aad_fails():
    kid, blob = encrypt(b"geheim", aad=b"credential:1:1")
    with pytest.raises(InvalidTag):
        decrypt(kid, blob, aad=b"credential:2:1")


def test_tampered_fails():
    kid, blob = encrypt(b"geheim", aad=b"a")
    bad = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(InvalidTag):
        decrypt(kid, bad, aad=b"a")


def test_unknown_key_id():
    with pytest.raises(CredentialKeyError, match="Schlüssel k9 fehlt"):
        decrypt("k9", b"\x00" * 40, aad=b"a")


def test_rotation():
    with override_settings(TACHYON_ENCRYPTION_KEYS=keys(("old", 3))):
        kid, blob = encrypt(b"alt", aad=b"a")
    with override_settings(TACHYON_ENCRYPTION_KEYS=keys(("new", 4), ("old", 3))):
        assert decrypt(kid, blob, aad=b"a") == b"alt"
        assert encrypt(b"neu", aad=b"a")[0] == "new"


@pytest.mark.parametrize(
    "bad",
    ["", "k1", "k1:", "k1:abc", "k1:" + base64.b64encode(b"x" * 16).decode(), keys(("k1", 1)) + "," + keys(("k1", 2))],
)
def test_parse_keys_rejects(bad):
    with pytest.raises(ImproperlyConfigured):
        parse_keys(bad)


def test_config_rejects_bad_key():
    from tachyon.config import load
    from tests.test_settings import PROD

    with pytest.raises(ImproperlyConfigured):
        load({**PROD, "TACHYON_ENCRYPTION_KEYS": "k1:kurz"})
