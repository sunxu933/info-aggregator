"""
Tests for app.db.session module.

Covers the get_session alias and module exports.
"""

import pytest


@pytest.mark.unit
class TestSessionModule:
    """Tests for the session module exports."""

    def test_get_session_is_get_db(self) -> None:
        """Test that get_session is an alias for get_db."""
        from app.db.base import get_db
        from app.db.session import get_db as session_get_db
        from app.db.session import get_session

        assert get_session is get_db
        assert get_session is session_get_db

    def test_get_session_is_callable(self) -> None:
        """Test that get_session is callable."""
        from app.db.session import get_session

        assert callable(get_session)

    def test_get_db_is_callable(self) -> None:
        """Test that get_db from session module is callable."""
        from app.db.session import get_db

        assert callable(get_db)

    def test_module_all_exports(self) -> None:
        """Test __all__ exports expected names."""
        from app.db import session as session_module

        assert "get_session" in session_module.__all__
        assert "get_db" in session_module.__all__
        assert len(session_module.__all__) == 2
