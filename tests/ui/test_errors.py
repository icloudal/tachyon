"""Fehlerseiten im Aussehen der App, ohne Datenbank und ohne Einzelheiten zum Fehler"""

import pytest
from django.test import Client, RequestFactory

from ui import errors


@pytest.mark.django_db
def test_not_found_is_styled():
    r = Client().get("/gibt/es/nicht")
    html = r.content.decode()
    assert r.status_code == 404 and "error-box" in html and 'href="/"' in html
    api = Client().get("/api/v1/gibt-es-nicht")
    assert api.status_code == 404 and api.headers["Content-Type"] == "application/json"


def test_server_error_needs_no_database():
    """Ohne django_db: ein Zugriff auf die Datenbank liesse den Test scheitern"""
    r = errors.server_error(RequestFactory().get("/projekte/?q=1"))
    assert r.status_code == 500 and "Etwas ist schiefgelaufen" in r.content.decode()
    # Ein abgeschicktes Formular nicht per Link wiederholen
    assert "Noch einmal" not in errors.server_error(RequestFactory().post("/projekte/")).content.decode()


@pytest.mark.django_db
def test_csrf_failure_explains_itself():
    r = Client(enforce_csrf_checks=True).post("/anmelden", {"username": "a", "password": "b"})
    assert r.status_code == 403 and "Seite abgelaufen" in r.content.decode()
