"""Callback: merkt sich pro Host, ob Systemupdates installiert wurden und ob ein Neustart aussteht

Gelesen werden nur die Ergebnisse bekannter Module (apt, dnf, win_updates, reboot …), nie deren Text: in die Datei
kommen nur Wahrheitswerte und Zahlen. Aktiv, wenn TACHYON_PATCH_FILE gesetzt ist
"""

import json
import os

from ansible.plugins.callback import CallbackBase

DOCUMENTATION = """
name: tachyon_patch
type: aggregate
short_description: Update-Stand pro Host für Tachyon
description: Schreibt pro Host nach TACHYON_PATCH_FILE, ob Updates installiert wurden und ein Neustart aussteht
"""

REBOOT_FILES = ("/var/run/reboot-required", "/run/reboot-required")
# Paketmodule: «alles aktualisieren» ist name "*" mit state latest
ALL_LATEST = {"apt", "dnf", "dnf5", "yum", "zypper", "package", "apk", "pacman"}


def _true(value) -> bool:
    return str(value).lower() in ("true", "yes", "1", "on")


def _names(value) -> list:
    return value if isinstance(value, list) else [x.strip() for x in str(value or "").split(",")]


def is_upgrade(module: str, args: dict) -> bool:
    """Aktualisiert dieser Aufruf das ganze System (und nicht nur ein einzelnes Paket)?"""
    if module == "win_updates":
        return str(args.get("state") or "installed") != "searched"
    if module == "apt" and str(args.get("upgrade") or "no").lower() in ("yes", "true", "safe", "dist", "full"):
        return True
    if module in ("apk", "pacman") and _true(args.get("upgrade")):
        return True
    if module == "zypper" and str(args.get("state")) == "dist-upgrade":
        return True
    names = _names(args.get("name") or args.get("pkg"))
    return module in ALL_LATEST and "*" in names and str(args.get("state")) == "latest"


def read(module: str, args: dict, result: dict, check: bool) -> dict:
    """Was dieses Ergebnis über den Update-Stand sagt; leer, wenn nichts"""
    out: dict = {}
    if is_upgrade(module, args):
        out["failed" if result.get("failed") else "patched"] = True
        if check:
            out.pop("patched", None)
        for key, field in (("installed_update_count", "count"), ("failed_update_count", "errors")):
            if isinstance(result.get(key), int) and not check:
                out[field] = result[key]
    if module == "win_updates" and isinstance(result.get("reboot_required"), bool):
        out["reboot"] = result["reboot_required"]
        # Windows lehnt neue Updates ab, bis neu gestartet ist: ein offener Neustart, kein fehlgeschlagenes Update
        if out["reboot"] and not result.get("failed_update_count"):
            out.pop("failed", None)
    elif module in ("reboot", "win_reboot") and result.get("rebooted") is True:
        out["reboot"] = False
    elif module == "stat" and str(args.get("path")) in REBOOT_FILES and isinstance(result.get("stat"), dict):
        out["reboot"] = bool(result["stat"].get("exists"))
    return out


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "aggregate"
    CALLBACK_NAME = "tachyon_patch"
    CALLBACK_NEEDS_ENABLED = True

    def __init__(self):
        super().__init__()
        self._hosts: dict[str, dict] = {}

    def _note(self, result, failed: bool = False) -> None:
        # Ein Fehler hier darf nie einen Job stören
        try:
            module = str(getattr(result._task, "action", "")).rsplit(".", 1)[-1]
            data = result._result
            check = bool(getattr(result._task, "check_mode", False))
            for item in data.get("results") if isinstance(data.get("results"), list) else [data]:
                if not isinstance(item, dict) or item.get("skipped"):
                    continue
                args = (item.get("invocation") or {}).get("module_args") or getattr(result._task, "args", None) or {}
                found = read(module, args, {**item, "failed": failed or bool(item.get("failed"))}, check)
                if not found:
                    continue
                host = self._hosts.setdefault(result._host.get_name(), {})
                if found.get("failed"):
                    host.pop("patched", None)
                elif found.get("patched"):
                    # Mehrere Durchgänge (erst Pakete, dann Kernel) zählen zusammen
                    found["count"] = host.get("count", 0) + found["count"] if "count" in found else host.get("count")
                    host.pop("failed", None)
                host.update({k: v for k, v in found.items() if v is not None})
        except Exception:  # noqa: BLE001
            return

    def v2_runner_on_ok(self, result):
        self._note(result)

    def v2_runner_on_failed(self, result, ignore_errors=False):
        self._note(result, failed=True)

    def v2_playbook_on_stats(self, stats):
        path = os.environ.get("TACHYON_PATCH_FILE")
        if path and self._hosts:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(self._hosts, fh)
