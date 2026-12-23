import pytest
from django.test import override_settings

from inventories.parse import InventoryError, parse_static

INI = """
[web]
web-01 ansible_host=10.0.0.11
web-02

[db]
db-01

[prod:children]
web
db
"""

YAML = """
all:
  children:
    web:
      hosts:
        web-01:
          ansible_host: 10.0.0.11
        web-02:
"""


def test_ini():
    t = parse_static(INI, "ini")
    assert t.groups["web"].hosts == ["web-01", "web-02"]
    assert t.groups["prod"].children == ["db", "web"]
    assert t.host_count == 3


def test_yaml():
    t = parse_static(YAML, "yaml")
    assert t.groups["web"].hosts == ["web-01", "web-02"]
    assert t.host_count == 2


def test_yaml_plugin_rejected():
    with pytest.raises(InventoryError, match="Plugins"):
        parse_static("plugin: script\nscript: /bin/sh\n", "yaml")


def test_jinja_not_executed(tmp_path):
    marker = tmp_path / "pwned"
    content = f"[web]\nweb-01 x=\"{{{{ lookup('pipe', 'touch {marker}') }}}}\"\n"
    t = parse_static(content, "ini")
    assert t.host_count == 1
    assert not marker.exists()


def test_invalid_ini():
    with pytest.raises(InventoryError):
        parse_static("[web\nweb-01\n", "ini")


def test_empty_rejected():
    with pytest.raises(InventoryError, match="leer"):
        parse_static("   \n", "ini")


def test_timeout(tmp_path):
    sleeper = tmp_path / "sleeper"
    sleeper.write_text("#!/bin/sh\nsleep 30\n")
    sleeper.chmod(0o755)
    with override_settings(TACHYON_INVENTORY_BINARY=str(sleeper), TACHYON_INVENTORY_TIMEOUT=1):
        with pytest.raises(InventoryError, match="Zeitüberschreitung"):
            parse_static("[web]\nx\n", "ini")


def test_finds_ansible_inventory_next_to_python(monkeypatch):
    # Webserver ohne aktiviertes venv (WSL-Start): ansible-inventory liegt neben dem Interpreter
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    tree = parse_static(INI, "ini")
    assert "web-01" in str(tree)


def test_missing_binary_is_validation_error(settings):
    settings.TACHYON_INVENTORY_BINARY = "/nicht/vorhanden/ansible-inventory"
    with pytest.raises(InventoryError, match="nicht gefunden"):
        parse_static(INI, "ini")


def test_saved_inventory_is_parsed_once(monkeypatch):
    from inventories import parse

    calls = []
    real = parse.parse_static
    monkeypatch.setattr(parse, "parse_static", lambda *a: calls.append(a) or real(*a))
    parse.parse_saved.cache_clear()
    assert parse.parse_saved(INI, "ini") is parse.parse_saved(INI, "ini") and len(calls) == 1
    for _ in range(2):
        with pytest.raises(InventoryError):
            parse.parse_saved("   ", "ini")
    assert len(calls) == 3
