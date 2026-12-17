"""Forwards to agora.wsgi; see mta2/__init__.py."""

import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mta2.settings")

from agora.wsgi import application  # noqa: E402,F401
