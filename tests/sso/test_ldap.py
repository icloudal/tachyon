"""Sign-in through LDAP/Active Directory, then with Tachyon MFA as locally

Runs against a real OpenLDAP server (slapd) that is started for the tests. Skipped without slapd (Debian/Ubuntu: apt
install slapd ldap-utils)"""

import os
import shutil
import socket
import subprocess
import time
import uuid

import pytest
from django.contrib.auth import authenticate, get_user_model
from django.urls import reverse

from sso import ldap as sso_ldap
from sso.models import ExternalIdentity
from tachyon.config import LDAP_TYPES

from .conftest import PW

SLAPD = shutil.which("slapd") or "/usr/sbin/slapd"
BASE = "dc=example,dc=com"
ADMIN = "cn=admin,dc=example,dc=com"
GROUP = "cn=tachyon-users,ou=groups,dc=example,dc=com"

CONF = """
include /etc/ldap/schema/core.schema
include /etc/ldap/schema/cosine.schema
include /etc/ldap/schema/inetorgperson.schema
include /etc/ldap/schema/nis.schema
modulepath /usr/lib/ldap
moduleload back_mdb
moduleload memberof
pidfile {dir}/slapd.pid
database mdb
suffix "dc=example,dc=com"
rootdn "cn=admin,dc=example,dc=com"
rootpw admin-pw
directory {dir}/db
overlay memberof
"""

LDIF = """
dn: dc=example,dc=com
objectClass: dcObject
objectClass: organization
o: Example
dc: example

dn: ou=users,dc=example,dc=com
objectClass: organizationalUnit
ou: users

dn: ou=groups,dc=example,dc=com
objectClass: organizationalUnit
ou: groups

dn: uid=svc-tachyon,ou=users,dc=example,dc=com
objectClass: inetOrgPerson
uid: svc-tachyon
cn: svc-tachyon
sn: svc
userPassword: svc-pw

dn: uid=AMuster,ou=users,dc=example,dc=com
objectClass: inetOrgPerson
uid: AMuster
cn: Anna Muster
sn: Muster
displayName: Anna Muster
mail: anna@example.com
userPassword: Anna-Pass-1

dn: uid=bob,ou=users,dc=example,dc=com
objectClass: inetOrgPerson
uid: bob
cn: Bob
sn: Bob
userPassword: Bob-Pass-1

dn: cn=tachyon-users,ou=groups,dc=example,dc=com
objectClass: groupOfNames
cn: tachyon-users
member: uid=AMuster,ou=users,dc=example,dc=com
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def slapd(tmp_path_factory):
    if not os.path.exists(SLAPD) or not shutil.which("ldapadd"):
        pytest.skip("slapd not installed")
    d = tmp_path_factory.mktemp("slapd")
    (d / "db").mkdir()
    (d / "slapd.conf").write_text(CONF.format(dir=d))
    port = _free_port()
    url = f"ldap://127.0.0.1:{port}"
    subprocess.run([SLAPD, "-f", str(d / "slapd.conf"), "-h", url + "/"], check=True)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    subprocess.run(
        ["ldapadd", "-x", "-H", url, "-D", ADMIN, "-w", "admin-pw"],
        input=LDIF,
        text=True,
        check=True,
        capture_output=True,
    )
    yield url
    subprocess.run(["kill", (d / "slapd.pid").read_text().strip()], check=False)


@pytest.fixture
def directory(settings, slapd, db):
    settings.TACHYON_LDAP = {
        "url": slapd,
        "starttls": False,
        "ca_file": "",
        "bind_dn": "uid=svc-tachyon,ou=users,dc=example,dc=com",
        "bind_password": "svc-pw",
        "user_base": BASE,
        "user_filter": LDAP_TYPES["generic"]["filter"],
        "username_attr": "uid",
        "id_attr": "entryUUID",
        "group_rule": "memberOf",
        "required_group": "",
        "name": "LDAP",
    }
    settings.AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend", "sso.ldap.LdapBackend"]
    settings.TACHYON_MFA_REQUIRED = True
    return settings.TACHYON_LDAP


def test_login_creates_user_linked_by_entryuuid(directory):
    user = authenticate(username="amuster", password="Anna-Pass-1")
    assert user is not None and user.username == "amuster" and not user.has_usable_password()
    assert user.email == "anna@example.com" and user.display_name == "Anna Muster"
    ident = ExternalIdentity.objects.get()
    assert ident.provider == "ldap" and uuid.UUID(ident.subject)
    assert authenticate(username="AMUSTER", password="Anna-Pass-1") == user


@pytest.mark.parametrize("password", ["wrong", ""])
def test_wrong_or_empty_password(directory, password):
    assert authenticate(username="amuster", password=password) is None
    assert not get_user_model().objects.exists()


def test_filter_injection_escaped(directory):
    assert sso_ldap._filter("*)(uid=*") == "(&(objectClass=person)(uid=\\2a\\29\\28uid=\\2a))"
    assert authenticate(username="*", password="Anna-Pass-1") is None


def test_required_group(directory):
    directory["required_group"] = GROUP
    assert authenticate(username="bob", password="Bob-Pass-1") is None
    assert authenticate(username="amuster", password="Anna-Pass-1") is not None
    directory["group_rule"] = LDAP_TYPES["ad"]["group_rule"]
    assert "memberOf:1.2.840.113556.1.4.1941:=" in sso_ldap._filter("x")


def test_ad_object_guid_is_little_endian():
    guid = uuid.uuid4()
    assert sso_ldap._stable_id({"objectGUID": [guid.bytes_le]}, "objectGUID", "cn=x") == str(guid)
    assert sso_ldap._stable_id({}, "objectGUID", "CN=X,DC=f") == "cn=x,dc=f"


def test_local_account_never_taken_over(directory, make_user):
    make_user("bob")
    assert authenticate(username="bob", password="Bob-Pass-1") is None
    assert authenticate(username="bob", password=PW).username == "bob"


def test_service_account_wrong_or_server_down(directory):
    directory["bind_password"] = "wrong"
    assert authenticate(username="amuster", password="Anna-Pass-1") is None
    directory["bind_password"] = "svc-pw"
    directory["url"] = f"ldap://127.0.0.1:{_free_port()}"
    assert authenticate(username="amuster", password="Anna-Pass-1") is None


def test_ldaps_requires_valid_certificate(directory):
    # No TLS on this port: the handshake must fail, never continue unencrypted
    directory["url"] = directory["url"].replace("ldap://", "ldaps://")
    assert authenticate(username="amuster", password="Anna-Pass-1") is None


def test_locked_user(directory):
    user = authenticate(username="amuster", password="Anna-Pass-1")
    user.is_active = False
    user.save()
    assert authenticate(username="amuster", password="Anna-Pass-1") is None


def test_login_form_requires_tachyon_mfa(client, directory):
    r = client.post(reverse("login"), {"username": "amuster", "password": "Anna-Pass-1"})
    assert r.status_code == 302
    r = client.get("/projects/")
    assert r.status_code == 302 and r["Location"] == reverse("mfa:setup")
    assert "auth_via" not in client.session


def test_ldap_user_with_factor_goes_to_verify(client, directory):
    from mfa.models import TotpDevice

    user = authenticate(username="amuster", password="Anna-Pass-1")
    TotpDevice.objects.create(user=user, confirmed_at="2026-01-01T00:00Z")
    r = client.post(reverse("login"), {"username": "amuster", "password": "Anna-Pass-1"})
    assert r["Location"] == reverse("mfa:verify")
    assert "_auth_user_id" not in client.session


def test_login_page_does_not_reveal_directory(client, directory):
    assert "LDAP account" not in client.get(reverse("login")).content.decode()
