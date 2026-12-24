"""Real client IP behind a reverse proxy (Traefik)

X-Forwarded-For only counts if the connection comes from a trusted proxy. Read from the right, the first address
that is not a trusted proxy is used"""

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
    """For the sign-in page: from which address to which server. Without the port, which would reveal something about
    the setup"""
    return {"client_ip": client_ip(request), "server_name": re.sub(r":\d+$", "", request.get_host())}
