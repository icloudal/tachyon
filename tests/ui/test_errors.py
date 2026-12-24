"""Error pages in the look of the app, without a database and without details about the error"""

import pytest
from django.test import Client, RequestFactory

from ui import errors


@pytest.mark.django_db
def test_not_found_is_styled():
    r = Client().get("/does/not/exist")
    html = r.content.decode()
    assert r.status_code == 404 and "error-box" in html and 'href="/"' in html
    api = Client().get("/api/v1/does-not-exist")
    assert api.status_code == 404 and api.headers["Content-Type"] == "application/json"


def test_server_error_needs_no_database():
    """Without django_db: access to the database would make the test fail"""
    r = errors.server_error(RequestFactory().get("/projects/?q=1"))
    assert r.status_code == 500 and "Something went wrong" in r.content.decode()
    # Do not repeat a submitted form with a link
    assert "Try again" not in errors.server_error(RequestFactory().post("/projects/")).content.decode()


@pytest.mark.django_db
def test_csrf_failure_explains_itself():
    r = Client(enforce_csrf_checks=True).post("/login", {"username": "a", "password": "b"})
    assert r.status_code == 403 and "Page expired" in r.content.decode()


@pytest.mark.django_db
def test_nul_bytes_are_a_bad_request(client, django_user_model):
    """Found by the test with nonsense input: PostgreSQL rejects NUL, which caused a server error"""
    client.force_login(django_user_model.objects.create_user(username="nul", password="x"))
    for url in ("/dashboards/jobs?template=%00", "/search?q=a%00b", "/dashboards/jobs?mode=%00"):
        assert client.get(url).status_code == 400, url
    assert client.post("/navigation/pin", {"key": "\x00"}).status_code == 400


def test_nul_in_json_is_invalid(rf):
    from tachyon.text import json_body

    for body, ok in ((b'{"a": "\\u0000"}', False), (b"{", False), (b"", True), (b'{"a": 1}', True)):
        request = rf.post("/x", data=body, content_type="application/json")
        if ok:
            json_body(request)
        else:
            with pytest.raises(ValueError):
                json_body(request)
