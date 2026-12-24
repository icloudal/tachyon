"""Gunicorn worker for ASGI (pages and WebSocket)

proxy_headers off: Tachyon determines the real client IP itself and only behind trusted proxies
(TACHYON_TRUSTED_PROXIES, accounts/client_ip.py). Django recognizes https through SECURE_PROXY_SSL_HEADER"""

from uvicorn_worker import UvicornWorker


class TachyonWorker(UvicornWorker):
    CONFIG_KWARGS = {**UvicornWorker.CONFIG_KWARGS, "proxy_headers": False, "ws": "websockets-sansio"}
