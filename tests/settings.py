"""Settings for the tests: fixed values that are only valid locally, then load the real settings"""

import base64
import os

os.environ.setdefault("TACHYON_ENV", "test")
os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-" + "x" * 50)
os.environ.setdefault("DB_NAME", "tachyon")
os.environ.setdefault("DB_USER", "tachyon")
os.environ.setdefault("DB_PASSWORD", "devpass-only-local")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("TACHYON_ENCRYPTION_KEYS", "k1:" + base64.b64encode(b"\x01" * 32).decode())

from tachyon.settings import *  # noqa: E402,F403

# The tests compare with the English source texts
FALLBACK_LANGUAGE = "en"
