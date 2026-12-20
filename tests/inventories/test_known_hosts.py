import pytest
from django.core.exceptions import ValidationError

from inventories.known_hosts import validate_known_hosts

KEY = "AAAAC3NzaC1lZDI1NTE5AAAAIOmsfSCJPwejQSuGzmLdMw0XjEM/aOp+q7X6X1HhU+7l"


@pytest.mark.parametrize(
    "text",
    [
        "",
        f"192.168.1.11 ssh-ed25519 {KEY}",
        f"[srv.example.org]:2222 ssh-ed25519 {KEY}\n# Kommentar\n\nweb1,10.0.0.5 ssh-ed25519 {KEY} kommentar",
        f"|1|c2FsdA==|aGFzaA== ssh-ed25519 {KEY}",
        f"@cert-authority *.example.org ssh-ed25519 {KEY}",
        f"db ecdsa-sha2-nistp256 {KEY}",
    ],
)
def test_valid_known_hosts(text):
    validate_known_hosts(text)


def test_user_public_key_is_explained():
    with pytest.raises(ValidationError) as exc:
        validate_known_hosts(f"ssh-ed25519 {KEY} acceso-servidores")
    msg = " ".join(exc.value.messages)
    assert "Zeile 1" in msg and "öffentlicher Benutzer-Schlüssel" in msg and "ssh-keyscan" in msg


@pytest.mark.parametrize(
    "text,part",
    [
        ("nur-ein-wort", "Zeile 1"),
        (f"host ssh-ed25519 {KEY}\nhost foo-type {KEY}", "Zeile 2"),
        ("host ssh-ed25519 kein*base64", "Zeile 1"),
    ],
)
def test_invalid_known_hosts(text, part):
    with pytest.raises(ValidationError) as exc:
        validate_known_hosts(text)
    assert part in " ".join(exc.value.messages)
