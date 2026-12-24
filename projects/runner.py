"""Runner profiles: where and how the job pods of a project run in Kubernetes

nodeSelector and tolerations decide on the nodes (e.g. separate nodes in the DMZ), CPU and memory override the
global limits. Every job pod has the labels tachyon/project and tachyon/runner-profile, so that separate
NetworkPolicies per project or profile are possible"""

import re

import yaml
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from tachyon import safeyaml

# Kubernetes label: optional DNS prefix, name up to 63 characters; value up to 63 characters
LABEL_KEY = re.compile(r"^([a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?/)?[A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?$")
LABEL_VALUE = re.compile(r"^([A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?)?$")
CPU = re.compile(r"^([1-9][0-9]{0,2}|[1-9][0-9]{0,5}m|0\.[0-9]{1,3})$")
MEMORY = re.compile(r"^[1-9][0-9]{0,5}(Mi|Gi)$")
EFFECTS = {"NoSchedule", "PreferNoSchedule", "NoExecute"}


def _load(text):
    try:
        return safeyaml.safe_load(text or "")
    except yaml.YAMLError as exc:
        raise ValidationError(_("Not valid YAML")) from exc


def parse_node_selector(text: str) -> dict:
    data = _load(text) or {}
    if not isinstance(data, dict) or len(data) > 10:
        raise ValidationError(_("Mapping label: value, e.g. “tachyon/zone: dmz”"))
    out = {}
    for k, v in data.items():
        k, v = str(k), "" if v is None else str(v)
        if not LABEL_KEY.match(k) or not LABEL_VALUE.match(v):
            raise ValidationError(_("Invalid label %(k)s=%(v)s") % {"k": k, "v": v})
        out[k] = v
    return out


def parse_tolerations(text: str) -> list:
    data = _load(text) or []
    if not isinstance(data, list) or len(data) > 10:
        raise ValidationError(_("List of tolerations, e.g. “- key: dmz, operator: Exists, effect: NoSchedule”"))
    out = []
    for item in data:
        if not isinstance(item, dict) or set(item) - {"key", "operator", "value", "effect", "tolerationSeconds"}:
            raise ValidationError(_("Allowed: key, operator, value, effect, tolerationSeconds"))
        t = {}
        op = item.get("operator", "Equal")
        if op not in ("Equal", "Exists"):
            raise ValidationError(_("operator is Equal or Exists"))
        t["operator"] = op
        if "key" in item:
            if not LABEL_KEY.match(str(item["key"])):
                raise ValidationError(_("Invalid key %(k)s") % {"k": item["key"]})
            t["key"] = str(item["key"])
        if "value" in item:
            if op == "Exists" or not LABEL_VALUE.match(str(item["value"])):
                raise ValidationError(_("value only with operator Equal and as a valid label value"))
            t["value"] = str(item["value"])
        if "effect" in item:
            if item["effect"] not in EFFECTS:
                raise ValidationError(_("effect is NoSchedule, PreferNoSchedule or NoExecute"))
            t["effect"] = item["effect"]
        if "tolerationSeconds" in item:
            if not isinstance(item["tolerationSeconds"], int) or item["tolerationSeconds"] < 0:
                raise ValidationError(_("tolerationSeconds is a whole number from 0"))
            t["tolerationSeconds"] = item["tolerationSeconds"]
        out.append(t)
    return out


def apply(pod_spec: dict, profile) -> None:
    """Apply the profile to the pod specification"""
    if profile.node_selector:
        pod_spec["nodeSelector"] = dict(profile.node_selector)
    if profile.tolerations:
        pod_spec["tolerations"] = list(profile.tolerations)
    limits = pod_spec["containers"][0]["resources"]["limits"]
    if profile.cpu_limit:
        limits["cpu"] = profile.cpu_limit
    if profile.memory_limit:
        limits["memory"] = profile.memory_limit
