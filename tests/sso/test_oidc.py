"""Sign-in through OpenID Connect (Entra ID, Keycloak, GitLab), without an additional Tachyon factor"""

import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from joserfc import jwt
from joserfc.jwk import RSAKey

from audit.models import AuditEvent
from mfa.models import TotpDevice
from sso import oidc
from sso.models import ExternalIdentity

from .conftest import PW

ISS = "https://login.example.com/tenant/v2.0"
CFG = {
    "issuer": ISS,
    "metadata_url": ISS + "/.well-known/openid-configuration",
    "client_id": "tachyon-client",
    "client_secret": "s3cr3t",
    "scopes": "openid email profile",
    "name": "Entra ID",
    "username_claim": "preferred_username",
    "create_users": True,
    "allowed_domains": [],
}
KEY = RSAKey.generate_key(2048, parameters={"kid": "k1", "use": "sig", "alg": "RS256"})
METADATA = {
    "issuer": ISS,
    "authorization_endpoint": "https://login.example.com/authorize",
    "token_endpoint": "https://login.example.com/token",
    "jwks_uri": "https://login.example.com/keys",
    "userinfo_endpoint": "https://login.example.com/userinfo",
    "id_token_signing_alg_values_supported": ["RS256"],
}


@pytest.fixture
def cfg(settings, db):
    settings.TACHYON_OIDC = dict(CFG)
    settings.TACHYON_MFA_REQUIRED = True
    oidc._oauth.cache_clear()
    yield settings.TACHYON_OIDC
    oidc._oauth.cache_clear()


def claims(**kw):
    return {
        "iss": ISS,
        "sub": "abc-123",
        "preferred_username": "Anna@Example.com",
        "email": "anna@example.com",
        "name": "Anna Muster",
        **kw,
    }


def test_disabled_by_default(client, db):
    assert client.get(reverse("sso:oidc_login")).status_code == 302
    assert "Entra" not in client.get(reverse("login")).content.decode()


def test_login_page_shows_button(client, cfg):
    html = client.get(reverse("login")).content.decode()
    assert "Sign in with Entra ID" in html


def test_create_user_and_reuse_identity(cfg):
    user, created = oidc.user_for_claims(claims())
    assert created and user.username == "anna@example.com" and not user.has_usable_password()
    assert user.display_name == "Anna Muster"
    again, created = oidc.user_for_claims(claims(preferred_username="renamed@example.com"))
    assert again == user and not created
    assert ExternalIdentity.objects.count() == 1


def test_no_auto_create(cfg):
    cfg["create_users"] = False
    with pytest.raises(oidc.OidcError, match="no access"):
        oidc.user_for_claims(claims())


def test_never_takes_over_local_account(cfg, make_user):
    make_user("anna@example.com")
    with pytest.raises(oidc.OidcError, match="already taken"):
        oidc.user_for_claims(claims())
    assert not ExternalIdentity.objects.exists()


def test_domain_filter(cfg):
    cfg["allowed_domains"] = ["example.com"]
    with pytest.raises(oidc.OidcError, match="domain"):
        oidc.user_for_claims(claims(sub="x", preferred_username="eve@evil.com", email="eve@evil.com"))
    # an unverified email does not count
    with pytest.raises(oidc.OidcError, match="domain"):
        oidc.user_for_claims(claims(sub="y", preferred_username="eve", email="eve@example.com", email_verified=False))
    # The username only counts for Entra ID (assigned by the organization there), not for Keycloak, for example
    with pytest.raises(oidc.OidcError, match="domain"):
        oidc.user_for_claims(claims(sub="k", preferred_username="eve@example.com", email=""))
    entra = "https://login.microsoftonline.com/tid/v2.0"
    assert oidc.user_for_claims(claims(iss=entra, sub="e", preferred_username="eve@example.com", email=""))[1]
    assert oidc.user_for_claims(claims())[1]


def test_inactive_and_invalid(cfg):
    user, _ = oidc.user_for_claims(claims())
    user.is_active = False
    user.save()
    with pytest.raises(oidc.OidcError, match="locked"):
        oidc.user_for_claims(claims())
    with pytest.raises(oidc.OidcError, match="username"):
        oidc.user_for_claims(claims(sub="z", preferred_username="a b/c", email=""))
    with pytest.raises(oidc.OidcError, match="Incomplete"):
        oidc.user_for_claims({"iss": ISS})


class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status
        self.text = json.dumps(data)
        self.content = self.text.encode()
        self.headers = {"content-type": "application/json"}

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


@pytest.fixture
def provider(monkeypatch):
    """Simulated provider: metadata, JWKS and token endpoint with a signed ID token"""
    state = {"nonce": None, "aud": CFG["client_id"], "iss": ISS, "posted": None, "drop": [], "info_sub": "abc-123"}

    def fake_request(self, method, url, **kw):
        if url == CFG["metadata_url"]:
            return FakeResponse(METADATA)
        if url == METADATA["jwks_uri"]:
            return FakeResponse({"keys": [KEY.as_dict(private=False)]})
        if url == METADATA["userinfo_endpoint"]:
            return FakeResponse(
                {"sub": state["info_sub"], "preferred_username": "gitlab-user", "email": "g@example.com"}
            )
        if url == METADATA["token_endpoint"]:
            state["posted"] = kw.get("data")
            now = int(time.time())
            id_token = jwt.encode(
                {"alg": "RS256", "kid": "k1"},
                {
                    **{k: v for k, v in claims().items() if k not in state["drop"]},
                    "iss": state["iss"],
                    "aud": state["aud"],
                    "iat": now,
                    "exp": now + 300,
                    "nonce": state["nonce"],
                },
                KEY,
            )
            return FakeResponse({"access_token": "at", "token_type": "Bearer", "expires_in": 300, "id_token": id_token})
        raise AssertionError(url)

    monkeypatch.setattr("requests.Session.request", fake_request)
    return state


def start(client, provider, next_url="/projects/"):
    r = client.get(reverse("sso:oidc_login"), {"next": next_url})
    assert r.status_code == 302
    q = parse_qs(urlsplit(r["Location"]).query)
    assert q["code_challenge_method"] == ["S256"] and q["code_challenge"] and q["nonce"]
    assert q["redirect_uri"] == ["http://testserver/login/oidc/callback"]
    provider["nonce"] = q["nonce"][0]
    return q["state"][0]


def test_full_flow_without_tachyon_mfa(client, cfg, provider):
    state = start(client, provider)
    r = client.get(reverse("sso:oidc_callback"), {"code": "c1", "state": state})
    assert r.status_code == 302 and r["Location"] == "/projects/"
    assert "code_verifier" in str(provider["posted"])
    user = get_user_model().objects.get(username="anna@example.com")
    assert not TotpDevice.objects.filter(user=user).exists()
    # No detour through the setup of the second factor
    assert client.get("/projects/").status_code == 200
    assert AuditEvent.objects.filter(action="login.oidc").exists()


@pytest.mark.parametrize("bad", ["aud", "iss", "nonce", "state"])
def test_callback_rejects_invalid_token(client, cfg, provider, bad):
    state = start(client, provider)
    if bad == "aud":
        provider["aud"] = "other-client"
    elif bad == "iss":
        provider["iss"] = "https://evil.example.com"
    elif bad == "nonce":
        provider["nonce"] = "wrong"
    else:
        state = "tampered"
    r = client.get(reverse("sso:oidc_callback"), {"code": "c1", "state": state})
    assert r.status_code == 302 and r["Location"] == reverse("login")
    assert not get_user_model().objects.filter(username="anna@example.com").exists()
    assert "_auth_user_id" not in client.session
    html = client.get(reverse("login")).content.decode()
    assert 'class="auth-alert" role="alert"' in html
    assert AuditEvent.objects.filter(action="login.oidc_failed").exists()


def test_open_redirect_blocked(client, cfg, provider):
    state = start(client, provider, next_url="https://evil.example.com/")
    r = client.get(reverse("sso:oidc_callback"), {"code": "c1", "state": state})
    assert r["Location"] == "/"


def test_provider_error_param(client, cfg):
    r = client.get(reverse("sso:oidc_callback"), {"error": "access_denied"})
    assert r["Location"] == reverse("login")


def test_local_user_still_needs_mfa(client, cfg, make_user):
    make_user("local")
    client.login(username="local", password=PW)
    r = client.get("/projects/")
    assert r.status_code == 302 and r["Location"] == reverse("mfa:setup")


def test_username_from_userinfo_when_missing_in_id_token(client, cfg, provider):
    provider["drop"] = ["preferred_username", "email"]
    state = start(client, provider)
    r = client.get(reverse("sso:oidc_callback"), {"code": "c1", "state": state})
    assert r.status_code == 302 and r["Location"] == "/projects/"
    assert list(get_user_model().objects.values_list("username", flat=True)) == ["gitlab-user"]


def test_userinfo_with_other_subject_rejected(client, cfg, provider):
    provider["drop"] = ["preferred_username", "email"]
    provider["info_sub"] = "someone-different"
    state = start(client, provider)
    r = client.get(reverse("sso:oidc_callback"), {"code": "c1", "state": state})
    assert r["Location"] == reverse("login")
    assert not get_user_model().objects.filter(username="gitlab-user").exists()


@pytest.mark.parametrize(
    "asked,age,fresh",
    [
        (False, None, False),  # silently redirected, the provider does not say since when (Entra ID)
        (True, None, True),
        (False, 60, True),
        (False, 3600, False),
        (True, 3600, False),  # New entry requested, but the provider did not ask for one
    ],
)
def test_silent_sign_in_does_not_count_as_fresh(client, cfg, provider, monkeypatch, asked, age, fresh):
    if age is not None:
        real = claims
        monkeypatch.setitem(globals(), "claims", lambda **kw: real(**kw) | {"auth_time": int(time.time()) - age})
    r = client.get(reverse("sso:oidc_login"), {"next": "/account/api-tokens/"} | ({"fresh": "1"} if asked else {}))
    q = parse_qs(urlsplit(r["Location"]).query)
    assert (q.get("prompt") == ["login"]) == asked
    provider["nonce"] = q["nonce"][0]
    r = client.get(reverse("sso:oidc_callback"), {"code": "c1", "state": q["state"][0]})
    html = client.get(r["Location"]).content.decode()
    assert ('id="relogin"' not in html) == fresh
    assert fresh or f"{reverse('sso:oidc_login')}?fresh=1&amp;next=/account/api-tokens/" in html
