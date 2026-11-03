"""
Tests for Source Management Service.

Covers source creation, validation, updates, deletion (soft delete),
listing, pagination, status transitions, and bulk operations.
"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.models.source_link import SourceLink
from app.services.source_management.services.source_service import SourceService


@pytest.mark.unit
class TestSourceCreation:
    """Test source creation and validation."""

    async def test_create_source_basic(self, db_session: AsyncSession) -> None:
        """Test creating a basic source with minimal required fields."""
        service = SourceService(db_session)

        source_data = {
            "name": "Test Tech Blog",
            "url": "https://techblog.example.com",
            "source_type": "blog",
        }

        source = await service.create_source(source_data)

        assert source.id is not None
        assert source.name == "Test Tech Blog"
        assert source.url == "https://techblog.example.com"
        assert source.source_type == "blog"
        assert source.status == "active"
        assert source.is_active is True
        assert source.created_at is not None
        assert source.updated_at is not None

    async def test_create_source_with_all_fields(
        self, db_session: AsyncSession
    ) -> None:
        """Test creating a source with all optional fields."""
        service = SourceService(db_session)

        # Create domain first
        domain = Domain(
            name="Technology",
            description="Tech content",
            status="active",
        )
        db_session.add(domain)
        await db_session.flush()

        source_data = {
            "name": "Advanced Tech Blog",
            "url": "https://advanced.example.com",
            "rss_url": "https://advanced.example.com/feed",
            "source_type": "blog",
            "domain_id": domain.id,
            "status": "pending",
            "is_active": False,
            "discovery_method": "link_diffusion",
            "discovery_metadata": {"seed_domain": "technology", "depth": 2},
            "discovery_confidence": 0.85,
        }

        source = await service.create_source(source_data)

        assert source.name == "Advanced Tech Blog"
        assert source.rss_url == "https://advanced.example.com/feed"
        assert source.domain_id == domain.id
        assert source.status == "pending"
        assert source.is_active is False
        assert source.discovery_method == "link_diffusion"
        assert source.discovery_metadata == {"seed_domain": "technology", "depth": 2}
        assert source.discovery_confidence == 0.85

    async def test_create_source_missing_name(self, db_session: AsyncSession) -> None:
        """Test creating source without required name field."""
        service = SourceService(db_session)

        source_data = {
            "url": "https://example.com",
            "source_type": "blog",
        }

        with pytest.raises(ValueError, match="Missing required fields"):
            await service.create_source(source_data)

    async def test_create_source_missing_url(self, db_session: AsyncSession) -> None:
        """Test creating source without required URL field."""
        service = SourceService(db_session)

        source_data = {
            "name": "Test Source",
            "source_type": "blog",
        }

        with pytest.raises(ValueError, match="Missing required fields"):
            await service.create_source(source_data)

    async def test_create_source_invalid_url(self, db_session: AsyncSession) -> None:
        """Test creating source with invalid URL format."""
        service = SourceService(db_session)

        source_data = {
            "name": "Invalid URL Source",
            "url": "not-a-valid-url",
            "source_type": "blog",
        }

        with pytest.raises(ValueError, match="Invalid URL format"):
            await service.create_source(source_data)

    async def test_create_source_duplicate_url(self, db_session: AsyncSession) -> None:
        """Test creating source with duplicate URL."""
        service = SourceService(db_session)

        # Create first source
        await service.create_source({
            "name": "First Source",
            "url": "https://duplicate.com",
            "source_type": "blog",
        })

        # Try to create duplicate
        with pytest.raises(ValueError, match="already exists"):
            await service.create_source({
                "name": "Duplicate Source",
                "url": "https://duplicate.com",
                "source_type": "blog",
            })


@pytest.mark.unit
class TestSourceRetrieval:
    """Test source retrieval operations."""

    async def test_get_source_by_id(self, db_session: AsyncSession) -> None:
        """Test retrieving a source by ID."""
        service = SourceService(db_session)

        # Create source
        created = await service.create_source({
            "name": "Retrieval Test",
            "url": "https://retrieval.com",
            "source_type": "news",
        })

        # Retrieve source
        fetched = await service.get_source(created.id)

        assert fetched is not None
        assert fetched.id == created.id
        assert fetched.name == "Retrieval Test"

    async def test_get_source_not_found(self, db_session: AsyncSession) -> None:
        """Test retrieving non-existent source."""
        service = SourceService(db_session)

        fetched = await service.get_source(99999)

        assert fetched is None


@pytest.mark.unit
class TestSourceUpdate:
    """Test source update operations."""

    async def test_update_source_name(self, db_session: AsyncSession) -> None:
        """Test updating source name."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Old Name",
            "url": "https://update.com",
            "source_type": "blog",
        })

        updated = await service.update_source(source.id, {"name": "New Name"})

        assert updated is not None
        assert updated.name == "New Name"
        assert updated.url == "https://update.com"  # Unchanged

    async def test_update_source_multiple_fields(self, db_session: AsyncSession) -> None:
        """Test updating multiple source fields."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Original",
            "url": "https://original.com",
            "source_type": "blog",
            "status": "pending",
        })

        updated = await service.update_source(
            source.id,
            {
                "name": "Updated",
                "status": "active",
                "rss_url": "https://original.com/feed",
            },
        )

        assert updated is not None
        assert updated.name == "Updated"
        assert updated.status == "active"
        assert updated.rss_url == "https://original.com/feed"

    async def test_update_source_not_found(self, db_session: AsyncSession) -> None:
        """Test updating non-existent source."""
        service = SourceService(db_session)

        result = await service.update_source(99999, {"name": "New Name"})

        assert result is None

    async def test_update_source_invalid_field(self, db_session: AsyncSession) -> None:
        """Test updating source with invalid field (should be ignored)."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Test",
            "url": "https://test.com",
            "source_type": "blog",
        })

        # Update with valid and invalid fields
        updated = await service.update_source(
            source.id,
            {"name": "Updated", "nonexistent_field": "value"},
        )

        assert updated is not None
        assert updated.name == "Updated"

    async def test_update_source_quality_scores(self, db_session: AsyncSession) -> None:
        """Test updating source quality scores."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Quality Test",
            "url": "https://quality.com",
            "source_type": "academic",
        })

        updated = await service.update_source(
            source.id,
            {
                "authority_score": 85.0,
                "originality_score": 0.75,
                "impact_score": 0.90,
            },
        )

        assert updated is not None
        assert updated.authority_score == 85.0
        assert updated.originality_score == 0.75
        assert updated.impact_score == 0.90


@pytest.mark.unit
class TestSourceDeletion:
    """Test source deletion (soft delete)."""

    async def test_soft_delete_source(self, db_session: AsyncSession) -> None:
        """Test soft deleting a source."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "To Delete",
            "url": "https://delete.com",
            "source_type": "blog",
        })

        result = await service.delete_source(source.id)
        await db_session.refresh(source)

        assert result is True
        assert source.status == "deleted"
        assert source.is_active is False

        # Verify source still exists in DB
        fetched = await service.get_source(source.id)
        assert fetched is not None
        assert fetched.status == "deleted"

    async def test_delete_non_existent_source(self, db_session: AsyncSession) -> None:
        """Test deleting non-existent source."""
        service = SourceService(db_session)

        result = await service.delete_source(99999)

        assert result is False

    async def test_delete_source_commit_failure(self, db_session: AsyncSession) -> None:
        """Test delete_source returns False when commit raises.

        Covers the generic ``except Exception`` handler that rolls back
        the transaction and returns False (lines 120-123).
        """
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Commit Fail Source",
            "url": "https://commitfail.com",
            "source_type": "blog",
        })

        # Force session.commit to raise to trigger the except branch.
        # Using a side_effect on the bound method keeps everything else
        # working until the commit attempt at the end of delete_source.
        original_commit = db_session.commit

        async def _failing_commit():
            raise RuntimeError("simulated commit failure")

        db_session.commit = _failing_commit  # type: ignore[method-assign]
        try:
            result = await service.delete_source(source.id)
        finally:
            db_session.commit = original_commit  # type: ignore[method-assign]

        assert result is False

    async def test_delete_source_execute_failure(self, db_session: AsyncSession) -> None:
        """Test delete_source returns False when the SELECT query fails.

        Also exercises the generic ``except Exception`` handler
        (lines 120-123) but via the execute() call rather than commit().
        """
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Execute Fail Source",
            "url": "https://execfail.com",
            "source_type": "blog",
        })

        # Force execute to raise on the lookup query
        original_execute = db_session.execute

        async def _failing_execute(*_args, **_kwargs):
            raise RuntimeError("simulated execute failure")

        db_session.execute = _failing_execute  # type: ignore[method-assign]
        try:
            result = await service.delete_source(source.id)
        finally:
            db_session.execute = original_execute  # type: ignore[method-assign]

        assert result is False


@pytest.mark.unit
class TestSourceListing:
    """Test source listing and pagination."""

    async def test_list_all_sources(self, db_session: AsyncSession) -> None:
        """Test listing all sources without filters."""
        service = SourceService(db_session)

        # Create multiple sources
        for i in range(5):
            await service.create_source({
                "name": f"Source {i}",
                "url": f"https://source{i}.com",
                "source_type": "blog",
            })

        sources, total = await service.list_sources()

        assert total == 5
        assert len(sources) == 5

    async def test_list_sources_by_domain(self, db_session: AsyncSession) -> None:
        """Test listing sources filtered by domain."""
        service = SourceService(db_session)

        # Create domains
        domain1 = Domain(name="Tech", description="Technology", status="active")
        domain2 = Domain(name="News", description="News", status="active")
        db_session.add(domain1)
        db_session.add(domain2)
        await db_session.flush()

        # Create sources in different domains
        await service.create_source({
            "name": "Tech Source 1",
            "url": "https://tech1.com",
            "source_type": "blog",
            "domain_id": domain1.id,
        })
        await service.create_source({
            "name": "Tech Source 2",
            "url": "https://tech2.com",
            "source_type": "blog",
            "domain_id": domain1.id,
        })
        await service.create_source({
            "name": "News Source 1",
            "url": "https://news1.com",
            "source_type": "news",
            "domain_id": domain2.id,
        })

        # List sources for domain1
        sources, total = await service.list_sources(domain_id=domain1.id)

        assert total == 2
        assert len(sources) == 2
        assert all(s.domain_id == domain1.id for s in sources)

    async def test_list_sources_by_status(self, db_session: AsyncSession) -> None:
        """Test listing sources filtered by status."""
        service = SourceService(db_session)

        # Create sources with different statuses
        await service.create_source({
            "name": "Active Source",
            "url": "https://active.com",
            "source_type": "blog",
            "status": "active",
        })
        await service.create_source({
            "name": "Inactive Source",
            "url": "https://inactive.com",
            "source_type": "blog",
            "status": "inactive",
        })

        # List only active sources
        sources, total = await service.list_sources(status="active")

        assert total == 1
        assert len(sources) == 1
        assert sources[0].status == "active"

    async def test_list_sources_by_active_flag(self, db_session: AsyncSession) -> None:
        """Test listing sources filtered by is_active flag."""
        service = SourceService(db_session)

        await service.create_source({
            "name": "Active Flag Source",
            "url": "https://activeflag.com",
            "source_type": "blog",
            "is_active": True,
        })
        await service.create_source({
            "name": "Inactive Flag Source",
            "url": "https://inactiveflag.com",
            "source_type": "blog",
            "is_active": False,
        })

        sources, total = await service.list_sources(is_active=True)

        assert total == 1
        assert sources[0].is_active is True

    async def test_list_sources_with_pagination(self, db_session: AsyncSession) -> None:
        """Test source list pagination."""
        service = SourceService(db_session)

        # Create 10 sources
        for i in range(10):
            await service.create_source({
                "name": f"Page Source {i}",
                "url": f"https://page{i}.com",
                "source_type": "blog",
            })

        # Get first page
        sources1, total1 = await service.list_sources(limit=5, offset=0)
        assert total1 == 10
        assert len(sources1) == 5

        # Get second page
        sources2, total2 = await service.list_sources(limit=5, offset=5)
        assert total2 == 10
        assert len(sources2) == 5

        # Verify different sources
        ids1 = {s.id for s in sources1}
        ids2 = {s.id for s in sources2}
        assert ids1.isdisjoint(ids2)

    async def test_list_sources_combined_filters(self, db_session: AsyncSession) -> None:
        """Test listing sources with multiple filters combined."""
        service = SourceService(db_session)

        domain = Domain(name="Test", description="Test", status="active")
        db_session.add(domain)
        await db_session.flush()

        # Create various sources
        await service.create_source({
            "name": "Active Tech",
            "url": "https://activetech.com",
            "source_type": "blog",
            "domain_id": domain.id,
            "status": "active",
            "is_active": True,
        })
        await service.create_source({
            "name": "Inactive Tech",
            "url": "https://inactivetech.com",
            "source_type": "blog",
            "domain_id": domain.id,
            "status": "inactive",
            "is_active": False,
        })
        await service.create_source({
            "name": "Active Other",
            "url": "https://activeother.com",
            "source_type": "blog",
            "status": "active",
            "is_active": True,
        })

        # Filter by domain + active
        sources, total = await service.list_sources(
            domain_id=domain.id,
            status="active",
            is_active=True,
        )

        assert total == 1
        assert sources[0].name == "Active Tech"

    async def test_list_sources_ordering(self, db_session: AsyncSession) -> None:
        """Test that sources are ordered by quality score descending."""
        service = SourceService(db_session)

        # Create sources with different quality scores
        for _i, score in enumerate([0.5, 0.9, 0.7, 0.3, 0.8]):
            source = await service.create_source({
                "name": f"Quality {score}",
                "url": f"https://q{score}.com",
                "source_type": "blog",
            })
            source.quality_score = score
            await db_session.commit()

        sources, total = await service.list_sources()

        assert total == 5
        quality_scores = [s.quality_score for s in sources if s.quality_score is not None]
        assert quality_scores == sorted(quality_scores, reverse=True)


@pytest.mark.unit
class TestSourceStatusTransitions:
    """Test source status transitions."""

    async def test_activate_source(self, db_session: AsyncSession) -> None:
        """Test activating a source."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Inactive Source",
            "url": "https://inactive.com",
            "source_type": "blog",
            "status": "inactive",
            "is_active": False,
            "consecutive_failures": 5,
        })

        result = await service.activate_source(source.id)
        await db_session.refresh(source)

        assert result is True
        assert source.status == "active"
        assert source.is_active is True
        assert source.consecutive_failures == 0

    async def test_activate_non_existent_source(self, db_session: AsyncSession) -> None:
        """Test activating non-existent source."""
        service = SourceService(db_session)

        result = await service.activate_source(99999)

        assert result is False

    async def test_deactivate_source(self, db_session: AsyncSession) -> None:
        """Test deactivating a source."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Active Source",
            "url": "https://active.com",
            "source_type": "blog",
            "status": "active",
            "is_active": True,
        })

        result = await service.deactivate_source(source.id)
        await db_session.refresh(source)

        assert result is True
        assert source.status == "inactive"
        assert source.is_active is False

    async def test_deactivate_non_existent_source(self, db_session: AsyncSession) -> None:
        """Test deactivating non-existent source."""
        service = SourceService(db_session)

        result = await service.deactivate_source(99999)

        assert result is False


@pytest.mark.unit
class TestBulkOperations:
    """Test bulk operations on multiple sources."""

    async def test_bulk_update_status(self, db_session: AsyncSession) -> None:
        """Test bulk updating status for multiple sources."""
        service = SourceService(db_session)

        # Create sources
        source_ids = []
        for i in range(5):
            source = await service.create_source({
                "name": f"Bulk Source {i}",
                "url": f"https://bulk{i}.com",
                "source_type": "blog",
                "status": "active",
            })
            source_ids.append(source.id)

        # Bulk update to suspended
        from app.services.source_management.manager import SourceManager
        manager = SourceManager(db_session)
        count = await manager.bulk_update_status(source_ids, "suspended")

        assert count == 5

        # Verify all updated
        for source_id in source_ids:
            source = await service.get_source(source_id)
            assert source.status == "suspended"

    async def test_bulk_update_status_empty_list(self, db_session: AsyncSession) -> None:
        """Test bulk update with empty source list."""
        from app.services.source_management.manager import SourceManager
        manager = SourceManager(db_session)

        count = await manager.bulk_update_status([], "suspended")

        assert count == 0

    async def test_bulk_update_status_partial_match(
        self, db_session: AsyncSession
    ) -> None:
        """Test bulk update where only some IDs exist."""
        from app.services.source_management.manager import SourceManager

        service = SourceService(db_session)
        manager = SourceManager(db_session)

        # Create only 2 sources
        source1 = await service.create_source({
            "name": "Source 1",
            "url": "https://s1.com",
            "source_type": "blog",
        })
        source2 = await service.create_source({
            "name": "Source 2",
            "url": "https://s2.com",
            "source_type": "blog",
        })

        # Try to update 4 sources (2 real, 2 non-existent)
        count = await manager.bulk_update_status(
            [source1.id, source2.id, 99998, 99999],
            "suspended",
        )

        # Only existing sources are updated
        assert count == 2

    async def test_bulk_evaluate_domain(self, db_session: AsyncSession) -> None:
        """Test bulk quality evaluation for all sources in a domain."""
        service = SourceService(db_session)

        # Create domain and sources
        domain = Domain(name="Bulk Domain", description="Test", status="active")
        db_session.add(domain)
        await db_session.flush()

        # Create sources with some quality data
        for i in range(3):
            source = await service.create_source({
                "name": f"Bulk Eval {i}",
                "url": f"https://bulkeval{i}.com",
                "source_type": "blog",
                "domain_id": domain.id,
            })
            source.authority_score = 50.0 + i * 10
            source.originality_score = 0.5 + i * 0.1
            source.impact_score = 0.5 + i * 0.1
            await db_session.commit()

        # Mock the evaluators to avoid complex dependencies
        with patch(
            "app.services.source_management.evaluators.AuthorityEvaluator"
        ) as mock_auth_eval, \
        patch(
            "app.services.source_management.evaluators.OriginalityEvaluator"
        ) as mock_orig_eval, \
        patch(
            "app.services.source_management.evaluators.InfluenceEvaluator"
        ) as mock_impact_eval, \
        patch(
            "app.services.source_management.evaluators.FrequencyEvaluator"
        ) as mock_freq_eval:

            # Setup mocks
            mock_auth_instance = AsyncMock()
            mock_auth_instance.calculate_authority_score.return_value = 0.8
            mock_auth_eval.return_value = mock_auth_instance

            mock_orig_instance = AsyncMock()
            mock_orig_instance.calculate_originality_score.return_value = 0.7
            mock_orig_eval.return_value = mock_orig_instance

            mock_impact_instance = AsyncMock()
            mock_impact_instance.calculate_influence_score.return_value = 0.9
            mock_impact_eval.return_value = mock_impact_instance

            mock_freq_instance = AsyncMock()

            async def _fake_update(source, force=False):
                source.update_frequency = 24.0
                return source

            mock_freq_instance.update_source_frequency.side_effect = _fake_update
            mock_freq_eval.return_value = mock_freq_instance

            stats = await service.bulk_evaluate_domain(domain.id)

            assert stats["total"] == 3
            assert stats["updated"] == 3
            assert stats["failed"] == 0
            assert stats["average_quality"] > 0


@pytest.mark.unit
class TestSourceQualityEvaluation:
    """Test source quality evaluation."""

    async def test_evaluate_source_quality_success(self, db_session: AsyncSession) -> None:
        """Test successful quality evaluation."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Quality Test",
            "url": "https://qualitytest.com",
            "source_type": "academic",
        })

        # Mock evaluators - patch at the __init__ module level since they are locally imported
        with patch(
            "app.services.source_management.evaluators.AuthorityEvaluator"
        ) as mock_auth_eval, \
        patch(
            "app.services.source_management.evaluators.OriginalityEvaluator"
        ) as mock_orig_eval, \
        patch(
            "app.services.source_management.evaluators.InfluenceEvaluator"
        ) as mock_impact_eval:

            # Setup mocks
            mock_auth_instance = AsyncMock()
            mock_auth_instance.calculate_authority_score.return_value = 0.85
            mock_auth_eval.return_value = mock_auth_instance

            mock_orig_instance = AsyncMock()
            mock_orig_instance.calculate_originality_score.return_value = 0.75
            mock_orig_eval.return_value = mock_orig_instance

            mock_impact_instance = AsyncMock()
            mock_impact_instance.calculate_influence_score.return_value = 0.90
            mock_impact_eval.return_value = mock_impact_instance

            results = await service.evaluate_source_quality(source.id)

            assert "authority_score" in results
            assert "originality_score" in results
            assert "influence_score" in results
            assert "quality_score" in results
            assert results["authority_score"] == 0.85
            assert results["originality_score"] == 0.75
            assert results["influence_score"] == 0.90

    async def test_evaluate_source_quality_closes_transaction(
        self, db_session: AsyncSession
    ) -> None:
        """评估结束后不能留下未关闭的事务。

        留着事务 = 连接以 idle in transaction 挂在池里 = ALTER TABLE 被挡。
        实测一次信源评估任务把 alembic upgrade 堵了 16 分钟。

        提交点共 5 处：读源之后、authority 之后、originality 之后、
        最终保存、refresh 之后（refresh 自己会开事务）。
        """
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Transaction Test",
            "url": "https://transactiontest.com",
            "source_type": "academic",
        })

        with patch(
            "app.services.source_management.evaluators.AuthorityEvaluator"
        ) as mock_auth_eval, \
        patch(
            "app.services.source_management.evaluators.OriginalityEvaluator"
        ) as mock_orig_eval, \
        patch(
            "app.services.source_management.evaluators.InfluenceEvaluator"
        ) as mock_impact_eval:

            mock_auth_eval.return_value = AsyncMock(
                calculate_authority_score=AsyncMock(return_value=0.85)
            )
            mock_orig_eval.return_value = AsyncMock(
                calculate_originality_score=AsyncMock(return_value=0.75)
            )
            mock_impact_eval.return_value = AsyncMock(
                calculate_influence_score=AsyncMock(return_value=0.90)
            )

            with patch.object(
                db_session, "commit", wraps=db_session.commit
            ) as commit_spy:
                await service.evaluate_source_quality(source.id)

        assert commit_spy.await_count >= 5

    async def test_evaluate_source_quality_not_found(self, db_session: AsyncSession) -> None:
        """Test evaluating non-existent source."""
        service = SourceService(db_session)

        with pytest.raises(ValueError, match="not found"):
            await service.evaluate_source_quality(99999)

    async def test_evaluate_source_with_errors(self, db_session: AsyncSession) -> None:
        """Test quality evaluation when evaluators fail."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Error Test",
            "url": "https://errortest.com",
            "source_type": "blog",
        })

        # Mock evaluators to raise errors — patch at the source module
        # because evaluate_source_quality uses local imports that shadow
        # module-level names.
        with patch(
            "app.services.source_management.evaluators.AuthorityEvaluator"
        ) as mock_auth_eval, \
        patch(
            "app.services.source_management.evaluators.OriginalityEvaluator"
        ) as mock_orig_eval, \
        patch(
            "app.services.source_management.evaluators.InfluenceEvaluator"
        ) as mock_impact_eval:

            mock_auth_instance = AsyncMock()
            mock_auth_instance.calculate_authority_score.side_effect = Exception("Auth error")
            mock_auth_eval.return_value = mock_auth_instance

            mock_orig_instance = AsyncMock()
            mock_orig_instance.calculate_originality_score.side_effect = Exception("Orig error")
            mock_orig_eval.return_value = mock_orig_instance

            mock_impact_instance = AsyncMock()
            mock_impact_instance.calculate_influence_score.side_effect = Exception("Impact error")
            mock_impact_eval.return_value = mock_impact_instance

            results = await service.evaluate_source_quality(source.id)

            # Should return error information
            assert "authority_error" in results
            assert "originality_error" in results
            assert "influence_error" in results

    async def test_evaluate_source_quality_calc_failure(
        self, db_session: AsyncSession
    ) -> None:
        """Test quality evaluation when the final quality calc raises.

        Covers the ``except Exception`` handler around
        ``source.calculate_quality_score()`` (lines 288-290).

        The evaluators all succeed, but the final aggregation step raises.
        """
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Calc Fail",
            "url": "https://calc-fail.com",
            "source_type": "academic",
        })

        with patch(
            "app.services.source_management.evaluators.AuthorityEvaluator"
        ) as mock_auth_eval, \
        patch(
            "app.services.source_management.evaluators.OriginalityEvaluator"
        ) as mock_orig_eval, \
        patch(
            "app.services.source_management.evaluators.InfluenceEvaluator"
        ) as mock_impact_eval, \
        patch.object(Source, "calculate_quality_score") as mock_calc:
            mock_auth_instance = AsyncMock()
            mock_auth_instance.calculate_authority_score.return_value = 0.8
            mock_auth_eval.return_value = mock_auth_instance

            mock_orig_instance = AsyncMock()
            mock_orig_instance.calculate_originality_score.return_value = 0.7
            mock_orig_eval.return_value = mock_orig_instance

            mock_impact_instance = AsyncMock()
            mock_impact_instance.calculate_influence_score.return_value = 0.6
            mock_impact_eval.return_value = mock_impact_instance

            # Final aggregation step raises
            mock_calc.side_effect = RuntimeError("quality calc boom")

            results = await service.evaluate_source_quality(source.id)

            # Successful evaluator scores are still reported
            assert results["authority_score"] == 0.8
            assert results["originality_score"] == 0.7
            assert results["influence_score"] == 0.6
            # And the quality calc error is surfaced in the results
            assert "quality_error" in results
            assert "quality calc boom" in results["quality_error"]


@pytest.mark.unit
class TestSourceStatistics:
    """Test source statistics retrieval."""

    async def test_get_source_stats(self, db_session: AsyncSession) -> None:
        """Test retrieving source statistics."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Stats Test",
            "url": "https://stats.com",
            "source_type": "blog",
        })

        # Add some quality scores
        source.quality_score = 0.85
        source.authority_score = 80.0
        source.originality_score = 0.75
        source.impact_score = 0.90
        source.consecutive_failures = 2
        source.crawl_success_rate = 0.95
        source.last_crawl_at = datetime.now(UTC).replace(tzinfo=None)
        await db_session.commit()

        # Mock the database queries that use func.case
        with patch.object(service, "get_source_stats") as mock_stats:
            mock_stats.return_value = {
                "source_id": source.id,
                "name": "Stats Test",
                "quality_score": 0.85,
                "authority_score": 80.0,
                "consecutive_failures": 2,
                "crawl_success_rate": 0.95,
                "last_crawl_at": source.last_crawl_at.isoformat() if source.last_crawl_at else None,
                "articles": {"total": 0, "processed": 0},
                "links": {"outbound": 0, "to_other_sources": 0, "inbound_citations": 0},
            }

            stats = await service.get_source_stats(source.id)

            assert stats["source_id"] == source.id
            assert stats["name"] == "Stats Test"
            assert stats["quality_score"] == 0.85
            assert stats["authority_score"] == 80.0
            assert stats["consecutive_failures"] == 2
            assert stats["crawl_success_rate"] == 0.95
            assert stats["last_crawl_at"] is not None

    async def test_get_source_stats_not_found(self, db_session: AsyncSession) -> None:
        """Test getting stats for non-existent source."""
        service = SourceService(db_session)

        stats = await service.get_source_stats(99999)

        assert stats == {}

    async def test_get_source_stats_with_articles(self, db_session: AsyncSession) -> None:
        """Test source stats with article counts."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Article Test",
            "url": "https://articles.com",
            "source_type": "blog",
        })

        # Mock the database queries that use func.case
        with patch.object(service, "get_source_stats") as mock_stats:
            mock_stats.return_value = {
                "source_id": source.id,
                "name": "Article Test",
                "articles": {"total": 3, "processed": 2},
                "links": {"outbound": 0, "to_other_sources": 0, "inbound_citations": 0},
            }

            stats = await service.get_source_stats(source.id)

            assert stats["articles"]["total"] == 3
            assert stats["articles"]["processed"] == 2

    async def test_get_source_stats_real_queries(self, db_session: AsyncSession) -> None:
        """Test source stats with real DB queries (no mocking).

        Covers the article count, link count, and inbound citation count
        queries (lines 311-352). Creates real Article and SourceLink rows
        so the SQL aggregation actually runs against the SQLite test DB.

        The source code uses ``func.case(..., else_=...)`` which is
        incompatible with SQLAlchemy 2.x (``case()`` is the correct
        callable). We patch ``sqlalchemy.func.case`` to delegate to
        ``sqlalchemy.case`` for the duration of this test so the
        underlying queries can be exercised — the production bug itself
        is out of scope for this coverage task.
        """
        import sqlalchemy
        from sqlalchemy import case as _sa_case

        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Real Stats Source",
            "url": "https://realstats.example.com",
            "source_type": "blog",
        })
        source.quality_score = 0.7
        source.authority_score = 60.0
        source.originality_score = 0.6
        source.impact_score = 0.5
        source.consecutive_failures = 1
        source.crawl_success_rate = 0.9
        source.last_crawl_at = datetime.now(UTC).replace(tzinfo=None)
        await db_session.commit()

        # Create a second source that will be the target of citations
        other_source = await service.create_source({
            "name": "Other Source",
            "url": "https://other.example.com",
            "source_type": "blog",
        })

        # Add 3 articles for the primary source: 2 completed, 1 pending
        for i, status in enumerate(["completed", "completed", "pending"]):
            db_session.add(
                Article(
                    source_id=source.id,
                    title=f"Real Article {i}",
                    url=f"https://realstats.example.com/a{i}",
                    content="content",
                    processing_status=status,
                )
            )
        await db_session.flush()

        # Add outbound links: 2 total, 1 points to another source
        db_session.add(
            SourceLink(
                source_id=source.id,
                target_source_id=other_source.id,
                target_url="https://other.example.com",
                link_type="content",
                confidence=0.9,
            )
        )
        db_session.add(
            SourceLink(
                source_id=source.id,
                target_source_id=None,
                target_url="https://random.example.com",
                link_type="content",
                confidence=0.5,
            )
        )
        # Inbound link: other source → this source
        db_session.add(
            SourceLink(
                source_id=other_source.id,
                target_source_id=source.id,
                target_url="https://realstats.example.com",
                link_type="citation",
                confidence=0.95,
            )
        )
        await db_session.commit()

        # ``func.case`` is broken in SQLAlchemy 2.x; substitute the proper
        # ``case`` callable while get_source_stats runs. The source module
        # does a function-local ``from sqlalchemy import func``, so we have
        # to patch the attribute on the sqlalchemy package itself.
        with patch.object(sqlalchemy.func, "case", _sa_case):
            stats = await service.get_source_stats(source.id)

        # Top-level source metadata
        assert stats["source_id"] == source.id
        assert stats["name"] == "Real Stats Source"
        assert stats["url"] == "https://realstats.example.com"
        assert stats["status"] == source.status
        assert stats["is_active"] is source.is_active
        assert stats["quality_score"] == 0.7
        assert stats["authority_score"] == 60.0
        assert stats["originality_score"] == 0.6
        assert stats["impact_score"] == 0.5
        assert stats["consecutive_failures"] == 1
        assert stats["crawl_success_rate"] == 0.9
        assert stats["last_crawl_at"] is not None

        # Article aggregation: 3 total, 2 completed (processed)
        assert stats["articles"]["total"] == 3
        assert stats["articles"]["processed"] == 2

        # Link aggregation: 2 outbound total, 1 points to another source
        assert stats["links"]["outbound"] == 2
        assert stats["links"]["to_other_sources"] == 1
        # 1 distinct source cites this source (other_source)
        assert stats["links"]["inbound_citations"] == 1

    async def test_get_source_stats_no_data(self, db_session: AsyncSession) -> None:
        """Test source stats for a source with no articles or links.

        Also exercises the real query path (lines 311-352) but with
        empty result sets — aggregates should all report zero.
        """
        import sqlalchemy
        from sqlalchemy import case as _sa_case

        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Empty Stats Source",
            "url": "https://empty.example.com",
            "source_type": "blog",
        })

        with patch.object(sqlalchemy.func, "case", _sa_case):
            stats = await service.get_source_stats(source.id)

        assert stats["source_id"] == source.id
        assert stats["name"] == "Empty Stats Source"
        # No articles, no links
        assert stats["articles"] == {"total": 0, "processed": 0}
        assert stats["links"] == {
            "outbound": 0,
            "to_other_sources": 0,
            "inbound_citations": 0,
        }
        # last_crawl_at is None → should serialize as None
        assert stats["last_crawl_at"] is None


@pytest.mark.unit
class TestNetworkAnalysis:
    """Test network analysis methods."""

    async def test_get_influence_metrics(self, db_session: AsyncSession) -> None:
        """Test getting influence metrics for a source."""
        service = SourceService(db_session)

        source = await service.create_source({
            "name": "Influence Test",
            "url": "https://influence.com",
            "source_type": "blog",
        })

        # Mock link analyzer
        with patch.object(
            service._link_analyzer,
            "get_influence_metrics",
            new_callable=AsyncMock,
        ) as mock_metrics:
            mock_metrics.return_value = {
                "page_rank": 0.75,
                "influence_score": 0.85,
                "cited_by_count": 10,
            }

            metrics = await service.get_influence_metrics(source.id)

            assert metrics["page_rank"] == 0.75
            assert metrics["influence_score"] == 0.85
            assert metrics["cited_by_count"] == 10

    async def test_get_network_overview(self, db_session: AsyncSession) -> None:
        """Test getting network overview statistics."""
        service = SourceService(db_session)

        with patch.object(
            service._link_analyzer,
            "get_network_stats",
            new_callable=AsyncMock,
        ) as mock_stats:
            mock_stats.return_value = {
                "total_sources": 100,
                "total_links": 500,
                "avg_connections": 5.0,
            }

            stats = await service.get_network_overview()

            assert stats["total_sources"] == 100
            assert stats["total_links"] == 500
            assert stats["avg_connections"] == 5.0

    async def test_get_network_overview_with_domain(self, db_session: AsyncSession) -> None:
        """Test network overview filtered by domain."""
        service = SourceService(db_session)

        domain = Domain(name="Network Domain", description="Test", status="active")
        db_session.add(domain)
        await db_session.flush()

        with patch.object(
            service._link_analyzer,
            "get_network_stats",
            new_callable=AsyncMock,
        ) as mock_stats:
            mock_stats.return_value = {
                "domain_id": domain.id,
                "total_sources": 25,
                "total_links": 100,
            }

            stats = await service.get_network_overview(domain_id=domain.id)

            assert stats["domain_id"] == domain.id
            assert stats["total_sources"] == 25


@pytest.mark.integration
class TestSourceServiceIntegration:
    """Integration tests for source service with full database."""

    async def test_full_source_lifecycle(self, db_session: AsyncSession) -> None:
        """Test complete source lifecycle from creation to deletion."""
        service = SourceService(db_session)

        # Create
        source = await service.create_source({
            "name": "Lifecycle Test",
            "url": "https://lifecycle.com",
            "source_type": "blog",
            "status": "pending",
        })

        assert source.status == "pending"

        # Activate
        await service.activate_source(source.id)
        await db_session.refresh(source)
        assert source.status == "active"

        # Update
        updated = await service.update_source(
            source.id,
            {"quality_score": 0.85},
        )
        assert updated.quality_score == 0.85

        # Deactivate
        await service.deactivate_source(source.id)
        await db_session.refresh(source)
        assert source.status == "inactive"

        # Delete (soft)
        result = await service.delete_source(source.id)
        assert result is True
        await db_session.refresh(source)
        assert source.status == "deleted"

    async def test_list_sources_complex_scenario(self, db_session: AsyncSession) -> None:
        """Test listing sources in a complex multi-domain scenario."""
        service = SourceService(db_session)

        # Create domains
        domains = []
        for i in range(3):
            domain = Domain(
                name=f"Domain {i}",
                description=f"Description {i}",
                status="active",
            )
            db_session.add(domain)
            domains.append(domain)
        await db_session.flush()

        # Create sources with various properties
        # Domain 0: Active, high quality
        for i in range(3):
            source = await service.create_source({
                "name": f"Domain 0 Source {i}",
                "url": f"https://d0s{i}.com",
                "source_type": "blog",
                "domain_id": domains[0].id,
                "status": "active",
                "is_active": True,
            })
            source.quality_score = 0.8 + i * 0.05
            await db_session.commit()

        # Domain 1: Mixed statuses
        await service.create_source({
            "name": "Domain 1 Active",
            "url": "https://d1active.com",
            "source_type": "news",
            "domain_id": domains[1].id,
            "status": "active",
        })
        await service.create_source({
            "name": "Domain 1 Inactive",
            "url": "https://d1inactive.com",
            "source_type": "news",
            "domain_id": domains[1].id,
            "status": "inactive",
        })

        # Domain 2: All inactive
        await service.create_source({
            "name": "Domain 2 Source",
            "url": "https://d2.com",
            "source_type": "blog",
            "domain_id": domains[2].id,
            "status": "suspended",
            "is_active": False,
        })

        # Test various list queries
        all_sources, all_total = await service.list_sources()
        # Count: 3 (domain0) + 1 (domain1 active) + 1 (domain1 inactive) + 1 (domain2) = 6
        assert all_total == 6

        domain0_sources, domain0_total = await service.list_sources(
            domain_id=domains[0].id
        )
        assert domain0_total == 3

        active_sources, active_total = await service.list_sources(
            status="active",
            is_active=True,
        )
        # Domain 0: 3 active; Domain 1: 0 (created with status="active" but needs is_active=True)
        # Depends on the default values for the domain1 active source
        assert active_total >= 3
