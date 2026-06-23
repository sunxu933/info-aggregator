"""
Logging configuration and utilities.
"""

import logging
import sys
from typing import Any

from app.core.config import settings


def setup_logging() -> None:
    """Setup application logging based on configuration."""
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    # Configure root logger
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )


def get_logger(name: str) -> logging.Logger:
    """
    Get a logger instance with the given name.

    Args:
        name: Logger name (typically __name__ of the module)

    Returns:
        Logger instance
    """
    return logging.getLogger(name)


class LoggerMixin:
    """Mixin class to add logging capability to any class."""

    @property
    def logger(self) -> logging.Logger:
        """Get logger for this class."""
        return get_logger(self.__class__.__name__)


def log_method_call(method: Any, *args: Any, **kwargs: Any) -> None:
    """
    Log method call with arguments.

    Args:
        method: Method being called
        *args: Positional arguments
        **kwargs: Keyword arguments
    """
    logger = get_logger(method.__self__.__class__.__name__)
    logger.debug(
        f"Calling {method.__name__} with args={args}, kwargs={kwargs.keys()}"
    )
