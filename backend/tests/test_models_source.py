"""
Tests for Source model.

Covers CRUD operations, status management, scoring updates,
crawl time tracking, and frequency calculations.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.domain import Domain
from app.models.source import Source


def _to_naive_utc(dt: datetime) -> datetime:
    """Convert a datetime to naive UTC for comparison with DB-stored timestamps."""
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


@pytest.mark.unit
class TestSourceCRUD:
    """Test Source model CRUD operations."""

    async def test_create_source(self, db_session: AsyncSession) -> None:
        """Test creating a new source."""
        source = Source(
            name="Test Blog",
            url="https://example.com",
            rss_url="https://example.com/feed",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.id is not None
        assert source.name == "Test Blog"
        assert source.url == "https://example.com"
        assert source.rss_url == "https://example.com/feed"
        assert source.source_type == "blog"
        assert source.status == "active"
        assert source.is_active is True
        assert source.created_at is not None
        assert source.updated_at is not None

    async def test_create_source_with_domain(
        self, db_session: AsyncSession
    ) -> None:
        """Test creating a source with associated domain."""
        # Create domain first
        domain = Domain(
            name="Technology",
            description="Tech related content",
            status="active",
        )
        db_session.add(domain)
        await db_session.flush()

        # Create source with domain
        source = Source(
            name="Tech Blog",
            url="https://techblog.com",
            source_type="blog",
            domain_id=domain.id,
            status="active",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.domain_id == domain.id

    async def test_read_source(self, db_session: AsyncSession) -> None:
        """Test reading a source from database."""
        # Create source
        source = Source(
            name="News Site",
            url="https://news.com",
            source_type="news",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        # Read source
        result = await db_session.execute(
            select(Source).where(Source.id == source.id)
        )
        fetched_source = result.scalar_one()

        assert fetched_source.id == source.id
        assert fetched_source.name == "News Site"
        assert fetched_source.url == "https://news.com"

    async def test_update_source(self, db_session: AsyncSession) -> None:
        """Test updating a source."""
        source = Source(
            name="Old Name",
            url="https://old.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        # Update source
        source.name = "New Name"
        source.url = "https://new.com"
        await db_session.commit()
        await db_session.refresh(source)

        assert source.name == "New Name"
        assert source.url == "https://new.com"

    async def test_delete_source(self, db_session: AsyncSession) -> None:
        """Test deleting a source."""
        source = Source(
            name="To Delete",
            url="https://delete.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()
        source_id = source.id

        # Delete source
        await db_session.delete(source)
        await db_session.commit()

        # Verify deletion
        result = await db_session.execute(
            select(Source).where(Source.id == source_id)
        )
        assert result.scalar_one_or_none() is None

    async def test_source_repr(self, db_session: AsyncSession) -> None:
        """Test source string representation."""
        source = Source(
            name="Test Source",
            url="https://test.com",
            source_type="rss",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        repr_str = repr(source)
        assert "Source" in repr_str
        assert str(source.id) in repr_str
        assert "Test Source" in repr_str
        assert "https://test.com" in repr_str
        assert "active" in repr_str


@pytest.mark.unit
class TestSourceStatusManagement:
    """Test source status management."""

    async def test_status_pending(self, db_session: AsyncSession) -> None:
        """Test source with pending status."""
        source = Source(
            name="Pending Source",
            url="https://pending.com",
            source_type="rss",
            status="pending",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.status == "pending"
        # Pending sources may not be active yet
        assert source.is_active is True  # Default is True

    async def test_status_active(self, db_session: AsyncSession) -> None:
        """Test source with active status."""
        source = Source(
            name="Active Source",
            url="https://active.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.status == "active"

    async def test_status_inactive(self, db_session: AsyncSession) -> None:
        """Test source with inactive status."""
        source = Source(
            name="Inactive Source",
            url="https://inactive.com",
            source_type="news",
            status="inactive",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.status == "inactive"

    async def test_status_failed(self, db_session: AsyncSession) -> None:
        """Test source with failed status."""
        source = Source(
            name="Failed Source",
            url="https://failed.com",
            source_type="rss",
            status="failed",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.status == "failed"

    async def test_is_active_flag(self, db_session: AsyncSession) -> None:
        """Test is_active flag independent of status."""
        source = Source(
            name="Test Source",
            url="https://test.com",
            source_type="blog",
            status="active",
            is_active=False,
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.status == "active"
        assert source.is_active is False

    async def test_is_healthy_active_source(
        self, db_session: AsyncSession
    ) -> None:
        """Test is_healthy returns True for active healthy source."""
        source = Source(
            name="Healthy Source",
            url="https://healthy.com",
            source_type="blog",
            status="active",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.is_healthy() is True

    async def test_is_healthy_inactive_status(
        self, db_session: AsyncSession
    ) -> None:
        """Test is_healthy returns False for inactive status."""
        source = Source(
            name="Inactive Status",
            url="https://inactive.com",
            source_type="blog",
            status="inactive",
            is_active=True,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.is_healthy() is False

    async def test_is_healthy_not_active_flag(
        self, db_session: AsyncSession
    ) -> None:
        """Test is_healthy returns False when is_active is False."""
        source = Source(
            name="Not Active",
            url="https://notactive.com",
            source_type="blog",
            status="active",
            is_active=False,
            consecutive_failures=0,
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.is_healthy() is False

    async def test_is_healthy_too_many_failures(
        self, db_session: AsyncSession
    ) -> None:
        """Test is_healthy returns False with 5+ consecutive failures."""
        source = Source(
            name="Failed Source",
            url="https://failed.com",
            source_type="blog",
            status="active",
            is_active=True,
            consecutive_failures=5,
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.is_healthy() is False

    async def test_is_healthy_boundary_4_failures(
        self, db_session: AsyncSession
    ) -> None:
        """Test is_healthy returns True with 4 consecutive failures (boundary)."""
        source = Source(
            name="Boundary Source",
            url="https://boundary.com",
            source_type="blog",
            status="active",
            is_active=True,
            consecutive_failures=4,
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.is_healthy() is True


@pytest.mark.unit
class TestSourceScoring:
    """Test source scoring field updates."""

    async def test_authority_score_update(
        self, db_session: AsyncSession
    ) -> None:
        """Test updating authority score."""
        source = Source(
            name="Authority Source",
            url="https://authority.com",
            source_type="academic",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        source.authority_score = 85.5
        source.authority_samples = 100
        source.authority_confidence = 0.9
        await db_session.commit()
        await db_session.refresh(source)

        assert source.authority_score == 85.5
        assert source.authority_samples == 100
        assert source.authority_confidence == 0.9

    async def test_originality_score_update(
        self, db_session: AsyncSession
    ) -> None:
        """Test updating originality score."""
        source = Source(
            name="Original Source",
            url="https://original.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        source.originality_score = 0.85
        source.originality_confidence = 0.8
        await db_session.commit()
        await db_session.refresh(source)

        assert source.originality_score == 0.85
        assert source.originality_confidence == 0.8

    async def test_impact_score_update(self, db_session: AsyncSession) -> None:
        """Test updating impact score."""
        source = Source(
            name="Impact Source",
            url="https://impact.com",
            source_type="news",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        source.impact_score = 0.92
        source.impact_confidence = 0.95
        await db_session.commit()
        await db_session.refresh(source)

        assert source.impact_score == 0.92
        assert source.impact_confidence == 0.95

    async def test_calculate_quality_score_all_present(
        self, db_session: AsyncSession
    ) -> None:
        """Test quality score calculation with all scores present."""
        source = Source(
            name="Quality Source",
            url="https://quality.com",
            source_type="academic",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        source.authority_score = 80.0  # 0.8 normalized
        source.originality_score = 0.7
        source.impact_score = 0.9
        # 4-dimension model (2026): frequency weight 0.20; 0h -> score 1.0.
        source.update_frequency = 0.0
        await db_session.commit()
        await db_session.refresh(source)

        # Calculate: 0.8*0.30 + 0.7*0.25 + 0.9*0.25 + 1.0*0.20
        # = 0.24 + 0.175 + 0.225 + 0.20 = 0.84
        quality = source.calculate_quality_score()
        assert quality == 0.84

    async def test_calculate_quality_score_missing_scores(
        self, db_session: AsyncSession
    ) -> None:
        """Incomplete evaluation yields None (not 0.0).

        The fetch scheduler gates on ``quality_score IS NULL OR >= threshold``:
        NULL means "not fully evaluated, give it a chance". A missing
        dimension must therefore NOT collapse to 0.0, which the gate reads
        as "evaluated and terrible" -- one evaluate pass zeroed the whole
        live crawl pool that way and stalled all fetching (2026-11-05).
        """
        source = Source(
            name="Incomplete Source",
            url="https://incomplete.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        # Only set authority, missing originality and impact
        source.authority_score = 80.0
        await db_session.commit()
        await db_session.refresh(source)

        quality = source.calculate_quality_score()
        assert quality is None

    async def test_calculate_quality_score_edge_cases(
        self, db_session: AsyncSession
    ) -> None:
        """A fully-evaluated source CAN score a real 0.0 (all dims present)."""
        source = Source(
            name="Edge Case Source",
            url="https://edge.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        # All four dimensions present but worthless: authority/originality/
        # impact at zero, and an enormous update interval (frequency score
        # decays to ~0). This is a genuine "evaluated and terrible" 0.0.
        source.authority_score = 0.0
        source.originality_score = 0.0
        source.impact_score = 0.0
        source.update_frequency = 100000.0
        await db_session.commit()
        await db_session.refresh(source)

        quality = source.calculate_quality_score()
        assert quality == 0.0

        # Test with maximum values
        source.authority_score = 100.0
        source.originality_score = 1.0
        source.impact_score = 1.0
        source.update_frequency = 0.0
        await db_session.commit()
        await db_session.refresh(source)

        quality = source.calculate_quality_score()
        assert quality == 1.0

    async def test_quality_score_rounding(
        self, db_session: AsyncSession
    ) -> None:
        """Test quality score is rounded to 4 decimal places."""
        source = Source(
            name="Precision Source",
            url="https://precision.com",
            source_type="academic",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        source.authority_score = 75.55
        source.originality_score = 0.66666
        source.impact_score = 0.88888
        source.update_frequency = 24.0
        await db_session.commit()
        await db_session.refresh(source)

        quality = source.calculate_quality_score()
        assert quality is not None
        # Should be rounded to 4 decimal places
        assert len(str(quality).split(".")[-1]) <= 4


@pytest.mark.unit
class TestSourceCrawlTracking:
    """Test source crawl time tracking."""

    async def test_record_crawl_success(self, db_session: AsyncSession) -> None:
        """Test recording a successful crawl."""
        source = Source(
            name="Success Source",
            url="https://success.com",
            source_type="blog",
            status="active",
            consecutive_failures=3,
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        before = datetime.now(UTC).replace(tzinfo=None)
        source.record_crawl_result(success=True)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.last_crawl_at is not None
        assert _to_naive_utc(source.last_crawl_at) >= before
        assert source.last_fetch_at is not None
        assert source.consecutive_failures == 0

    async def test_record_crawl_failure(self, db_session: AsyncSession) -> None:
        """Test recording a failed crawl."""
        source = Source(
            name="Failure Source",
            url="https://failure.com",
            source_type="blog",
            status="active",
            consecutive_failures=2,
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        before = datetime.now(UTC).replace(tzinfo=None)
        source.record_crawl_result(success=False)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.last_fetch_at is not None
        assert _to_naive_utc(source.last_fetch_at) >= before
        assert source.consecutive_failures == 3
        # last_crawl_at should not be updated on failure
        assert source.last_crawl_at is None

    async def test_crawl_success_rate_update(
        self, db_session: AsyncSession
    ) -> None:
        """Test crawl success rate updates with exponential moving average."""
        source = Source(
            name="Rate Source",
            url="https://rate.com",
            source_type="blog",
            status="active",
            crawl_success_rate=0.0,
        )
        db_session.add(source)
        await db_session.commit()

        # First success
        source.record_crawl_result(success=True)
        await db_session.commit()
        await db_session.refresh(source)
        assert source.crawl_success_rate == 1.0

        # First failure (should use EMA: 0.1 * 0 + 0.9 * 1.0 = 0.9)
        source.record_crawl_result(success=False)
        await db_session.commit()
        await db_session.refresh(source)
        assert source.crawl_success_rate == 0.9

        # Second failure (0.1 * 0 + 0.9 * 0.9 = 0.81)
        source.record_crawl_result(success=False)
        await db_session.commit()
        await db_session.refresh(source)
        assert source.crawl_success_rate == 0.81

    async def test_last_crawl_at_update(self, db_session: AsyncSession) -> None:
        """Test last_crawl_at is only updated on success."""
        source = Source(
            name="Timestamp Source",
            url="https://timestamp.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        # Failure should not update last_crawl_at
        source.record_crawl_result(success=False)
        await db_session.commit()
        await db_session.refresh(source)
        assert source.last_crawl_at is None

        # Success should update last_crawl_at
        source.record_crawl_result(success=True)
        await db_session.commit()
        await db_session.refresh(source)
        assert source.last_crawl_at is not None

    async def test_consecutive_failures_reset(
        self, db_session: AsyncSession
    ) -> None:
        """Test consecutive failures reset on success."""
        source = Source(
            name="Reset Source",
            url="https://reset.com",
            source_type="blog",
            status="active",
            consecutive_failures=10,
        )
        db_session.add(source)
        await db_session.commit()

        source.record_crawl_result(success=True)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.consecutive_failures == 0


@pytest.mark.unit
class TestSourceFrequency:
    """Test source frequency calculation and management."""

    async def test_update_frequency_storage(
        self, db_session: AsyncSession
    ) -> None:
        """Test storing update frequency."""
        source = Source(
            name="Frequent Source",
            url="https://frequent.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        source.update_frequency = 24.0  # Updates daily
        source.update_frequency_confidence = 0.85
        await db_session.commit()
        await db_session.refresh(source)

        assert source.update_frequency == 24.0
        assert source.update_frequency_confidence == 0.85

    async def test_update_frequency_none(
        self, db_session: AsyncSession
    ) -> None:
        """Test source without update frequency."""
        source = Source(
            name="Unknown Frequency",
            url="https://unknown.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.update_frequency is None
        assert source.update_frequency_confidence is None

    async def test_discovery_metadata_storage(
        self, db_session: AsyncSession
    ) -> None:
        """Test storing discovery metadata."""
        source = Source(
            name="Discovered Source",
            url="https://discovered.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()

        metadata = {
            "seed_domain": "technology",
            "discovery_depth": 2,
            "referring_sources": ["source1", "source2"],
        }
        source.discovery_method = "link_diffusion"
        source.discovery_metadata = metadata
        source.discovery_confidence = 0.75
        await db_session.commit()
        await db_session.refresh(source)

        assert source.discovery_method == "link_diffusion"
        assert source.discovery_metadata == metadata
        assert source.discovery_confidence == 0.75

    async def test_source_type_options(self, db_session: AsyncSession) -> None:
        """Test various source type values."""
        source_types = ["rss", "blog", "news", "social", "academic"]

        for source_type in source_types:
            source = Source(
                name=f"{source_type.capitalize()} Source",
                url=f"https://{source_type}.com",
                source_type=source_type,
                status="active",
            )
            db_session.add(source)

        await db_session.commit()

        # Verify all types were stored
        result = await db_session.execute(
            select(Source).where(Source.source_type.in_(source_types))
        )
        sources = result.scalars().all()
        assert len(sources) == len(source_types)


@pytest.mark.unit
class TestSourceQueries:
    """Test common source queries and filters."""

    async def test_query_active_sources(self, db_session: AsyncSession) -> None:
        """Test querying only active sources."""
        # Create sources with different statuses
        for status in ["active", "inactive", "failed", "suspended"]:
            source = Source(
                name=f"{status.capitalize()} Source",
                url=f"https://{status}.com",
                source_type="blog",
                status=status,
            )
            db_session.add(source)

        await db_session.commit()

        # Query active sources
        result = await db_session.execute(
            select(Source).where(Source.status == "active")
        )
        active_sources = result.scalars().all()

        assert len(active_sources) == 1
        assert active_sources[0].status == "active"

    async def test_query_by_source_type(self, db_session: AsyncSession) -> None:
        """Test querying sources by type."""
        types = ["rss", "blog", "news"]
        for source_type in types:
            for i in range(2):
                source = Source(
                    name=f"{source_type.capitalize()} {i}",
                    url=f"https://{source_type}{i}.com",
                    source_type=source_type,
                    status="active",
                )
                db_session.add(source)

        await db_session.commit()

        # Query blog sources
        result = await db_session.execute(
            select(Source).where(Source.source_type == "blog")
        )
        blog_sources = result.scalars().all()

        assert len(blog_sources) == 2
        for source in blog_sources:
            assert source.source_type == "blog"

    async def test_query_healthy_sources(self, db_session: AsyncSession) -> None:
        """Test querying healthy sources (active + low failures)."""
        # Create healthy sources
        for i in range(3):
            source = Source(
                name=f"Healthy {i}",
                url=f"https://healthy{i}.com",
                source_type="blog",
                status="active",
                is_active=True,
                consecutive_failures=0,
            )
            db_session.add(source)

        # Create unhealthy sources
        source = Source(
            name="Unhealthy",
            url="https://unhealthy.com",
            source_type="blog",
            status="active",
            is_active=True,
            consecutive_failures=10,
        )
        db_session.add(source)

        await db_session.commit()

        # Query and filter healthy sources
        result = await db_session.execute(select(Source))
        all_sources = result.scalars().all()
        healthy_sources = [s for s in all_sources if s.is_healthy()]

        assert len(healthy_sources) == 3

    async def test_query_by_quality_range(
        self, db_session: AsyncSession
    ) -> None:
        """Test querying sources within quality score range."""
        sources = []
        for i in range(5):
            source = Source(
                name=f"Quality {i}",
                url=f"https://quality{i}.com",
                source_type="blog",
                status="active",
            )
            source.authority_score = 50.0 + i * 10
            source.originality_score = 0.5 + i * 0.1
            source.impact_score = 0.5 + i * 0.1
            # 72h -> frequency score ~0.0736; keeps exactly sources 2-4 > 0.6.
            source.update_frequency = 72.0
            source.quality_score = source.calculate_quality_score()
            sources.append(source)
            db_session.add(source)

        await db_session.commit()

        # Query high quality sources (> 0.6)
        result = await db_session.execute(
            select(Source).where(Source.quality_score > 0.6)
        )
        high_quality = result.scalars().all()

        assert len(high_quality) == 3  # Sources 2, 3, 4


@pytest.mark.integration
class TestSourceRelationships:
    """Test source relationships with other models."""

    async def test_source_domain_relationship(
        self, db_session: AsyncSession
    ) -> None:
        """Test source-domain relationship."""
        domain = Domain(
            name="Science",
            description="Science content",
            status="active",
        )
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Science Blog",
            url="https://science.com",
            source_type="blog",
            domain_id=domain.id,
            status="active",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        # Access through relationship
        assert source.domain_id == domain.id
        assert source.domain.name == "Science"

    async def test_source_without_domain(
        self, db_session: AsyncSession
    ) -> None:
        """Test source without domain (nullable foreign key)."""
        source = Source(
            name="Orphan Source",
            url="https://orphan.com",
            source_type="blog",
            status="active",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        assert source.domain_id is None
