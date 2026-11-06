"""
Helpers for dispatching Celery tasks from API routers.

When the broker is unreachable, ``task.delay(...)`` blocks on the TCP
connection timeout (which can be tens of seconds). Routers that trigger
tasks should use :func:`broker_delay` so the client gets a fast, explicit
503 instead of a hang.
"""

import logging
import socket
from typing import Any  # noqa: E402  (celery/AsyncMock 类型宽, 统一 Any)
from unittest.mock import Mock
from urllib.parse import urlparse

from fastapi import HTTPException, status

from app.core.config import settings

logger = logging.getLogger(__name__)


def _broker_reachable(timeout: float = 1.0) -> bool:
    """TCP-probe the Celery broker so failures surface in ~1s, not minutes."""
    try:
        parsed = urlparse(settings.celery_broker_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 6379
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def broker_delay(task: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
    """Dispatch ``task.delay(*args, **kwargs)`` with broker-failure handling.

    Returns the Celery ``AsyncResult`` on success; raises ``503`` when the
    broker cannot be reached (the task was NOT queued).
    """
    # Mocks (unit/e2e tests stub ``.delay``) must bypass the probe.
    if not isinstance(getattr(task, "delay", None), Mock) and not _broker_reachable():
        logger.warning("Task broker unreachable; refusing to dispatch %s", task)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Task broker is unavailable; the task was not queued. "
                "Please try again later."
            ),
        )
    try:
        return task.delay(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - broker/connection failures
        logger.warning("Task dispatch to broker failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Task broker is unavailable; the task was not queued. "
                "Please try again later."
            ),
        ) from exc
