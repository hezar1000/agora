"""Forwards to agora.asgi; see mta2/__init__.py."""

import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mta2.settings")

from agora.asgi import application  # noqa: E402,F401
