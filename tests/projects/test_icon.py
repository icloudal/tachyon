"""Icon of a project: selection, own picture, and what does not pass as a picture"""

import base64
import struct
import zlib

import pytest
from django.urls import reverse

from projects.models import Membership, ProjectImage, Role

from .conftest import PW


def png(side=2, extra=b"", kind=6):
    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))

    rows = b"".join(b"\0" + b"\x10\x80\x90\xff" * side for _ in range(side))
    head = struct.pack(">IIBBBBB", side, side, 8, kind, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + extra + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
    )


def url_of(raw, mime="image/png"):
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


@pytest.fixture
def owner(client, project):
    client.login(username="owner", password=PW)
    return client


def save(client, **values):
    return client.post(reverse("projects:edit", args=["web"]), {"name": "Web", **values})


def test_symbol_and_initials(owner, project):
    assert save(owner, icon="terminal").status_code == 302
    assert "#terminal" in owner.get(reverse("projects:list")).content.decode()
    save(owner, icon="")
    project.refresh_from_db()
    assert project.icon == ""
    assert "icon" in save(owner, icon="gibtsnicht").context["form"].errors


def test_own_image_only_for_members(owner, client, project, make_user):
    text = struct.pack(">I", 4) + b"tEXt" + b"Ort!" + struct.pack(">I", zlib.crc32(b"tEXtOrt!"))
    assert save(owner, icon="image", icon_png=url_of(png(extra=text))).status_code == 302
    project.refresh_from_db()
    url = reverse("projects:image", args=["web", project.icon])
    assert url in owner.get(reverse("projects:list")).content.decode()
    r = owner.get(url)
    assert r["Content-Type"] == "image/png" and "private" in r["Cache-Control"]
    assert r.content == png()  # without metadata
    assert owner.get(reverse("projects:image", args=["web", "img-alt"])).status_code == 404
    # saved without a new picture: the old one stays
    save(owner, icon="image")
    assert ProjectImage.objects.count() == 1
    make_user("foreign")
    client.login(username="foreign", password=PW)
    assert client.get(url).status_code == 404
    Membership.objects.create(project=project, user=make_user("visitor"), role=Role.GUEST)
    client.login(username="visitor", password=PW)
    assert client.get(url).status_code == 200
    assert save(client, icon="").status_code in (403, 404)


def test_image_is_deleted_with_the_choice(owner, project):
    save(owner, icon="image", icon_png=url_of(png()))
    save(owner, icon="server")
    assert not ProjectImage.objects.exists()


@pytest.mark.parametrize(
    "value",
    [
        "",
        "not a picture",
        url_of(b"<svg onload='alert(1)'/>", "image/svg+xml"),
        url_of(b"<svg onload='alert(1)'/>"),
        url_of(png(side=300)),
        url_of(png()[:-6]),
        url_of(png()[:20] + b"x" + png()[21:]),
        url_of(b"\x89PNG\r\n\x1a\n"),
        url_of(b"\0" * 300_000),
    ],
)
def test_only_small_png(owner, project, value):
    assert "icon" in save(owner, icon="image", icon_png=value).context["form"].errors
    assert not ProjectImage.objects.exists()
