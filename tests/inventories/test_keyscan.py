import base64
import hashlib
import stat
import textwrap

import pytest
from django.urls import reverse

from audit.models import AuditEvent
from inventories import keyscan
from inventories.models import Inventory
from inventories.parse import parse_static
from projects.models import Membership, Role

from .conftest import PW

BLOB = base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519" + b"\x00\x00\x00\x20" + bytes(range(32))).decode()
FPR = "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(BLOB)).digest()).decode().rstrip("=")

INI = """
[web]
web-01 ansible_host=10.0.0.11
web-02 ansible_host=10.0.0.12 ansible_port=2222
db.example.com
"""


@pytest.fixture
def fake_keyscan(tmp_path, settings):
    """Gibt für jeden Host auf stdin eine Zeile im Format von ssh-keyscan aus und protokolliert die Argumente"""
    log = tmp_path / "args.log"
    script = tmp_path / "ssh-keyscan"
    script.write_text(
        textwrap.dedent(f"""\
        #!/bin/sh
        echo "$@" >> {log}
        port=22
        while [ $# -gt 0 ]; do [ "$1" = "-p" ] && port="$2"; shift; done
        while read h; do
          if [ "$port" = "22" ]; then echo "$h ssh-ed25519 {BLOB}"; else echo "[$h]:$port ssh-ed25519 {BLOB}"; fi
        done
        """)
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    settings.TACHYON_KEYSCAN_BINARY = str(script)
    return log


def test_targets_from_hostvars():
    tree = parse_static(INI, "ini")
    assert tree.targets == {
        "web-01": ("10.0.0.11", 22),
        "web-02": ("10.0.0.12", 2222),
        "db.example.com": ("db.example.com", 22),
    }


def test_fingerprint_like_openssh():
    assert keyscan.fingerprint(f"10.0.0.11 ssh-ed25519 {BLOB}") == FPR


@pytest.mark.parametrize("bad", ["-oProxyCommand=x", "a b", "", "x" * 300, "host;rm", "{{ var }}"])
def test_unsafe_addresses_rejected(bad):
    assert not keyscan.valid_address(bad)


def test_scan_groups_by_port(fake_keyscan):
    found = keyscan.scan({"a": ("10.0.0.11", 22), "b": ("10.0.0.12", 2222)})
    assert [(f.host, f.line.split()[0], f.fingerprint) for f in found] == [
        ("a", "10.0.0.11", FPR),
        ("b", "[10.0.0.12]:2222", FPR),
    ]
    args = fake_keyscan.read_text()
    assert "-p 22" in args and "-p 2222" in args and "-T" in args


def test_unsafe_target_skipped_not_scanned(fake_keyscan):
    found = keyscan.scan({"ok": ("10.0.0.11", 22), "böse": ("-oProxyCommand=id", 22)})
    assert [f.host for f in found] == ["ok"]


@pytest.fixture
def manager(project, make_user):
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    return u


@pytest.fixture
def inv(project):
    return Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content=INI)


def test_fetch_then_apply_merges(client, project, manager, inv, fake_keyscan):
    inv.ssh_known_hosts = "alt.example.com ssh-ed25519 AAAA"
    inv.save()
    client.login(username=manager.username, password=PW)
    url = reverse("inventories:keyscan", args=[project.slug, inv.pk])
    assert client.get(url).status_code == 405
    html = client.post(url).content.decode()
    assert FPR in html and "web-02" in html
    r = client.post(reverse("inventories:keyscan_apply", args=[project.slug, inv.pk]))
    assert r.status_code == 302
    inv.refresh_from_db()
    lines = inv.ssh_known_hosts.splitlines()
    assert lines[0] == "alt.example.com ssh-ed25519 AAAA" and len(lines) == 4
    assert AuditEvent.objects.filter(action="inventory.host_keys", project_id=project.pk).exists()
    client.post(url)
    client.post(reverse("inventories:keyscan_apply", args=[project.slug, inv.pk]))
    inv.refresh_from_db()
    assert len(inv.ssh_known_hosts.splitlines()) == 4


def test_apply_without_scan_does_nothing(client, project, manager, inv):
    client.login(username=manager.username, password=PW)
    client.post(reverse("inventories:keyscan_apply", args=[project.slug, inv.pk]))
    inv.refresh_from_db()
    assert inv.ssh_known_hosts == ""


def test_guest_cannot_scan(client, project, make_user, inv, fake_keyscan):
    g = make_user("gast")
    Membership.objects.create(project=project, user=g, role=Role.GUEST)
    client.login(username="gast", password=PW)
    assert client.post(reverse("inventories:keyscan", args=[project.slug, inv.pk])).status_code == 403
    assert not fake_keyscan.exists()


PROD_YML = """
all:
  children:
    linux:
      hosts:
        srv-01:
          ansible_host: 10.0.0.21
        srv-02:
          ansible_host: 10.0.0.22
"""


def _git_repo(tmp_path, files):
    import subprocess

    bare, work = tmp_path / "bare.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    for name, content in files.items():
        p = work / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, tuple):
            p.symlink_to(content[1])
        else:
            p.write_text(content)
    subprocess.run(["git", "-C", str(work), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(work), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], check=True
    )
    subprocess.run(["git", "-C", str(work), "push", "-q", str(bare), "main"], check=True, capture_output=True)
    return bare


@pytest.fixture
def repo_inv(project, tmp_path, settings):
    from repos.models import Repository

    settings.TACHYON_GIT_TEST_ALLOW_FILE = True
    secret = tmp_path / "outside.yml"
    secret.write_text("ansible_port: 9999\n")
    bare = _git_repo(
        tmp_path,
        {
            "inventories/linux/production.yml": PROD_YML,
            "inventories/linux/group_vars/linux.yml": "ansible_port: 2201\n",
            "inventories/linux/group_vars/all/vault.yml": "$ANSIBLE_VAULT;1.1;AES256\n6162\n",
            "inventories/linux/host_vars/srv-02.yml": ("link", str(secret)),
        },
    )
    repo = Repository.objects.create(project=project, name="Ansible", url=bare.as_uri(), branch="main")
    return Inventory.objects.create(
        project=project, name="Linux", kind="repo", repository=repo, path="inventories/linux/production.yml"
    )


def test_repo_inventory_hosts_with_group_vars(repo_inv):
    from inventories.repo_source import load_repo_inventory

    tree = load_repo_inventory(repo_inv)
    assert tree.targets == {"srv-01": ("10.0.0.21", 2201), "srv-02": ("10.0.0.22", 2201)}


def test_repo_inventory_scan_button_and_flow(client, project, manager, repo_inv, fake_keyscan):
    client.login(username=manager.username, password=PW)
    detail = client.get(reverse("inventories:detail", args=[project.slug, repo_inv.pk])).content.decode()
    assert reverse("inventories:keyscan", args=[project.slug, repo_inv.pk]) in detail
    html = client.post(reverse("inventories:keyscan", args=[project.slug, repo_inv.pk])).content.decode()
    assert FPR in html and "srv-01" in html and "srv-02" in html
    assert "-p 2201" in fake_keyscan.read_text()
    client.post(reverse("inventories:keyscan_apply", args=[project.slug, repo_inv.pk]))
    repo_inv.refresh_from_db()
    assert "[10.0.0.21]:2201 ssh-ed25519" in repo_inv.ssh_known_hosts


def test_repo_inventory_missing_file_is_clear_error(client, project, manager, repo_inv):
    repo_inv.path = "inventories/fehlt.yml"
    repo_inv.save()
    client.login(username=manager.username, password=PW)
    r = client.post(reverse("inventories:keyscan", args=[project.slug, repo_inv.pk]), follow=True)
    assert "inventories/fehlt.yml" in r.content.decode() and "nicht gefunden" in r.content.decode()


OTHER = base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519" + b"\x00\x00\x00\x20" + bytes(range(1, 33))).decode()


def test_classify_new_known_changed():
    existing = f"10.0.0.11 ssh-ed25519 {BLOB}\n[10.0.0.12]:2222 ssh-ed25519 {OTHER}"
    found = [
        keyscan.FoundKey("web-01", f"10.0.0.11 ssh-ed25519 {BLOB}", "ssh-ed25519", FPR),
        keyscan.FoundKey("web-02", f"[10.0.0.12]:2222 ssh-ed25519 {BLOB}", "ssh-ed25519", FPR),
        keyscan.FoundKey("db", f"db.example.com ssh-ed25519 {BLOB}", "ssh-ed25519", FPR),
    ]
    assert [keyscan.classify(existing, f) for f in found] == ["known", "changed", "new"]


def test_merge_replaces_changed_key_instead_of_adding():
    existing = f"alt ssh-rsa AAAA\n[10.0.0.12]:2222 ssh-ed25519 {OTHER}"
    out = keyscan.merge(existing, [f"[10.0.0.12]:2222 ssh-ed25519 {BLOB}"]).splitlines()
    assert out == ["alt ssh-rsa AAAA", f"[10.0.0.12]:2222 ssh-ed25519 {BLOB}"]


def test_scan_page_groups_hosts_and_warns_on_change(client, project, manager, inv, fake_keyscan):
    inv.ssh_known_hosts = f"10.0.0.11 ssh-ed25519 {OTHER}"
    inv.save()
    client.login(username=manager.username, password=PW)
    html = client.post(reverse("inventories:keyscan", args=[project.slug, inv.pk])).content.decode()
    assert "Geändert" in html and 'data-copy="' + FPR + '"' in html
    assert "ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub" in html
    assert html.count('class="ks-host') == 3


def test_apply_only_selected_hosts(client, project, manager, inv, fake_keyscan):
    """Nur angehakte Hosts werden vertraut; ohne Auswahl wird nichts übernommen"""
    client.login(username=manager.username, password=PW)
    url = reverse("inventories:keyscan", args=[project.slug, inv.pk])
    apply = reverse("inventories:keyscan_apply", args=[project.slug, inv.pk])
    html = client.post(url).content.decode()
    assert 'name="host" value="[10.0.0.12]:2222"' in html and 'form="ks-apply"' in html
    client.post(apply, {"auswahl": "1", "host": ["[10.0.0.12]:2222"]})
    inv.refresh_from_db()
    assert inv.ssh_known_hosts.splitlines() == [f"[10.0.0.12]:2222 ssh-ed25519 {BLOB}"]
    client.post(url)
    r = client.post(apply, {"auswahl": "1"})
    assert r.status_code == 302
    inv.refresh_from_db()
    assert len(inv.ssh_known_hosts.splitlines()) == 1


def test_only_strongest_key_per_host_and_weaker_entries_removed():
    """Pro Host nur der stärkste Schlüssel (Ed25519 > ECDSA > RSA); beim Übernehmen verschwinden schwächere Einträge"""
    found = [
        keyscan.FoundKey("a", "[10.0.0.14]:2222 ssh-rsa RSAKEY", "ssh-rsa", "x"),
        keyscan.FoundKey("a", "[10.0.0.14]:2222 ecdsa-sha2-nistp256 ECKEY", "ecdsa-sha2-nistp256", "y"),
        keyscan.FoundKey("a", "[10.0.0.14]:2222 ssh-ed25519 EDKEY", "ssh-ed25519", "z"),
        keyscan.FoundKey("b", "10.0.0.15 ssh-rsa ONLYRSA", "ssh-rsa", "w"),
    ]
    best = keyscan.strongest(found)
    assert [f.key_type for f in best] == ["ssh-ed25519", "ssh-rsa"]
    existing = "[10.0.0.14]:2222 ssh-rsa RSAKEY\n[10.0.0.14]:2222 ecdsa-sha2-nistp256 ECKEY\nother ssh-ed25519 K"
    merged = keyscan.merge(existing, [f.line for f in best]).splitlines()
    assert merged == ["other ssh-ed25519 K", "[10.0.0.14]:2222 ssh-ed25519 EDKEY", "10.0.0.15 ssh-rsa ONLYRSA"]
    # Erneut übernehmen ändert nichts
    assert keyscan.merge("\n".join(merged), [best[0].line]).splitlines() == merged


def test_other_key_type_of_known_host_is_changed_not_new():
    """Ein fremder Ed25519-Schlüssel darf den hinterlegten RSA-Schlüssel nicht als «neu» verdrängen"""
    ed = keyscan.FoundKey("a", "10.0.0.14 ssh-ed25519 FREMD", "ssh-ed25519", "x")
    assert keyscan.classify("10.0.0.14 ssh-rsa ECHT", ed) == "changed"
    assert keyscan.classify("10.0.0.15 ssh-rsa ANDERER", ed) == "new"
    both = "10.0.0.14 ssh-ed25519 FREMD\n10.0.0.14 ssh-rsa ECHT"
    assert keyscan.classify(both, ed) == "known" and keyscan.other_entries(both, ed) == 1


def test_known_host_with_extra_entries_can_be_tidied(client, project, manager, inv, fake_keyscan):
    inv.ssh_known_hosts = f"10.0.0.11 ssh-ed25519 {BLOB}\n10.0.0.11 ssh-rsa AAAA\n10.0.0.12 ssh-rsa BBBB"
    inv.save()
    client.login(username=manager.username, password=PW)
    html = client.post(reverse("inventories:keyscan", args=[project.slug, inv.pk])).content.decode()
    assert 'value="10.0.0.11" form="ks-apply" checked' in html
    client.post(
        reverse("inventories:keyscan_apply", args=[project.slug, inv.pk]), {"auswahl": "1", "host": ["10.0.0.11"]}
    )
    inv.refresh_from_db()
    assert set(inv.ssh_known_hosts.splitlines()) == {f"10.0.0.11 ssh-ed25519 {BLOB}", "10.0.0.12 ssh-rsa BBBB"}
