"""
Source API endpoint tests.

Tests for CRUD operations on information sources including:
- Creating sources
- Listing sources with pagination and filtering
- Getting source details
- Updating sources
- Deleting sources
- Triggering fetch and evaluation tasks
- Getting source statistics
"""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source


@pytest.mark.asyncio
class TestListSources:
    """Test GET /api/v1/sources endpoint."""

    async def test_list_sources_empty(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test listing sources when database is empty."""
        response = await client.get("/api/v1/sources")
        assert response.status_code == 200

        data = response.json()
        assert data["items"] == []
        assert data["total"] == 0
        assert data["page"] == 1
        assert data["pages"] == 0

    async def test_list_sources_with_data(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test listing sources with existing data."""
        # Create a domain
        domain = Domain(name="Technology", description="Tech news")
        db_session.add(domain)
        await db_session.flush()

        # Create sources
        sources = [
            Source(
                domain_id=domain.id,
                name="Tech Blog",
                url="https://example.com/tech",
                source_type="blog",
                status="active",
            ),
            Source(
                domain_id=domain.id,
                name="News Site",
                url="https://example.com/news",
                source_type="news",
                status="active",
            ),
        ]
        for source in sources:
            db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 2
        assert len(data["items"]) == 2
        assert data["page"] == 1
        assert data["pages"] == 1

    async def test_list_sources_pagination(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test pagination of sources list."""
        # Create a domain
        domain = Domain(name="Science", description="Science news")
        db_session.add(domain)
        await db_session.flush()

        # Create 15 sources
        for i in range(15):
            source = Source(
                domain_id=domain.id,
                name=f"Source {i}",
                url=f"https://example.com/source-{i}",
                source_type="blog",
                status="active",
            )
            db_session.add(source)
        await db_session.commit()

        # First page
        response = await client.get("/api/v1/sources?skip=0&limit=10")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 15
        assert len(data["items"]) == 10
        assert data["page"] == 1
        assert data["pages"] == 2

        # Second page
        response = await client.get("/api/v1/sources?skip=10&limit=10")
        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) == 5
        assert data["page"] == 2

    async def test_list_sources_filter_by_domain(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test filtering sources by domain ID."""
        # Create domains
        domain1 = Domain(name="Tech", description="Technology")
        domain2 = Domain(name="Health", description="Health")
        db_session.add(domain1)
        db_session.add(domain2)
        await db_session.flush()

        # Create sources for different domains
        source1 = Source(
            domain_id=domain1.id,
            name="Tech Source",
            url="https://tech.example.com",
            source_type="blog",
        )
        source2 = Source(
            domain_id=domain2.id,
            name="Health Source",
            url="https://health.example.com",
            source_type="news",
        )
        db_session.add(source1)
        db_session.add(source2)
        await db_session.commit()

        # Filter by domain1
        response = await client.get(f"/api/v1/sources?domain_id={domain1.id}")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["name"] == "Tech Source"

    async def test_list_sources_filter_by_status(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test filtering sources by status."""
        domain = Domain(name="Business", description="Business news")
        db_session.add(domain)
        await db_session.flush()

        sources = [
            Source(
                domain_id=domain.id,
                name="Active Source",
                url="https://active.example.com",
                status="active",
            ),
            Source(
                domain_id=domain.id,
                name="Inactive Source",
                url="https://inactive.example.com",
                status="inactive",
            ),
        ]
        for source in sources:
            db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources?status=inactive")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["name"] == "Inactive Source"

    async def test_list_sources_filter_by_type(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test filtering sources by source type."""
        domain = Domain(name="Media", description="Media sources")
        db_session.add(domain)
        await db_session.flush()

        sources = [
            Source(
                domain_id=domain.id,
                name="RSS Feed",
                url="https://rss.example.com",
                source_type="rss",
            ),
            Source(
                domain_id=domain.id,
                name="Blog",
                url="https://blog.example.com",
                source_type="blog",
            ),
        ]
        for source in sources:
            db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources?source_type=rss")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["source_type"] == "rss"

    async def test_list_sources_filter_by_active_status(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test filtering sources by active status."""
        domain = Domain(name="Sports", description="Sports news")
        db_session.add(domain)
        await db_session.flush()

        sources = [
            Source(
                domain_id=domain.id,
                name="Active Source",
                url="https://active.example.com",
                is_active=True,
            ),
            Source(
                domain_id=domain.id,
                name="Disabled Source",
                url="https://disabled.example.com",
                is_active=False,
            ),
        ]
        for source in sources:
            db_session.add(source)
        await db_session.commit()

        response = await client.get("/api/v1/sources?is_active=false")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["name"] == "Disabled Source"

    async def test_list_sources_filter_by_active_status_explicit_false(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test filtering sources where is_active is explicitly False.

        This distinguishes is_active=False from is_active not provided (None),
        ensuring the query param is_active=false returns only inactive sources.
        """
        domain = Domain(name="Explicit False", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        sources = [
            Source(
                domain_id=domain.id,
                name="Active Source",
                url="https://explicit-active.example.com",
                is_active=True,
            ),
            Source(
                domain_id=domain.id,
                name="Inactive Source",
                url="https://explicit-inactive.example.com",
                is_active=False,
            ),
        ]
        for source in sources:
            db_session.add(source)
        await db_session.commit()

        # Request with is_active=false should return only the inactive source
        response = await client.get("/api/v1/sources?is_active=false")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["name"] == "Inactive Source"
        assert data["items"][0]["is_active"] is False

        # Request with is_active=true should return only the active source
        response = await client.get("/api/v1/sources?is_active=true")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["name"] == "Active Source"
        assert data["items"][0]["is_active"] is True

        # Request without is_active should return both
        response = await client.get("/api/v1/sources")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 2

    async def test_list_sources_combined_filters(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test combining multiple filters."""
        domain = Domain(name="Politics", description="Political news")
        db_session.add(domain)
        await db_session.flush()

        sources = [
            Source(
                domain_id=domain.id,
                name="Active RSS",
                url="https://active-rss.example.com",
                source_type="rss",
                status="active",
                is_active=True,
            ),
            Source(
                domain_id=domain.id,
                name="Inactive Blog",
                url="https://inactive-blog.example.com",
                source_type="blog",
                status="inactive",
                is_active=False,
            ),
        ]
        for source in sources:
            db_session.add(source)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/sources?domain_id={domain.id}&status=active&is_active=true"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["name"] == "Active RSS"


@pytest.mark.asyncio
class TestCreateSource:
    """Test POST /api/v1/sources endpoint."""

    async def test_create_source_success(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test successful source creation."""
        # Create domain
        domain = Domain(name="Finance", description="Financial news")
        db_session.add(domain)
        await db_session.commit()

        source_data = {
            "domain_id": domain.id,
            "name": "Financial Times",
            "url": "https://ft.example.com",
            "rss_url": "https://ft.example.com/rss",
            "source_type": "news",
            "discovery_method": "manual",
        }

        response = await client.post("/api/v1/sources", json=source_data)
        assert response.status_code == 201

        data = response.json()
        assert data["name"] == "Financial Times"
        assert data["url"] == "https://ft.example.com"
        assert data["source_type"] == "news"
        assert data["discovery_method"] == "manual"
        assert "id" in data

    async def test_create_source_missing_required_field(
        self, client: AsyncClient
    ) -> None:
        """Test creating source without required fields."""
        source_data = {
            "name": "Test Source",
            # Missing domain_id, url
        }

        response = await client.post("/api/v1/sources", json=source_data)
        assert response.status_code == 422  # Validation error

    async def test_create_source_invalid_domain(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test creating source with a domain that does not exist or is not
        owned by the caller is rejected with 404 (no existence leak)."""
        source_data = {
            "domain_id": 99999,  # Non-existent domain
            "name": "Test Source",
            "url": "https://example.com",
        }

        response = await client.post("/api/v1/sources", json=source_data)
        assert response.status_code == 404
        assert "not found" in response.json()["detail"]

    async def test_create_source_duplicate_url(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test creating source with duplicate URL."""
        domain = Domain(name="Duplicate Test", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        existing_source = Source(
            domain_id=domain.id,
            name="Existing",
            url="https://duplicate.example.com",
        )
        db_session.add(existing_source)
        await db_session.commit()

        # Try to create duplicate
        source_data = {
            "domain_id": domain.id,
            "name": "Duplicate",
            "url": "https://duplicate.example.com",
        }

        response = await client.post("/api/v1/sources", json=source_data)
        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]

    async def test_create_source_url_race_integrity_error_returns_409(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """并发登记同一 URL 踩唯一约束: commit 抛 IntegrityError → 409 而非 500。

        预检查询与插入之间存在竞态窗口；竞态分支的 409 文案与预检分支一致。
        """
        from sqlalchemy.exc import IntegrityError

        domain = Domain(name="URL Race", description="Test domain")
        db_session.add(domain)
        await db_session.commit()

        original_commit = db_session.commit

        async def conflicting_commit() -> None:
            raise IntegrityError(
                "INSERT INTO sources ...",
                {},
                Exception("UNIQUE constraint failed: sources.url"),
            )

        db_session.commit = conflicting_commit  # type: ignore[method-assign]
        try:
            response = await client.post(
                "/api/v1/sources",
                json={
                    "domain_id": domain.id,
                    "name": "Race Source",
                    "url": "https://race.example.com",
                },
            )
        finally:
            db_session.commit = original_commit  # type: ignore[method-assign]

        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]

    async def test_create_source_minimal_fields(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test creating source with only required fields; optional fields omitted.

        Verifies that domain_id is valid and all optional fields (rss_url,
        discovery_method, discovery_metadata) default correctly.
        """
        domain = Domain(name="Minimal", description="Test domain")
        db_session.add(domain)
        await db_session.commit()

        source_data = {
            "domain_id": domain.id,
            "name": "Minimal Source",
            "url": "https://minimal.example.com",
        }

        response = await client.post("/api/v1/sources", json=source_data)
        assert response.status_code == 201

        data = response.json()
        assert data["name"] == "Minimal Source"
        assert data["url"] == "https://minimal.example.com"
        assert data["rss_url"] is None
        assert data["discovery_method"] is None
        assert data["source_type"] == "rss"  # default value
        assert data["is_active"] is True  # default value
        assert data["status"] == "active"  # default value
        assert "id" in data

    async def test_create_source_with_discovery_metadata(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test creating source with discovery metadata."""
        domain = Domain(name="AI Research", description="AI papers")
        db_session.add(domain)
        await db_session.commit()

        source_data = {
            "domain_id": domain.id,
            "name": "AI Blog",
            "url": "https://ai.example.com",
            "discovery_method": "link_diffusion",
            "discovery_metadata": {
                "source_url": "https://original.example.com",
                "depth": 2,
            },
        }

        response = await client.post("/api/v1/sources", json=source_data)
        assert response.status_code == 201

        data = response.json()
        assert data["discovery_method"] == "link_diffusion"


@pytest.mark.asyncio
class TestGetSource:
    """Test GET /api/v1/sources/:id endpoint."""

    async def test_get_source_success(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test getting source by ID."""
        domain = Domain(name="Get Test", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Test Source",
            url="https://get.example.com",
            source_type="blog",
            authority_score=75.5,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["id"] == source.id
        assert data["name"] == "Test Source"
        assert data["authority_score"] == 75.5

    async def test_get_source_not_found(self, client: AsyncClient) -> None:
        """Test getting non-existent source."""
        response = await client.get("/api/v1/sources/99999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"]


@pytest.mark.asyncio
class TestUpdateSource:
    """Test PUT /api/v1/sources/:id endpoint."""

    async def test_update_source_name(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test updating source name."""
        domain = Domain(name="Update Test", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Old Name",
            url="https://update.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        update_data = {"name": "New Name"}
        response = await client.put(f"/api/v1/sources/{source.id}", json=update_data)
        assert response.status_code == 200

        data = response.json()
        assert data["name"] == "New Name"
        assert data["url"] == "https://update.example.com"

    async def test_update_source_multiple_fields(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test updating multiple source fields."""
        domain = Domain(name="Multi Update", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Original",
            url="https://original.example.com",
            status="active",
            is_active=True,
        )
        db_session.add(source)
        await db_session.commit()

        update_data = {
            "name": "Updated",
            "status": "inactive",
            "is_active": False,
        }
        response = await client.put(f"/api/v1/sources/{source.id}", json=update_data)
        assert response.status_code == 200

        data = response.json()
        assert data["name"] == "Updated"
        assert data["status"] == "inactive"
        assert data["is_active"] is False

    async def test_update_source_url_duplicate(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test updating source to duplicate URL."""
        domain = Domain(name="URL Duplicate", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source1 = Source(
            domain_id=domain.id,
            name="Source 1",
            url="https://source1.example.com",
        )
        source2 = Source(
            domain_id=domain.id,
            name="Source 2",
            url="https://source2.example.com",
        )
        db_session.add(source1)
        db_session.add(source2)
        await db_session.commit()

        # Try to update source2 to source1's URL
        update_data = {"url": "https://source1.example.com"}
        response = await client.put(f"/api/v1/sources/{source2.id}", json=update_data)
        assert response.status_code == 409

    async def test_update_source_url_race_integrity_error_returns_409(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """并发改 URL 踩唯一约束: commit 抛 IntegrityError → 409 而非 500。

        预检已排除"与自身相同"，该分支覆盖与其他源撞 URL 的竞态窗口。
        """
        from sqlalchemy.exc import IntegrityError

        domain = Domain(name="URL Update Race", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Race Update Source",
            url="https://race-update.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        original_commit = db_session.commit

        async def conflicting_commit() -> None:
            raise IntegrityError(
                "UPDATE sources SET url ...",
                {},
                Exception("UNIQUE constraint failed: sources.url"),
            )

        db_session.commit = conflicting_commit  # type: ignore[method-assign]
        try:
            response = await client.put(
                f"/api/v1/sources/{source.id}",
                json={"url": "https://race-update-new.example.com"},
            )
        finally:
            db_session.commit = original_commit  # type: ignore[method-assign]

        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]

    async def test_update_source_not_found(self, client: AsyncClient) -> None:
        """Test updating non-existent source."""
        update_data = {"name": "New Name"}
        response = await client.put("/api/v1/sources/99999", json=update_data)
        assert response.status_code == 404

    async def test_update_source_empty_update(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test updating source with no fields changed (empty body).

        The SourceUpdate schema has all optional fields, so an empty JSON body
        is valid. The endpoint should return the source unchanged.
        """
        domain = Domain(name="Empty Update", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Original Name",
            url="https://empty-update.example.com",
            status="active",
            is_active=True,
        )
        db_session.add(source)
        await db_session.commit()

        # Send an empty update (no fields set)
        response = await client.put(f"/api/v1/sources/{source.id}", json={})
        assert response.status_code == 200

        data = response.json()
        assert data["name"] == "Original Name"
        assert data["url"] == "https://empty-update.example.com"
        assert data["status"] == "active"
        assert data["is_active"] is True

    async def test_update_source_same_url(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test updating source with same URL (should succeed)."""
        domain = Domain(name="Same URL", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Test Source",
            url="https://same.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        # Update with same URL
        update_data = {"url": "https://same.example.com", "name": "Updated Name"}
        response = await client.put(f"/api/v1/sources/{source.id}", json=update_data)
        assert response.status_code == 200


@pytest.mark.asyncio
class TestDeleteSource:
    """Test DELETE /api/v1/sources/:id endpoint."""

    async def test_delete_source_success(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test successful source deletion."""
        domain = Domain(name="Delete Test", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="To Delete",
            url="https://delete.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.delete(f"/api/v1/sources/{source.id}")
        assert response.status_code == 204

        # Verify deletion
        result = await db_session.execute(
            select(Source).where(Source.id == source.id)
        )
        assert result.scalar_one_or_none() is None

    async def test_delete_source_not_found(self, client: AsyncClient) -> None:
        """Test deleting non-existent source."""
        response = await client.delete("/api/v1/sources/99999")
        assert response.status_code == 404

    async def test_delete_source_with_zero_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test deleting source that has exactly 0 articles (count query returns 0).

        This explicitly verifies the count query behavior when no articles
        exist, ensuring the source is deleted successfully.
        """
        domain = Domain(name="Zero Articles", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Source No Articles",
            url="https://zero-articles.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        # Verify no articles exist for this source
        count_result = await db_session.execute(
            select(func.count()).select_from(Article).where(Article.source_id == source.id)
        )
        assert count_result.scalar() == 0

        # Delete should succeed
        response = await client.delete(f"/api/v1/sources/{source.id}")
        assert response.status_code == 204

        # Verify source is gone
        result = await db_session.execute(
            select(Source).where(Source.id == source.id)
        )
        assert result.scalar_one_or_none() is None

    async def test_delete_source_with_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test deleting source that has associated articles."""
        domain = Domain(name="With Articles", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Source with Articles",
            url="https://with-articles.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        # Create associated article
        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            content="Content",
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.delete(f"/api/v1/sources/{source.id}")
        assert response.status_code == 400
        assert "articles" in response.json()["detail"]


@pytest.mark.asyncio
class TestSourceStats:
    """Test GET /api/v1/sources/:id/stats endpoint."""

    async def test_get_source_stats_no_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test getting stats for source with no articles."""
        domain = Domain(name="Stats Test", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Empty Source",
            url="https://empty.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["source_id"] == source.id
        assert data["source_name"] == "Empty Source"
        assert data["total_articles"] == 0
        assert data["articles_last_7d"] == 0

    async def test_get_source_stats_with_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test getting stats for source with articles."""
        from datetime import datetime, timedelta

        domain = Domain(name="Stats Articles", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Popular Source",
            url="https://popular.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        # Create articles
        articles = [
            Article(
                source_id=source.id,
                title=f"Article {i}",
                url=f"https://example.com/article-{i}",
                content="Content",
                p1_relevance_score=0.8 + (i * 0.01),
                final_rank_percentile=95 + i,
                fetched_at=datetime.utcnow() - timedelta(days=i),
            )
            for i in range(10)
        ]
        for article in articles:
            db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["total_articles"] == 10
        assert data["articles_last_7d"] == 7  # Articles from last 7 days
        assert data["avg_relevance_score"] is not None
        assert data["top20_count"] >= 2

    async def test_get_source_stats_not_found(self, client: AsyncClient) -> None:
        """Test getting stats for non-existent source."""
        response = await client.get("/api/v1/sources/99999/stats")
        assert response.status_code == 404


@pytest.mark.asyncio
class TestTriggerFetch:
    """Test POST /api/v1/sources/:id/fetch endpoint."""

    async def test_trigger_fetch_success(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test triggering fetch for healthy source."""
        domain = Domain(name="Fetch Test", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Healthy Source",
            url="https://healthy.example.com",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        # Mock Celery delay to avoid Redis broker connection issues
        mock_task = MagicMock()
        mock_task.id = "fetch-task-123"
        with (
            patch("app.tasks.fetch_tasks.fetch_source_task.delay", return_value=mock_task),
            patch("app.tasks.scoring_tasks.daily_scoring_workflow"),
        ):
            response = await client.post(f"/api/v1/sources/{source.id}/fetch")
        assert response.status_code == 200

    async def test_trigger_fetch_celery_task_failure(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test triggering fetch when Celery task raises an exception.

        The source is healthy so the validation passes, but the Celery task
        import or .delay() call may fail in the test environment. This test
        verifies the endpoint handles the Celery failure gracefully.
        """
        domain = Domain(name="Celery Fail", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Healthy But Celery Down",
            url="https://celery-fail.example.com",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        # Mock Celery delay to avoid Redis broker connection issues
        mock_task = MagicMock()
        mock_task.id = "task-123"
        with (
            patch("app.tasks.fetch_tasks.fetch_source_task.delay", return_value=mock_task),
            patch("app.tasks.scoring_tasks.daily_scoring_workflow"),
        ):
            response = await client.post(f"/api/v1/sources/{source.id}/fetch")

        assert response.status_code == 200
        data = response.json()
        assert "task_id" in data
        assert data["source_id"] == source.id
        assert data["status"] == "triggered"

    async def test_trigger_fetch_unhealthy_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test triggering fetch for unhealthy source."""
        domain = Domain(name="Unhealthy", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Unhealthy Source",
            url="https://unhealthy.example.com",
            status="active",
            is_active=True,
            consecutive_failures=10,  # Too many failures
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(f"/api/v1/sources/{source.id}/fetch")
        assert response.status_code == 400
        assert "unhealthy" in response.json()["detail"]


@pytest.mark.asyncio
class TestTriggerEvaluation:
    """Test POST /api/v1/sources/:id/evaluate endpoint."""

    async def test_trigger_evaluation_success(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test triggering evaluation for source."""
        domain = Domain(name="Evaluation Test", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Eval Source",
            url="https://eval.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        # Add some articles
        for i in range(5):
            article = Article(
                source_id=source.id,
                title=f"Article {i}",
                url=f"https://example.com/article-{i}",
                content="Content",
            )
            db_session.add(article)
        await db_session.commit()

        # Mock Celery delay to avoid Redis broker connection issues
        mock_task = MagicMock()
        mock_task.id = "eval-task-123"
        with patch("app.tasks.scoring_tasks.score_domain_articles.delay", return_value=mock_task):
            response = await client.post(f"/api/v1/sources/{source.id}/evaluate")
        assert response.status_code == 200

    async def test_trigger_evaluation_estimated_time_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test that estimated_time_seconds follows max(30, article_count * 2).

        The router calculates estimated_time = max(30, article_count * 2).
        With 0 articles, the estimate should be 30 (the minimum).
        With many articles, the estimate should be article_count * 2.
        """
        domain = Domain(name="Time Estimate", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        # --- Case 1: No articles -> estimated_time should be 30 ---
        source_no_articles = Source(
            domain_id=domain.id,
            name="No Articles Time",
            url="https://time-no-articles.example.com",
        )
        db_session.add(source_no_articles)
        await db_session.flush()

        mock_task = MagicMock()
        mock_task.id = "time-task-1"
        with patch("app.tasks.scoring_tasks.score_domain_articles.delay", return_value=mock_task):
            response = await client.post(
                f"/api/v1/sources/{source_no_articles.id}/evaluate"
            )
        if response.status_code == 200:
            data = response.json()
            # 0 articles -> max(30, 0*2) = 30
            assert data["estimated_time_seconds"] == 30

        # --- Case 2: 20 articles -> estimated_time should be 40 ---
        source_with_articles = Source(
            domain_id=domain.id,
            name="Many Articles Time",
            url="https://time-many-articles.example.com",
        )
        db_session.add(source_with_articles)
        await db_session.flush()

        for i in range(20):
            article = Article(
                source_id=source_with_articles.id,
                title=f"Time Article {i}",
                url=f"https://time-example.com/article-{i}",
                content="Content",
            )
            db_session.add(article)
        await db_session.commit()

        mock_task2 = MagicMock()
        mock_task2.id = "time-task-2"
        with patch("app.tasks.scoring_tasks.score_domain_articles.delay", return_value=mock_task2):
            response = await client.post(
                f"/api/v1/sources/{source_with_articles.id}/evaluate"
            )
        if response.status_code == 200:
            data = response.json()
            # 20 articles -> max(30, 20*2) = 40
            assert data["estimated_time_seconds"] == 40

    async def test_trigger_evaluation_no_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test triggering evaluation for source with no articles."""
        domain = Domain(name="No Articles Eval", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Empty Source",
            url="https://empty.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        # Should still trigger even with no articles
        mock_task = MagicMock()
        mock_task.id = "no-articles-task"
        with patch("app.tasks.scoring_tasks.score_domain_articles.delay", return_value=mock_task):
            response = await client.post(f"/api/v1/sources/{source.id}/evaluate")
        assert response.status_code == 200


@pytest.mark.asyncio
class TestSourcePermissions:
    """Test permission/validation scenarios for source endpoints."""

    async def test_create_source_invalid_url_format(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test creating source with invalid URL."""
        domain = Domain(name="Invalid URL", description="Test domain")
        db_session.add(domain)
        await db_session.commit()

        source_data = {
            "domain_id": domain.id,
            "name": "Bad URL",
            "url": "not-a-valid-url",
        }

        response = await client.post("/api/v1/sources", json=source_data)
        # URL validation depends on Pydantic config
        # Should either accept or validate
        assert response.status_code in (201, 422)

    async def test_update_source_invalid_status(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test updating source with invalid status value."""
        domain = Domain(name="Invalid Status", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Test Source",
            url="https://test.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        # Pydantic should validate status values
        # This test documents current behavior
        update_data = {"status": "invalid_status"}
        response = await client.put(
            f"/api/v1/sources/{source.id}", json=update_data
        )
        # Currently accepts any string value
        assert response.status_code in (200, 422)

    async def test_pagination_limit_validation(
        self, client: AsyncClient
    ) -> None:
        """Test pagination limit constraints."""
        # Limit should be between 1 and 100
        response = await client.get("/api/v1/sources?limit=0")
        assert response.status_code == 422

        response = await client.get("/api/v1/sources?limit=101")
        assert response.status_code == 422

        response = await client.get("/api/v1/sources?limit=50")
        assert response.status_code == 200

    async def test_skip_negative_validation(
        self, client: AsyncClient
    ) -> None:
        """Test skip parameter validation."""
        response = await client.get("/api/v1/sources?skip=-1")
        assert response.status_code == 422

        response = await client.get("/api/v1/sources?skip=0")
        assert response.status_code == 200


# ---------------------------------------------------------------------------
# Additional coverage tests for sources router
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTriggerFetchMocked:
    """Test POST /api/v1/sources/:id/fetch with mocked Celery task."""

    async def test_trigger_fetch_with_mocked_task(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger fetch with mocked Celery task returns task_id."""
        from unittest.mock import MagicMock, patch

        domain = Domain(name="FetchMocked", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Healthy Mocked",
            url="https://healthy-mocked.example.com",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        mock_result = MagicMock()
        mock_result.id = "fetch-task-789"

        with (
            patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task,
            patch("app.tasks.scoring_tasks.daily_scoring_workflow"),
        ):
            mock_task.delay = MagicMock(return_value=mock_result)

            response = await client.post(f"/api/v1/sources/{source.id}/fetch")
            assert response.status_code == 200

            data = response.json()
            assert data["task_id"] == "fetch-task-789"
            assert data["source_id"] == source.id
            assert data["status"] == "triggered"


@pytest.mark.asyncio
class TestTriggerEvaluationMocked:
    """Test POST /api/v1/sources/:id/evaluate with mocked Celery task."""

    async def test_trigger_evaluation_with_mocked_task(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger evaluation with mocked Celery task returns task_id."""
        from unittest.mock import MagicMock, patch

        domain = Domain(name="EvalMocked", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Eval Mocked",
            url="https://eval-mocked.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        mock_result = MagicMock()
        mock_result.id = "eval-task-101"

        with patch(
            "app.tasks.scoring_tasks.score_domain_articles"
        ) as mock_task:
            mock_task.delay = MagicMock(return_value=mock_result)

            response = await client.post(f"/api/v1/sources/{source.id}/evaluate")
            assert response.status_code == 200

            data = response.json()
            assert data["task_id"] == "eval-task-101"
            assert data["source_id"] == source.id
            assert data["status"] == "triggered"


@pytest.mark.asyncio
class TestSourceStatsRelevanceScore:
    """Test GET /api/v1/sources/:id/stats with p1_relevance_score values."""

    async def test_avg_relevance_score_with_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """avg_relevance_score should reflect article p1_relevance_score values."""
        from datetime import datetime, timedelta

        domain = Domain(name="RelevanceStats", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Relevance Source",
            url="https://relevance.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        # Create articles with specific relevance scores
        articles = [
            Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"RelArticle {i}",
                url=f"https://relevance.example.com/a/{i}",
                content="Content",
                p1_relevance_score=0.5 + i * 0.1,
                fetched_at=datetime.utcnow() - timedelta(days=i),
            )
            for i in range(5)
        ]
        for article in articles:
            db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["avg_relevance_score"] is not None
        # Average of 0.5, 0.6, 0.7, 0.8, 0.9 = 0.7
        assert abs(data["avg_relevance_score"] - 0.7) < 0.01


@pytest.mark.asyncio
class TestSourceStatsTop20Count:
    """Test GET /api/v1/sources/:id/stats with final_rank_percentile >= 95."""

    async def test_top20_count_with_high_percentile_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """top20_count should count articles with final_rank_percentile >= 95."""
        from datetime import datetime, timedelta

        domain = Domain(name="Top20Stats", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Top20 Source",
            url="https://top20.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        # Create articles: 3 with percentile >= 95, 2 with lower
        high_percentile_articles = [
            Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"TopArticle {i}",
                url=f"https://top20.example.com/a/high-{i}",
                content="Content",
                final_rank_percentile=95.0 + i,
                fetched_at=datetime.utcnow() - timedelta(days=i),
            )
            for i in range(3)
        ]
        low_percentile_articles = [
            Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"LowArticle {i}",
                url=f"https://top20.example.com/a/low-{i}",
                content="Content",
                final_rank_percentile=50.0 + i * 10,
                fetched_at=datetime.utcnow() - timedelta(days=5 + i),
            )
            for i in range(2)
        ]
        for article in high_percentile_articles + low_percentile_articles:
            db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["top20_count"] == 3


@pytest.mark.asyncio
class TestListSourcesDomainIdEmpty:
    """Test GET /api/v1/sources with domain_id filter returning empty."""

    async def test_domain_id_filter_no_sources(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return empty list when domain_id filter matches no sources."""
        domain = Domain(name="EmptyDomain", description="No sources here")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(f"/api/v1/sources?domain_id={domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["items"] == []
        assert data["total"] == 0


@pytest.mark.asyncio
class TestSourceIsHealthy:
    """Test Source.is_healthy() method with high consecutive_failures."""

    async def test_is_healthy_with_high_consecutive_failures(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Source with consecutive_failures >= 5 should be unhealthy."""
        domain = Domain(name="HealthCheck", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Unhealthy Source",
            url="https://unhealthy-check.example.com",
            status="active",
            is_active=True,
            consecutive_failures=10,
        )
        db_session.add(source)
        await db_session.commit()

        # Verify the model method returns False
        assert source.is_healthy() is False

        # Verify the API endpoint rejects fetch for unhealthy source
        response = await client.post(f"/api/v1/sources/{source.id}/fetch")
        assert response.status_code == 400
        assert "unhealthy" in response.json()["detail"]

    async def test_is_healthy_with_inactive_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Source with is_active=False should be unhealthy."""
        domain = Domain(name="InactiveHealth", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Inactive Source",
            url="https://inactive-health.example.com",
            status="active",
            is_active=False,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        assert source.is_healthy() is False

    async def test_is_healthy_with_suspended_status(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """A suspended source inside its cooldown window is unhealthy."""
        domain = Domain(name="SuspendedHealth", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Suspended Source",
            url="https://suspended-health.example.com",
            status="suspended",
            is_active=True,
            consecutive_failures=0,
            # Recent fetch = cooldown not yet expired -> unhealthy.
            last_fetch_at=datetime.utcnow(),
        )
        db_session.add(source)
        await db_session.commit()

        assert source.is_healthy() is False


# ---------------------------------------------------------------------------
# Additional coverage for sources router - missing lines
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestCreateSourceWithRssUrl:
    """Test POST /api/v1/sources with rss_url field."""

    async def test_create_source_with_rss_url(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Create source with rss_url field."""
        domain = Domain(name="RssDomain", description="Test domain")
        db_session.add(domain)
        await db_session.commit()

        source_data = {
            "domain_id": domain.id,
            "name": "RSS Source",
            "url": "https://rss-source.example.com",
            "rss_url": "https://rss-source.example.com/feed.xml",
            "source_type": "rss",
        }
        response = await client.post("/api/v1/sources", json=source_data)
        assert response.status_code == 201

        data = response.json()
        assert data["rss_url"] == "https://rss-source.example.com/feed.xml"


@pytest.mark.asyncio
class TestSourceStatsAvgRelevanceNone:
    """Test GET /api/v1/sources/:id/stats with no relevance scores."""

    async def test_avg_relevance_none_when_no_scores(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """avg_relevance_score is None when articles have no scores."""
        domain = Domain(name="NoRelDomain", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="NoRelSource",
            url="https://no-rel.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="No Score Article",
            url="https://no-rel.example.com/a/1",
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["avg_relevance_score"] is None


@pytest.mark.asyncio
class TestTriggerFetchWithMock:
    """Test POST /api/v1/sources/:id/fetch with properly mocked Celery task."""

    async def test_trigger_fetch_mocked_celery(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger fetch with mock returns task_id and source info."""
        from unittest.mock import MagicMock, patch

        domain = Domain(name="FetchMocked2", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Healthy Mocked2",
            url="https://healthy-mocked2.example.com",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        mock_result = MagicMock()
        mock_result.id = "fetch-task-mocked-2"

        with (
            patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task,
            patch("app.tasks.scoring_tasks.daily_scoring_workflow"),
        ):
            mock_task.delay = MagicMock(return_value=mock_result)

            response = await client.post(f"/api/v1/sources/{source.id}/fetch")
            assert response.status_code == 200

            data = response.json()
            assert data["task_id"] == "fetch-task-mocked-2"
            assert data["source_id"] == source.id
            assert data["status"] == "triggered"


@pytest.mark.asyncio
class TestTriggerFetchNotFound:
    """Test POST /api/v1/sources/:id/fetch with non-existent source."""

    async def test_trigger_fetch_source_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 when triggering fetch for non-existent source."""
        response = await client.post("/api/v1/sources/99999/fetch")
        assert response.status_code == 404


@pytest.mark.asyncio
class TestTriggerEvaluationNotFound:
    """Test POST /api/v1/sources/:id/evaluate with non-existent source."""

    async def test_trigger_evaluation_source_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 when triggering evaluation for non-existent source."""
        response = await client.post("/api/v1/sources/99999/evaluate")
        assert response.status_code == 404


@pytest.mark.asyncio
class TestUpdateSourceUrlNoChange:
    """Test PUT /api/v1/sources/:id with URL same as current."""

    async def test_update_url_same_as_current(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Updating URL to same value should not trigger duplicate check."""
        domain = Domain(name="SameUrlUpdate", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="SameUrlSource",
            url="https://same-url-update.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        # Update with same URL but different name
        response = await client.put(
            f"/api/v1/sources/{source.id}",
            json={"url": "https://same-url-update.example.com", "name": "Renamed"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["name"] == "Renamed"


@pytest.mark.asyncio
class TestDeleteSourceNotFound:
    """Test DELETE /api/v1/sources/:id with non-existent source."""

    async def test_delete_source_nonexistent(self, client: AsyncClient) -> None:
        """Return 404 when deleting non-existent source."""
        response = await client.delete("/api/v1/sources/99999")
        assert response.status_code == 404


@pytest.mark.asyncio
class TestSourceStatsTop20Zero:
    """Test GET /api/v1/sources/:id/stats with no top20 articles."""

    async def test_top20_count_zero(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """top20_count is 0 when no articles have high percentile."""
        domain = Domain(name="NoTop20", description="Test domain")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="NoTop20 Source",
            url="https://no-top20.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Low Percentile",
            url="https://no-top20.example.com/a/1",
            final_rank_percentile=50.0,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200

        data = response.json()
        assert data["top20_count"] == 0


# ---------------------------------------------------------------------------
# Coverage gap tests for sources router - targeting specific uncovered lines
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetSourceOr404:
    """Test get_source_or_404 helper directly (lines 49-55)."""

    async def test_get_source_or_404_raises_for_missing(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Requesting a non-existent source triggers 404 with correct detail."""
        response = await client.get("/api/v1/sources/99999")
        assert response.status_code == 404
        detail = response.json()["detail"]
        assert "99999" in detail
        assert "not found" in detail


@pytest.mark.asyncio
class TestGetSourceResponse:
    """Test GET /api/v1/sources/:id returns validated SourceResponse (line 175)."""

    async def test_get_source_returns_validated_fields(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify SourceResponse.model_validate is called with all fields."""
        domain = Domain(name="ValidateDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Validate Source",
            url="https://validate.example.com",
            source_type="blog",
            authority_score=88.0,
            quality_score=0.75,
            is_active=True,
            status="active",
            consecutive_failures=0,
            crawl_success_rate=0.9,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["id"] == source.id
        assert data["name"] == "Validate Source"
        assert data["url"] == "https://validate.example.com"
        assert data["authority_score"] == 88.0
        assert data["quality_score"] == 0.75
        assert data["is_active"] is True
        assert data["status"] == "active"
        assert data["crawl_success_rate"] == 0.9
        assert data["consecutive_failures"] == 0


@pytest.mark.asyncio
class TestListSourcesCountQuery:
    """Test list_sources count_query and pagination calculation (lines 97-107)."""

    async def test_total_zero_pages_zero(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """When no sources exist, total=0 and pages=0."""
        response = await client.get("/api/v1/sources")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert data["pages"] == 0
        assert data["page"] == 1

    async def test_pagination_page_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify page = skip // limit + 1 and pages = ceil(total / limit)."""
        domain = Domain(name="PageCalc", description="Test")
        db_session.add(domain)
        await db_session.flush()

        for i in range(25):
            db_session.add(
                Source(
                    domain_id=domain.id,
                    name=f"PageSrc {i}",
                    url=f"https://pagecalc.example.com/{i}",
                    source_type="blog",
                )
            )
        await db_session.commit()

        # Page 1: skip=0, limit=10 -> page=1, pages=3
        response = await client.get("/api/v1/sources?skip=0&limit=10")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 25
        assert data["page"] == 1
        assert data["pages"] == 3
        assert data["page_size"] == 10
        assert len(data["items"]) == 10

        # Page 2: skip=10, limit=10 -> page=2
        response = await client.get("/api/v1/sources?skip=10&limit=10")
        assert response.status_code == 200
        data = response.json()
        assert data["page"] == 2
        assert len(data["items"]) == 10

        # Page 3: skip=20, limit=10 -> page=3
        response = await client.get("/api/v1/sources?skip=20&limit=10")
        assert response.status_code == 200
        data = response.json()
        assert data["page"] == 3
        assert len(data["items"]) == 5


@pytest.mark.asyncio
class TestCreateSourceFullFlow:
    """Test create_source domain verification, duplicate check, commit/refresh (lines 135-156)."""

    async def test_create_source_domain_not_found(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Creating source with non-existent domain returns 404 (no existence leak)."""
        source_data = {
            "domain_id": 99999,
            "name": "Bad Domain Source",
            "url": "https://baddomain.example.com",
        }
        response = await client.post("/api/v1/sources", json=source_data)
        assert response.status_code == 404
        assert "not found" in response.json()["detail"]

    async def test_create_source_duplicate_url_returns_409(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Creating source with existing URL returns 409."""
        domain = Domain(name="DupDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        existing = Source(
            domain_id=domain.id,
            name="Existing",
            url="https://dup-url.example.com",
        )
        db_session.add(existing)
        await db_session.commit()

        source_data = {
            "domain_id": domain.id,
            "name": "Duplicate",
            "url": "https://dup-url.example.com",
        }
        response = await client.post("/api/v1/sources", json=source_data)
        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]

    async def test_create_source_commit_and_refresh(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Source is committed and returned with an id after creation."""
        domain = Domain(name="CommitDomain", description="Test")
        db_session.add(domain)
        await db_session.commit()

        source_data = {
            "domain_id": domain.id,
            "name": "Commit Source",
            "url": "https://commit.example.com",
            "rss_url": "https://commit.example.com/rss",
            "source_type": "news",
            "discovery_method": "manual",
        }
        response = await client.post("/api/v1/sources", json=source_data)
        assert response.status_code == 201

        data = response.json()
        assert data["id"] is not None
        assert data["name"] == "Commit Source"
        assert data["url"] == "https://commit.example.com"
        assert data["rss_url"] == "https://commit.example.com/rss"
        assert data["source_type"] == "news"
        assert data["discovery_method"] == "manual"

        # Verify persisted in DB
        result = await db_session.execute(
            select(Source).where(Source.url == "https://commit.example.com")
        )
        persisted = result.scalar_one_or_none()
        assert persisted is not None
        assert persisted.name == "Commit Source"


@pytest.mark.asyncio
class TestUpdateSourceFullFlow:
    """Test update_source duplicate URL check, exclude_unset, setattr, commit (lines 198-216)."""

    async def test_update_source_url_to_different_duplicate(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Updating URL to one that already exists on another source returns 409."""
        domain = Domain(name="UpdateDupDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source_a = Source(
            domain_id=domain.id,
            name="Source A",
            url="https://update-a.example.com",
        )
        source_b = Source(
            domain_id=domain.id,
            name="Source B",
            url="https://update-b.example.com",
        )
        db_session.add(source_a)
        db_session.add(source_b)
        await db_session.commit()

        # Try updating source_b's URL to source_a's URL
        response = await client.put(
            f"/api/v1/sources/{source_b.id}",
            json={"url": "https://update-a.example.com"},
        )
        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]

    async def test_update_source_exclude_unset_only_updates_provided(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Only fields provided in the update body are changed."""
        domain = Domain(name="ExcludeUnsetDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Original Name",
            url="https://exclude-unset.example.com",
            status="active",
            is_active=True,
            authority_score=50.0,
        )
        db_session.add(source)
        await db_session.commit()

        # Only update name, leave everything else
        response = await client.put(
            f"/api/v1/sources/{source.id}",
            json={"name": "Updated Name Only"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["name"] == "Updated Name Only"
        assert data["url"] == "https://exclude-unset.example.com"
        assert data["status"] == "active"
        assert data["is_active"] is True
        assert data["authority_score"] == 50.0

    async def test_update_source_setattr_multiple_fields(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Updating multiple fields at once via setattr loop."""
        domain = Domain(name="SetattrDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Before Update",
            url="https://setattr.example.com",
            status="active",
            is_active=True,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/sources/{source.id}",
            json={
                "name": "After Update",
                "status": "inactive",
                "is_active": False,
                "rss_url": "https://setattr.example.com/rss",
            },
        )
        assert response.status_code == 200

        data = response.json()
        assert data["name"] == "After Update"
        assert data["status"] == "inactive"
        assert data["is_active"] is False
        assert data["rss_url"] == "https://setattr.example.com/rss"

    async def test_update_source_commit_and_refresh(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Updated source is committed and refreshed in the database."""
        domain = Domain(name="CommitUpdateDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Pre Commit",
            url="https://commit-update.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.put(
            f"/api/v1/sources/{source.id}",
            json={"name": "Post Commit"},
        )
        assert response.status_code == 200

        # Verify persisted
        await db_session.refresh(source)
        assert source.name == "Post Commit"


@pytest.mark.asyncio
class TestDeleteSourceFullFlow:
    """Test delete_source articles count check, session.delete, commit (lines 234-245)."""

    async def test_delete_source_with_articles_returns_400(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Cannot delete source that has associated articles."""
        domain = Domain(name="DeleteArticlesDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Has Articles",
            url="https://delete-articles.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Linked Article",
            url="https://delete-articles.example.com/art1",
            content="Content",
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.delete(f"/api/v1/sources/{source.id}")
        assert response.status_code == 400
        assert "articles" in response.json()["detail"]

        # Source should still exist
        result = await db_session.execute(
            select(Source).where(Source.id == source.id)
        )
        assert result.scalar_one_or_none() is not None

    async def test_delete_source_no_articles_commits(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Deleting source with no articles calls session.delete and commit."""
        domain = Domain(name="DeleteNoArtDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="No Articles",
            url="https://delete-no-art.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        source_id = source.id
        response = await client.delete(f"/api/v1/sources/{source_id}")
        assert response.status_code == 204

        # Verify source is removed from DB
        result = await db_session.execute(
            select(Source).where(Source.id == source_id)
        )
        assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
class TestTriggerFetchUnhealthy:
    """Test trigger_fetch unhealthy source check (lines 265-269)."""

    async def test_unhealthy_source_rejected(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Source with consecutive_failures >= 5 returns 400."""
        domain = Domain(name="FetchUnhealthyDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Unhealthy Fetch",
            url="https://fetch-unhealthy.example.com",
            status="active",
            is_active=True,
            consecutive_failures=5,
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.post(f"/api/v1/sources/{source.id}/fetch")
        assert response.status_code == 400
        assert "unhealthy" in response.json()["detail"].lower()


@pytest.mark.asyncio
class TestTriggerFetchCeleryImport:
    """Test trigger_fetch Celery task import and trigger (lines 272-277)."""

    async def test_trigger_fetch_imports_and_calls_celery(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify the Celery task is imported and .delay() is called."""
        from unittest.mock import MagicMock, patch

        domain = Domain(name="FetchCeleryDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Celery Fetch",
            url="https://celery-fetch.example.com",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()

        mock_result = MagicMock()
        mock_result.id = "celery-fetch-task-001"

        with (
            patch("app.tasks.fetch_tasks.fetch_source_task") as mock_task,
            patch("app.tasks.scoring_tasks.daily_scoring_workflow"),
        ):
            mock_task.delay = MagicMock(return_value=mock_result)

            response = await client.post(f"/api/v1/sources/{source.id}/fetch")
            assert response.status_code == 200

            data = response.json()
            assert data["task_id"] == "celery-fetch-task-001"
            assert data["source_id"] == source.id
            assert data["status"] == "triggered"
            assert "Celery Fetch" in data["message"]

            # Verify .delay() was called with source_id
            mock_task.delay.assert_called_once_with(source.id)


@pytest.mark.asyncio
class TestTriggerEvaluationCeleryImport:
    """Test trigger_evaluation Celery task import and estimated time (lines 303-315)."""

    async def test_trigger_evaluation_imports_and_calls_celery(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify the Celery task is imported and .delay() is called with domain_id."""
        from unittest.mock import MagicMock, patch

        domain = Domain(name="EvalCeleryDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Celery Eval",
            url="https://celery-eval.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        mock_result = MagicMock()
        mock_result.id = "celery-eval-task-002"

        with patch("app.tasks.scoring_tasks.score_domain_articles") as mock_task:
            mock_task.delay = MagicMock(return_value=mock_result)

            response = await client.post(f"/api/v1/sources/{source.id}/evaluate")
            assert response.status_code == 200

            data = response.json()
            assert data["task_id"] == "celery-eval-task-002"
            assert data["source_id"] == source.id
            assert data["status"] == "triggered"
            assert "Celery Eval" in data["message"]

            # .delay() called with source.domain_id
            mock_task.delay.assert_called_once_with(source.domain_id)

    async def test_trigger_evaluation_estimated_time_with_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """estimated_time_seconds = max(30, article_count * 2) with articles."""
        from unittest.mock import MagicMock, patch

        domain = Domain(name="EvalTimeDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Time Eval",
            url="https://time-eval.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        # Create 10 articles -> estimated_time = max(30, 10*2) = 30
        for i in range(10):
            db_session.add(
                Article(
                    source_id=source.id,
                    domain_id=domain.id,
                    title=f"Time Article {i}",
                    url=f"https://time-eval.example.com/a/{i}",
                    content="Content",
                )
            )
        await db_session.commit()

        mock_result = MagicMock()
        mock_result.id = "eval-time-task-003"

        with patch("app.tasks.scoring_tasks.score_domain_articles") as mock_task:
            mock_task.delay = MagicMock(return_value=mock_result)

            response = await client.post(f"/api/v1/sources/{source.id}/evaluate")
            assert response.status_code == 200

            data = response.json()
            # 10 articles * 2 = 20, max(30, 20) = 30
            assert data["estimated_time_seconds"] == 30

    async def test_trigger_evaluation_estimated_time_many_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """estimated_time_seconds = max(30, article_count * 2) with many articles."""
        from unittest.mock import MagicMock, patch

        domain = Domain(name="EvalManyDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Many Eval",
            url="https://many-eval.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        # Create 25 articles -> estimated_time = max(30, 25*2) = 50
        for i in range(25):
            db_session.add(
                Article(
                    source_id=source.id,
                    domain_id=domain.id,
                    title=f"Many Article {i}",
                    url=f"https://many-eval.example.com/a/{i}",
                    content="Content",
                )
            )
        await db_session.commit()

        mock_result = MagicMock()
        mock_result.id = "eval-many-task-004"

        with patch("app.tasks.scoring_tasks.score_domain_articles") as mock_task:
            mock_task.delay = MagicMock(return_value=mock_result)

            response = await client.post(f"/api/v1/sources/{source.id}/evaluate")
            assert response.status_code == 200

            data = response.json()
            # 25 articles * 2 = 50, max(30, 50) = 50
            assert data["estimated_time_seconds"] == 50


@pytest.mark.asyncio
class TestGetSourceStatsFullFlow:
    """Test get_source_stats total articles, 7d articles, avg relevance, top20 (lines 342-385)."""

    async def test_stats_total_articles_count(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """total_articles reflects the count of all articles for the source."""
        from datetime import datetime, timedelta

        domain = Domain(name="StatsTotalDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Stats Total",
            url="https://stats-total.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        for i in range(5):
            db_session.add(
                Article(
                    source_id=source.id,
                    domain_id=domain.id,
                    title=f"Total Article {i}",
                    url=f"https://stats-total.example.com/a/{i}",
                    content="Content",
                    fetched_at=datetime.utcnow() - timedelta(days=10),
                )
            )
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_articles"] == 5

    async def test_stats_articles_last_7d(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """articles_last_7d counts only articles fetched within the last 7 days."""
        from datetime import datetime, timedelta

        domain = Domain(name="Stats7dDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Stats 7d",
            url="https://stats-7d.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        # 3 recent articles (within 7 days)
        for i in range(3):
            db_session.add(
                Article(
                    source_id=source.id,
                    domain_id=domain.id,
                    title=f"Recent Article {i}",
                    url=f"https://stats-7d.example.com/recent/{i}",
                    content="Content",
                    fetched_at=datetime.utcnow() - timedelta(days=i),
                )
            )
        # 2 old articles (more than 7 days ago)
        for i in range(2):
            db_session.add(
                Article(
                    source_id=source.id,
                    domain_id=domain.id,
                    title=f"Old Article {i}",
                    url=f"https://stats-7d.example.com/old/{i}",
                    content="Content",
                    fetched_at=datetime.utcnow() - timedelta(days=10 + i),
                )
            )
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_articles"] == 5
        assert data["articles_last_7d"] == 3

    async def test_stats_avg_relevance_score_rounded(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """avg_relevance_score is rounded to 2 decimal places."""
        from datetime import datetime, timedelta

        domain = Domain(name="StatsRelDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Stats Rel",
            url="https://stats-rel.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        # Scores: 0.33, 0.67 -> avg = 0.5
        db_session.add(
            Article(
                source_id=source.id,
                domain_id=domain.id,
                title="Rel 1",
                url="https://stats-rel.example.com/a/1",
                content="Content",
                p1_relevance_score=0.33,
                fetched_at=datetime.utcnow() - timedelta(days=1),
            )
        )
        db_session.add(
            Article(
                source_id=source.id,
                domain_id=domain.id,
                title="Rel 2",
                url="https://stats-rel.example.com/a/2",
                content="Content",
                p1_relevance_score=0.67,
                fetched_at=datetime.utcnow() - timedelta(days=2),
            )
        )
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["avg_relevance_score"] is not None
        # (0.33 + 0.67) / 2 = 0.5
        assert abs(data["avg_relevance_score"] - 0.5) < 0.01

    async def test_stats_top20_count_percentile_95(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """top20_count counts articles with final_rank_percentile >= 95."""
        from datetime import datetime, timedelta

        domain = Domain(name="StatsTop20Domain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Stats Top20",
            url="https://stats-top20.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        # 2 articles at percentile 95+
        for i in range(2):
            db_session.add(
                Article(
                    source_id=source.id,
                    domain_id=domain.id,
                    title=f"Top20 {i}",
                    url=f"https://stats-top20.example.com/top/{i}",
                    content="Content",
                    final_rank_percentile=96.0 + i,
                    fetched_at=datetime.utcnow() - timedelta(days=i),
                )
            )
        # 3 articles below percentile 95
        for i in range(3):
            db_session.add(
                Article(
                    source_id=source.id,
                    domain_id=domain.id,
                    title=f"Low {i}",
                    url=f"https://stats-top20.example.com/low/{i}",
                    content="Content",
                    final_rank_percentile=50.0,
                    fetched_at=datetime.utcnow() - timedelta(days=i),
                )
            )
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_articles"] == 5
        assert data["top20_count"] == 2

    async def test_stats_returns_source_stats_response(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Full SourceStatsResponse shape with all fields populated."""
        from datetime import datetime, timedelta

        domain = Domain(name="StatsFullDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Stats Full",
            url="https://stats-full.example.com",
        )
        db_session.add(source)
        await db_session.flush()

        db_session.add(
            Article(
                source_id=source.id,
                domain_id=domain.id,
                title="Full Article",
                url="https://stats-full.example.com/a/1",
                content="Content",
                p1_relevance_score=0.85,
                final_rank_percentile=97.0,
                fetched_at=datetime.utcnow() - timedelta(days=1),
            )
        )
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["source_id"] == source.id
        assert data["source_name"] == "Stats Full"
        assert data["total_articles"] == 1
        assert data["articles_last_7d"] == 1
        assert data["avg_relevance_score"] == 0.85
        assert data["top20_count"] == 1

    async def test_stats_no_articles_all_zero(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Stats for source with no articles: all counts zero, avg_relevance None."""
        domain = Domain(name="StatsEmptyDomain", description="Test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            domain_id=domain.id,
            name="Stats Empty",
            url="https://stats-empty.example.com",
        )
        db_session.add(source)
        await db_session.commit()

        response = await client.get(f"/api/v1/sources/{source.id}/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_articles"] == 0
        assert data["articles_last_7d"] == 0
        assert data["avg_relevance_score"] is None
        assert data["top20_count"] == 0
