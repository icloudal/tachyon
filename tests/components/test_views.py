import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from audit.models import AuditEvent
from components import osv
from components.models import Scan

PW = "Sehr-sicheres-Passwort-42"
REPORT = {
    "components": [
        {
            "name": "demo",
            "version": "1.4.1",
            "latest": "2.1.0",
            "latest_patch": "1.4.2",
            "worst": "high",
            "vulns": [
                {
                    "id": "GHSA-aaaa",
                    "cve": "CVE-2026-0001",
                    "summary": "DoS",
                    "level": "high",
                    "score": 7.5,
                    "fixed": "1.4.2",
                    "url": "https://osv.dev/vulnerability/GHSA-aaaa",
                }
            ],
        },
        {"name": "sauber", "version": "3.0", "latest": "3.0", "latest_patch": "3.0", "worst": "none", "vulns": []},
    ],
    "counts": {"critical": 0, "high": 1, "medium": 0, "low": 0, "unknown": 0},
    "warnings": [],
}


@pytest.fixture
def admin(client, db):
    u = get_user_model().objects.create_superuser(username="admin", password=PW)
    client.force_login(u)
    return u


def test_page_admin_only(client, db):
    get_user_model().objects.create_user(username="ana", password=PW)
    client.login(username="ana", password=PW)
    assert client.get(reverse("components:list")).status_code == 404


def test_empty_state(client, admin):
    html = client.get(reverse("components:list")).content.decode()
    assert "Noch nicht geprüft" in html


def test_shows_latest_scan(client, admin):
    Scan.objects.create(ok=True, results=REPORT)
    html = client.get(reverse("components:list")).content.decode()
    assert "CVE-2026-0001" in html and "1.4.2" in html and "https://osv.dev/vulnerability/GHSA-aaaa" in html
    assert 'rel="noopener noreferrer"' in html
    assert "sauber" not in html
    assert "sauber" in client.get(reverse("components:list") + "?filter=alle").content.decode()


def test_check_now(client, admin, monkeypatch):
    monkeypatch.setattr(osv, "scan", lambda: REPORT)
    assert client.get(reverse("components:check")).status_code == 405
    r = client.post(reverse("components:check"))
    assert r.status_code == 302 and Scan.objects.filter(ok=True).count() == 1
    assert AuditEvent.objects.filter(action="components.checked").exists()


def test_check_failure_stored(client, admin, monkeypatch):
    def boom():
        raise osv.SourceError("api.osv.dev nicht erreichbar")

    monkeypatch.setattr(osv, "scan", boom)
    client.post(reverse("components:check"))
    s = Scan.objects.get()
    assert not s.ok and "nicht erreichbar" in s.error
    assert "nicht erreichbar" in client.get(reverse("components:list")).content.decode()


def test_dashboard_warns_admin_about_vulns(client, admin):
    Scan.objects.create(ok=True, results=REPORT)
    html = client.get(reverse("home")).content.decode()
    assert "1 Schwachstelle" in html and reverse("components:list") in html


def test_alert_only_until_read_and_again_for_new(client, admin):
    import copy

    home = reverse("home")
    Scan.objects.create(ok=True, results=REPORT)
    assert "alert-bar" in client.get(home).content.decode()
    assert client.post(reverse("components:seen")).status_code == 302
    assert "alert-bar" not in client.get(home).content.decode()
    Scan.objects.create(ok=True, results=REPORT)  # nächste tägliche Prüfung, gleiches Ergebnis
    assert "alert-bar" not in client.get(home).content.decode()
    more = copy.deepcopy(REPORT)
    more["components"][1]["vulns"] = [{**REPORT["components"][0]["vulns"][0], "id": "GHSA-neu"}]
    Scan.objects.create(ok=True, results=more)
    html = client.get(home).content.decode()
    assert "alert-bar" in html and "1 neue Schwachstelle" in html
    client.get(reverse("components:list"))  # Liste geöffnet = gelesen
    assert "alert-bar" not in client.get(home).content.decode()
    other = get_user_model().objects.create_superuser(username="zweite", password=PW)
    client.force_login(other)
    assert "alert-bar" in client.get(home).content.decode()
