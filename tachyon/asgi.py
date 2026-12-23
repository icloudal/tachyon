"""ASGI: normale Seiten über Django, die Live-Ausgabe der Jobs über WebSocket (Django Channels)

Start in Produktion: gunicorn -k uvicorn_worker.UvicornWorker tachyon.asgi:application
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tachyon.settings")
os.environ.setdefault("TACHYON_DB_POOL", "10")  # pro Webprozess, 3 Prozesse je Kopie; PostgreSQL erlaubt 100
django_asgi_app = get_asgi_application()  # zuerst: lädt die Apps, bevor Consumer importiert werden

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402
from django.urls import path  # noqa: E402

from runs.consumers import RunOutputConsumer  # noqa: E402

websocket_urlpatterns = [
    path("ws/projekte/<slug:slug>/laeufe/<int:pk>/", RunOutputConsumer.as_asgi()),
]

# Origin-Prüfung gegen ALLOWED_HOSTS verhindert Cross-Site-WebSocket-Hijacking mit dem Sitzungs-Cookie
application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        "websocket": AllowedHostsOriginValidator(AuthMiddlewareStack(URLRouter(websocket_urlpatterns))),
    }
)
