"""
Tests for database base module.

Covers get_db generator, get_db_context context manager, init_db, and close_db.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import close_db, engine, get_db, get_db_context, init_db


class TestGetDb:
    """Test get_db async generator."""

    @pytest.mark.asyncio
    async def test_yields_session(self):
        """Test that get_db yields an AsyncSession."""
        async for session in get_db():
            assert isinstance(session, AsyncSession)

    @pytest.mark.asyncio
    async def test_session_is_closed_after_yield(self):
        """Test that the session is closed after the generator completes."""
        with patch("app.db.base.async_session_maker") as mock_maker:
            mock_session = AsyncMock(spec=AsyncSession)
            mock_cm = MagicMock()
            mock_cm.__aenter__ = AsyncMock(return_value=mock_session)
            mock_cm.__aexit__ = AsyncMock(return_value=False)
            mock_maker.return_value = mock_cm

            async for session in get_db():
                pass

            mock_session.close.assert_awaited()


class TestGetDbContext:
    """Test get_db_context context manager."""

    @pytest.mark.asyncio
    async def test_commits_on_success(self):
        """Test that get_db_context commits on successful block."""
        with patch("app.db.base.async_session_maker") as mock_maker:
            mock_session = AsyncMock(spec=AsyncSession)
            mock_cm = MagicMock()
            mock_cm.__aenter__ = AsyncMock(return_value=mock_session)
            mock_cm.__aexit__ = AsyncMock(return_value=False)
            mock_maker.return_value = mock_cm

            async with get_db_context() as session:
                assert session is mock_session

            mock_session.commit.assert_awaited_once()
            mock_session.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_rollbacks_on_exception(self):
        """Test that get_db_context rolls back on exception."""
        with patch("app.db.base.async_session_maker") as mock_maker:
            mock_session = AsyncMock(spec=AsyncSession)
            mock_cm = MagicMock()
            mock_cm.__aenter__ = AsyncMock(return_value=mock_session)
            mock_cm.__aexit__ = AsyncMock(return_value=False)
            mock_maker.return_value = mock_cm

            with pytest.raises(ValueError, match="test error"):
                async with get_db_context() as session:
                    raise ValueError("test error")

            mock_session.rollback.assert_awaited_once()
            mock_session.commit.assert_not_awaited()
            mock_session.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_closes_session_on_exception(self):
        """Test that session is always closed even on exception."""
        with patch("app.db.base.async_session_maker") as mock_maker:
            mock_session = AsyncMock(spec=AsyncSession)
            mock_cm = MagicMock()
            mock_cm.__aenter__ = AsyncMock(return_value=mock_session)
            mock_cm.__aexit__ = AsyncMock(return_value=False)
            mock_maker.return_value = mock_cm

            with pytest.raises(RuntimeError):
                async with get_db_context() as session:
                    raise RuntimeError("db error")

            mock_session.close.assert_awaited_once()


class TestInitDb:
    """Test init_db function."""

    @pytest.mark.asyncio
    async def test_init_db_runs_sync(self):
        """Test that init_db runs a sync operation on the engine."""
        with patch("app.db.base.engine") as mock_engine:
            mock_conn = AsyncMock()
            mock_begin = MagicMock()
            mock_begin.__aenter__ = AsyncMock(return_value=mock_conn)
            mock_begin.__aexit__ = AsyncMock(return_value=False)
            mock_engine.begin.return_value = mock_begin

            await init_db()

            mock_conn.run_sync.assert_awaited_once()


class TestCloseDb:
    """Test close_db function."""

    @pytest.mark.asyncio
    async def test_disposes_engine(self):
        """Test that close_db disposes the engine."""
        with patch("app.db.base.engine") as mock_engine:
            mock_engine.dispose = AsyncMock()
            await close_db()
            mock_engine.dispose.assert_awaited_once()
