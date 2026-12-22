"""Runner-Profile: wo und wie die Job-Pods eines Projekts in Kubernetes laufen

nodeSelector und Tolerations legen die Knoten fest (z. B. eigene Knoten in der DMZ), CPU und Speicher überschreiben
die globalen Grenzen. Jeder Job-Pod trägt die Labels tachyon/project und tachyon/runner-profile, damit eigene
NetworkPolicies pro Projekt oder Profil möglich sind
"""

import re

import yaml
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from tachyon import safeyaml

# Kubernetes-Label: optionales DNS-Präfix, Name bis 63 Zeichen; Wert bis 63 Zeichen
LABEL_KEY = re.compile(r"^([a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?/)?[A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?$")
LABEL_VALUE = re.compile(r"^([A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?)?$")
CPU = re.compile(r"^([1-9][0-9]{0,2}|[1-9][0-9]{0,5}m|0\.[0-9]{1,3})$")
MEMORY = re.compile(r"^[1-9][0-9]{0,5}(Mi|Gi)$")
EFFECTS = {"NoSchedule", "PreferNoSchedule", "NoExecute"}


def _load(text):
    try:
        return safeyaml.safe_load(text or "")
    except yaml.YAMLError as exc:
        raise ValidationError(_("Kein gültiges YAML")) from exc


def parse_node_selector(text: str) -> dict:
    data = _load(text) or {}
    if not isinstance(data, dict) or len(data) > 10:
        raise ValidationError(_("Zuordnung Label: Wert, z. B. «tachyon/zone: dmz»"))
    out = {}
    for k, v in data.items():
        k, v = str(k), "" if v is None else str(v)
        if not LABEL_KEY.match(k) or not LABEL_VALUE.match(v):
            raise ValidationError(_("Ungültiges Label %(k)s=%(v)s") % {"k": k, "v": v})
        out[k] = v
    return out


def parse_tolerations(text: str) -> list:
    data = _load(text) or []
    if not isinstance(data, list) or len(data) > 10:
        raise ValidationError(_("Liste von Tolerations, z. B. «- key: dmz, operator: Exists, effect: NoSchedule»"))
    out = []
    for item in data:
        if not isinstance(item, dict) or set(item) - {"key", "operator", "value", "effect", "tolerationSeconds"}:
            raise ValidationError(_("Erlaubt sind key, operator, value, effect, tolerationSeconds"))
        t = {}
        op = item.get("operator", "Equal")
        if op not in ("Equal", "Exists"):
            raise ValidationError(_("operator ist Equal oder Exists"))
        t["operator"] = op
        if "key" in item:
            if not LABEL_KEY.match(str(item["key"])):
                raise ValidationError(_("Ungültiger key %(k)s") % {"k": item["key"]})
            t["key"] = str(item["key"])
        if "value" in item:
            if op == "Exists" or not LABEL_VALUE.match(str(item["value"])):
                raise ValidationError(_("value nur mit operator Equal und als gültiger Label-Wert"))
            t["value"] = str(item["value"])
        if "effect" in item:
            if item["effect"] not in EFFECTS:
                raise ValidationError(_("effect ist NoSchedule, PreferNoSchedule oder NoExecute"))
            t["effect"] = item["effect"]
        if "tolerationSeconds" in item:
            if not isinstance(item["tolerationSeconds"], int) or item["tolerationSeconds"] < 0:
                raise ValidationError(_("tolerationSeconds ist eine ganze Zahl ab 0"))
            t["tolerationSeconds"] = item["tolerationSeconds"]
        out.append(t)
    return out


def apply(pod_spec: dict, profile) -> None:
    """Profil in die Pod-Spezifikation übernehmen"""
    if profile.node_selector:
        pod_spec["nodeSelector"] = dict(profile.node_selector)
    if profile.tolerations:
        pod_spec["tolerations"] = list(profile.tolerations)
    limits = pod_spec["containers"][0]["resources"]["limits"]
    if profile.cpu_limit:
        limits["cpu"] = profile.cpu_limit
    if profile.memory_limit:
        limits["memory"] = profile.memory_limit
