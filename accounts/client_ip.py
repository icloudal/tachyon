"""Echte Client-IP hinter einem Reverse-Proxy (Traefik)

X-Forwarded-For wird nur ausgewertet, wenn die Verbindung von einem vertrauenswürdigen Proxy kommt.
Von rechts gelesen zählt die erste Adresse, die kein vertrauenswürdiger Proxy ist
"""

import ipaddress
import re

from django.conf import settings


def _networks():
    return [ipaddress.ip_network(n, strict=False) for n in getattr(settings, "TACHYON_TRUSTED_PROXIES", [])]


def _trusted(addr: str, nets) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return any(ip in n for n in nets)


def client_ip(request) -> str:
    remote = request.META.get("REMOTE_ADDR", "")
    nets = _networks()
    if not nets or not _trusted(remote, nets):
        return remote
    hops = [h.strip() for h in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if h.strip()]
    for hop in reversed(hops):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return remote
        if not _trusted(hop, nets):
            return hop
    return remote


def login_context(request) -> dict:
    """Für die Anmeldung: von welcher Adresse an welchen Server. Ohne Port, der verrät etwas über den Aufbau"""
    return {"client_ip": client_ip(request), "server_name": re.sub(r":\d+$", "", request.get_host())}
