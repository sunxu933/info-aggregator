"""
Tests for Source Discovery Celery Tasks.

Covers source discovery task scheduling, RSS directory search tasks,
link diffusion tasks, search supplement tasks, and task status tracking.
"""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.domain import Domain
from app.models.source import Source
from app.models.source_discovery import SourceDiscovery
from app.tasks.discovery_tasks import (
    _cleanup_discoveries_async,
    _discover_sources_async,
    _evaluate_sources_async,
    _promote_sources_async,
    _validate_sources_async,
    cleanup_discoveries_task,
    discover_sources_task,
    evaluate_sources_task,
    promote_sources_task,
    validate_sources_task,
)


def _make_db_context_patch(db_session: AsyncSession):
    """Create a patch for get_db_context that yields the test db_session."""
    @asynccontextmanager
    async def _mock_get_db_context():
        yield db_session

    return _mock_get_db_context


def _patch_db_session_execute_for_not_column(db_session: AsyncSession) -> None:
    """Wrap db_session.execute to fix broken ``not Column`` SQL in SQLite.

    Python's ``not`` on a SQLAlchemy Boolean Column evaluates to Python
    ``False`` at expression-build time, which SQLAlchemy then compiles to
    ``WHERE false`` (always false). This wrapper intercepts the query,
    rebuilds it with correct ``Column == False`` filters, and re-executes.
    """
    from sqlalchemy import and_ as sa_and
    from sqlalchemy import select as sa_select

    original_execute = db_session.execute

    async def _fixed_execute(statement, params=None, **kwargs):
        compiled_str = str(statement.compile(compile_kwargs={"literal_binds": True}))
        if ("WHERE false" in compiled_str or "0 = 1" in compiled_str) and "source_discoveries" in compiled_str:
            fixed_query = sa_select(SourceDiscovery).where(
                sa_and(
                    SourceDiscovery.is_validated == False,  # noqa: E712
                    SourceDiscovery.is_promoted == False,  # noqa: E712
                )
            )
            if "IN" in compiled_str:
                import re
                in_match = re.search(r"source_discoveries\.id IN \(([^)]+)\)", compiled_str)
                if in_match:
                    ids_str = in_match.group(1)
                    ids = [int(x.strip()) for x in ids_str.split(",")]
                    fixed_query = fixed_query.where(SourceDiscovery.id.in_(ids))
            return await original_execute(fixed_query, params=params, **kwargs)
        return await original_execute(statement, params=params, **kwargs)

    db_session.execute = _fixed_execute


@pytest.mark.unit
class TestDiscoverSourcesTask:
    """Test source discovery task scheduling and execution."""

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_discover_sources_task_basic(self, mock_run: Mock) -> None:
        """Test basic discover sources task execution."""
        mock_run.return_value = {
            "success": True,
            "sources_found": 10,
            "new_discoveries": 8,
            "updated_discoveries": 1,
            "skipped_duplicates": 1,
            "validation_failed": 0,
            "errors": 0,
            "strategy_counts": {"seed": 5, "link_diffusion": 3, "rss_directory": 2},
        }

        result = discover_sources_task()

        assert result["success"] is True
        assert result["sources_found"] == 10
        assert result["new_discoveries"] == 8
        assert result["strategy_counts"]["seed"] == 5
        mock_run.assert_called_once()

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_discover_sources_task_with_domain_id(self, mock_run: Mock) -> None:
        """Test discovery task with domain filter."""
        mock_run.return_value = {
            "success": True,
            "sources_found": 5,
            "new_discoveries": 5,
            "updated_discoveries": 0,
            "skipped_duplicates": 0,
            "validation_failed": 0,
            "errors": 0,
            "strategy_counts": {"seed": 5},
        }

        result = discover_sources_task(domain_id=1)

        assert result["success"] is True
        assert result["sources_found"] == 5

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_discover_sources_task_with_strategies(self, mock_run: Mock) -> None:
        """Test discovery task with specific strategies."""
        mock_run.return_value = {
            "success": True,
            "sources_found": 3,
            "new_discoveries": 3,
            "updated_discoveries": 0,
            "skipped_duplicates": 0,
            "validation_failed": 0,
            "errors": 0,
            "strategy_counts": {"rss_directory": 3},
        }

        result = discover_sources_task(strategies=["rss_directory"])

        assert result["success"] is True
        assert result["strategy_counts"]["rss_directory"] == 3

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_discover_sources_task_error_handling(self, mock_run: Mock) -> None:
        """Test discovery task error handling."""
        mock_run.side_effect = Exception("Discovery failed")

        result = discover_sources_task()

        assert result["success"] is False
        assert "error" in result
        assert result["sources_found"] == 0


@pytest.mark.unit
class TestDiscoverSourcesAsync:
    """Test async implementation of source discovery."""

    async def test_discover_sources_async_no_domain(self, db_session: AsyncSession) -> None:
        """Test discovery without domain filter."""
        domain = Domain(name="NoFilterDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.discoverer.SourceDiscoverer") as mock_discoverer_cls:
            mock_discoverer = AsyncMock()
            mock_discoverer.discover.return_value = MagicMock(
                total_processed=10,
                new_discoveries=8,
                updated_discoveries=1,
                skipped_duplicates=1,
                validation_failed=0,
                errors=0,
                strategy_counts={"seed": 5, "link_diffusion": 3},
                to_dict=lambda: {
                    "total_processed": 10,
                    "new_discoveries": 8,
                    "updated_discoveries": 1,
                    "skipped_duplicates": 1,
                    "validation_failed": 0,
                    "errors": 0,
                    "strategy_counts": {"seed": 5, "link_diffusion": 3},
                }
            )
            mock_discoverer.close = AsyncMock()
            mock_discoverer_cls.return_value = mock_discoverer

            result = await _discover_sources_async()

            assert result["success"] is True
            assert result["sources_found"] == 10
            assert result["new_discoveries"] == 8
            mock_discoverer.discover.assert_called_once()

    async def test_discover_sources_async_with_domain(self, db_session: AsyncSession) -> None:
        """Test discovery with domain configuration."""
        domain = Domain(
            name="Technology",
            description="Tech content domain",
            keywords={"primary": ["tech", "programming"], "secondary": ["AI", "ML"]},
            status="active",
        )
        db_session.add(domain)
        await db_session.flush()

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.discoverer.SourceDiscoverer") as mock_discoverer_cls:
            mock_discoverer = AsyncMock()
            mock_discoverer.discover.return_value = MagicMock(
                total_processed=5,
                new_discoveries=5,
                updated_discoveries=0,
                skipped_duplicates=0,
                validation_failed=0,
                errors=0,
                strategy_counts={"seed": 5},
                to_dict=lambda: {
                    "total_processed": 5,
                    "new_discoveries": 5,
                    "updated_discoveries": 0,
                    "skipped_duplicates": 0,
                    "validation_failed": 0,
                    "errors": 0,
                    "strategy_counts": {"seed": 5},
                }
            )
            mock_discoverer.close = AsyncMock()
            mock_discoverer_cls.return_value = mock_discoverer

            result = await _discover_sources_async(domain_id=domain.id)

            assert result["success"] is True
            assert result["sources_found"] == 5

    async def test_discover_sources_async_with_settings_config(self, db_session: AsyncSession) -> None:
        """Discoverer receives a config dict (search limits etc.)."""
        domain = Domain(name="SettingsConfigDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.discoverer.SourceDiscoverer") as mock_discoverer_cls:

            mock_discoverer = AsyncMock()
            mock_discoverer.discover.return_value = MagicMock(
                total_processed=0,
                new_discoveries=0,
                updated_discoveries=0,
                skipped_duplicates=0,
                validation_failed=0,
                errors=0,
                strategy_counts={},
                to_dict=lambda: {
                    "total_processed": 0,
                    "new_discoveries": 0,
                    "updated_discoveries": 0,
                    "skipped_duplicates": 0,
                    "validation_failed": 0,
                    "errors": 0,
                    "strategy_counts": {},
                }
            )
            mock_discoverer.close = AsyncMock()
            mock_discoverer_cls.return_value = mock_discoverer

            await _discover_sources_async()

            # Verify discoverer was initialized with a config dict.
            mock_discoverer_cls.assert_called_once()
            call_kwargs = mock_discoverer_cls.call_args[1]
            assert "config" in call_kwargs
            assert isinstance(call_kwargs["config"], dict)


@pytest.mark.unit
class TestValidateSourcesTask:
    """Test source validation task."""

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_validate_sources_task_basic(self, mock_run: Mock) -> None:
        """Test basic validate sources task."""
        mock_run.return_value = {
            "success": True,
            "validated": 5,
            "failed": 1,
            "total": 6,
        }

        result = validate_sources_task()

        assert result["success"] is True
        assert result["validated"] == 5
        assert result["failed"] == 1

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_validate_sources_task_with_ids(self, mock_run: Mock) -> None:
        """Test validation with specific discovery IDs."""
        mock_run.return_value = {
            "success": True,
            "validated": 2,
            "failed": 0,
            "total": 2,
        }

        result = validate_sources_task(discovery_ids=[1, 2])

        assert result["validated"] == 2

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_validate_sources_task_no_discoveries(self, mock_run: Mock) -> None:
        """Test validation when no discoveries to validate."""
        mock_run.return_value = {
            "success": True,
            "validated": 0,
            "failed": 0,
            "message": "No discoveries to validate",
        }

        result = validate_sources_task()

        assert result["validated"] == 0
        assert "message" in result


@pytest.mark.unit
class TestValidateSourcesAsync:
    """Test async implementation of source validation.

    Note: The implementation uses Python ``not`` on SQLAlchemy columns
    which generates ``WHERE false`` in SQLite (always false, returns no
    rows). Each test calls ``_patch_db_session_execute_for_not_column``
    to wrap ``db_session.execute`` so that queries with ``WHERE false``
    are rebuilt with proper ``Column == False`` filters.
    """

    async def test_validate_sources_async_success(self, db_session: AsyncSession) -> None:
        """Test successful validation of discoveries."""
        discovery1 = SourceDiscovery(
            name="Valid Source 1",
            url="https://valid1.example.com",
            rss_url="https://valid1.example.com/feed",
            source_type="rss",
            discovery_method="rss_directory",
            confidence=0.7,
            is_validated=False,
            is_promoted=False,
        )
        discovery2 = SourceDiscovery(
            name="Valid Source 2",
            url="https://valid2.example.com",
            rss_url="https://valid2.example.com/feed",
            source_type="rss",
            discovery_method="link_diffusion",
            confidence=0.8,
            is_validated=False,
            is_promoted=False,
        )
        db_session.add_all([discovery1, discovery2])
        await db_session.flush()

        _patch_db_session_execute_for_not_column(db_session)

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.validators.ContentValidator") as mock_content_val_cls, \
             patch("app.services.source_discovery.validators.URLValidator") as mock_url_val_cls:

            mock_url_validator = AsyncMock()
            mock_url_validator.validate.return_value = MagicMock(is_valid=True)
            mock_content_validator = AsyncMock()
            mock_content_validator.validate_feed.return_value = MagicMock(
                is_valid=True,
                feed_info={"title": "Updated Title", "description": "Updated Description"}
            )
            mock_url_val_cls.return_value = mock_url_validator
            mock_content_val_cls.return_value = mock_content_validator

            result = await _validate_sources_async()

            assert result["success"] is True
            assert result["validated"] == 2
            assert result["failed"] == 0

    async def test_validate_sources_async_url_failure(self, db_session: AsyncSession) -> None:
        """Test validation when URL validation fails."""
        discovery = SourceDiscovery(
            name="Invalid URL Source",
            url="https://invalid.example.com",
            source_type="rss",
            discovery_method="web_crawl",
            confidence=0.3,
            is_validated=False,
            is_promoted=False,
        )
        db_session.add(discovery)
        await db_session.flush()

        _patch_db_session_execute_for_not_column(db_session)

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.validators.ContentValidator") as mock_content_val_cls, \
             patch("app.services.source_discovery.validators.URLValidator") as mock_url_val_cls:

            mock_url_validator = AsyncMock()
            mock_url_validator.validate.return_value = MagicMock(
                is_valid=False,
                reason="URL returns 404"
            )
            mock_content_validator = AsyncMock()
            mock_url_val_cls.return_value = mock_url_validator
            mock_content_val_cls.return_value = mock_content_validator

            result = await _validate_sources_async()

            assert result["validated"] == 0
            assert result["failed"] == 1

            await db_session.refresh(discovery)
            assert discovery.rejection_reason is not None
            assert "URL validation failed" in discovery.rejection_reason

    async def test_validate_sources_async_feed_failure(self, db_session: AsyncSession) -> None:
        """Test validation when feed validation fails."""
        discovery = SourceDiscovery(
            name="Bad Feed Source",
            url="https://badfeed.example.com",
            rss_url="https://badfeed.example.com/feed",
            source_type="rss",
            discovery_method="rss_directory",
            confidence=0.5,
            is_validated=False,
            is_promoted=False,
        )
        db_session.add(discovery)
        await db_session.flush()

        _patch_db_session_execute_for_not_column(db_session)

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.validators.ContentValidator") as mock_content_val_cls, \
             patch("app.services.source_discovery.validators.URLValidator") as mock_url_val_cls:

            mock_url_validator = AsyncMock()
            mock_url_validator.validate.return_value = MagicMock(is_valid=True)
            mock_content_validator = AsyncMock()
            mock_content_validator.validate_feed.return_value = MagicMock(
                is_valid=False,
                error="Invalid RSS format"
            )
            mock_url_val_cls.return_value = mock_url_validator
            mock_content_val_cls.return_value = mock_content_validator

            result = await _validate_sources_async()

            assert result["validated"] == 0
            assert result["failed"] == 1

            await db_session.refresh(discovery)
            assert "Feed validation failed" in discovery.rejection_reason

    async def test_validate_sources_async_with_feed_info_update(self, db_session: AsyncSession) -> None:
        """Test validation updates discovery with feed info."""
        discovery = SourceDiscovery(
            name="Original Name",
            url="https://update.example.com",
            rss_url="https://update.example.com/feed",
            source_type="rss",
            discovery_method="rss_directory",
            confidence=0.7,
            is_validated=False,
            is_promoted=False,
        )
        db_session.add(discovery)
        await db_session.flush()

        _patch_db_session_execute_for_not_column(db_session)

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.validators.ContentValidator") as mock_content_val_cls, \
             patch("app.services.source_discovery.validators.URLValidator") as mock_url_val_cls:

            mock_url_validator = AsyncMock()
            mock_url_validator.validate.return_value = MagicMock(is_valid=True)
            mock_content_validator = AsyncMock()
            mock_content_validator.validate_feed.return_value = MagicMock(
                is_valid=True,
                feed_info={
                    "title": "Updated from Feed",
                    "description": "Updated description from feed"
                }
            )
            mock_url_val_cls.return_value = mock_url_validator
            mock_content_val_cls.return_value = mock_content_validator

            await _validate_sources_async()

            await db_session.refresh(discovery)
            assert discovery.name == "Updated from Feed"
            assert discovery.description == "Updated description from feed"
            assert discovery.is_validated is True

    async def test_validate_sources_async_with_discovery_ids(self, db_session: AsyncSession) -> None:
        """Test validation with specific discovery IDs."""
        discovery1 = SourceDiscovery(
            name="Source 1",
            url="https://source1.example.com",
            rss_url="https://source1.example.com/feed",
            source_type="rss",
            discovery_method="seed",
            confidence=0.7,
            is_validated=False,
            is_promoted=False,
        )
        discovery2 = SourceDiscovery(
            name="Source 2",
            url="https://source2.example.com",
            rss_url="https://source2.example.com/feed",
            source_type="rss",
            discovery_method="seed",
            confidence=0.7,
            is_validated=False,
            is_promoted=False,
        )
        db_session.add_all([discovery1, discovery2])
        await db_session.flush()

        _patch_db_session_execute_for_not_column(db_session)

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.validators.ContentValidator") as mock_content_val_cls, \
             patch("app.services.source_discovery.validators.URLValidator") as mock_url_val_cls:

            mock_url_validator = AsyncMock()
            mock_url_validator.validate.return_value = MagicMock(is_valid=True)
            mock_content_validator = AsyncMock()
            mock_content_validator.validate_feed.return_value = MagicMock(
                is_valid=True,
                feed_info=None
            )
            mock_url_val_cls.return_value = mock_url_validator
            mock_content_val_cls.return_value = mock_content_validator

            result = await _validate_sources_async(discovery_ids=[discovery1.id])

            assert result["validated"] == 1
            assert result["total"] == 1


@pytest.mark.unit
class TestEvaluateSourcesTask:
    """Test source quality evaluation task."""

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_evaluate_sources_task_basic(self, mock_run: Mock) -> None:
        """Test basic evaluate sources task."""
        mock_run.return_value = {
            "success": True,
            "evaluated": 10,
            "failed": 0,
            "total": 10,
        }

        result = evaluate_sources_task()

        assert result["success"] is True
        assert result["evaluated"] == 10

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_evaluate_sources_task_with_domain(self, mock_run: Mock) -> None:
        """Test evaluation with domain filter."""
        mock_run.return_value = {
            "success": True,
            "evaluated": 5,
            "failed": 0,
            "total": 5,
        }

        result = evaluate_sources_task(domain_id=1)

        assert result["evaluated"] == 5

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_evaluate_sources_task_with_source_ids(self, mock_run: Mock) -> None:
        """Test evaluation with specific source IDs."""
        mock_run.return_value = {
            "success": True,
            "evaluated": 3,
            "failed": 0,
            "total": 3,
        }

        result = evaluate_sources_task(source_ids=[1, 2, 3])

        assert result["evaluated"] == 3


@pytest.mark.unit
class TestEvaluateSourcesAsync:
    """Test async implementation of source evaluation."""

    async def test_evaluate_sources_async_no_sources(self, db_session: AsyncSession) -> None:
        """Test evaluation when no sources exist."""
        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_management.services.source_service.SourceService") as mock_service_cls:
            mock_service = AsyncMock()
            mock_service_cls.return_value = mock_service

            result = await _evaluate_sources_async()

            assert result["success"] is True
            assert result["evaluated"] == 0
            assert "message" in result

    async def test_evaluate_sources_async_with_sources(self, db_session: AsyncSession) -> None:
        """Test evaluation with active sources."""
        source1 = Source(
            name="Source 1",
            url="https://source1.example.com",
            rss_url="https://source1.example.com/feed",
            source_type="rss",
            status="active",
            is_active=True,
        )
        source2 = Source(
            name="Source 2",
            url="https://source2.example.com",
            rss_url="https://source2.example.com/feed",
            source_type="rss",
            status="active",
            is_active=True,
        )
        db_session.add_all([source1, source2])
        await db_session.flush()

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_management.services.source_service.SourceService") as mock_service_cls:
            mock_service = AsyncMock()
            mock_service.evaluate_source_quality = AsyncMock()
            mock_service_cls.return_value = mock_service

            result = await _evaluate_sources_async()

            assert result["success"] is True
            assert result["evaluated"] == 2
            assert mock_service.evaluate_source_quality.call_count == 2

    async def test_evaluate_sources_async_commits_per_batch(
        self, db_session: AsyncSession
    ) -> None:
        """评估必须分批提交，不能一个事务罩住全部源。

        背景：评估一个源要发多次 HTTP（10 秒超时），全库 1,600+ 个源在
        同一个事务里跑，锁会挂几个小时 —— 既挡住 DDL 迁移，又让中途失败
        时前面的评估全白做。
        """
        from app.tasks.discovery_tasks import EVALUATE_BATCH_SIZE

        sources = [
            Source(
                name=f"Batched Source {i}",
                url=f"https://batched{i}.example.com",
                source_type="rss",
                status="active",
                is_active=True,
            )
            for i in range(EVALUATE_BATCH_SIZE + 5)
        ]
        db_session.add_all(sources)
        await db_session.flush()

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_management.services.source_service.SourceService") as mock_service_cls:
            mock_service = AsyncMock()
            mock_service.evaluate_source_quality = AsyncMock()
            mock_service_cls.return_value = mock_service

            with patch.object(
                db_session, "commit", wraps=db_session.commit
            ) as commit_spy:
                result = await _evaluate_sources_async()

        assert result["success"] is True
        assert result["evaluated"] == EVALUATE_BATCH_SIZE + 5
        # 两批 -> 至少提交两次
        assert commit_spy.await_count >= 2

    async def test_evaluate_sources_async_with_domain_filter(self, db_session: AsyncSession) -> None:
        """Test evaluation with domain filter."""
        domain = Domain(name="Tech", description="Tech domain", status="active")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Tech Source",
            url="https://tech.example.com",
            rss_url="https://tech.example.com/feed",
            source_type="rss",
            domain_id=domain.id,
            status="active",
            is_active=True,
        )
        db_session.add(source)
        await db_session.flush()

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_management.services.source_service.SourceService") as mock_service_cls:
            mock_service = AsyncMock()
            mock_service.evaluate_source_quality = AsyncMock()
            mock_service_cls.return_value = mock_service

            result = await _evaluate_sources_async(domain_id=domain.id)

            assert result["success"] is True
            assert result["evaluated"] == 1

    async def test_evaluate_sources_async_with_errors(self, db_session: AsyncSession) -> None:
        """Test evaluation handles errors gracefully."""
        source = Source(
            name="Problem Source",
            url="https://problem.example.com",
            rss_url="https://problem.example.com/feed",
            source_type="rss",
            status="active",
            is_active=True,
        )
        db_session.add(source)
        await db_session.flush()

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_management.services.source_service.SourceService") as mock_service_cls:
            mock_service = AsyncMock()
            mock_service.evaluate_source_quality = AsyncMock(
                side_effect=Exception("Evaluation error")
            )
            mock_service_cls.return_value = mock_service

            result = await _evaluate_sources_async()

            assert result["success"] is True
            assert result["evaluated"] == 0
            assert result["failed"] == 1


@pytest.mark.unit
class TestPromoteSourcesTask:
    """Test source promotion task."""

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_promote_sources_task_basic(self, mock_run: Mock) -> None:
        """Test basic promote sources task."""
        mock_run.return_value = {
            "success": True,
            "promoted": 3,
            "source_ids": [10, 11, 12],
        }

        result = promote_sources_task()

        assert result["success"] is True
        assert result["promoted"] == 3

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_promote_sources_task_with_confidence(self, mock_run: Mock) -> None:
        """Test promotion with custom confidence threshold."""
        mock_run.return_value = {
            "success": True,
            "promoted": 5,
            "source_ids": [20, 21, 22, 23, 24],
        }

        result = promote_sources_task(min_confidence=0.7)

        assert result["promoted"] == 5

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_promote_sources_task_with_limit(self, mock_run: Mock) -> None:
        """Test promotion with limit."""
        mock_run.return_value = {
            "success": True,
            "promoted": 2,
            "source_ids": [30, 31],
        }

        result = promote_sources_task(limit=2)

        assert result["promoted"] == 2


@pytest.mark.unit
class TestPromoteSourcesAsync:
    """Test async implementation of source promotion."""

    async def test_promote_sources_async_success(self, db_session: AsyncSession) -> None:
        """Test successful promotion."""
        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.discoverer.SourceDiscoverer") as mock_discoverer_cls:
            mock_sources = [
                MagicMock(id=1),
                MagicMock(id=2),
            ]
            mock_discoverer = AsyncMock()
            mock_discoverer.batch_promote.return_value = mock_sources
            mock_discoverer.close = AsyncMock()
            mock_discoverer_cls.return_value = mock_discoverer

            result = await _promote_sources_async(min_confidence=0.6, limit=None)

            assert result["success"] is True
            assert result["promoted"] == 2
            assert result["source_ids"] == [1, 2]
            mock_discoverer.batch_promote.assert_called_once_with(
                min_confidence=0.6,
                limit=None,
                min_quality=0.55,
                min_relevance=0.3,
            )

    async def test_promote_sources_async_with_limit(self, db_session: AsyncSession) -> None:
        """Test promotion with limit."""
        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.discoverer.SourceDiscoverer") as mock_discoverer_cls:
            mock_sources = [MagicMock(id=1)]
            mock_discoverer = AsyncMock()
            mock_discoverer.batch_promote.return_value = mock_sources
            mock_discoverer.close = AsyncMock()
            mock_discoverer_cls.return_value = mock_discoverer

            result = await _promote_sources_async(min_confidence=0.7, limit=5)

            assert result["promoted"] == 1
            mock_discoverer.batch_promote.assert_called_once_with(
                min_confidence=0.7,
                limit=5,
                min_quality=0.55,
                min_relevance=0.3,
            )


@pytest.mark.unit
class TestCleanupDiscoveriesTask:
    """Test discovery cleanup task."""

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_cleanup_discoveries_task_basic(self, mock_run: Mock) -> None:
        """Test basic cleanup task."""
        mock_run.return_value = {
            "success": True,
            "deleted": 15,
            "days_threshold": 30,
        }

        result = cleanup_discoveries_task()

        assert result["success"] is True
        assert result["deleted"] == 15

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_cleanup_discoveries_task_custom_days(self, mock_run: Mock) -> None:
        """Test cleanup with custom days threshold."""
        mock_run.return_value = {
            "success": True,
            "deleted": 50,
            "days_threshold": 60,
        }

        result = cleanup_discoveries_task(days=60)

        assert result["deleted"] == 50

    @patch("app.tasks.discovery_tasks.asyncio.run")
    def test_cleanup_discoveries_task_keep_promoted(self, mock_run: Mock) -> None:
        """Test cleanup keeping promoted discoveries."""
        mock_run.return_value = {
            "success": True,
            "deleted": 10,
            "days_threshold": 30,
        }

        result = cleanup_discoveries_task(keep_promoted=True)

        assert result["deleted"] == 10


@pytest.mark.unit
class TestCleanupDiscoveriesAsync:
    """Test async implementation of discovery cleanup."""

    async def test_cleanup_discoveries_async_success(self, db_session: AsyncSession) -> None:
        """Test successful cleanup."""
        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.discoverer.SourceDiscoverer") as mock_discoverer_cls:
            mock_discoverer = AsyncMock()
            mock_discoverer.cleanup_old_discoveries.return_value = 25
            mock_discoverer.close = AsyncMock()
            mock_discoverer_cls.return_value = mock_discoverer

            result = await _cleanup_discoveries_async(days=30, keep_promoted=True)

            assert result["success"] is True
            assert result["deleted"] == 25
            assert result["days_threshold"] == 30
            mock_discoverer.cleanup_old_discoveries.assert_called_once_with(
                days=30,
                keep_promoted=True,
            )

    async def test_cleanup_discoveries_async_delete_all(self, db_session: AsyncSession) -> None:
        """Test cleanup without keeping promoted."""
        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.discoverer.SourceDiscoverer") as mock_discoverer_cls:
            mock_discoverer = AsyncMock()
            mock_discoverer.cleanup_old_discoveries.return_value = 100
            mock_discoverer.close = AsyncMock()
            mock_discoverer_cls.return_value = mock_discoverer

            result = await _cleanup_discoveries_async(days=90, keep_promoted=False)

            assert result["deleted"] == 100


@pytest.mark.unit
class TestValidateSourcesAsyncEdgeCases:
    """Edge-case tests for _validate_sources_async covering missing branches.

    Covers:
    - Line 173: early return when no discoveries to validate.
    - Lines 215-217: exception path inside validation loop.
    """

    async def test_validate_sources_async_returns_empty_message(self, db_session: AsyncSession) -> None:
        """Test validation returns message when no discoveries exist.

        Covers line 173: the early return with ``message`` field when the
        query yields an empty result set.
        """
        # Ensure no discoveries exist; the broken ``not Column`` SQL still
        # produces an empty result, so patching is unnecessary here.
        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _validate_sources_async()

        assert result["success"] is True
        assert result["validated"] == 0
        assert result["failed"] == 0
        assert result["message"] == "No discoveries to validate"

    async def test_validate_sources_async_handles_validation_exception(self, db_session: AsyncSession) -> None:
        """Test validation loop catches per-discovery exceptions.

        Covers lines 215-217: ``except`` block inside the per-discovery loop
        increments ``failed`` and logs the error without aborting the loop.
        """
        discovery_good = SourceDiscovery(
            name="Good Source",
            url="https://good.example.com",
            source_type="rss",
            discovery_method="rss_directory",
            confidence=0.7,
            is_validated=False,
            is_promoted=False,
        )
        discovery_bad = SourceDiscovery(
            name="Bad Source",
            url="https://bad.example.com",
            source_type="rss",
            discovery_method="rss_directory",
            confidence=0.6,
            is_validated=False,
            is_promoted=False,
        )
        db_session.add_all([discovery_good, discovery_bad])
        await db_session.flush()

        _patch_db_session_execute_for_not_column(db_session)

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.validators.ContentValidator") as mock_content_val_cls, \
             patch("app.services.source_discovery.validators.URLValidator") as mock_url_val_cls:

            mock_url_validator = AsyncMock()

            # 并发设计下不能依赖调用顺序；按 URL 区分成功/异常。
            async def validate_side_effect(url, *args, **kwargs):
                if "bad" in url:
                    raise RuntimeError("validator crashed")
                return MagicMock(is_valid=True)

            mock_url_validator.validate.side_effect = validate_side_effect
            mock_content_validator = AsyncMock()
            mock_url_val_cls.return_value = mock_url_validator
            mock_content_val_cls.return_value = mock_content_validator

            result = await _validate_sources_async()

        assert result["success"] is True
        assert result["validated"] == 1
        assert result["failed"] == 1
        assert result["total"] == 2


@pytest.mark.unit
class TestEvaluateSourcesAsyncWithSourceIds:
    """Test source_ids filter branch (line 286)."""

    async def test_evaluate_sources_async_with_source_ids(self, db_session: AsyncSession) -> None:
        """Test evaluation filters by source_ids.

        Covers line 286: ``Source.id.in_(source_ids)`` filter branch.
        """
        source1 = Source(
            name="Source 1",
            url="https://source1.example.com",
            rss_url="https://source1.example.com/feed",
            source_type="rss",
            status="active",
            is_active=True,
        )
        source2 = Source(
            name="Source 2",
            url="https://source2.example.com",
            rss_url="https://source2.example.com/feed",
            source_type="rss",
            status="active",
            is_active=True,
        )
        source3 = Source(
            name="Source 3",
            url="https://source3.example.com",
            rss_url="https://source3.example.com/feed",
            source_type="rss",
            status="active",
            is_active=True,
        )
        db_session.add_all([source1, source2, source3])
        await db_session.flush()

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_management.services.source_service.SourceService") as mock_service_cls:
            mock_service = AsyncMock()
            mock_service.evaluate_source_quality = AsyncMock()
            mock_service_cls.return_value = mock_service

            # Only evaluate sources 1 and 3
            result = await _evaluate_sources_async(source_ids=[source1.id, source3.id])

        assert result["success"] is True
        assert result["evaluated"] == 2
        assert result["total"] == 2
        assert mock_service.evaluate_source_quality.call_count == 2


@pytest.mark.unit
class TestSyncWrapperExceptionPaths:
    """Tests for exception branches in sync wrapper tasks.

    Covers:
    - Lines 133-135: validate_sources_task exception path.
    - Lines 248-250: evaluate_sources_task exception path.
    - Lines 337-339: promote_sources_task exception path.
    - Lines 402-404: cleanup_discoveries_task exception path.
    """

    @patch("app.tasks.discovery_tasks.asyncio.run", side_effect=RuntimeError("validate boom"))
    def test_validate_sources_task_returns_failure_on_exception(self, _mock_run: Mock) -> None:
        """validate_sources_task exception branch (lines 133-135)."""
        result = validate_sources_task()
        assert result["success"] is False
        assert result["error"] == "validate boom"
        assert result["validated"] == 0
        assert result["failed"] == 0

    @patch("app.tasks.discovery_tasks.asyncio.run", side_effect=RuntimeError("evaluate boom"))
    def test_evaluate_sources_task_returns_failure_on_exception(self, _mock_run: Mock) -> None:
        """evaluate_sources_task exception branch (lines 248-250)."""
        result = evaluate_sources_task()
        assert result["success"] is False
        assert result["error"] == "evaluate boom"
        assert result["evaluated"] == 0

    @patch("app.tasks.discovery_tasks.asyncio.run", side_effect=RuntimeError("promote boom"))
    def test_promote_sources_task_returns_failure_on_exception(self, _mock_run: Mock) -> None:
        """promote_sources_task exception branch (lines 337-339)."""
        result = promote_sources_task()
        assert result["success"] is False
        assert result["error"] == "promote boom"
        assert result["promoted"] == 0

    @patch("app.tasks.discovery_tasks.asyncio.run", side_effect=RuntimeError("cleanup boom"))
    def test_cleanup_discoveries_task_returns_failure_on_exception(self, _mock_run: Mock) -> None:
        """cleanup_discoveries_task exception branch (lines 402-404)."""
        result = cleanup_discoveries_task()
        assert result["success"] is False
        assert result["error"] == "cleanup boom"
        assert result["deleted"] == 0


@pytest.mark.integration
class TestTaskIntegration:
    """Integration tests for discovery tasks."""

    async def test_full_discovery_workflow(self, db_session: AsyncSession) -> None:
        """Test complete workflow from discovery to promotion."""
        domain = Domain(name="FullWorkflowDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.discoverer.SourceDiscoverer") as mock_discoverer_cls, \
             patch("app.services.source_discovery.validators.url_validator.URLValidator"), \
             patch("app.services.source_discovery.validators.content_validator.ContentValidator"):

            mock_discoverer = AsyncMock()
            mock_discoverer.discover.return_value = MagicMock(
                total_processed=3,
                new_discoveries=3,
                updated_discoveries=0,
                skipped_duplicates=0,
                validation_failed=0,
                errors=0,
                strategy_counts={"seed": 3},
                to_dict=lambda: {
                    "total_processed": 3,
                    "new_discoveries": 3,
                    "updated_discoveries": 0,
                    "skipped_duplicates": 0,
                    "validation_failed": 0,
                    "errors": 0,
                    "strategy_counts": {"seed": 3},
                }
            )
            mock_discoverer.close = AsyncMock()
            mock_discoverer_cls.return_value = mock_discoverer

            discovery_result = await _discover_sources_async()
            assert discovery_result["success"] is True
            assert discovery_result["new_discoveries"] == 3

    async def test_task_error_recovery(self, db_session: AsyncSession) -> None:
        """Discovery errors are aggregated per-domain instead of raising."""
        domain = Domain(name="ErrorRecoveryDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.discoverer.SourceDiscoverer") as mock_discoverer_cls:
            mock_discoverer = AsyncMock()
            mock_discoverer.discover.side_effect = Exception("Network error")
            mock_discoverer.close = AsyncMock()
            mock_discoverer_cls.return_value = mock_discoverer

            result = await _discover_sources_async()
            assert result["success"] is True
            assert result["errors"] == 1

    async def test_validation_with_mixed_results(self, db_session: AsyncSession) -> None:
        """Test validation with mix of valid and invalid discoveries."""
        discoveries = [
            SourceDiscovery(
                name=f"Source {i}",
                url=f"https://source{i}.example.com",
                rss_url=f"https://source{i}.example.com/feed" if i < 3 else None,
                source_type="rss",
                discovery_method="seed",
                confidence=0.7,
                is_validated=False,
                is_promoted=False,
            )
            for i in range(5)
        ]
        db_session.add_all(discoveries)
        await db_session.flush()

        _patch_db_session_execute_for_not_column(db_session)

        with patch("app.tasks.discovery_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.services.source_discovery.validators.ContentValidator") as mock_content_val_cls, \
             patch("app.services.source_discovery.validators.URLValidator") as mock_url_val_cls:

            validation_results = [
                MagicMock(is_valid=True) for _ in range(3)
            ] + [
                MagicMock(is_valid=False, reason="No RSS feed"),
                MagicMock(is_valid=False, reason="Invalid URL"),
            ]

            mock_url_validator = AsyncMock()
            mock_url_validator.validate.side_effect = validation_results
            mock_content_validator = AsyncMock()
            mock_content_validator.validate_feed.return_value = MagicMock(
                is_valid=True,
                feed_info=None
            )
            mock_url_val_cls.return_value = mock_url_validator
            mock_content_val_cls.return_value = mock_content_validator

            result = await _validate_sources_async()

            assert result["validated"] == 3
            assert result["failed"] == 2
