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


@pytest.mark.django_db
def test_nul_bytes_are_a_bad_request(client, django_user_model):
    """Fand der Test mit unsinnigen Eingaben: PostgreSQL lehnt NUL ab, das gab einen Serverfehler"""
    client.force_login(django_user_model.objects.create_user(username="nul", password="x"))
    for url in ("/dashboards/jobs?template=%00", "/suche?q=a%00b", "/dashboards/jobs?mode=%00"):
        assert client.get(url).status_code == 400, url
    assert client.post("/navigation/anheften", {"key": "\x00"}).status_code == 400


def test_nul_in_json_is_invalid(rf):
    from tachyon.text import json_body

    for body, ok in ((b'{"a": "\\u0000"}', False), (b"{", False), (b"", True), (b'{"a": 1}', True)):
        request = rf.post("/x", data=body, content_type="application/json")
        if ok:
            json_body(request)
        else:
            with pytest.raises(ValueError):
                json_body(request)
