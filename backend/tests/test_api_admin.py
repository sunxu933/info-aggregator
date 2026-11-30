"""
Tests for the admin API router.

Covers:
- GET  /api/v1/admin/stats - system statistics
- GET  /api/v1/admin/stats/domains - domain-wise statistics
- GET  /api/v1/admin/health - system health check
- POST /api/v1/admin/tasks/discover - trigger discovery task
- POST /api/v1/admin/tasks/fetch - trigger fetch task
- POST /api/v1/admin/tasks/score - trigger scoring task
- POST /api/v1/admin/tasks/top20 - trigger top20 generation
- GET  /api/v1/admin/tasks/summary - task summary
- GET  /api/v1/admin/config - system configuration
- POST /api/v1/admin/maintenance/reset-stuck-tasks - reset stuck tasks
"""

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.fetch_task import FetchTask
from app.models.source import Source


def _seed_domain(
    db: AsyncSession,
    name: str = "TestDomain",
    status: str = "active",
) -> Domain:
    return Domain(name=name, description=f"Desc for {name}", status=status)


def _seed_source(
    db: AsyncSession,
    domain_id: int,
    name: str = "TestSource",
    is_active: bool = True,
) -> Source:
    return Source(
        domain_id=domain_id,
        name=name,
        url=f"https://example.com/{name.lower().replace(' ', '-')}",
        is_active=is_active,
    )


def _seed_article(
    db: AsyncSession,
    source_id: int,
    domain_id: int,
    title: str = "Article",
    is_top20: bool = False,
    is_duplicate: bool = False,
    final_rank_score: float | None = None,
    processing_status: str = "fetched",
) -> Article:
    return Article(
        source_id=source_id,
        domain_id=domain_id,
        title=title,
        url=f"https://example.com/a/{title.lower().replace(' ', '-')}",
        is_top20=is_top20,
        is_duplicate=is_duplicate,
        final_rank_score=final_rank_score,
        processing_status=processing_status,
    )


def _seed_fetch_task(
    db: AsyncSession,
    source_id: int,
    task_type: str = "incremental",
    status: str = "pending",
    started_at: datetime | None = None,
    completed_at: datetime | None = None,
    created_at: datetime | None = None,
) -> FetchTask:
    task = FetchTask(
        source_id=source_id,
        task_type=task_type,
        status=status,
        started_at=started_at,
        completed_at=completed_at,
    )
    if created_at is not None:
        task.created_at = created_at
    return task


def _mock_celery_task():
    """Return a mock that simulates Celery .delay() return value.

    The admin router uses `xxx.delay()` without await (correct Celery usage).
    """
    mock_result = MagicMock()
    mock_result.id = "fake-task-id-123"
    return mock_result


# ---------------------------------------------------------------------------
# GET /admin/stats
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetSystemStats:
    """Test GET /api/v1/admin/stats."""

    async def test_stats_empty_database(self, client: AsyncClient) -> None:
        """Return zero counts when database is empty."""
        response = await client.get("/api/v1/admin/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["domains"]["total"] == 0
        assert data["sources"]["total"] == 0
        assert data["articles"]["total"] == 0
        assert data["tasks"]["total"] == 0

    async def test_stats_with_data(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return correct counts with seeded data."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Top Article",
            is_top20=True,
            final_rank_score=0.85,
        )
        dup_article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Dup Article",
            is_duplicate=True,
        )
        db_session.add(article)
        db_session.add(dup_article)
        await db_session.flush()

        task = _seed_fetch_task(db_session, source.id, status="pending")
        db_session.add(task)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["domains"]["total"] == 1
        assert data["domains"]["active"] == 1
        assert data["sources"]["total"] == 1
        assert data["articles"]["total"] == 2
        assert data["articles"]["top20"] == 1
        assert data["articles"]["duplicates"] == 1
        assert data["tasks"]["total"] == 1
        assert data["tasks"]["pending"] == 1

    async def test_stats_inactive_domain(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Count inactive domains correctly."""
        active = _seed_domain(db_session, "Active", "active")
        inactive = _seed_domain(db_session, "Inactive", "inactive")
        db_session.add(active)
        db_session.add(inactive)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["domains"]["total"] == 2
        assert data["domains"]["active"] == 1
        assert data["domains"]["inactive"] == 1


# ---------------------------------------------------------------------------
# GET /admin/stats/domains
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetDomainsStats:
    """Test GET /api/v1/admin/stats/domains."""

    async def test_empty_database(self, client: AsyncClient) -> None:
        """Return empty list when no domains exist."""
        response = await client.get("/api/v1/admin/stats/domains")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 0
        assert data["domains"] == []

    async def test_with_domains(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return per-domain statistics."""
        domain = _seed_domain(db_session, "StatsDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Scored Article",
            is_top20=True,
            final_rank_score=0.75,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats/domains")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["domains"][0]["name"] == "StatsDomain"
        assert data["domains"][0]["sources"] == 1
        assert data["domains"][0]["articles"] == 1
        assert data["domains"][0]["top20_articles"] == 1


# ---------------------------------------------------------------------------
# GET /admin/health
# ---------------------------------------------------------------------------


# 健康检查的 worker/broker 段读**真实** Redis 与 celery 队列: 本机有
# Memurai 时侥幸通过, CI(无 Redis) 会因 "broker unreachable" 把 warning
# 覆盖成 critical —— 这些用例只断言 domain/任务维度, 必须隔离这一层。
_HEALTHY_WORKER = {
    "broker_reachable": True,
    "workers": ["fetch@test"],
    "queued": {"celery": 0, "fetch": 0, "discovery": 0, "scoring": 0},
    "always_eager": False,
}


@pytest.mark.asyncio
class TestGetSystemHealth:
    """Test GET /api/v1/admin/health."""

    @patch("app.api.routers.admin._worker_status")
    async def test_healthy_system(
        self,
        worker_status: MagicMock,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """Return healthy status when system is fine.

        `_worker_status()` reads the REAL Redis broker and the REAL celery
        queues, so a backlog on the developer's machine turns this into
        "Tasks queued but unconsumed" and the endpoint answers "warning".
        A unit test must not depend on the live stack's queue depth, so the
        worker status is pinned here.
        """
        worker_status.return_value = {
            "broker_reachable": True,
            "workers": ["fetch@test"],
            "queued": {"celery": 0, "fetch": 0, "discovery": 0, "scoring": 0},
            "always_eager": False,
        }

        domain = _seed_domain(db_session, "Healthy", "active")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get("/api/v1/admin/health")
        assert response.status_code == 200

        data = response.json()
        assert data["status"] == "healthy"
        assert data["active_domains"] >= 1
        assert data["issues"] == []

    @patch("app.api.routers.admin._worker_status")
    async def test_warning_no_active_domains(
        self,
        worker_status: MagicMock,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """Return warning when no active domains exist."""
        worker_status.return_value = _HEALTHY_WORKER
        domain = _seed_domain(db_session, "Inactive", "inactive")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get("/api/v1/admin/health")
        assert response.status_code == 200

        data = response.json()
        assert data["status"] == "warning"
        assert any("No active domains" in issue for issue in data["issues"])

    @patch("app.api.routers.admin._worker_status")
    async def test_warning_many_running_tasks(
        self,
        worker_status: MagicMock,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """Return warning when too many running tasks."""
        worker_status.return_value = _HEALTHY_WORKER
        domain = _seed_domain(db_session, "Busy", "active")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        for _ in range(51):
            task = _seed_fetch_task(db_session, source.id, status="running")
            db_session.add(task)
        await db_session.commit()

        response = await client.get("/api/v1/admin/health")
        assert response.status_code == 200

        data = response.json()
        assert data["status"] == "warning"
        assert any("running tasks" in issue.lower() for issue in data["issues"])

    @patch("app.api.routers.admin._worker_status")
    async def test_warning_many_recent_failures(
        self,
        worker_status: MagicMock,
        client: AsyncClient,
        db_session: AsyncSession,
    ) -> None:
        """Return warning when many recent task failures."""
        worker_status.return_value = _HEALTHY_WORKER
        domain = _seed_domain(db_session, "Failing", "active")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        for _ in range(11):
            task = _seed_fetch_task(
                db_session,
                source.id,
                status="failed",
                created_at=datetime.utcnow() - timedelta(minutes=30),
            )
            db_session.add(task)
        await db_session.commit()

        response = await client.get("/api/v1/admin/health")
        assert response.status_code == 200

        data = response.json()
        assert data["status"] == "warning"
        assert any("failures" in issue.lower() for issue in data["issues"])


# ---------------------------------------------------------------------------
# POST /admin/tasks/discover
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTriggerDiscoveryTask:
    """Test POST /api/v1/admin/tasks/discover."""

    @patch("app.api.routers.admin.discover_sources_for_domain")
    async def test_trigger_discovery_success(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger discovery for an existing domain."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "Discover")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/discover?domain_id={domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["domain_id"] == domain.id
        assert data["task_id"] == "fake-task-id-123"
        mock_task.delay.assert_called_once_with(domain.id)

    async def test_trigger_discovery_domain_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 for non-existent domain."""
        response = await client.post("/api/v1/admin/tasks/discover?domain_id=99999")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# POST /admin/tasks/fetch
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTriggerFetchTask:
    """Test POST /api/v1/admin/tasks/fetch."""

    @patch("app.api.routers.admin.batch_fetch_task")
    async def test_trigger_batch_fetch(
        self, mock_batch, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger batch fetch for a domain (no source_id)."""
        mock_batch.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "FetchDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/fetch?domain_id={domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["estimated_time_seconds"] == 600
        mock_batch.delay.assert_called_once_with(domain.id)

    @patch("app.api.routers.admin.fetch_source_task")
    async def test_trigger_single_source_fetch(
        self, mock_fetch, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger fetch for a specific source.

        The admin router used to do ``from app.tasks.fetch_tasks import
        fetch_from_source`` -- a name that does not exist -- which turned this
        endpoint into a 500. It now dispatches ``fetch_source_task``.
        """
        mock_fetch.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "FetchSource")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/fetch?domain_id={domain.id}&source_id=42"
        )
        assert response.status_code == 200
        mock_fetch.delay.assert_called_once_with(42)

    async def test_trigger_fetch_domain_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 for non-existent domain."""
        response = await client.post(
            "/api/v1/admin/tasks/fetch?domain_id=99999"
        )
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# POST /admin/tasks/score
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTriggerScoringTask:
    """Test POST /api/v1/admin/tasks/score."""

    @patch("app.api.routers.admin.score_domain_articles")
    async def test_trigger_scoring_success(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger scoring for an existing domain."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "ScoreDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        # Add unscored articles
        for i in range(5):
            article = _seed_article(
                db_session,
                source.id,
                domain.id,
                f"Unscored {i}",
                processing_status="fetched",
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/score?domain_id={domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["articles_to_score"] == 5
        assert data["estimated_time_seconds"] >= 60
        mock_task.delay.assert_called_once()

    @patch("app.api.routers.admin.score_domain_articles")
    async def test_trigger_scoring_with_date_and_force(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger scoring with custom date and force flag."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "ScoreDate")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/score?domain_id={domain.id}&date=2025-01-15&force=true"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["date"] == "2025-01-15"
        assert data["force"] is True

    async def test_trigger_scoring_domain_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 for non-existent domain."""
        response = await client.post(
            "/api/v1/admin/tasks/score?domain_id=99999"
        )
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# POST /admin/tasks/top20
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTriggerTop20Task:
    """Test POST /api/v1/admin/tasks/top20."""

    @patch("app.api.routers.admin.generate_daily_top20")
    async def test_trigger_top20_success(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger top20 generation for an existing domain."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "Top20Domain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/top20?domain_id={domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["estimated_time_seconds"] == 30
        mock_task.delay.assert_called_once()

    @patch("app.api.routers.admin.generate_daily_top20")
    async def test_trigger_top20_with_date(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger top20 with a custom date."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "Top20Date")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/top20?domain_id={domain.id}&date=2025-03-01"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["date"] == "2025-03-01"

    async def test_trigger_top20_domain_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 for non-existent domain."""
        response = await client.post(
            "/api/v1/admin/tasks/top20?domain_id=99999"
        )
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# GET /admin/tasks/summary
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetTasksSummary:
    """Test GET /api/v1/admin/tasks/summary."""

    async def test_summary_empty(self, client: AsyncClient) -> None:
        """Return zero counts when no tasks exist."""
        response = await client.get("/api/v1/admin/tasks/summary")
        assert response.status_code == 200

        data = response.json()
        assert data["period"] == "last_24_hours"
        assert data["total_tasks"] == 0
        assert data["success_rate"] == 0.0

    async def test_summary_with_tasks(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return correct summary with recent tasks."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        completed = _seed_fetch_task(
            db_session,
            source.id,
            status="completed",
            started_at=now - timedelta(minutes=10),
            completed_at=now - timedelta(minutes=5),
            created_at=now - timedelta(minutes=15),
        )
        failed = _seed_fetch_task(
            db_session,
            source.id,
            status="failed",
            created_at=now - timedelta(minutes=12),
        )
        db_session.add(completed)
        db_session.add(failed)
        await db_session.commit()

        response = await client.get("/api/v1/admin/tasks/summary")
        assert response.status_code == 200

        data = response.json()
        assert data["total_tasks"] == 2
        assert data["by_status"]["completed"] == 1
        assert data["by_status"]["failed"] == 1
        assert data["success_rate"] == 50.0


# ---------------------------------------------------------------------------
# GET /admin/config
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetSystemConfig:
    """Test GET /api/v1/admin/config."""

    async def test_config_returns_settings(self, client: AsyncClient) -> None:
        """Return system configuration with the real settings object."""
        response = await client.get("/api/v1/admin/config")
        assert response.status_code == 200
        data = response.json()
        assert "environment" in data
        assert "debug" in data
        assert "embedding" in data
        assert "scoring" in data
        assert "database" in data
        assert "redis" in data


# ---------------------------------------------------------------------------
# POST /admin/maintenance/reset-stuck-tasks
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestResetStuckTasks:
    """Test POST /api/v1/admin/maintenance/reset-stuck-tasks."""

    async def test_no_stuck_tasks(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return zero reset count when no stuck tasks exist."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        task = _seed_fetch_task(db_session, source.id, status="completed")
        db_session.add(task)
        await db_session.commit()

        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks?hours=2"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["tasks_reset"] == 0

    async def test_reset_stuck_running_tasks(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Reset tasks that have been running too long."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        stuck = _seed_fetch_task(
            db_session,
            source.id,
            status="running",
            started_at=now - timedelta(hours=5),
        )
        not_stuck = _seed_fetch_task(
            db_session,
            source.id,
            status="running",
            started_at=now - timedelta(minutes=30),
        )
        db_session.add(stuck)
        db_session.add(not_stuck)
        await db_session.commit()

        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks?hours=2"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["tasks_reset"] == 1

    async def test_hours_parameter_validation(
        self, client: AsyncClient
    ) -> None:
        """Validate hours parameter constraints ([0, 24]).

        0 是**合法**下界: admin.py 的 docstring 写明
        "hours: Hours threshold (0 = 立即清理所有非终态任务)" —— 那是一次性
        把僵尸 running/pending 扫干净的运维动作。越界指负数与 >24。
        旧断言要求 0 返回 422, 与实现的 ge=0 冲突, 从首个提交起就是红的。
        """
        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks?hours=-1"
        )
        assert response.status_code == 422

        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks?hours=25"
        )
        assert response.status_code == 422

        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks?hours=2"
        )
        assert response.status_code == 200


# ---------------------------------------------------------------------------
# Additional coverage tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetSystemStatsAdditional:
    """Additional tests for GET /api/v1/admin/stats."""

    async def test_active_sources_count(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Count active and inactive sources correctly."""
        domain = _seed_domain(db_session, "SourceCountDomain")
        db_session.add(domain)
        await db_session.flush()

        active_source = _seed_source(db_session, domain.id, "ActiveSrc", is_active=True)
        inactive_source = _seed_source(
            db_session, domain.id, "InactiveSrc", is_active=False
        )
        db_session.add(active_source)
        db_session.add(inactive_source)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["sources"]["total"] == 2
        assert data["sources"]["active"] == 1
        assert data["sources"]["inactive"] == 1

    async def test_running_tasks_count(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Count running tasks correctly in stats."""
        domain = _seed_domain(db_session, "RunningTaskDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        pending_task = _seed_fetch_task(db_session, source.id, status="pending")
        running_task = _seed_fetch_task(db_session, source.id, status="running")
        db_session.add(pending_task)
        db_session.add(running_task)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["tasks"]["total"] == 2
        assert data["tasks"]["pending"] == 1
        assert data["tasks"]["running"] == 1

    async def test_average_quality_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Calculate average_quality from articles with final_rank_score."""
        domain = _seed_domain(db_session, "QualityDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article_a = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Quality A",
            final_rank_score=0.6,
        )
        article_b = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Quality B",
            final_rank_score=0.8,
        )
        article_no_score = _seed_article(
            db_session,
            source.id,
            domain.id,
            "No Score",
            final_rank_score=None,
        )
        db_session.add(article_a)
        db_session.add(article_b)
        db_session.add(article_no_score)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats")
        assert response.status_code == 200

        data = response.json()
        # Average of 0.6 and 0.8 only (None excluded)
        assert data["articles"]["average_quality"] == 0.7

    async def test_average_quality_no_scored_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return 0.0 average_quality when no articles have final_rank_score."""
        domain = _seed_domain(db_session, "NoScoreDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Unscored",
            final_rank_score=None,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["articles"]["average_quality"] == 0.0

    async def test_unique_articles_count(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Calculate unique articles as total minus duplicates."""
        domain = _seed_domain(db_session, "UniqueDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        regular = _seed_article(
            db_session, source.id, domain.id, "Regular", is_duplicate=False
        )
        dup = _seed_article(
            db_session, source.id, domain.id, "Dup", is_duplicate=True
        )
        db_session.add(regular)
        db_session.add(dup)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["articles"]["total"] == 2
        assert data["articles"]["duplicates"] == 1
        assert data["articles"]["unique"] == 1


@pytest.mark.asyncio
class TestGetDomainsStatsAdditional:
    """Additional tests for GET /api/v1/admin/stats/domains."""

    async def test_domain_with_no_sources_or_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Domain with no sources or articles shows zero counts."""
        domain = _seed_domain(db_session, "EmptyDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats/domains")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        entry = data["domains"][0]
        assert entry["name"] == "EmptyDomain"
        assert entry["sources"] == 0
        assert entry["articles"] == 0
        assert entry["top20_articles"] == 0

    async def test_domain_with_articles_but_no_top20(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Domain with articles but none in top20 shows top20_articles=0."""
        domain = _seed_domain(db_session, "NoTop20Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Regular Article",
            is_top20=False,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats/domains")
        assert response.status_code == 200

        data = response.json()
        entry = data["domains"][0]
        assert entry["articles"] == 1
        assert entry["top20_articles"] == 0

    async def test_is_active_field(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """is_active field reflects domain status correctly."""
        active = _seed_domain(db_session, "ActiveDom", "active")
        inactive = _seed_domain(db_session, "InactiveDom", "inactive")
        db_session.add(active)
        db_session.add(inactive)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats/domains")
        assert response.status_code == 200

        data = response.json()
        by_name = {d["name"]: d for d in data["domains"]}
        assert by_name["ActiveDom"]["is_active"] is True
        assert by_name["InactiveDom"]["is_active"] is False

    async def test_created_at_field(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """created_at field is present and is an ISO format string."""
        domain = _seed_domain(db_session, "DateDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats/domains")
        assert response.status_code == 200

        data = response.json()
        entry = data["domains"][0]
        assert entry["created_at"] is not None
        # Verify it parses as an ISO datetime
        parsed = datetime.fromisoformat(entry["created_at"])
        assert isinstance(parsed, datetime)

    async def test_domain_average_quality(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Per-domain average_quality is calculated from scored articles."""
        domain = _seed_domain(db_session, "DomQuality")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        scored_a = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Scored A",
            final_rank_score=0.5,
        )
        scored_b = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Scored B",
            final_rank_score=0.9,
        )
        db_session.add(scored_a)
        db_session.add(scored_b)
        await db_session.commit()

        response = await client.get("/api/v1/admin/stats/domains")
        assert response.status_code == 200

        data = response.json()
        entry = data["domains"][0]
        assert entry["average_quality"] == 0.7


@pytest.mark.asyncio
class TestGetSystemHealthAdditional:
    """Additional tests for GET /api/v1/admin/health."""

    @patch("app.api.routers.admin._worker_status")
    async def test_completely_empty_database(
        self, worker_status: MagicMock, client: AsyncClient
    ) -> None:
        """Return warning when database has no domains at all."""
        worker_status.return_value = _HEALTHY_WORKER
        response = await client.get("/api/v1/admin/health")
        assert response.status_code == 200

        data = response.json()
        assert data["status"] == "warning"
        assert data["active_domains"] == 0
        assert any("No active domains" in issue for issue in data["issues"])


@pytest.mark.asyncio
class TestGetTasksSummaryAdditional:
    """Additional tests for GET /api/v1/admin/tasks/summary."""

    async def test_average_duration_seconds(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify average_duration_seconds field is present in summary.

        NOTE: The admin router uses `func.avg(completed_at - started_at)`
        which returns a timedelta on PostgreSQL but may return 0.0 on SQLite
        due to datetime subtraction differences. We verify the field exists
        and is a valid number rather than asserting an exact value.
        """
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        task = _seed_fetch_task(
            db_session,
            source.id,
            status="completed",
            started_at=now - timedelta(minutes=7),
            completed_at=now - timedelta(minutes=5),
            created_at=now - timedelta(minutes=10),
        )
        db_session.add(task)
        await db_session.commit()

        response = await client.get("/api/v1/admin/tasks/summary")
        assert response.status_code == 200

        data = response.json()
        # Verify the field exists and is a number
        assert "average_duration_seconds" in data
        assert isinstance(data["average_duration_seconds"], (int, float, type(None)))

    async def test_tasks_older_than_24_hours_excluded(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Tasks created more than 24 hours ago are not counted."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        # Old task - should be excluded
        old_task = _seed_fetch_task(
            db_session,
            source.id,
            status="completed",
            created_at=now - timedelta(hours=48),
        )
        # Recent task - should be included
        recent_task = _seed_fetch_task(
            db_session,
            source.id,
            status="completed",
            created_at=now - timedelta(hours=2),
        )
        db_session.add(old_task)
        db_session.add(recent_task)
        await db_session.commit()

        response = await client.get("/api/v1/admin/tasks/summary")
        assert response.status_code == 200

        data = response.json()
        assert data["total_tasks"] == 1
        assert data["by_status"]["completed"] == 1

    async def test_pending_status_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """by_status.pending is calculated as total - completed - failed - running."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        completed = _seed_fetch_task(
            db_session,
            source.id,
            status="completed",
            created_at=now - timedelta(hours=1),
        )
        pending = _seed_fetch_task(
            db_session,
            source.id,
            status="pending",
            created_at=now - timedelta(minutes=30),
        )
        db_session.add(completed)
        db_session.add(pending)
        await db_session.commit()

        response = await client.get("/api/v1/admin/tasks/summary")
        assert response.status_code == 200

        data = response.json()
        assert data["total_tasks"] == 2
        assert data["by_status"]["completed"] == 1
        assert data["by_status"]["pending"] == 1

    async def test_average_duration_no_completed_tasks(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return 0.0 average_duration_seconds when no completed tasks exist."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        pending = _seed_fetch_task(
            db_session,
            source.id,
            status="pending",
            created_at=now - timedelta(minutes=30),
        )
        db_session.add(pending)
        await db_session.commit()

        response = await client.get("/api/v1/admin/tasks/summary")
        assert response.status_code == 200

        data = response.json()
        assert data["average_duration_seconds"] == 0.0


@pytest.mark.asyncio
class TestTriggerDiscoveryTaskAdditional:
    """Additional tests for POST /api/v1/admin/tasks/discover."""

    @patch("app.api.routers.admin.discover_sources_for_domain")
    async def test_discover_full_response_structure(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify full response structure including message and estimated_time_seconds."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "DiscoverFull")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/discover?domain_id={domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["message"] == "Source discovery triggered for domain DiscoverFull"
        assert data["domain_id"] == domain.id
        assert data["domain_name"] == "DiscoverFull"
        assert data["task_id"] == "fake-task-id-123"
        assert data["estimated_time_seconds"] == 300


@pytest.mark.asyncio
class TestTriggerFetchTaskAdditional:
    """Additional tests for POST /api/v1/admin/tasks/fetch."""

    @patch("app.api.routers.admin.batch_fetch_task")
    async def test_fetch_full_response_structure(
        self, mock_batch, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify full response structure for batch fetch."""
        mock_batch.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "FetchFull")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/fetch?domain_id={domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["message"] == "Content fetch triggered for domain FetchFull"
        assert data["domain_id"] == domain.id
        assert data["source_id"] is None
        assert data["task_id"] == "fake-task-id-123"
        assert data["estimated_time_seconds"] == 600


@pytest.mark.asyncio
class TestTriggerScoringTaskAdditional:
    """Additional tests for POST /api/v1/admin/tasks/score."""

    @patch("app.api.routers.admin.score_domain_articles")
    async def test_scoring_default_force_and_no_date(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger scoring with force=False (default) and no date specified."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "ScoreDefault")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/score?domain_id={domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["force"] is False
        # date should default to today's date in YYYY-MM-DD format
        assert data["date"] == datetime.utcnow().strftime("%Y-%m-%d")


@pytest.mark.asyncio
class TestResetStuckTasksAdditional:
    """Additional tests for POST /api/v1/admin/maintenance/reset-stuck-tasks."""

    async def test_reset_with_hours_1(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Reset stuck tasks with hours=1 threshold."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        # Running for 2 hours - should be reset with hours=1
        stuck = _seed_fetch_task(
            db_session,
            source.id,
            status="running",
            started_at=now - timedelta(hours=2),
        )
        db_session.add(stuck)
        await db_session.commit()

        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks?hours=1"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["tasks_reset"] == 1
        assert data["hours_threshold"] == 1

    async def test_reset_with_hours_24(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Reset stuck tasks with hours=24 threshold."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        # Running for 25 hours - should be reset with hours=24
        stuck = _seed_fetch_task(
            db_session,
            source.id,
            status="running",
            started_at=now - timedelta(hours=25),
        )
        # Running for 12 hours - should NOT be reset with hours=24
        not_stuck = _seed_fetch_task(
            db_session,
            source.id,
            status="running",
            started_at=now - timedelta(hours=12),
        )
        db_session.add(stuck)
        db_session.add(not_stuck)
        await db_session.commit()

        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks?hours=24"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["tasks_reset"] == 1
        assert data["hours_threshold"] == 24

    async def test_reset_updates_task_status_to_failed(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify reset stuck tasks sets status to failed with error message."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        stuck = _seed_fetch_task(
            db_session,
            source.id,
            status="running",
            started_at=now - timedelta(hours=5),
        )
        db_session.add(stuck)
        await db_session.commit()

        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks?hours=2"
        )
        assert response.status_code == 200

        # Refresh and verify the task was updated
        await db_session.refresh(stuck)
        assert stuck.status == "failed"
        assert "stuck" in stuck.error_message.lower()
        assert "2 hours" in stuck.error_message


# ---------------------------------------------------------------------------
# Coverage improvement tests for admin router
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetSystemConfigPatched:
    """Test GET /api/v1/admin/config with patched settings."""

    @patch("app.core.config.settings")
    async def test_config_with_patched_settings(
        self, mock_settings, client: AsyncClient
    ) -> None:
        """Return system configuration when settings attributes exist."""
        mock_settings.app_env = "testing"
        mock_settings.debug = True
        mock_settings.embedding_provider = "openai"
        mock_settings.openai_embedding_model = "text-embedding-3-small"
        mock_settings.scoring_provider = "deepseek"
        mock_settings.scoring_daily_limit = 1000
        mock_settings.database_echo = False
        mock_settings.redis_url = "redis://user:pass@localhost:6379/0"

        response = await client.get("/api/v1/admin/config")
        assert response.status_code == 200

        data = response.json()
        assert data["environment"] == "testing"
        assert data["debug"] is True
        assert data["embedding"]["provider"] == "openai"
        assert data["embedding"]["model"] == "text-embedding-3-small"
        assert data["scoring"]["provider"] == "deepseek"
        assert data["scoring"]["daily_limit"] == 1000
        assert data["database"]["echo"] is False

    @patch("app.core.config.settings")
    async def test_config_redis_url_with_at_sign(
        self, mock_settings, client: AsyncClient
    ) -> None:
        """Redis URL is sanitized by removing the auth part before @."""
        mock_settings.app_env = "production"
        mock_settings.debug = False
        mock_settings.embedding_provider = "jina"
        mock_settings.openai_embedding_model = "default"
        mock_settings.scoring_provider = "openai"
        mock_settings.scoring_daily_limit = 500
        mock_settings.database_echo = True
        mock_settings.redis_url = "redis://admin:secret@redis-host:6379/0"

        response = await client.get("/api/v1/admin/config")
        assert response.status_code == 200

        data = response.json()
        # URL after @ should be exposed, not the credentials
        assert data["redis"]["url"] == "redis-host:6379/0"

    @patch("app.core.config.settings")
    async def test_config_redis_url_without_at_sign(
        self, mock_settings, client: AsyncClient
    ) -> None:
        """Redis URL without auth returns 'configured'."""
        mock_settings.app_env = "development"
        mock_settings.debug = True
        mock_settings.embedding_provider = "openai"
        mock_settings.openai_embedding_model = "default"
        mock_settings.scoring_provider = "deepseek"
        mock_settings.scoring_daily_limit = 100
        mock_settings.database_echo = False
        mock_settings.redis_url = "redis://localhost:6379/0"

        response = await client.get("/api/v1/admin/config")
        assert response.status_code == 200

        data = response.json()
        assert data["redis"]["url"] == "configured"

    @patch("app.core.config.settings")
    async def test_config_embedding_model_present(
        self, mock_settings, client: AsyncClient
    ) -> None:
        """When EMBEDDING_MODEL is in settings, getattr returns the value."""
        mock_settings.app_env = "development"
        mock_settings.debug = False
        mock_settings.embedding_provider = "openai"
        mock_settings.openai_embedding_model = "text-embedding-3-large"
        mock_settings.scoring_provider = "deepseek"
        mock_settings.scoring_daily_limit = 100
        mock_settings.database_echo = False
        mock_settings.redis_url = "redis://localhost:6379/0"

        response = await client.get("/api/v1/admin/config")
        assert response.status_code == 200

        data = response.json()
        assert data["embedding"]["model"] == "text-embedding-3-large"


@pytest.mark.asyncio
class TestGetSystemHealthDatabaseError:
    """Test GET /api/v1/admin/health database error path."""

    async def test_health_database_connectivity_issue(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return critical status when database connectivity fails.

        The health endpoint catches exceptions on the first db.execute
        (database connectivity check) and sets status to 'critical'.
        We patch the session's execute to raise on the first call.
        """
        original_execute = db_session.execute
        call_count = 0

        async def flaky_execute(statement, *args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("Connection refused")
            return await original_execute(statement, *args, **kwargs)

        # Patch the instance's execute method directly
        db_session.execute = flaky_execute

        try:
            domain = _seed_domain(db_session, "HealthCheck", "active")
            db_session.add(domain)
            await db_session.commit()

            response = await client.get("/api/v1/admin/health")
            assert response.status_code == 200

            data = response.json()
            assert data["status"] == "critical"
            assert any("Database connectivity" in issue for issue in data["issues"])
        finally:
            db_session.execute = original_execute


@pytest.mark.asyncio
class TestTriggerFetchTaskSingleSource:
    """Test POST /api/v1/admin/tasks/fetch with source_id parameter."""

    @patch("app.api.routers.admin.fetch_source_task")
    async def test_trigger_single_source_fetch_success(
        self, mock_fetch_source, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger fetch for a specific source using source_id parameter."""
        mock_fetch_source.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "SingleFetch")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/fetch?domain_id={domain.id}&source_id=42"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["source_id"] == 42
        assert data["estimated_time_seconds"] == 60
        mock_fetch_source.delay.assert_called_once_with(42)

    @patch("app.api.routers.admin.fetch_source_task")
    async def test_single_source_fetch_response_fields(
        self, mock_fetch_source, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify full response structure for single source fetch."""
        mock_fetch_source.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "SingleFetchFields")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/fetch?domain_id={domain.id}&source_id=7"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["message"] == "Content fetch triggered for domain SingleFetchFields"
        assert data["domain_id"] == domain.id
        assert data["source_id"] == 7
        assert data["task_id"] == "fake-task-id-123"


@pytest.mark.asyncio
class TestGetTasksSummaryRunning:
    """Additional tests for GET /api/v1/admin/tasks/summary."""

    async def test_summary_with_running_tasks(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Running tasks within 24 hours are counted in summary."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        running = _seed_fetch_task(
            db_session,
            source.id,
            status="running",
            created_at=now - timedelta(hours=1),
        )
        db_session.add(running)
        await db_session.commit()

        response = await client.get("/api/v1/admin/tasks/summary")
        assert response.status_code == 200

        data = response.json()
        assert data["by_status"]["running"] == 1

    async def test_summary_success_rate_100_percent(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Success rate is 100% when all tasks are completed."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        for _ in range(3):
            task = _seed_fetch_task(
                db_session,
                source.id,
                status="completed",
                started_at=now - timedelta(minutes=10),
                completed_at=now - timedelta(minutes=5),
                created_at=now - timedelta(minutes=15),
            )
            db_session.add(task)
        await db_session.commit()

        response = await client.get("/api/v1/admin/tasks/summary")
        assert response.status_code == 200

        data = response.json()
        assert data["success_rate"] == 100.0

    async def test_summary_success_rate_zero(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Success rate is 0% when all tasks failed."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        for _ in range(2):
            task = _seed_fetch_task(
                db_session,
                source.id,
                status="failed",
                created_at=now - timedelta(hours=1),
            )
            db_session.add(task)
        await db_session.commit()

        response = await client.get("/api/v1/admin/tasks/summary")
        assert response.status_code == 200

        data = response.json()
        assert data["success_rate"] == 0.0


@pytest.mark.asyncio
class TestResetStuckTasksAdditionalCoverage:
    """Additional tests for POST /api/v1/admin/maintenance/reset-stuck-tasks."""

    async def test_reset_cutoff_time_format(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify cutoff_time in response is a valid ISO format string."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks?hours=4"
        )
        assert response.status_code == 200

        data = response.json()
        assert "cutoff_time" in data
        # Verify it parses as an ISO datetime
        parsed = datetime.fromisoformat(data["cutoff_time"])
        assert isinstance(parsed, datetime)
        assert data["hours_threshold"] == 4

    async def test_reset_multiple_stuck_tasks(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Reset multiple stuck tasks at once."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        for i in range(3):
            stuck = _seed_fetch_task(
                db_session,
                source.id,
                status="running",
                started_at=now - timedelta(hours=5 + i),
            )
            db_session.add(stuck)
        await db_session.commit()

        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks?hours=2"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["tasks_reset"] == 3

    async def test_reset_default_hours(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Default hours parameter is 2."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.commit()

        response = await client.post(
            "/api/v1/admin/maintenance/reset-stuck-tasks"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["hours_threshold"] == 2


@pytest.mark.asyncio
class TestTriggerScoringTaskAdditionalCoverage:
    """Additional tests for POST /api/v1/admin/tasks/score."""

    @patch("app.api.routers.admin.score_domain_articles")
    async def test_scoring_estimated_time_minimum(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Estimated time is at least 60 seconds even with 0 unscored articles."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "MinTime")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/score?domain_id={domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["estimated_time_seconds"] >= 60
        assert data["articles_to_score"] == 0

    @patch("app.api.routers.admin.score_domain_articles")
    async def test_scoring_estimated_time_scales(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Estimated time scales with number of unscored articles (3s each)."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "ScaleTime")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        # Create 30 unscored articles
        for i in range(30):
            article = _seed_article(
                db_session,
                source.id,
                domain.id,
                f"Unscored {i}",
                processing_status="fetched",
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/score?domain_id={domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["articles_to_score"] == 30
        # max(60, 30 * 3) = 90
        assert data["estimated_time_seconds"] == 90


@pytest.mark.asyncio
class TestTriggerTop20TaskAdditionalCoverage:
    """Additional tests for POST /api/v1/admin/tasks/top20."""

    @patch("app.api.routers.admin.generate_daily_top20")
    async def test_top20_default_date(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Top20 task uses today's date when no date is provided."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "Top20Default")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/top20?domain_id={domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["date"] == datetime.utcnow().strftime("%Y-%m-%d")

    @patch("app.api.routers.admin.generate_daily_top20")
    async def test_top20_full_response(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify full response structure for top20 task."""
        mock_task.delay.return_value = _mock_celery_task()

        domain = _seed_domain(db_session, "Top20Full")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/admin/tasks/top20?domain_id={domain.id}&date=2025-06-15"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["message"] == "Top20 generation triggered for domain Top20Full"
        assert data["domain_id"] == domain.id
        assert data["date"] == "2025-06-15"
        assert data["task_id"] == "fake-task-id-123"
        assert data["estimated_time_seconds"] == 30


# ---------------------------------------------------------------------------
# POST /admin/maintenance/backfill-quality-gate
# ---------------------------------------------------------------------------


class TestBackfillQualityGate:
    """Test POST /api/v1/admin/maintenance/backfill-quality-gate."""

    async def _seed_scored(
        self, db_session: AsyncSession, depth: float, *, reuse_domain: bool = False
    ) -> Article:
        if reuse_domain:
            from sqlalchemy import select

            domain = (
                await db_session.execute(select(Domain).where(Domain.name == "TestDomain"))
            ).scalar_one()
            await db_session.flush()
        else:
            domain = _seed_domain(db_session)
            db_session.add(domain)
            await db_session.flush()
        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()
        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            f"Gate article depth={depth}",
        )
        article.p2_depth_score = depth
        article.p2_uniqueness_score = 0.5
        article.p2_relevance_score = 0.5
        article.p2_raw_score = 0.5
        db_session.add(article)
        await db_session.commit()
        return article

    @pytest.mark.asyncio
    async def test_backfills_low_depth_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """depth < 阈值的已评分文章被标记 is_low_quality, 其余不动。"""
        low = await self._seed_scored(db_session, 0.1)
        ok = await self._seed_scored(db_session, 0.7, reuse_domain=True)

        response = await client.post("/api/v1/admin/maintenance/backfill-quality-gate")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["newly_flagged"] >= 1

        await db_session.refresh(low)
        await db_session.refresh(ok)
        assert low.is_low_quality is True
        assert ok.is_low_quality is False

    @pytest.mark.asyncio
    async def test_is_idempotent(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """重复调用幂等: 已标记的不重复计数。"""
        await self._seed_scored(db_session, 0.1)
        first = await client.post("/api/v1/admin/maintenance/backfill-quality-gate")
        assert first.status_code == 200
        assert first.json()["newly_flagged"] >= 1

        second = await client.post("/api/v1/admin/maintenance/backfill-quality-gate")
        assert second.status_code == 200
        assert second.json()["newly_flagged"] == 0
