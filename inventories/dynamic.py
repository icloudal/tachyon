"""Dynamic inventories: an Ansible inventory plugin queries the hosts anew for every job.

Only the plugins in SOURCES are allowed. Credentials are never in the configuration, they come from a credential and
are passed to the job as environment variables (the way the plugins intend it)."""

import re

import yaml
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from tachyon import safeyaml

# Source -> plugin, file name (the plugin recognizes its file by the ending), credential kind, forbidden keys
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
        "  - rg-production\n"
        "plain_host_names: true\n"
        "keyed_groups:\n"
        "  - prefix: tag\n"
        "    key: tags\n"
    ),
}
# Lookups could write files or environment variables (that is, the credentials) into host variables
LOOKUP = re.compile(r"\b(lookup|query|q)\s*\(")
MAX_CONFIG = 20_000


def validate_config(source: str, content: str) -> dict:
    if source not in SOURCES:
        raise ValidationError(_("Unknown source"))
    meta = SOURCES[source]
    if len(content) > MAX_CONFIG:
        raise ValidationError(_("Configuration too long"))
    try:
        data = safeyaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise ValidationError(_("Not valid YAML: %(e)s") % {"e": str(exc).splitlines()[0]}) from exc
    if not isinstance(data, dict):
        raise ValidationError(_("The configuration must be a YAML mapping"))
    if data.get("plugin") != meta["plugin"]:
        raise ValidationError(_("“plugin:” must be %(p)s") % {"p": meta["plugin"]})
    found = sorted(meta["forbidden"] & set(data))
    if found:
        raise ValidationError(
            _("Credentials belong in the credential, not in the configuration: %(k)s") % {"k": ", ".join(found)}
        )
    if source == "azure" and data.get("auth_source", "env") not in ("env", "auto"):
        raise ValidationError(_("auth_source must be “env”: the login comes from the credential"))
    if LOOKUP.search(content):
        raise ValidationError(_("Lookups are not allowed in the configuration"))
    return data


def credential_env(source: str, credential) -> tuple[dict, list[str]]:
    """Environment variables for the plugin and the values that are masked in the output"""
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
