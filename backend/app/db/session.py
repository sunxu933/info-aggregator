"""Database session management for dependency injection."""

from app.db.base import get_db

# Export get_db as get_session for consistency with route implementations
get_session = get_db

__all__ = ["get_session", "get_db"]
