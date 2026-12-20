"""Dynamische Inventories im Runner: Datei für das Plugin, Zugangsdaten nur als Umgebungsvariablen.

Der End-to-End-Test fragt mit dem echten Plugin community.proxmox.proxmox einen Proxmox-Stub ab. Er läuft nur,
wenn die Collection installiert ist (im Runner-Image immer, lokal optional)."""

import io
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from runner.job import RUNNER_ERROR, RunnerError, build_command, plugin_inventory, run

PVE = "plugin: community.proxmox.proxmox\nurl: http://127.0.0.1:{port}\nvalidate_certs: false\n"
DEFAULT = PVE.format(port=1)
ENV = {"PROXMOX_USER": "ansible@pve", "PROXMOX_TOKEN_ID": "tachyon", "PROXMOX_TOKEN_SECRET": "3f1c-geheim-77"}


def inv(content=DEFAULT, env=None, plugin="community.proxmox.proxmox"):
    return {
        "kind": "plugin",
        "plugin": plugin,
        "content": content,
        "env": ENV if env is None else env,
        "secrets": [ENV["PROXMOX_TOKEN_SECRET"]],
    }


def test_writes_file_with_plugin_extension(tmp_path):
    path, env = plugin_inventory(inv(), tmp_path)
    assert path.name == "tachyon.proxmox.yml" and "community.proxmox.proxmox" in path.read_text()
    assert env == ENV
    assert "3f1c-geheim-77" not in path.read_text()


@pytest.mark.parametrize(
    ("kw", "msg"),
    [
        ({"plugin": "community.general.script"}, "nicht erlaubt"),
        ({"content": "plugin: azure.azcollection.azure_rm\n"}, "passt nicht"),
        ({"content": "plugin: community.proxmox.proxmox\nplugin: x\n"}, "passt nicht"),
        ({"env": {"LD_PRELOAD": "x.so"}}, "Zugangsdaten"),
        ({"env": {"PROXMOX_USER": "a\nb"}}, "Ungültiger Wert"),
    ],
)
def test_rejects(tmp_path, kw, msg):
    with pytest.raises(RunnerError, match=msg):
        plugin_inventory(inv(**kw), tmp_path)


def test_build_command_uses_plugin_env_and_system_collections(tmp_path):
    spec = {"inventory": inv(), "playbook": "site.yml", "env": {"PROXMOX_USER": "von-environment"}}
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "site.yml").write_text("- hosts: all\n")
    cmd, env = build_command(spec, tmp_path, tmp_path / "repo")
    assert cmd[cmd.index("-i") + 1].endswith("tachyon.proxmox.yml")
    assert env["PROXMOX_USER"] == "ansible@pve"  # Credential gewinnt gegen das Environment
    assert env["ANSIBLE_COLLECTIONS_PATH"].endswith("/usr/share/ansible/collections")


class Stub(BaseHTTPRequestHandler):
    auth = []

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        Stub.auth.append(self.headers.get("Authorization"))
        path = self.path
        if path.startswith("/api2/json/cluster/status"):
            data = [{"type": "node", "name": "pve01", "online": 1, "ip": "10.0.0.1"}]
        elif path.startswith("/api2/json/cluster/resources"):
            data = [
                {"type": "qemu", "node": "pve01", "vmid": 100, "name": "web01", "status": "running"},
                {"type": "lxc", "node": "pve01", "vmid": 101, "name": "db01", "status": "stopped"},
            ]
        elif path.startswith("/api2/json/pools"):
            data = []
        elif path.endswith("/status/current"):
            data = {"status": "running"}
        else:
            data = {}
        body = json.dumps({"data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _has_proxmox() -> bool:
    out = subprocess.run(
        [str(Path(sys.executable).parent / "ansible-doc"), "-t", "inventory", "-l"], capture_output=True, text=True
    )
    return "community.proxmox.proxmox" in out.stdout


@pytest.mark.skipif(not _has_proxmox(), reason="Collection community.proxmox nicht installiert")
def test_real_proxmox_plugin_against_stub(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        Stub.auth.clear()
        content = PVE.format(port=server.server_address[1])
        path, env = plugin_inventory(inv(content=content), tmp_path)
        full = {**os.environ, **env, "ANSIBLE_NOCOLOR": "1"}
        out = subprocess.run(
            [str(Path(sys.executable).parent / "ansible-inventory"), "-i", str(path), "--list"],
            capture_output=True,
            text=True,
            env=full,
            timeout=60,
        )
        assert out.returncode == 0, out.stderr
        data = json.loads(out.stdout)
        hosts = data["_meta"]["hostvars"]
        assert {"web01", "db01"} <= set(hosts)
        assert "pve01" in data["proxmox_nodes"]["hosts"]
        assert "web01" in data["proxmox_all_running"]["hosts"]
        assert "PVEAPIToken=ansible@pve!tachyon=3f1c-geheim-77" in Stub.auth
    finally:
        server.shutdown()


@pytest.mark.skipif(not _has_proxmox(), reason="Collection community.proxmox nicht installiert")
def test_full_run_masks_token_and_reaches_hosts(tmp_path):
    """Ganzer Runner-Lauf (Ad-hoc ping, ohne Repository): Hosts kommen aus Proxmox, das Token erscheint nie"""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        content = (
            PVE.format(port=server.server_address[1])
            + "compose:\n  ansible_connection: \"'local'\"\n  ansible_python_interpreter: \"'"
            + sys.executable
            + "'\"\n"
        )
        spec = {
            "repo": None,
            "inventory": inv(content=content),
            "adhoc": {"module": "ping", "pattern": "web01", "args": "", "allowed_modules": ["ping"]},
            "verbosity": 3,
            "timeout": 120,
        }
        out = io.StringIO()
        code = run(spec, out)
        text = out.getvalue()
        assert code == 0, text[-3000:]
        assert "web01 | SUCCESS" in text
        assert "3f1c-geheim-77" not in text
    finally:
        server.shutdown()


@pytest.mark.skipif(not _has_proxmox(), reason="Collection community.proxmox nicht installiert")
def test_unreachable_source_fails_the_job(tmp_path):
    """Proxmox nicht erreichbar: der Job darf nicht ohne Hosts als erfolgreich enden"""
    spec = {
        "repo": None,
        "inventory": inv(content=PVE.format(port=9)),
        "adhoc": {"module": "ping", "pattern": "all", "args": "", "allowed_modules": ["ping"]},
        "timeout": 120,
    }
    out = io.StringIO()
    assert run(spec, out) != 0
    assert "3f1c-geheim-77" not in out.getvalue()


def test_unknown_plugin_is_runner_error(tmp_path):
    out = io.StringIO()
    spec = {
        "repo": None,
        "inventory": inv(plugin="x.y.z"),
        "adhoc": {"module": "ping", "pattern": "all", "args": "", "allowed_modules": ["ping"]},
    }
    assert run(spec, out) == RUNNER_ERROR
    assert "nicht erlaubt" in out.getvalue()
