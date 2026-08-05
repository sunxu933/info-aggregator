"""
Shared slowapi limiter instance.

Created once at import time from settings so routers can decorate sensitive
endpoints with stricter per-route limits. ``main.py`` mounts the
``SlowAPIMiddleware`` that applies ``default_limits`` to every other route.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[settings.rate_limit_default],
    enabled=settings.rate_limit_enabled and not settings.debug,
    storage_uri=settings.rate_limit_storage_url or None,
    in_memory_fallback_enabled=True,
)
