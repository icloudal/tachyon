"""Dynamische Inventories: ein Ansible-Inventory-Plugin fragt die Hosts bei jedem Job neu ab.

Erlaubt sind nur die Plugins in SOURCES. Zugangsdaten stehen nie in der Konfiguration, sondern kommen aus einem
Credential und werden dem Job als Umgebungsvariablen übergeben (so wie es die Plugins vorsehen)."""

import re

import yaml
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from tachyon import safeyaml

# Quelle -> Plugin, Dateiname (das Plugin erkennt seine Datei an der Endung), Credential-Art, verbotene Schlüssel
SOURCES = {
    "proxmox": {
        "plugin": "community.proxmox.proxmox",
        "filename": "tachyon.proxmox.yml",
        "credential": "proxmox",
        "forbidden": {"user", "password", "token_id", "token_secret"},
    },
    "azure": {
        "plugin": "azure.azcollection.azure_rm",
        "filename": "tachyon.azure_rm.yml",
        "credential": "azure",
        "forbidden": {"client_id", "secret", "tenant", "subscription_id", "ad_user", "password", "profile"},
    },
}
EXAMPLES = {
    "proxmox": (
        "plugin: community.proxmox.proxmox\n"
        "url: https://pve01.example.ch:8006\n"
        "validate_certs: true\n"
        "want_facts: true\n"
        "keyed_groups:\n"
        "  - key: proxmox_tags_parsed\n"
        '    separator: ""\n'
        "    prefix: tag_\n"
        "filters:\n"
        "  - proxmox_status == 'running'\n"
    ),
    "azure": (
        "plugin: azure.azcollection.azure_rm\n"
        "auth_source: env\n"
        "include_vm_resource_groups:\n"
        "  - rg-produktion\n"
        "plain_host_names: true\n"
        "keyed_groups:\n"
        "  - prefix: tag\n"
        "    key: tags\n"
    ),
}
# Lookups könnten Dateien oder Umgebungsvariablen (also die Zugangsdaten) in Host-Variablen schreiben
LOOKUP = re.compile(r"\b(lookup|query|q)\s*\(")
MAX_CONFIG = 20_000


def validate_config(source: str, content: str) -> dict:
    if source not in SOURCES:
        raise ValidationError(_("Unbekannte Quelle"))
    meta = SOURCES[source]
    if len(content) > MAX_CONFIG:
        raise ValidationError(_("Konfiguration zu lang"))
    try:
        data = safeyaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise ValidationError(_("Kein gültiges YAML: %(e)s") % {"e": str(exc).splitlines()[0]}) from exc
    if not isinstance(data, dict):
        raise ValidationError(_("Die Konfiguration muss ein YAML-Objekt sein"))
    if data.get("plugin") != meta["plugin"]:
        raise ValidationError(_("Bei «plugin:» muss %(p)s stehen") % {"p": meta["plugin"]})
    found = sorted(meta["forbidden"] & set(data))
    if found:
        raise ValidationError(
            _("Zugangsdaten gehören ins Credential, nicht in die Konfiguration: %(k)s") % {"k": ", ".join(found)}
        )
    if source == "azure" and data.get("auth_source", "env") not in ("env", "auto"):
        raise ValidationError(_("auth_source muss «env» sein: die Anmeldung kommt aus dem Credential"))
    if LOOKUP.search(content):
        raise ValidationError(_("Lookups sind in der Konfiguration nicht erlaubt"))
    return data


def credential_env(source: str, credential) -> tuple[dict, list[str]]:
    """Umgebungsvariablen für das Plugin und die Werte, die in der Ausgabe maskiert werden"""
    secret = credential.reveal()
    p = credential.params or {}
    if source == "proxmox":
        env = {
            "PROXMOX_USER": p.get("api_user", ""),
            "PROXMOX_TOKEN_ID": p.get("token_id", ""),
            "PROXMOX_TOKEN_SECRET": secret,
        }
    else:
        env = {
            "AZURE_TENANT": p.get("tenant_id", ""),
            "AZURE_CLIENT_ID": p.get("client_id", ""),
            "AZURE_SUBSCRIPTION_ID": p.get("subscription_id", ""),
            "AZURE_SECRET": secret,
        }
    return env, [secret]
