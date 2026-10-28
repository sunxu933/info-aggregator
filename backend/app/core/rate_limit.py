"""
Shared slowapi limiter instance.

Created once at import time from settings so routers can decorate sensitive
endpoints with stricter per-route limits. ``main.py`` mounts the
``SlowAPIMiddleware`` that applies ``default_limits`` to every other route.
"""

from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings

# slowapi's ``Limiter()`` implicitly loads ``.env`` through
# ``starlette.config.Config``, which opens the file with the *platform default*
# encoding (cp936 on a Chinese Windows host). A UTF-8 ``.env`` holding any
# non-ASCII character then raises ``UnicodeDecodeError`` at import time and
# takes the whole application down. We rely on no ``RATELIMIT_*`` file settings
# (every limit comes from ``settings`` below), so point slowapi at a dedicated
# ASCII-only file instead of the shared ``.env``. Environment variables still
# apply, because starlette's Config also falls back to ``os.environ``.
_RATELIMIT_CONFIG = Path(__file__).resolve().parents[2] / "ratelimit.env"

# A dedicated Redis database keeps limiter counters out of the cache/queue
# databases. Without it slowapi falls back to per-process memory, so limits are
# not shared between workers.
_RATE_LIMIT_DB = 3


def _resolve_storage_uri() -> str | None:
    """Return the Redis URL used for rate-limit counters, if any."""
    if settings.rate_limit_storage_url:
        return settings.rate_limit_storage_url
    if not settings.redis_url.startswith("redis://"):
        return None
    parts = urlsplit(settings.redis_url)
    if not parts.netloc:
        return None
    return urlunsplit(
        (parts.scheme, parts.netloc, f"/{_RATE_LIMIT_DB}", parts.query, parts.fragment)
    )


limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[settings.rate_limit_default],
    enabled=settings.rate_limit_enabled and not settings.debug,
    storage_uri=_resolve_storage_uri(),
    in_memory_fallback_enabled=True,
    # A Redis outage must never take the API down; fall back to memory limits.
    swallow_errors=True,
    config_filename=str(_RATELIMIT_CONFIG),
)
