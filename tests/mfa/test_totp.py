import time

import pyotp
import pytest
from cryptography.exceptions import InvalidTag

from mfa import service
from mfa.models import RecoveryCode, TotpDevice


def enrolled(user) -> str:
    secret = service.start_totp(user)
    assert service.confirm_totp(user, pyotp.TOTP(secret).now())
    # wie eine ältere Anmeldung: der nächste Code darf wieder gelten
    TotpDevice.objects.filter(user=user).update(last_timecode=0)
    return secret


def test_secret_encrypted_and_bound_to_user(ana, django_user_model):
    secret = service.start_totp(ana)
    dev = TotpDevice.objects.get(user=ana)
    assert secret.encode() not in bytes(dev.pending_ciphertext)
    assert dev.pending_secret() == secret and len(secret) >= 32
    other = django_user_model.objects.create_user(username="bob", password="x" * 20)
    copy = TotpDevice(user=other, pending_key_id=dev.pending_key_id, pending_ciphertext=dev.pending_ciphertext)
    with pytest.raises(InvalidTag):
        copy.pending_secret()


def test_unconfirmed_device_is_no_factor(ana):
    service.start_totp(ana)
    assert not service.has_factor(ana)


def test_code_valid_once(ana):
    secret = enrolled(ana)
    code = pyotp.TOTP(secret).now()
    assert service.verify_totp(ana, code)
    assert not service.verify_totp(ana, code)


def test_previous_step_ok_two_steps_not(ana):
    secret = enrolled(ana)
    totp = pyotp.TOTP(secret)
    assert not service.verify_totp(ana, totp.at(time.time() - 90))
    assert service.verify_totp(ana, totp.at(time.time() - 30))


def test_garbage_rejected(ana):
    enrolled(ana)
    for bad in ("", "12345", "1234567", "abcdef", "１２３４５６", None):
        assert not service.verify_totp(ana, bad)


def test_confirm_needs_valid_code_and_keeps_old_secret_until_then(ana):
    old = enrolled(ana)
    new = service.start_totp(ana)
    assert not service.confirm_totp(ana, "000000")
    assert service.verify_totp(ana, pyotp.TOTP(old).now())
    assert service.confirm_totp(ana, pyotp.TOTP(new).now())
    assert TotpDevice.objects.get(user=ana).secret() == new


def test_recovery_codes_hashed_and_single_use(ana):
    codes = service.new_recovery_codes(ana)
    assert len(codes) == 10 and len(set(codes)) == 10
    stored = [r.code_hash for r in RecoveryCode.objects.filter(user=ana)]
    assert all(c not in h for c in codes for h in stored)
    assert service.use_recovery_code(ana, " " + codes[0].lower() + " ")
    assert not service.use_recovery_code(ana, codes[0])
    assert service.remaining_recovery_codes(ana) == 9
    newer = service.new_recovery_codes(ana)
    assert not service.use_recovery_code(ana, codes[1])
    assert service.use_recovery_code(ana, newer[0])
