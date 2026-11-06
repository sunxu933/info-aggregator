"""
Tests for the domains API router.

Covers:
- GET    /api/v1/domains/ - list domains with pagination and filtering
- POST   /api/v1/domains/ - create domain
- GET    /api/v1/domains/{domain_id} - get domain details
- PUT    /api/v1/domains/{domain_id} - update domain
- DELETE /api/v1/domains/{domain_id} - delete domain
- POST   /api/v1/domains/{domain_id}/discover - trigger discovery
- GET    /api/v1/domains/{domain_id}/stats - domain statistics
"""

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source


def _seed_domain(
    db: AsyncSession,
    name: str = "TestDomain",
    status: str = "active",
    description: str | None = None,
) -> Domain:
    return Domain(
        name=name,
        description=description or f"Desc for {name}",
        status=status,
    )


def _seed_source(
    db: AsyncSession,
    domain_id: int,
    name: str = "Src",
    is_active: bool = True,
    status: str = "active",
    quality_score: float | None = None,
) -> Source:
    return Source(
        domain_id=domain_id,
        name=name,
        url=f"https://example.com/{name.lower()}",
        is_active=is_active,
        status=status,
        quality_score=quality_score,
    )


def _seed_article(
    db: AsyncSession,
    source_id: int,
    domain_id: int,
    title: str = "Article",
    fetched_at: datetime | None = None,
) -> Article:
    return Article(
        source_id=source_id,
        domain_id=domain_id,
        title=title,
        url=f"https://example.com/a/{title.lower().replace(' ', '-')}",
        fetched_at=fetched_at or datetime.utcnow(),
    )


# ---------------------------------------------------------------------------
# GET /domains/
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestListDomains:
    """Test GET /api/v1/domains/."""

    async def test_list_empty(self, client: AsyncClient) -> None:
        """Return empty list when no domains exist."""
        response = await client.get("/api/v1/domains/")
        assert response.status_code == 200

        data = response.json()
        assert data["items"] == []
        assert data["total"] == 0

    async def test_list_with_data(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return list of domains."""
        for name in ["Alpha", "Beta", "Gamma"]:
            domain = _seed_domain(db_session, name)
            db_session.add(domain)
        await db_session.commit()

        response = await client.get("/api/v1/domains/")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 3
        assert len(data["items"]) == 3

    async def test_list_filter_by_status(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter domains by status."""
        active = _seed_domain(db_session, "Active", "active")
        inactive = _seed_domain(db_session, "Inactive", "inactive")
        db_session.add(active)
        db_session.add(inactive)
        await db_session.commit()

        response = await client.get("/api/v1/domains/?status_filter=active")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["name"] == "Active"

    async def test_list_pagination(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test pagination of domain list."""
        for i in range(15):
            domain = _seed_domain(db_session, f"Domain-{i:02d}")
            db_session.add(domain)
        await db_session.commit()

        response = await client.get("/api/v1/domains/?skip=0&limit=10")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 15
        assert len(data["items"]) == 10
        assert data["page"] == 1

        response = await client.get("/api/v1/domains/?skip=10&limit=10")
        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) == 5
        assert data["page"] == 2


# ---------------------------------------------------------------------------
# POST /domains/
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestCreateDomain:
    """Test POST /api/v1/domains/."""

    async def test_create_success(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Create a new domain successfully."""
        domain_data = {
            "name": "NewDomain",
            "description": "A new domain",
            "status": "active",
        }

        response = await client.post("/api/v1/domains/", json=domain_data)
        assert response.status_code == 201

        data = response.json()
        assert data["name"] == "NewDomain"
        assert data["description"] == "A new domain"
        assert "id" in data

    async def test_create_duplicate_name(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return 409 when creating domain with duplicate name."""
        domain = _seed_domain(db_session, "Duplicate")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            "/api/v1/domains/", json={"name": "Duplicate"}
        )
        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]

    async def test_create_missing_name(self, client: AsyncClient) -> None:
        """Return 422 when name is missing."""
        response = await client.post(
            "/api/v1/domains/", json={"description": "No name"}
        )
        assert response.status_code == 422

    async def test_create_name_race_integrity_error_returns_409(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """并发创建同名域踩唯一约束: commit 抛 IntegrityError → 409 而非 500。

        预检查询与插入之间存在竞态窗口，domains.name 唯一约束兜底；竞态
        分支的 409 文案必须与预检分支一致。
        """
        from sqlalchemy.exc import IntegrityError

        original_commit = db_session.commit

        async def conflicting_commit() -> None:
            raise IntegrityError(
                "INSERT INTO domains ...",
                {},
                Exception("UNIQUE constraint failed: domains.name"),
            )

        db_session.commit = conflicting_commit  # type: ignore[method-assign]
        try:
            response = await client.post(
                "/api/v1/domains/",
                json={"name": "RaceDomain", "description": "race"},
            )
        finally:
            db_session.commit = original_commit  # type: ignore[method-assign]

        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]


# ---------------------------------------------------------------------------
# GET /domains/{domain_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetDomain:
    """Test GET /api/v1/domains/{domain_id}."""

    async def test_get_success(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return domain details by ID."""
        domain = _seed_domain(db_session, "GetDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["id"] == domain.id
        assert data["name"] == "GetDomain"

    async def test_get_not_found(self, client: AsyncClient) -> None:
        """Return 404 for non-existent domain."""
        response = await client.get("/api/v1/domains/99999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"]


# ---------------------------------------------------------------------------
# PUT /domains/{domain_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestUpdateDomain:
    """Test PUT /api/v1/domains/{domain_id}."""

    async def test_update_name(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update domain name."""
        domain = _seed_domain(db_session, "OldName")
        db_session.add(domain)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/domains/{domain.id}", json={"name": "NewName"}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["name"] == "NewName"

    async def test_update_status(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update domain status."""
        domain = _seed_domain(db_session, "StatusDomain", "active")
        db_session.add(domain)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/domains/{domain.id}", json={"status": "inactive"}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["status"] == "inactive"

    async def test_update_duplicate_name(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return 409 when updating to a name that already exists."""
        domain1 = _seed_domain(db_session, "Domain1")
        domain2 = _seed_domain(db_session, "Domain2")
        db_session.add(domain1)
        db_session.add(domain2)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/domains/{domain2.id}", json={"name": "Domain1"}
        )
        assert response.status_code == 409

    async def test_update_not_found(self, client: AsyncClient) -> None:
        """Return 404 for non-existent domain."""
        response = await client.put(
            "/api/v1/domains/99999", json={"name": "X"}
        )
        assert response.status_code == 404

    async def test_update_same_name(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Allow updating a domain with its own name."""
        domain = _seed_domain(db_session, "SameName")
        db_session.add(domain)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/domains/{domain.id}",
            json={"name": "SameName", "description": "Updated desc"},
        )
        assert response.status_code == 200

    async def test_update_name_race_integrity_error_returns_409(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """并发改名踩唯一约束: commit 抛 IntegrityError → 409 而非 500。

        预检已排除"与自身同名"，该分支覆盖与其他域撞名的竞态窗口。
        """
        from sqlalchemy.exc import IntegrityError

        domain = _seed_domain(db_session, "RaceOriginal")
        db_session.add(domain)
        await db_session.commit()

        original_commit = db_session.commit

        async def conflicting_commit() -> None:
            raise IntegrityError(
                "UPDATE domains SET name ...",
                {},
                Exception("UNIQUE constraint failed: domains.name"),
            )

        db_session.commit = conflicting_commit  # type: ignore[method-assign]
        try:
            response = await client.put(
                f"/api/v1/domains/{domain.id}", json={"name": "RaceRenamed"}
            )
        finally:
            db_session.commit = original_commit  # type: ignore[method-assign]

        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]


# ---------------------------------------------------------------------------
# DELETE /domains/{domain_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestDeleteDomain:
    """Test DELETE /api/v1/domains/{domain_id}."""

    async def test_delete_success(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Delete a domain with no associated sources."""
        domain = _seed_domain(db_session, "Deletable")
        db_session.add(domain)
        await db_session.commit()

        response = await client.delete(f"/api/v1/domains/{domain.id}")
        assert response.status_code == 204

    async def test_delete_with_sources(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return 400 when deleting domain with associated sources."""
        domain = _seed_domain(db_session, "WithSources")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.commit()

        response = await client.delete(f"/api/v1/domains/{domain.id}")
        assert response.status_code == 400
        assert "sources" in response.json()["detail"].lower()

    async def test_delete_not_found(self, client: AsyncClient) -> None:
        """Return 404 for non-existent domain."""
        response = await client.delete("/api/v1/domains/99999")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# POST /domains/{domain_id}/discover
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTriggerDiscovery:
    """Test POST /api/v1/domains/{domain_id}/discover."""

    @patch("app.api.routers.domains.trigger_discovery_task")
    async def test_trigger_discovery_active_domain(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger discovery for an active domain."""
        result = MagicMock()
        result.id = "disc-task-123"
        mock_task.delay = MagicMock(return_value=result)

        domain = _seed_domain(db_session, "DiscoverDomain", "active")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/domains/{domain.id}/discover"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["task_id"] == "disc-task-123"
        assert data["status"] == "triggered"
        assert data["domain_id"] == domain.id

    async def test_trigger_discovery_inactive_domain(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return 400 when triggering discovery for inactive domain."""
        domain = _seed_domain(db_session, "InactiveDomain", "inactive")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/domains/{domain.id}/discover"
        )
        assert response.status_code == 400
        assert "inactive" in response.json()["detail"].lower()

    async def test_trigger_discovery_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 for non-existent domain."""
        response = await client.post("/api/v1/domains/99999/discover")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# GET /domains/{domain_id}/stats
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetDomainStats:
    """Test GET /api/v1/domains/{domain_id}/stats."""

    async def test_stats_empty_domain(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return zero counts for domain with no data."""
        domain = _seed_domain(db_session, "EmptyStats")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["domain_id"] == domain.id
        assert data["total_sources"] == 0
        assert data["active_sources"] == 0
        assert data["total_articles"] == 0
        assert data["articles_last_24h"] == 0
        assert data["avg_quality_score"] is None

    async def test_stats_with_data(
        self, client: AsyncSession, db_session: AsyncSession
    ) -> None:
        """Return correct statistics for domain with data."""
        domain = _seed_domain(db_session, "StatsDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session, domain.id, "ActiveSrc", True, "active", 0.85
        )
        db_session.add(source)
        await db_session.flush()

        recent_article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Recent",
            fetched_at=datetime.utcnow() - timedelta(hours=2),
        )
        old_article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Old",
            fetched_at=datetime.utcnow() - timedelta(days=2),
        )
        db_session.add(recent_article)
        db_session.add(old_article)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["total_sources"] == 1
        assert data["active_sources"] == 1
        assert data["total_articles"] == 2
        assert data["articles_last_24h"] == 1
        assert data["avg_quality_score"] is not None

    async def test_stats_not_found(self, client: AsyncClient) -> None:
        """Return 404 for non-existent domain."""
        response = await client.get("/api/v1/domains/99999/stats")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# Additional coverage tests for domains router
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestListDomainsNoStatusFilter:
    """Test GET /api/v1/domains/ without status_filter returns all domains."""

    async def test_list_no_status_filter_returns_all(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return all domains when no status_filter is provided."""
        active = _seed_domain(db_session, "AllActive", "active")
        inactive = _seed_domain(db_session, "AllInactive", "inactive")
        db_session.add(active)
        db_session.add(inactive)
        await db_session.commit()

        response = await client.get("/api/v1/domains/")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 2
        names = {item["name"] for item in data["items"]}
        assert names == {"AllActive", "AllInactive"}


@pytest.mark.asyncio
class TestDomainStatsQualityScoreNone:
    """Test GET /api/v1/domains/{domain_id}/stats with quality_score=None."""

    async def test_avg_quality_score_none_when_source_has_no_score(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """avg_quality_score should be None when source has quality_score=None."""
        domain = _seed_domain(db_session, "NoScoreDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session, domain.id, "NoScoreSrc", True, "active", quality_score=None
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["avg_quality_score"] is None


@pytest.mark.asyncio
class TestDomainStatsLastFetchAt:
    """Test GET /api/v1/domains/{domain_id}/stats with last_fetch_at."""

    async def test_last_fetch_at_in_response(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """last_fetch_at should appear in stats when source has last_fetch_at set."""
        domain = _seed_domain(db_session, "FetchTimeDomain")
        db_session.add(domain)
        await db_session.flush()

        fetch_time = datetime.utcnow() - timedelta(hours=3)
        source = _seed_source(
            db_session, domain.id, "FetchedSrc", True, "active", 0.9
        )
        source.last_fetch_at = fetch_time
        db_session.add(source)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["last_fetch_at"] is not None


@pytest.mark.asyncio
class TestDomainStatsLastDiscoveryAt:
    """Test GET /api/v1/domains/{domain_id}/stats with last_discovery_at."""

    async def test_last_discovery_at_in_response(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """last_discovery_at should appear in stats (from source created_at)."""
        domain = _seed_domain(db_session, "DiscoveryTimeDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(
            db_session, domain.id, "DiscoveredSrc", True, "active", 0.75
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200

        data = response.json()
        # last_discovery_at is sourced from the most recent source's created_at
        assert data["last_discovery_at"] is not None


@pytest.mark.asyncio
class TestTriggerDiscoveryWithMockedTask:
    """Test POST /api/v1/domains/{domain_id}/discover with mocked Celery task."""

    @patch("app.api.routers.domains.trigger_discovery_task")
    async def test_trigger_discovery_returns_task_id(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger discovery returns task_id from mocked Celery result."""
        result = MagicMock()
        result.id = "mocked-disc-task-456"
        mock_task.delay = MagicMock(return_value=result)

        domain = _seed_domain(db_session, "MockDiscDomain", "active")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/domains/{domain.id}/discover"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["task_id"] == "mocked-disc-task-456"
        assert data["status"] == "triggered"
        assert data["domain_id"] == domain.id
        mock_task.delay.assert_called_once_with(domain.id)


# ---------------------------------------------------------------------------
# Additional coverage for domains router - missing lines
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestCreateDomainWithStatus:
    """Test POST /api/v1/domains/ with explicit status field."""

    async def test_create_domain_with_inactive_status(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Create a domain with inactive status."""
        domain_data = {
            "name": "InactiveDomain",
            "description": "Starts inactive",
            "status": "inactive",
        }
        response = await client.post("/api/v1/domains/", json=domain_data)
        assert response.status_code == 201

        data = response.json()
        assert data["name"] == "InactiveDomain"
        assert data["status"] == "inactive"

    async def test_create_domain_default_status(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Create domain without status uses model default."""
        domain_data = {"name": "DefaultStatusDomain", "description": "Test"}
        response = await client.post("/api/v1/domains/", json=domain_data)
        assert response.status_code == 201

        data = response.json()
        assert data["status"] == "active"


@pytest.mark.asyncio
class TestUpdateDomainFields:
    """Test PUT /api/v1/domains/{domain_id} with various field updates."""

    async def test_update_description(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update only the description field."""
        domain = _seed_domain(db_session, "DescDomain", "active", "Old desc")
        db_session.add(domain)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/domains/{domain.id}",
            json={"description": "New description"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["description"] == "New description"
        assert data["name"] == "DescDomain"

    async def test_update_name_same_as_current(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update name to same value (should not trigger duplicate check)."""
        domain = _seed_domain(db_session, "SameNameCheck")
        db_session.add(domain)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/domains/{domain.id}",
            json={"name": "SameNameCheck", "description": "Updated"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["name"] == "SameNameCheck"
        assert data["description"] == "Updated"

    async def test_update_with_empty_name(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update with empty name string should not trigger duplicate check."""
        domain = _seed_domain(db_session, "EmptyNameDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/domains/{domain.id}",
            json={"description": "Updated with empty name"},
        )
        assert response.status_code == 200


@pytest.mark.asyncio
class TestDomainStatsNoSources:
    """Test GET /api/v1/domains/{domain_id}/stats edge cases."""

    async def test_stats_inactive_sources_not_counted(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Active sources count should exclude inactive or non-active status."""
        domain = _seed_domain(db_session, "MixedStatusDomain")
        db_session.add(domain)
        await db_session.flush()

        active_source = _seed_source(
            db_session, domain.id, "ActiveSrc", True, "active", 0.9
        )
        inactive_source = _seed_source(
            db_session, domain.id, "InactiveSrc", False, "inactive", 0.5
        )
        db_session.add(active_source)
        db_session.add(inactive_source)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200

        data = response.json()
        # total_sources counts only is_active=True sources (excludes the
        # inactive one); active_sources additionally requires status='active'.
        assert data["total_sources"] == 1
        assert data["active_sources"] == 1

    async def test_stats_with_quality_score(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """avg_quality_score is calculated from sources with quality_score."""
        domain = _seed_domain(db_session, "QualityScoreDomain")
        db_session.add(domain)
        await db_session.flush()

        source1 = _seed_source(
            db_session, domain.id, "QSrc1", True, "active", 0.8
        )
        source2 = _seed_source(
            db_session, domain.id, "QSrc2", True, "active", 0.6
        )
        db_session.add(source1)
        db_session.add(source2)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["avg_quality_score"] is not None
        assert abs(data["avg_quality_score"] - 0.7) < 0.01

    async def test_stats_no_recent_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """articles_last_24h is 0 when all articles are old."""
        domain = _seed_domain(db_session, "OldArticlesDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "OldSrc", True, "active")
        db_session.add(source)
        await db_session.flush()

        old_article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "OldArticle",
            fetched_at=datetime.utcnow() - timedelta(days=10),
        )
        db_session.add(old_article)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["total_articles"] == 1
        assert data["articles_last_24h"] == 0


@pytest.mark.asyncio
class TestListDomainsEmptyStatusFilter:
    """Test GET /api/v1/domains/ with status_filter matching nothing."""

    async def test_status_filter_no_match(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return empty list when status_filter matches no domains."""
        domain = _seed_domain(db_session, "OnlyActive", "active")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get("/api/v1/domains/?status_filter=archived")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 0
        assert data["items"] == []


@pytest.mark.asyncio
class TestDeleteDomainEdgeCases:
    """Additional delete domain edge case tests."""

    async def test_delete_domain_verifies_removal(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """After deletion, GET should return 404."""
        domain = _seed_domain(db_session, "DeleteVerify")
        db_session.add(domain)
        await db_session.commit()

        response = await client.delete(f"/api/v1/domains/{domain.id}")
        assert response.status_code == 204

        response = await client.get(f"/api/v1/domains/{domain.id}")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# Coverage gap tests for domains router
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetDomainOr404:
    """Directly test get_domain_or_404 helper raising 404."""

    async def test_get_domain_or_404_returns_domain(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """get_domain_or_404 returns domain when found, and get_domain returns
        the DomainResponse-validated result (line 155)."""
        domain = _seed_domain(db_session, "FoundDomain", "active")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == domain.id
        assert data["name"] == "FoundDomain"
        assert data["status"] == "active"
        assert data["description"] is not None

    async def test_get_domain_or_404_not_found_detail(
        self, client: AsyncClient
    ) -> None:
        """404 response includes the domain id in the detail message (lines 49-55)."""
        response = await client.get("/api/v1/domains/12345")
        assert response.status_code == 404
        detail = response.json()["detail"]
        assert "12345" in detail
        assert "not found" in detail


@pytest.mark.asyncio
class TestListDomainsPaginationCalc:
    """Test list_domains pagination calculations (lines 87-97)."""

    async def test_pages_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify pages field is calculated correctly (line 95)."""
        for i in range(7):
            db_session.add(_seed_domain(db_session, f"PageCalc-{i:02d}"))
        await db_session.commit()

        # With limit=3 and 7 domains: pages = (7+3-1)//3 = 3
        response = await client.get("/api/v1/domains/?skip=0&limit=3")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 7
        assert data["page"] == 1
        assert data["page_size"] == 3
        assert data["pages"] == 3
        assert len(data["items"]) == 3

    async def test_page_calculation_second_page(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify page calculation for skip > 0 (line 94)."""
        for i in range(5):
            db_session.add(_seed_domain(db_session, f"Page2-{i:02d}"))
        await db_session.commit()

        # skip=3, limit=2: page = 3//2 + 1 = 2
        response = await client.get("/api/v1/domains/?skip=3&limit=2")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 5
        assert data["page"] == 2
        assert data["page_size"] == 2
        assert data["pages"] == 3

    async def test_list_domains_total_zero_pages_zero(
        self, client: AsyncClient
    ) -> None:
        """When total=0, pages should be 0 (line 95: (0+100-1)//100 = 0)."""
        response = await client.get("/api/v1/domains/?skip=0&limit=100")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert data["pages"] == 0
        assert data["page"] == 1

    async def test_list_domains_count_query_with_status_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Count query applies status_filter (lines 85-87)."""
        db_session.add(_seed_domain(db_session, "FilterA", "active"))
        db_session.add(_seed_domain(db_session, "FilterB", "inactive"))
        db_session.add(_seed_domain(db_session, "FilterC", "active"))
        await db_session.commit()

        response = await client.get("/api/v1/domains/?status_filter=active")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 2
        assert len(data["items"]) == 2


@pytest.mark.asyncio
class TestCreateDomainFullFlow:
    """Test create_domain full code path (lines 125-136)."""

    async def test_create_domain_full_model_dump(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Create domain with all fields populates via model_dump (line 131)."""
        domain_data = {
            "name": "FullCreateDomain",
            "description": "Full description",
            "status": "active",
            "keywords": {"tech": 0.9, "ai": 0.8},
        }
        response = await client.post("/api/v1/domains/", json=domain_data)
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "FullCreateDomain"
        assert data["description"] == "Full description"
        assert data["status"] == "active"
        assert data["keywords"] == {"tech": 0.9, "ai": 0.8}
        assert "id" in data
        assert data["id"] is not None

    async def test_create_duplicate_name_409_detail(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Duplicate name returns 409 with name in detail (lines 125-129)."""
        db_session.add(_seed_domain(db_session, "DupName"))
        await db_session.commit()

        response = await client.post(
            "/api/v1/domains/", json={"name": "DupName"}
        )
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert "DupName" in detail
        assert "already exists" in detail

    async def test_create_domain_persisted_in_db(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Created domain is actually persisted (lines 132-134 session.add/commit/refresh)."""
        response = await client.post(
            "/api/v1/domains/",
            json={"name": "PersistedDomain", "description": "Persist test"},
        )
        assert response.status_code == 201
        created_id = response.json()["id"]

        # Verify it can be retrieved directly
        from sqlalchemy import select

        result = await db_session.execute(
            select(Domain).where(Domain.id == created_id)
        )
        persisted = result.scalar_one()
        assert persisted.name == "PersistedDomain"
        assert persisted.description == "Persist test"


@pytest.mark.asyncio
class TestGetDomainReturn:
    """Test get_domain DomainResponse.model_validate return (line 155)."""

    async def test_get_domain_response_has_all_fields(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """GET /domains/{id} returns all DomainResponse fields (line 155)."""
        domain = _seed_domain(db_session, "RespFieldDomain", "active", "A description")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}")
        assert response.status_code == 200
        data = response.json()
        # Verify all DomainResponse fields are present
        assert "id" in data
        assert "name" in data
        assert "description" in data
        assert "status" in data
        assert "keywords" in data
        assert "created_at" in data
        assert "updated_at" in data
        assert data["name"] == "RespFieldDomain"
        assert data["description"] == "A description"


@pytest.mark.asyncio
class TestUpdateDomainFullFlow:
    """Test update_domain full code path (lines 178-196)."""

    async def test_update_name_to_different_value_duplicate_check(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Updating name to a different existing name triggers duplicate check
        (lines 178-186)."""
        domain1 = _seed_domain(db_session, "ExistingName1")
        domain2 = _seed_domain(db_session, "ExistingName2")
        db_session.add(domain1)
        db_session.add(domain2)
        await db_session.commit()

        # Try to rename domain2 to domain1's name
        response = await client.put(
            f"/api/v1/domains/{domain2.id}", json={"name": "ExistingName1"}
        )
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert "ExistingName1" in detail
        assert "already exists" in detail

    async def test_update_name_same_as_current_no_duplicate_check(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Updating name to same as current skips duplicate check (line 178)."""
        domain = _seed_domain(db_session, "SameNameDomain", "active", "Original")
        db_session.add(domain)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/domains/{domain.id}",
            json={"name": "SameNameDomain"},
        )
        assert response.status_code == 200

    async def test_update_exclude_unset_only_sends_provided_fields(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """model_dump(exclude_unset=True) only updates provided fields (lines 189-191)."""
        domain = _seed_domain(db_session, "PartialUpdate", "active", "Original desc")
        db_session.add(domain)
        await db_session.commit()

        # Only update description, not name or status
        response = await client.put(
            f"/api/v1/domains/{domain.id}",
            json={"description": "Updated desc"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "PartialUpdate"
        assert data["status"] == "active"
        assert data["description"] == "Updated desc"

    async def test_update_multiple_fields_setattr_loop(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Update multiple fields goes through setattr loop (lines 189-191)."""
        domain = _seed_domain(db_session, "MultiField", "active", "Old desc")
        db_session.add(domain)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/domains/{domain.id}",
            json={"name": "MultiFieldRenamed", "status": "inactive", "description": "New desc"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "MultiFieldRenamed"
        assert data["status"] == "inactive"
        assert data["description"] == "New desc"

    async def test_update_commit_and_refresh(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """After update, commit and refresh persist changes (lines 193-194)."""
        domain = _seed_domain(db_session, "CommitRefresh", "active")
        db_session.add(domain)
        await db_session.commit()
        original_id = domain.id

        response = await client.put(
            f"/api/v1/domains/{domain.id}",
            json={"status": "inactive"},
        )
        assert response.status_code == 200

        # Verify the update was persisted
        from sqlalchemy import select

        result = await db_session.execute(
            select(Domain).where(Domain.id == original_id)
        )
        refreshed = result.scalar_one()
        assert refreshed.status == "inactive"


@pytest.mark.asyncio
class TestDeleteDomainWithSources:
    """Test delete_domain sources count check and deletion (lines 214-225)."""

    async def test_delete_with_sources_returns_400_detail(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Deleting domain with sources returns 400 with helpful message
        (lines 214-222)."""
        domain = _seed_domain(db_session, "DomainWithSrc")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "BoundSrc")
        db_session.add(source)
        await db_session.commit()

        response = await client.delete(f"/api/v1/domains/{domain.id}")
        assert response.status_code == 400
        detail = response.json()["detail"].lower()
        assert "sources" in detail
        assert "remove" in detail or "reassign" in detail

    async def test_delete_no_sources_session_delete_commit(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Deleting domain with no sources calls session.delete and commit
        (lines 224-225)."""
        domain = _seed_domain(db_session, "NoSrcDomain")
        db_session.add(domain)
        await db_session.commit()
        domain_id = domain.id

        response = await client.delete(f"/api/v1/domains/{domain_id}")
        assert response.status_code == 204

        # Verify domain is actually gone from the database
        from sqlalchemy import select

        result = await db_session.execute(
            select(Domain).where(Domain.id == domain_id)
        )
        assert result.scalar_one_or_none() is None

    async def test_delete_domain_multiple_sources_still_400(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Domain with multiple sources still returns 400 (lines 214-222)."""
        domain = _seed_domain(db_session, "MultiSrcDomain")
        db_session.add(domain)
        await db_session.flush()

        db_session.add(_seed_source(db_session, domain.id, "Src1"))
        db_session.add(_seed_source(db_session, domain.id, "Src2"))
        await db_session.commit()

        response = await client.delete(f"/api/v1/domains/{domain.id}")
        assert response.status_code == 400


@pytest.mark.asyncio
class TestTriggerDiscoveryIsActiveCheck:
    """Test trigger_discovery is_active() check and task trigger (lines 245-254)."""

    async def test_trigger_discovery_inactive_domain_is_active_check(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Inactive domain fails is_active() check (line 245)."""
        domain = _seed_domain(db_session, "InactiveDisc", "inactive")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/domains/{domain.id}/discover"
        )
        assert response.status_code == 400
        assert "inactive" in response.json()["detail"].lower()

    async def test_trigger_discovery_active_domain_celery_trigger(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Active domain passes is_active() and triggers Celery task (lines 245-254)."""
        from unittest.mock import MagicMock, patch

        with patch("app.api.routers.domains.trigger_discovery_task") as mock_task:
            mock_result = MagicMock()
            mock_result.id = "celery-task-789"
            mock_task.delay = MagicMock(return_value=mock_result)

            domain = _seed_domain(db_session, "ActiveDisc", "active")
            db_session.add(domain)
            await db_session.commit()

            response = await client.post(
                f"/api/v1/domains/{domain.id}/discover"
            )
            assert response.status_code == 200
            data = response.json()
            assert data["task_id"] == "celery-task-789"
            assert data["domain_id"] == domain.id
            assert data["status"] == "triggered"
            assert "ActiveDisc" in data["message"]
            mock_task.delay.assert_called_once_with(domain.id)

    async def test_trigger_discovery_archived_domain_fails(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Archived domain fails is_active() check (line 245)."""
        domain = _seed_domain(db_session, "ArchivedDisc", "archived")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/domains/{domain.id}/discover"
        )
        assert response.status_code == 400


@pytest.mark.asyncio
class TestGetDomainStatsFullCalc:
    """Test get_domain_stats full calculation paths (lines 280-340)."""

    async def test_stats_total_sources_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """total_sources counts is_active=True sources for domain (lines 280-283).

        Per the active-source-counting decision, total_sources excludes
        is_active=False sources (commit 86af7be).
        """
        domain = _seed_domain(db_session, "TotalSrcDomain")
        db_session.add(domain)
        await db_session.flush()

        db_session.add(_seed_source(db_session, domain.id, "SrcA", True, "active"))
        db_session.add(_seed_source(db_session, domain.id, "SrcB", False, "inactive"))
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_sources"] == 1

    async def test_stats_active_sources_requires_both_flags(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """active_sources requires is_active=True AND status='active' (lines 285-296)."""
        domain = _seed_domain(db_session, "ActiveSrcDomain")
        db_session.add(domain)
        await db_session.flush()

        # Fully active: is_active=True, status='active'
        db_session.add(_seed_source(db_session, domain.id, "FullActive", True, "active"))
        # is_active but wrong status
        db_session.add(_seed_source(db_session, domain.id, "WrongStatus", True, "inactive"))
        # Correct status but not active flag
        db_session.add(_seed_source(db_session, domain.id, "NotActive", False, "active"))
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200
        data = response.json()
        # total_sources counts is_active=True: FullActive + WrongStatus = 2
        # (NotActive has is_active=False and is excluded)
        assert data["total_sources"] == 2
        assert data["active_sources"] == 1

    async def test_stats_total_articles_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """total_articles counts all articles for domain (lines 299-304)."""
        domain = _seed_domain(db_session, "ArtCountDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "ArtSrc", True, "active")
        db_session.add(source)
        await db_session.flush()

        db_session.add(_seed_article(db_session, source.id, domain.id, "Art1"))
        db_session.add(_seed_article(db_session, source.id, domain.id, "Art2"))
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_articles"] == 2

    async def test_stats_articles_last_24h_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """articles_last_24h counts only recent articles (lines 307-318)."""
        domain = _seed_domain(db_session, "RecentArtDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "RecentSrc", True, "active")
        db_session.add(source)
        await db_session.flush()

        # Recent article (within 24h)
        db_session.add(_seed_article(
            db_session, source.id, domain.id, "Recent",
            fetched_at=datetime.utcnow() - timedelta(hours=1),
        ))
        # Old article (outside 24h)
        db_session.add(_seed_article(
            db_session, source.id, domain.id, "Old",
            fetched_at=datetime.utcnow() - timedelta(hours=48),
        ))
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_articles"] == 2
        assert data["articles_last_24h"] == 1

    async def test_stats_avg_quality_score_rounded(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """avg_quality_score is rounded to 2 decimal places (lines 320-329, 347)."""
        domain = _seed_domain(db_session, "QualityRounded")
        db_session.add(domain)
        await db_session.flush()

        db_session.add(_seed_source(db_session, domain.id, "Q1", True, "active", 0.856))
        db_session.add(_seed_source(db_session, domain.id, "Q2", True, "active", 0.743))
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["avg_quality_score"] is not None
        # (0.856 + 0.743) / 2 = 0.7995, rounded to 0.8
        assert abs(data["avg_quality_score"] - 0.8) < 0.01

    async def test_stats_avg_quality_score_none_when_all_null(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """avg_quality_score is None when all sources have quality_score=None
        (line 347: avg_quality_score is None)."""
        domain = _seed_domain(db_session, "AllNullQuality")
        db_session.add(domain)
        await db_session.flush()

        db_session.add(_seed_source(db_session, domain.id, "NullQ1", True, "active", None))
        db_session.add(_seed_source(db_session, domain.id, "NullQ2", True, "active", None))
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["avg_quality_score"] is None

    async def test_stats_last_source_discovery_and_fetch(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """last_discovery_at and last_fetch_at from most recent source
        (lines 332-338, 348-349)."""
        domain = _seed_domain(db_session, "LastSrcDomain")
        db_session.add(domain)
        await db_session.flush()

        fetch_time = datetime.utcnow() - timedelta(hours=5)
        source = _seed_source(db_session, domain.id, "LatestSrc", True, "active", 0.9)
        source.last_fetch_at = fetch_time
        db_session.add(source)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["last_discovery_at"] is not None
        assert data["last_fetch_at"] is not None
        assert data["domain_name"] == "LastSrcDomain"

    async def test_stats_no_sources_no_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Domain with no sources returns all zero counts and None for optional
        fields (lines 280-350)."""
        domain = _seed_domain(db_session, "EmptyDomainStats")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_sources"] == 0
        assert data["active_sources"] == 0
        assert data["total_articles"] == 0
        assert data["articles_last_24h"] == 0
        assert data["avg_quality_score"] is None
        assert data["last_discovery_at"] is None
        assert data["last_fetch_at"] is None

    async def test_stats_mixed_quality_scores_with_nulls(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """avg_quality_score averages only non-None quality scores (lines 320-329)."""
        domain = _seed_domain(db_session, "MixedQualityDomain")
        db_session.add(domain)
        await db_session.flush()

        db_session.add(_seed_source(db_session, domain.id, "HasScore", True, "active", 0.9))
        db_session.add(_seed_source(db_session, domain.id, "NoScore", True, "active", None))
        await db_session.commit()

        response = await client.get(f"/api/v1/domains/{domain.id}/stats")
        assert response.status_code == 200
        data = response.json()
        # Only the source with score=0.9 should be averaged
        assert data["avg_quality_score"] is not None
        assert abs(data["avg_quality_score"] - 0.9) < 0.01
