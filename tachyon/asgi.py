"""ASGI: normal pages through Django, the live output of jobs over WebSocket (Django Channels)

Start in production: gunicorn -k uvicorn_worker.UvicornWorker tachyon.asgi:application"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tachyon.settings")
os.environ.setdefault("TACHYON_DB_POOL", "10")  # per web process, 3 processes per copy; PostgreSQL allows 100
django_asgi_app = get_asgi_application()  # first: loads the apps before consumers are imported

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402
from django.urls import path  # noqa: E402

from runs.consumers import RunOutputConsumer  # noqa: E402

websocket_urlpatterns = [
    path("ws/projects/<slug:slug>/jobs/<int:pk>/", RunOutputConsumer.as_asgi()),
]

# Origin check against ALLOWED_HOSTS prevents cross-site WebSocket hijacking with the session cookie
application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        "websocket": AllowedHostsOriginValidator(AuthMiddlewareStack(URLRouter(websocket_urlpatterns))),
    }
)
