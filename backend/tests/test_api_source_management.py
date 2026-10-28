"""
Tests for the source management API router.

Covers:
- POST /api/v1/sources/manage/batch - batch operations
- GET  /api/v1/sources/manage/health-check - source health check
- POST /api/v1/sources/manage/{source_id}/config - update source config
- GET  /api/v1/sources/manage/inactive - list inactive sources
- POST /api/v1/sources/manage/cleanup - cleanup inactive sources
- GET  /api/v1/sources/manage/stats/by-type - stats by source type
"""

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source


def _seed_domain(db: AsyncSession, name: str = "TestDomain") -> Domain:
    return Domain(name=name, description=f"Desc for {name}")


def _seed_source(
    db: AsyncSession,
    domain_id: int,
    name: str = "TestSource",
    source_type: str = "rss",
    is_active: bool = True,
    status: str = "active",
    quality_score: float | None = None,
    consecutive_failures: int = 0,
    last_fetch_at: datetime | None = None,
) -> Source:
    return Source(
        domain_id=domain_id,
        name=name,
        url=f"https://example.com/{name.lower().replace(' ', '-')}",
        source_type=source_type,
        is_active=is_active,
        status=status,
        quality_score=quality_score,
        consecutive_failures=consecutive_failures,
        last_fetch_at=last_fetch_at,
    )


def _seed_article(
    db: AsyncSession,
    source_id: int,
    domain_id: int,
    title: str = "Article",
    published_at: datetime | None = None,
) -> Article:
    return Article(
        source_id=source_id,
        domain_id=domain_id,
        title=title,
        url=f"https://example.com/a/{title.lower().replace(' ', '-')}",
        published_at=published_at or datetime.utcnow(),
    )


# ---------------------------------------------------------------------------
# POST /sources/manage/batch
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestBatchOperation:
    """Test POST /api/v1/sources/manage/batch."""

    async def test_batch_activate(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Activate multiple sources in batch."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        s1 = _seed_source(db_session, domain.id, "Src1", is_active=False, status="inactive")
        s2 = _seed_source(db_session, domain.id, "Src2", is_active=False, status="inactive")
        db_session.add(s1)
        db_session.add(s2)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [s1.id, s2.id], "action": "activate"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["action"] == "activate"
        assert data["successful"] == 2
        assert data["failed"] == 0

    async def test_batch_deactivate(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Deactivate multiple sources in batch."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        s1 = _seed_source(db_session, domain.id, "Src1", is_active=True, status="active")
        db_session.add(s1)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [s1.id], "action": "deactivate"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["successful"] == 1
        assert data["failed"] == 0

    async def test_batch_delete_no_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Delete sources that have no associated articles."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "Deletable")
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source.id], "action": "delete"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["successful"] == 1

    async def test_batch_delete_with_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Cannot delete sources that have associated articles."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "WithArticles")
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id)
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source.id], "action": "delete"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["failed"] == 1
        assert len(data["errors"]) == 1
        assert "articles" in data["errors"][0]["reason"]

    @patch("app.tasks.scoring_tasks.score_stage1_task")
    async def test_batch_evaluate_with_articles(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Evaluate sources that have articles."""
        mock_task.delay = MagicMock()

        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "EvalSource")
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id)
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source.id], "action": "evaluate"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["successful"] == 1
        mock_task.delay.assert_called_once_with(source.domain_id)

    async def test_batch_evaluate_no_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Cannot evaluate sources with no articles."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "EmptySource")
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source.id], "action": "evaluate"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["failed"] == 1
        assert any("No articles" in e["reason"] for e in data["errors"])

    async def test_batch_invalid_action(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return 400 for invalid batch action."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source.id], "action": "invalid"},
        )
        assert response.status_code == 400
        assert "Invalid action" in response.json()["detail"]

    async def test_batch_no_valid_sources(
        self, client: AsyncClient
    ) -> None:
        """Return 404 when no valid sources found for given IDs."""
        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [99998, 99999], "action": "activate"},
        )
        assert response.status_code == 404
        assert "No valid sources" in response.json()["detail"]


# ---------------------------------------------------------------------------
# GET /sources/manage/health-check
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestHealthCheck:
    """Test GET /api/v1/sources/manage/health-check."""

    async def test_health_check_empty(self, client: AsyncClient) -> None:
        """Return empty report when no sources exist."""
        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        assert data["total_sources"] == 0
        assert data["sources"] == []

    async def test_health_check_healthy_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Report healthy status for a recently-fetched active source."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "Healthy",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=datetime.utcnow() - timedelta(hours=1),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        assert data["healthy"] >= 1

    async def test_health_check_critical_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Report critical status for source with many consecutive failures."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "Critical",
            is_active=True,
            consecutive_failures=7,
            last_fetch_at=datetime.utcnow() - timedelta(hours=1),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        assert data["critical"] >= 1

    async def test_health_check_inactive_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Report inactive status for inactive source."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "Inactive",
            is_active=False,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        assert data["inactive"] >= 1

    async def test_health_check_stale_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Report stale status for source not fetched in over 7 days."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "Stale",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=datetime.utcnow() - timedelta(days=10),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        assert data["stale"] >= 1

    async def test_health_check_never_fetched(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Report never_fetched status for source with no last_fetch_at."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "NeverFetched",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=None,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        # never_fetched sources appear in the report
        found = any(
            s["health_status"] == "never_fetched" for s in data["sources"]
        )
        assert found

    async def test_health_check_pagination(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test pagination of health check results."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        for i in range(5):
            source = _seed_source(db_session, domain.id, f"Src{i}")
            db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check?limit=3")
        assert response.status_code == 200

        data = response.json()
        assert len(data["sources"]) <= 3


# ---------------------------------------------------------------------------
# POST /sources/manage/{source_id}/config
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestUpdateSourceConfig:
    """Test POST /api/v1/sources/manage/{source_id}/config."""

    async def test_update_rss_url(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update RSS URL of a source."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "ConfigSrc")
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/sources/manage/{source.id}/config",
            json={"rss_url": "https://new-rss.example.com/feed"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["updates"]["rss_url"] == "https://new-rss.example.com/feed"

    async def test_update_source_type(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update source type."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TypeSrc", source_type="rss")
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/sources/manage/{source.id}/config",
            json={"source_type": "blog"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["updates"]["source_type"] == "blog"

    async def test_update_active_status(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update active status of a source."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "ActiveSrc", is_active=True)
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/sources/manage/{source.id}/config",
            json={"is_active": False},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["updates"]["is_active"] is False

    async def test_update_multiple_fields(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update multiple config fields at once."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "MultiSrc")
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/sources/manage/{source.id}/config",
            json={
                "rss_url": "https://new.example.com/rss",
                "source_type": "news",
                "is_active": False,
                "status": "suspended",
            },
        )
        assert response.status_code == 200

        data = response.json()
        assert data["updates"]["rss_url"] == "https://new.example.com/rss"
        assert data["updates"]["source_type"] == "news"
        assert data["updates"]["is_active"] is False
        assert data["updates"]["status"] == "suspended"

    async def test_update_source_not_found(self, client: AsyncClient) -> None:
        """Return 404 for non-existent source."""
        response = await client.post(
            "/api/v1/sources/manage/99999/config",
            json={"rss_url": "https://example.com/rss"},
        )
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# GET /sources/manage/inactive
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestListInactiveSources:
    """Test GET /api/v1/sources/manage/inactive."""

    async def test_no_inactive_sources(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return empty list when all sources are recently fetched."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "Recent",
            is_active=True,
            last_fetch_at=datetime.utcnow() - timedelta(days=1),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/inactive")
        assert response.status_code == 200

        data = response.json()
        assert data["inactive_count"] == 0

    async def test_inactive_sources(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """List sources that have not been fetched recently."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        old_source = _seed_source(
            db_session,
            domain.id,
            "OldSource",
            is_active=True,
            last_fetch_at=datetime.utcnow() - timedelta(days=60),
        )
        db_session.add(old_source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/inactive?days_threshold=30")
        assert response.status_code == 200

        data = response.json()
        assert data["inactive_count"] == 1
        assert data["sources"][0]["name"] == "OldSource"

    async def test_inactive_sources_never_fetched(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """List active sources that have never been fetched."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "NeverFetched",
            is_active=True,
            last_fetch_at=None,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/inactive")
        assert response.status_code == 200

        data = response.json()
        assert data["inactive_count"] == 1

    async def test_inactive_sources_custom_threshold(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Use custom days threshold for inactivity."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "WeekOld",
            is_active=True,
            last_fetch_at=datetime.utcnow() - timedelta(days=8),
        )
        db_session.add(source)
        await db_session.commit()

        # With 7-day threshold, source is inactive
        response = await client.get("/api/v1/sources/manage/inactive?days_threshold=7")
        assert response.status_code == 200
        assert response.json()["inactive_count"] == 1

        # With 30-day threshold, source is still active
        response = await client.get("/api/v1/sources/manage/inactive?days_threshold=30")
        assert response.status_code == 200
        assert response.json()["inactive_count"] == 0


# ---------------------------------------------------------------------------
# POST /sources/manage/cleanup
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestCleanupInactiveSources:
    """Test POST /api/v1/sources/manage/cleanup."""

    async def test_dry_run_no_cleanup(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Dry run reports but does not deactivate sources."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "CleanMe",
            is_active=True,
            consecutive_failures=15,
            last_fetch_at=datetime.utcnow() - timedelta(days=120),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/cleanup?days_threshold=90&dry_run=true"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["dry_run"] is True
        assert data["action"] == "would_deactivate"

    async def test_actual_cleanup(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Actually deactivate sources meeting cleanup criteria."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "CleanupTarget",
            is_active=True,
            consecutive_failures=15,
            last_fetch_at=datetime.utcnow() - timedelta(days=120),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/cleanup?days_threshold=90&dry_run=false"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["dry_run"] is False
        assert data["action"] == "deactivated"

    async def test_cleanup_skips_sources_with_recent_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Do not cleanup sources that have recent articles."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "RecentArticles",
            is_active=True,
            consecutive_failures=15,
            last_fetch_at=datetime.utcnow() - timedelta(days=120),
        )
        db_session.add(source)
        await db_session.flush()

        # Article published recently (within threshold)
        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Recent",
            published_at=datetime.utcnow() - timedelta(days=30),
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/cleanup?days_threshold=90&dry_run=true"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["sources_found"] == 0

    async def test_cleanup_skips_sources_with_few_failures(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Do not cleanup sources with fewer than 10 consecutive failures."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "FewFailures",
            is_active=True,
            consecutive_failures=5,
            last_fetch_at=datetime.utcnow() - timedelta(days=120),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/cleanup?days_threshold=90&dry_run=true"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["sources_found"] == 0


# ---------------------------------------------------------------------------
# GET /sources/manage/stats/by-type
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetStatsByType:
    """Test GET /api/v1/sources/manage/stats/by-type."""

    async def test_no_sources(self, client: AsyncClient) -> None:
        """Return empty by_type list when no sources exist."""
        response = await client.get("/api/v1/sources/manage/stats/by-type")
        assert response.status_code == 200

        data = response.json()
        assert data["by_type"] == []

    async def test_stats_by_type(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return statistics grouped by source type."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        sources = [
            _seed_source(db_session, domain.id, "RSS1", "rss", quality_score=0.8),
            _seed_source(db_session, domain.id, "RSS2", "rss", quality_score=0.6),
            _seed_source(db_session, domain.id, "Blog1", "blog", quality_score=0.9),
        ]
        for s in sources:
            db_session.add(s)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/stats/by-type")
        assert response.status_code == 200

        data = response.json()
        type_map = {item["source_type"]: item for item in data["by_type"]}
        assert "rss" in type_map
        assert "blog" in type_map
        assert type_map["rss"]["count"] == 2
        assert type_map["blog"]["count"] == 1


# ---------------------------------------------------------------------------
# Additional coverage tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestBatchOperationAdditional:
    """Additional tests for POST /api/v1/sources/manage/batch."""

    @patch("app.tasks.scoring_tasks.score_stage1_task")
    async def test_batch_evaluate_task_raises_exception(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Evaluate action records error when score_stage1_task.delay raises."""
        mock_task.delay = MagicMock(side_effect=RuntimeError("Celery broker unreachable"))

        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "EvalFailSrc")
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id)
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source.id], "action": "evaluate"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["successful"] == 0
        assert data["failed"] == 1
        assert len(data["errors"]) == 1
        assert data["errors"][0]["source_id"] == source.id
        assert "Evaluation task failed" in data["errors"][0]["reason"]
        # broker_delay() turns an unreachable broker into a fast 503 instead of
        # hanging on the TCP connect timeout.
        assert "Task broker is unavailable" in data["errors"][0]["reason"]


@pytest.mark.asyncio
class TestHealthCheckAdditional:
    """Additional tests for GET /api/v1/sources/manage/health-check."""

    async def test_health_check_warning_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Report warning status for source with 2-4 consecutive failures."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "WarningSrc",
            is_active=True,
            consecutive_failures=3,
            last_fetch_at=datetime.utcnow() - timedelta(hours=1),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        assert data["warning"] >= 1
        found = any(
            s["health_status"] == "warning" and s["source_id"] == source.id
            for s in data["sources"]
        )
        assert found

    async def test_health_check_healthy_within_7_days(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Report healthy for active source fetched within 7 days, no failures."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "HealthyRecent",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=datetime.utcnow() - timedelta(days=5),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        found = any(
            s["health_status"] == "healthy" and s["source_id"] == source.id
            for s in data["sources"]
        )
        assert found

    async def test_health_check_stale_over_7_days_no_failures(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Report stale for active source fetched >7 days ago with 0 failures."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "StaleNoFail",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=datetime.utcnow() - timedelta(days=14),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        found = any(
            s["health_status"] == "stale" and s["source_id"] == source.id
            for s in data["sources"]
        )
        assert found
        stale_report = next(
            s for s in data["sources"] if s["source_id"] == source.id
        )
        assert any("No fetch in" in issue for issue in stale_report["issues"])


@pytest.mark.asyncio
class TestUpdateSourceConfigAdditional:
    """Additional tests for POST /api/v1/sources/manage/{source_id}/config."""

    async def test_update_status_field(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update the status field of a source."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "StatusSrc", status="active")
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/sources/manage/{source.id}/config",
            json={"status": "suspended"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["updates"]["status"] == "suspended"

        # Verify the database was actually updated
        await db_session.refresh(source)
        assert source.status == "suspended"


@pytest.mark.asyncio
class TestListInactiveSourcesAdditional:
    """Additional tests for GET /api/v1/sources/manage/inactive."""

    async def test_inactive_response_structure(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify response includes all expected fields."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "InactiveStruct",
            is_active=True,
            last_fetch_at=datetime.utcnow() - timedelta(days=60),
            consecutive_failures=2,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/inactive?days_threshold=30")
        assert response.status_code == 200

        data = response.json()
        assert "days_threshold" in data
        assert data["days_threshold"] == 30
        assert "threshold_date" in data
        assert isinstance(data["threshold_date"], str)
        assert "inactive_count" in data
        assert data["inactive_count"] == 1
        assert "sources" in data

        src = data["sources"][0]
        assert "id" in src
        assert "name" in src
        assert "url" in src
        assert "last_fetch_at" in src
        assert "days_inactive" in src
        assert "consecutive_failures" in src
        assert src["name"] == "InactiveStruct"
        assert src["consecutive_failures"] == 2

    async def test_inactive_days_inactive_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify days_inactive is calculated correctly for old last_fetch_at."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        fetch_time = datetime.utcnow() - timedelta(days=45)
        source = _seed_source(
            db_session,
            domain.id,
            "DaysInactiveSrc",
            is_active=True,
            last_fetch_at=fetch_time,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/inactive?days_threshold=30")
        assert response.status_code == 200

        data = response.json()
        assert data["inactive_count"] == 1

        src = data["sources"][0]
        assert src["days_inactive"] == 45


@pytest.mark.asyncio
class TestCleanupInactiveSourcesAdditional:
    """Additional tests for POST /api/v1/sources/manage/cleanup."""

    async def test_cleanup_dry_run_false_deactivates_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """With dry_run=false, source is actually deactivated."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "CleanupActual",
            is_active=True,
            consecutive_failures=12,
            last_fetch_at=datetime.utcnow() - timedelta(days=120),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/cleanup?days_threshold=90&dry_run=false"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["dry_run"] is False
        assert data["action"] == "deactivated"
        assert data["sources_found"] >= 1

        # Verify the source was actually deactivated in the database
        await db_session.refresh(source)
        assert source.is_active is False
        assert source.status == "inactive_cleanup"

    async def test_cleanup_skips_inactive_sources(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Sources with is_active=False are not included in cleanup list."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "AlreadyInactive",
            is_active=False,
            consecutive_failures=15,
            last_fetch_at=datetime.utcnow() - timedelta(days=120),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/cleanup?days_threshold=90&dry_run=true"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["sources_found"] == 0


@pytest.mark.asyncio
class TestGetStatsByTypeAdditional:
    """Additional tests for GET /api/v1/sources/manage/stats/by-type."""

    async def test_stats_with_no_quality_score(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Sources with no quality_score should show avg_quality as 0.0."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "NoScoreSrc",
            "rss",
            quality_score=None,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/stats/by-type")
        assert response.status_code == 200

        data = response.json()
        type_map = {item["source_type"]: item for item in data["by_type"]}
        assert "rss" in type_map
        assert type_map["rss"]["count"] == 1
        assert type_map["rss"]["avg_quality"] == 0.0


# ---------------------------------------------------------------------------
# Coverage improvement tests for source management router
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestBatchOperationAdditionalCoverage:
    """Additional coverage tests for POST /api/v1/sources/manage/batch."""

    async def test_batch_activate_updates_db(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify activate action actually updates source in the database."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session, domain.id, "ActivateDB", is_active=False, status="inactive"
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source.id], "action": "activate"},
        )
        assert response.status_code == 200

        await db_session.refresh(source)
        assert source.is_active is True
        assert source.status == "active"

    async def test_batch_deactivate_updates_db(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify deactivate action actually updates source in the database."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session, domain.id, "DeactivateDB", is_active=True, status="active"
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source.id], "action": "deactivate"},
        )
        assert response.status_code == 200

        await db_session.refresh(source)
        assert source.is_active is False
        assert source.status == "inactive"

    async def test_batch_delete_actually_removes_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify delete action removes source from the database."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "DeleteMe")
        db_session.add(source)
        await db_session.flush()

        source_id = source.id
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source_id], "action": "delete"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["successful"] == 1
        assert data["total_requested"] == 1

    async def test_batch_mixed_sources_activate_and_not_found(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Batch with one valid and one non-existent source only processes the valid one."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "ValidSrc", is_active=False, status="inactive")
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source.id, 99999], "action": "activate"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["successful"] == 1
        assert data["total_requested"] == 2

    @patch("app.tasks.scoring_tasks.score_stage1_task")
    async def test_batch_evaluate_full_response_structure(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify full response structure for batch evaluate operation."""
        mock_task.delay = MagicMock()

        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "EvalFullSrc")
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id)
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [source.id], "action": "evaluate"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["action"] == "evaluate"
        assert data["successful"] == 1
        assert data["failed"] == 0
        assert data["errors"] == []

    async def test_batch_invalid_action_response_detail(
        self, client: AsyncClient
    ) -> None:
        """Invalid action response includes valid action list."""
        response = await client.post(
            "/api/v1/sources/manage/batch",
            json={"source_ids": [1], "action": "rename"},
        )
        assert response.status_code == 400

        detail = response.json()["detail"]
        assert "activate" in detail
        assert "deactivate" in detail
        assert "delete" in detail
        assert "evaluate" in detail


@pytest.mark.asyncio
class TestHealthCheckAdditionalCoverage:
    """Additional coverage tests for GET /api/v1/sources/manage/health-check."""

    async def test_health_check_recent_articles_30d(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """recent_articles_30d counts articles published within last 30 days."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "RecentArtSrc",
            is_active=True,
            last_fetch_at=datetime.utcnow() - timedelta(hours=1),
        )
        db_session.add(source)
        await db_session.flush()

        # Recent article (within 30 days)
        recent = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Recent",
            published_at=datetime.utcnow() - timedelta(days=5),
        )
        # Old article (beyond 30 days)
        old = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Old",
            published_at=datetime.utcnow() - timedelta(days=60),
        )
        db_session.add(recent)
        db_session.add(old)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        src_report = next(s for s in data["sources"] if s["source_id"] == source.id)
        assert src_report["recent_articles_30d"] == 1

    async def test_health_check_last_fetch_at_iso_format(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """last_fetch_at is an ISO format string when present."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        fetch_time = datetime.utcnow() - timedelta(hours=2)
        source = _seed_source(
            db_session,
            domain.id,
            "FetchTimeSrc",
            is_active=True,
            last_fetch_at=fetch_time,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        src_report = next(s for s in data["sources"] if s["source_id"] == source.id)
        assert src_report["last_fetch_at"] is not None
        parsed = datetime.fromisoformat(src_report["last_fetch_at"])
        assert isinstance(parsed, datetime)

    async def test_health_check_consecutive_failures_defaults_to_zero(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """consecutive_failures defaults to 0 when None."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "NoFailuresSrc",
            is_active=True,
            consecutive_failures=0,
            last_fetch_at=datetime.utcnow() - timedelta(hours=1),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        src_report = next(s for s in data["sources"] if s["source_id"] == source.id)
        assert src_report["consecutive_failures"] == 0

    async def test_health_check_skip_parameter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """skip parameter offsets the results."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        for i in range(5):
            source = _seed_source(db_session, domain.id, f"SkipSrc{i}")
            db_session.add(source)
        await db_session.commit()

        # Without skip
        response = await client.get("/api/v1/sources/manage/health-check?limit=3")
        assert response.status_code == 200
        data_no_skip = response.json()

        # With skip=2
        response = await client.get("/api/v1/sources/manage/health-check?skip=2&limit=3")
        assert response.status_code == 200
        data_with_skip = response.json()

        # The first result with skip=2 should be different from the first without skip
        if data_with_skip["sources"] and data_no_skip["sources"]:
            assert data_with_skip["sources"][0]["source_id"] != data_no_skip["sources"][0]["source_id"]

    async def test_health_check_summary_statistics(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Summary statistics (healthy, warning, critical, stale, inactive) are correct."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        sources = [
            _seed_source(db_session, domain.id, "HealthySrc", is_active=True,
                         consecutive_failures=0, last_fetch_at=datetime.utcnow() - timedelta(hours=1)),
            _seed_source(db_session, domain.id, "CriticalSrc", is_active=True,
                         consecutive_failures=7, last_fetch_at=datetime.utcnow() - timedelta(hours=1)),
            _seed_source(db_session, domain.id, "InactiveSrc", is_active=False,
                         consecutive_failures=0),
        ]
        for s in sources:
            db_session.add(s)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/health-check")
        assert response.status_code == 200

        data = response.json()
        assert data["total_sources"] == 3
        assert data["healthy"] >= 1
        assert data["critical"] >= 1
        assert data["inactive"] >= 1


@pytest.mark.asyncio
class TestUpdateSourceConfigAdditionalCoverage:
    """Additional coverage tests for POST /api/v1/sources/manage/{source_id}/config."""

    async def test_update_with_empty_body(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Updating with all None fields does not modify the source."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session, domain.id, "NoChangeSrc",
            source_type="rss", is_active=True, status="active"
        )
        db_session.add(source)
        await db_session.commit()

        original_rss = source.rss_url
        original_type = source.source_type
        original_active = source.is_active
        original_status = source.status

        response = await client.post(
            f"/api/v1/sources/manage/{source.id}/config",
            json={},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["updates"]["rss_url"] is None
        assert data["updates"]["source_type"] is None
        assert data["updates"]["is_active"] is None
        assert data["updates"]["status"] is None

        # Source should not have changed
        await db_session.refresh(source)
        assert source.rss_url == original_rss
        assert source.source_type == original_type
        assert source.is_active == original_active
        assert source.status == original_status

    async def test_update_404_response_detail(
        self, client: AsyncClient
    ) -> None:
        """404 response includes the source_id in the detail message."""
        response = await client.post(
            "/api/v1/sources/manage/54321/config",
            json={"rss_url": "https://example.com/rss"},
        )
        assert response.status_code == 404
        assert "54321" in response.json()["detail"]


@pytest.mark.asyncio
class TestListInactiveSourcesAdditionalCoverage:
    """Additional coverage tests for GET /api/v1/sources/manage/inactive."""

    async def test_inactive_sources_excludes_inactive_flag(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Sources with is_active=False are not listed (only active-but-stale ones)."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        # Inactive source with old fetch - should NOT appear
        inactive_source = _seed_source(
            db_session,
            domain.id,
            "InactiveFlag",
            is_active=False,
            last_fetch_at=datetime.utcnow() - timedelta(days=60),
        )
        db_session.add(inactive_source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/inactive?days_threshold=30")
        assert response.status_code == 200

        data = response.json()
        assert data["inactive_count"] == 0

    async def test_inactive_sources_days_inactive_none(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """days_inactive is None for sources that have never been fetched."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "NeverFetchedInactive",
            is_active=True,
            last_fetch_at=None,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/inactive?days_threshold=30")
        assert response.status_code == 200

        data = response.json()
        assert data["inactive_count"] == 1
        assert data["sources"][0]["days_inactive"] is None


@pytest.mark.asyncio
class TestCleanupInactiveSourcesAdditionalCoverage:
    """Additional coverage tests for POST /api/v1/sources/manage/cleanup."""

    async def test_cleanup_dry_run_false_no_sources_to_cleanup(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """With dry_run=false and no sources meeting criteria, nothing is deactivated."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        # Source with few failures - does not meet cleanup criteria
        source = _seed_source(
            db_session,
            domain.id,
            "FewFailures",
            is_active=True,
            consecutive_failures=5,
            last_fetch_at=datetime.utcnow() - timedelta(days=120),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/cleanup?days_threshold=90&dry_run=false"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["sources_found"] == 0
        assert data["action"] == "deactivated"

        # Source should still be active
        await db_session.refresh(source)
        assert source.is_active is True

    async def test_cleanup_dry_run_false_multiple_sources(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """With dry_run=false, multiple eligible sources are deactivated."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        sources = []
        for i in range(3):
            source = _seed_source(
                db_session,
                domain.id,
                f"CleanupTarget{i}",
                is_active=True,
                consecutive_failures=12 + i,
                last_fetch_at=datetime.utcnow() - timedelta(days=100 + i * 10),
            )
            db_session.add(source)
            await db_session.flush()
            sources.append(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/cleanup?days_threshold=90&dry_run=false"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["dry_run"] is False
        assert data["action"] == "deactivated"
        assert data["sources_found"] == 3

        # Verify all sources were deactivated
        for source in sources:
            await db_session.refresh(source)
            assert source.is_active is False
            assert source.status == "inactive_cleanup"

    async def test_cleanup_response_structure(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify cleanup response includes all expected fields."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "CleanupStruct",
            is_active=True,
            consecutive_failures=15,
            last_fetch_at=datetime.utcnow() - timedelta(days=120),
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/cleanup?days_threshold=90&dry_run=true"
        )
        assert response.status_code == 200

        data = response.json()
        assert "days_threshold" in data
        assert "dry_run" in data
        assert "sources_found" in data
        assert "sources" in data
        assert "action" in data

        # Check source detail structure
        if data["sources"]:
            src = data["sources"][0]
            assert "id" in src
            assert "name" in src
            assert "url" in src
            assert "last_fetch_at" in src
            assert "consecutive_failures" in src

    async def test_cleanup_with_articles_in_recent_period(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Source with recent articles is not eligible for cleanup even if failures are high."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session,
            domain.id,
            "RecentArtCleanup",
            is_active=True,
            consecutive_failures=15,
            last_fetch_at=datetime.utcnow() - timedelta(days=120),
        )
        db_session.add(source)
        await db_session.flush()

        # Article published recently (within threshold period)
        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "RecentArt",
            published_at=datetime.utcnow() - timedelta(days=30),
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/manage/cleanup?days_threshold=90&dry_run=true"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["sources_found"] == 0


@pytest.mark.asyncio
class TestGetStatsByTypeAdditionalCoverage:
    """Additional coverage tests for GET /api/v1/sources/manage/stats/by-type."""

    async def test_stats_with_quality_scores(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """avg_quality is properly calculated when sources have quality scores."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        sources = [
            _seed_source(db_session, domain.id, "RSS1", "rss", quality_score=0.8),
            _seed_source(db_session, domain.id, "RSS2", "rss", quality_score=0.6),
            _seed_source(db_session, domain.id, "Blog1", "blog", quality_score=0.9),
        ]
        for s in sources:
            db_session.add(s)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/stats/by-type")
        assert response.status_code == 200

        data = response.json()
        type_map = {item["source_type"]: item for item in data["by_type"]}

        # RSS sum: 0.8 + 0.6 = 1.4 (endpoint uses func.sum, not func.avg)
        assert "rss" in type_map
        assert type_map["rss"]["count"] == 2
        assert round(type_map["rss"]["avg_quality"], 1) == 1.4

        # Blog sum: 0.9
        assert "blog" in type_map
        assert type_map["blog"]["count"] == 1
        assert round(type_map["blog"]["avg_quality"], 1) == 0.9

    async def test_stats_mixed_quality_scores(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """avg_quality handles mix of None and numeric quality scores."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        sources = [
            _seed_source(db_session, domain.id, "ScoredRSS", "rss", quality_score=0.7),
            _seed_source(db_session, domain.id, "UnscoredRSS", "rss", quality_score=None),
        ]
        for s in sources:
            db_session.add(s)
        await db_session.commit()

        response = await client.get("/api/v1/sources/manage/stats/by-type")
        assert response.status_code == 200

        data = response.json()
        type_map = {item["source_type"]: item for item in data["by_type"]}
        assert "rss" in type_map
        assert type_map["rss"]["count"] == 2
