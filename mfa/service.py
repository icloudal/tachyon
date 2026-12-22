"""MFA: Authenticator (TOTP, RFC 6238), Security-Keys (FIDO2/WebAuthn) und Recovery-Codes"""

import hashlib
import hmac
import json
import re
import secrets

import pyotp
import webauthn
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from pyotp.exceptions import OTPVerificationError
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AttestationConveyancePreference,
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    PublicKeyCredentialHint,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from mfa.models import RecoveryCode, SecurityKey, TotpDevice

ISSUER = "Tachyon"
VALID_WINDOW = 1  # ein Zeitschritt (30 s) vor und zurück, für ungenaue Uhren
RECOVERY_COUNT = 10
RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # ohne 0/O und 1/I, gut abzulesen
_SIX_DIGITS = re.compile(r"[0-9]{6}")


MAX_KEYS = 10
KEY_TIMEOUT_MS = 60000
_TRANSPORTS = {t.value for t in AuthenticatorTransport}


class KeyRejected(Exception):
    """Security-Key abgelehnt, Text ist für die Person bestimmt"""


def has_totp(user) -> bool:
    return TotpDevice.objects.filter(user=user, confirmed_at__isnull=False).exists()


def has_factor(user) -> bool:
    return has_totp(user) or SecurityKey.objects.filter(user=user).exists()


def factor_count(user) -> int:
    return int(has_totp(user)) + SecurityKey.objects.filter(user=user).count()


def _user_handle(user) -> bytes:
    # Stabil, ohne Personendaten: der Authenticator sieht nie Benutzernamen oder Datenbank-ID
    return hmac.new(settings.SECRET_KEY.encode(), f"webauthn-user:{user.pk}".encode(), hashlib.sha256).digest()


def _descriptors(user) -> list[PublicKeyCredentialDescriptor]:
    return [
        PublicKeyCredentialDescriptor(
            id=base64url_to_bytes(k.credential_id),
            transports=[AuthenticatorTransport(t) for t in k.transports if t in _TRANSPORTS] or None,
        )
        for k in SecurityKey.objects.filter(user=user)
    ]


def key_registration_options(user) -> tuple[str, bytes]:
    if SecurityKey.objects.filter(user=user).count() >= MAX_KEYS:
        raise KeyRejected(_("Maximal %(n)s Security-Keys pro Konto") % {"n": MAX_KEYS})
    opts = webauthn.generate_registration_options(
        rp_id=settings.TACHYON_WEBAUTHN_RP_ID,
        rp_name=ISSUER,
        user_id=_user_handle(user),
        user_name=user.get_username(),
        user_display_name=user.get_full_name() or user.get_username(),
        timeout=KEY_TIMEOUT_MS,
        attestation=AttestationConveyancePreference.NONE,
        authenticator_selection=AuthenticatorSelectionCriteria(
            # Nur externe Keys (YubiKey usw.), nicht Windows Hello oder Touch ID: der Faktor soll ein Gerät sein,
            # das man in der Hand hat und berühren muss
            authenticator_attachment=AuthenticatorAttachment.CROSS_PLATFORM,
            resident_key=ResidentKeyRequirement.DISCOURAGED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
        exclude_credentials=_descriptors(user),
        hints=[PublicKeyCredentialHint.SECURITY_KEY],
    )
    return webauthn.options_to_json(opts), opts.challenge


def register_key(user, credential, challenge: bytes, name: str) -> SecurityKey:
    try:
        v = webauthn.verify_registration_response(
            credential=json.dumps(credential),
            expected_challenge=challenge,
            expected_rp_id=settings.TACHYON_WEBAUTHN_RP_ID,
            expected_origin=settings.TACHYON_WEBAUTHN_ORIGINS,
        )
    except (WebAuthnException, ValueError, TypeError, KeyError) as exc:
        raise KeyRejected(_("Security-Key konnte nicht registriert werden")) from exc
    # Windows Hello, Touch ID und Passkeys im Handy-Speicher melden sich als «platform»: nur externe Keys zulassen
    if isinstance(credential, dict) and credential.get("authenticatorAttachment") == "platform":
        raise KeyRejected(
            _("Das war Windows Hello oder ein eingebauter Schlüssel. Bitte einen externen Security-Key verwenden")
        )
    cred_id = bytes_to_base64url(v.credential_id)
    transports = []
    if isinstance(credential, dict) and isinstance(credential.get("response"), dict):
        transports = [t for t in credential["response"].get("transports") or [] if t in _TRANSPORTS]
    with transaction.atomic():
        if SecurityKey.objects.select_for_update().filter(user=user).count() >= MAX_KEYS:
            raise KeyRejected(_("Maximal %(n)s Security-Keys pro Konto") % {"n": MAX_KEYS})
        if SecurityKey.objects.filter(credential_id=cred_id).exists():
            raise KeyRejected(_("Dieser Security-Key ist bereits registriert"))
        return SecurityKey.objects.create(
            user=user,
            name=name,
            credential_id=cred_id,
            public_key=v.credential_public_key,
            sign_count=v.sign_count,
            aaguid=str(v.aaguid),
            transports=transports,
        )


def key_authentication_options(user) -> tuple[str, bytes] | None:
    allow = _descriptors(user)
    if not allow:
        return None
    opts = webauthn.generate_authentication_options(
        rp_id=settings.TACHYON_WEBAUTHN_RP_ID,
        timeout=KEY_TIMEOUT_MS,
        allow_credentials=allow,
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    return webauthn.options_to_json(opts), opts.challenge


def verify_key(user, credential, challenge: bytes) -> SecurityKey | None:
    """Prüft die Signatur. Ein nicht steigender Zähler (geklonter Key) wird abgelehnt"""
    if not isinstance(credential, dict) or not isinstance(credential.get("rawId"), str):
        return None
    with transaction.atomic():
        key = SecurityKey.objects.select_for_update().filter(user=user, credential_id=credential["rawId"]).first()
        if key is None:
            return None
        try:
            v = webauthn.verify_authentication_response(
                credential=json.dumps(credential),
                expected_challenge=challenge,
                expected_rp_id=settings.TACHYON_WEBAUTHN_RP_ID,
                expected_origin=settings.TACHYON_WEBAUTHN_ORIGINS,
                credential_public_key=bytes(key.public_key),
                credential_current_sign_count=key.sign_count,
            )
        except (WebAuthnException, ValueError, TypeError, KeyError):
            return None
        key.sign_count = v.new_sign_count
        key.last_used_at = timezone.now()
        key.save(update_fields=["sign_count", "last_used_at"])
    return key


def remove_key(user, pk) -> SecurityKey | None:
    with transaction.atomic():
        key = SecurityKey.objects.select_for_update().filter(user=user, pk=pk).first()
        if key is not None:
            key.delete()
    return key


def _timecode(secret: str, code) -> int | None:
    if not isinstance(code, str):
        return None
    code = code.strip().replace(" ", "")
    if not _SIX_DIGITS.fullmatch(code):
        return None
    try:
        return pyotp.TOTP(secret).verify_and_get_timecode(code, valid_window=VALID_WINDOW)
    except OTPVerificationError:
        return None


def start_totp(user) -> str:
    """Neues Geheimnis (160 Bit) anlegen, gültig erst nach confirm_totp"""
    secret = pyotp.random_base32(length=32)
    dev, _created = TotpDevice.objects.get_or_create(user=user)
    dev.set_pending(secret)
    dev.save()
    return secret


def provisioning_uri(user, secret: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=user.get_username(), issuer_name=ISSUER)


def confirm_totp(user, code) -> bool:
    with transaction.atomic():
        dev = TotpDevice.objects.select_for_update().filter(user=user).first()
        if dev is None or not dev.pending_ciphertext:
            return False
        tc = _timecode(dev.pending_secret(), code)
        if tc is None:
            return False
        dev.activate_pending()
        dev.last_timecode = tc
        dev.confirmed_at = timezone.now()
        dev.save()
    return True


def verify_totp(user, code) -> bool:
    with transaction.atomic():
        dev = TotpDevice.objects.select_for_update().filter(user=user, confirmed_at__isnull=False).first()
        if dev is None:
            return False
        tc = _timecode(dev.secret(), code)
        if tc is None or tc <= dev.last_timecode:
            return False
        dev.last_timecode = tc
        dev.save(update_fields=["last_timecode", "updated_at"])
    return True


def remove_totp(user) -> None:
    TotpDevice.objects.filter(user=user).delete()


def _normalize(code) -> str:
    return re.sub(r"[\s-]", "", code or "").upper() if isinstance(code, str) else ""


def new_recovery_codes(user) -> list[str]:
    codes = []
    for _i in range(RECOVERY_COUNT):
        raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _j in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    with transaction.atomic():
        RecoveryCode.objects.filter(user=user).delete()
        RecoveryCode.objects.bulk_create(
            [RecoveryCode(user=user, code_hash=make_password(_normalize(c))) for c in codes]
        )
    return codes


def use_recovery_code(user, code) -> bool:
    norm = _normalize(code)
    if len(norm) != 10:
        return False
    with transaction.atomic():
        for rc in RecoveryCode.objects.select_for_update().filter(user=user, used_at__isnull=True):
            if check_password(norm, rc.code_hash):
                rc.used_at = timezone.now()
                rc.save(update_fields=["used_at"])
                return True
    return False


def remaining_recovery_codes(user) -> int:
    return RecoveryCode.objects.filter(user=user, used_at__isnull=True).count()


def reset_factors(user) -> None:
    with transaction.atomic():
        TotpDevice.objects.filter(user=user).delete()
        SecurityKey.objects.filter(user=user).delete()
        RecoveryCode.objects.filter(user=user).delete()


def status(user) -> dict:
    dev = TotpDevice.objects.filter(user=user).first()
    return {
        "totp": bool(dev and dev.confirmed_at),
        "totp_since": dev.confirmed_at if dev else None,
        "recovery_left": remaining_recovery_codes(user),
        "recovery_total": RECOVERY_COUNT,
        "keys": list(SecurityKey.objects.filter(user=user)),
    }
