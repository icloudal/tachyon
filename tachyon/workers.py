"""Gunicorn-Worker für ASGI (Seiten und WebSocket)

proxy_headers aus: die echte Client-IP bestimmt Tachyon selbst und nur hinter vertrauenswürdigen Proxys
(TACHYON_TRUSTED_PROXIES, accounts/client_ip.py). https erkennt Django über SECURE_PROXY_SSL_HEADER
"""

from uvicorn_worker import UvicornWorker


class TachyonWorker(UvicornWorker):
    CONFIG_KWARGS = {**UvicornWorker.CONFIG_KWARGS, "proxy_headers": False, "ws": "websockets-sansio"}
