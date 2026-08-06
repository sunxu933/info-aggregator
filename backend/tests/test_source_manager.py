"""
Tests for SourceManager CRUD operations.

Covers all public methods of SourceManager with mocked AsyncSession.
Uses plain MagicMock for Source-like objects to avoid SQLAlchemy
instrumentation issues and spec-related attribute restrictions.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.source_management.manager import SourceManager


def _make_source(
    id: int = 1,
    name: str = "Test Source",
    url: str = "https://example.com",
    rss_url: str | None = None,
    source_type: str = "rss",
    domain_id: int | None = None,
    is_active: bool = True,
    status: str = "active",
    quality_score: float | None = None,
    authority_score: float | None = None,
    originality_score: float | None = None,
    impact_score: float | None = None,
    consecutive_failures: int = 0,
    crawl_success_rate: float = 0.0,
) -> MagicMock:
    """Create a mock Source-like object with sensible defaults for testing.

    Uses a plain MagicMock (no spec) so that setattr works freely for
    attributes like updated_at that come from mixins. The mock has
    is_healthy configured to replicate Source.is_healthy logic.
    """
    source = MagicMock()
    source.id = id
    source.name = name
    source.url = url
    source.rss_url = rss_url
    source.source_type = source_type
    source.domain_id = domain_id
    source.is_active = is_active
    source.status = status
    source.quality_score = quality_score
    source.authority_score = authority_score
    source.originality_score = originality_score
    source.impact_score = impact_score
    source.consecutive_failures = consecutive_failures
    source.crawl_success_rate = crawl_success_rate
    source.discovery_method = None
    source.discovery_metadata = None
    source.discovery_confidence = None
    source.updated_at = None
    source.last_fetch_at = None
    source.last_crawl_at = None
    source.authority_samples = 0
    source.authority_confidence = None
    source.update_frequency = None
    source.update_frequency_confidence = None
    source.originality_confidence = None
    source.impact_confidence = None
    # is_healthy mirrors Source.is_healthy logic
    source.is_healthy = MagicMock(
        return_value=is_active and status == "active" and consecutive_failures < 5
    )
    source.record_crawl_result = MagicMock()
    source.calculate_quality_score = MagicMock(return_value=0.0)
    return source


def _make_mock_result(
    scalar_one_or_none=None,
    scalars_all=None,
    rowcount=0,
    all_rows=None,
):
    """Create a mock SQLAlchemy result object.

    The result itself is a synchronous mock because session.execute()
    returns a coroutine that, once awaited, yields a synchronous result.
    All chain methods (scalar_one_or_none, scalars, all, etc.) are
    synchronous on the real SQLAlchemy Result object.
    """
    result = MagicMock()
    result.scalar_one_or_none.return_value = scalar_one_or_none
    mock_scalars = MagicMock()
    mock_scalars.all.return_value = scalars_all if scalars_all is not None else []
    result.scalars.return_value = mock_scalars
    result.rowcount = rowcount
    result.all.return_value = all_rows if all_rows is not None else []
    return result


@pytest.fixture
def mock_session() -> AsyncMock:
    """Provide a mocked AsyncSession."""
    session = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.execute = AsyncMock()
    return session


@pytest.fixture
def manager(mock_session: AsyncMock) -> SourceManager:
    """Provide a SourceManager with mocked session."""
    return SourceManager(mock_session)


# ---------------------------------------------------------------------------
# add_source
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestAddSource:
    """Tests for SourceManager.add_source."""

    async def test_add_source_valid_data(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Adding a source with valid data creates and returns a Source."""
        mock_session.execute.return_value = _make_mock_result(scalar_one_or_none=None)

        source_data = {
            "name": "TechCrunch",
            "url": "https://techcrunch.com",
            "rss_url": "https://techcrunch.com/feed",
            "source_type": "blog",
            "domain_id": 5,
        }

        source = await manager.add_source(source_data)

        assert source.name == "TechCrunch"
        assert source.url == "https://techcrunch.com"
        assert source.rss_url == "https://techcrunch.com/feed"
        assert source.source_type == "blog"
        assert source.domain_id == 5
        mock_session.add.assert_called_once_with(source)
        mock_session.flush.assert_awaited_once()

    async def test_add_source_missing_name(self, manager: SourceManager) -> None:
        """Adding a source without 'name' raises ValueError."""
        source_data = {"url": "https://example.com"}

        with pytest.raises(ValueError, match="Missing required fields"):
            await manager.add_source(source_data)

    async def test_add_source_missing_url(self, manager: SourceManager) -> None:
        """Adding a source without 'url' raises ValueError."""
        source_data = {"name": "No URL Source"}

        with pytest.raises(ValueError, match="Missing required fields"):
            await manager.add_source(source_data)

    async def test_add_source_missing_both_required(self, manager: SourceManager) -> None:
        """Adding a source without name or url raises ValueError listing both."""
        with pytest.raises(ValueError, match="Missing required fields"):
            await manager.add_source({})

    async def test_add_source_invalid_url_no_scheme(self, manager: SourceManager) -> None:
        """Adding a source with a URL lacking http(s):// raises ValueError."""
        source_data = {"name": "Bad URL", "url": "ftp://example.com"}

        with pytest.raises(ValueError, match="Invalid URL format"):
            await manager.add_source(source_data)

    async def test_add_source_invalid_url_bare_domain(self, manager: SourceManager) -> None:
        """Adding a source with a bare domain (no scheme) raises ValueError."""
        source_data = {"name": "Bare Domain", "url": "example.com"}

        with pytest.raises(ValueError, match="Invalid URL format"):
            await manager.add_source(source_data)

    async def test_add_source_duplicate_url(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Adding a source with a URL that already exists raises ValueError."""
        existing = _make_source(url="https://duplicate.com")
        mock_session.execute.return_value = _make_mock_result(scalar_one_or_none=existing)

        source_data = {"name": "Duplicate", "url": "https://duplicate.com"}

        with pytest.raises(ValueError, match="already exists"):
            await manager.add_source(source_data)

    async def test_add_source_defaults(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Adding a source with only required fields uses sensible defaults."""
        mock_session.execute.return_value = _make_mock_result(scalar_one_or_none=None)

        source_data = {"name": "Minimal", "url": "https://minimal.com"}

        source = await manager.add_source(source_data)

        assert source.source_type == "rss"
        assert source.is_active is True
        assert source.status == "active"
        assert source.rss_url is None
        assert source.domain_id is None
        assert source.discovery_method is None

    async def test_add_source_with_all_optional_fields(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Adding a source with all optional fields populates them correctly."""
        mock_session.execute.return_value = _make_mock_result(scalar_one_or_none=None)

        source_data = {
            "name": "Full Source",
            "url": "https://full.com",
            "rss_url": "https://full.com/feed",
            "source_type": "blog",
            "domain_id": 7,
            "discovery_method": "search",
            "discovery_metadata": {"query": "test"},
            "discovery_confidence": 0.9,
            "status": "suspended",
            "is_active": False,
        }

        source = await manager.add_source(source_data)

        assert source.name == "Full Source"
        assert source.url == "https://full.com"
        assert source.rss_url == "https://full.com/feed"
        assert source.source_type == "blog"
        assert source.domain_id == 7
        assert source.discovery_method == "search"
        assert source.discovery_metadata == {"query": "test"}
        assert source.discovery_confidence == 0.9
        assert source.status == "suspended"
        assert source.is_active is False


# ---------------------------------------------------------------------------
# update_source
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestUpdateSource:
    """Tests for SourceManager.update_source."""

    async def test_update_source_found(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Updating an existing source modifies its fields and returns it."""
        source = _make_source(name="Old Name", status="active")

        with patch.object(manager, "get_by_id", return_value=source):
            updated = await manager.update_source(1, {"name": "New Name", "status": "inactive"})

        assert updated.name == "New Name"
        assert updated.status == "inactive"
        assert updated.updated_at is not None
        mock_session.flush.assert_awaited_once()

    async def test_update_source_not_found(self, manager: SourceManager) -> None:
        """Updating a non-existent source raises ValueError."""
        with patch.object(manager, "get_by_id", return_value=None), pytest.raises(
            ValueError, match="not found"
        ):
            await manager.update_source(999, {"name": "Ghost"})

    async def test_update_source_invalid_field_warning(
        self, manager: SourceManager
    ) -> None:
        """Updating with an invalid field logs a warning but does not crash."""
        # MagicMock returns MagicMock for any attribute access, so hasattr
        # always returns True. We need to make hasattr return False for
        # the invalid field by using a real Source spec or by adjusting
        # the mock. Use spec to restrict attributes.
        from app.models.source import Source
        source_with_spec = MagicMock(spec=Source)
        source_with_spec.name = "Test"
        source_with_spec.url = "https://example.com"
        source_with_spec.status = "active"
        source_with_spec.updated_at = None

        with patch.object(
            manager, "get_by_id", return_value=source_with_spec
        ), patch.object(manager, "_logger") as mock_logger:
            updated = await manager.update_source(1, {"nonexistent_field": "value"})

            mock_logger.warning.assert_called_once()
            assert "Invalid field" in mock_logger.warning.call_args[0][0]

        # The source should still be returned; the invalid field is simply skipped
        assert updated is source_with_spec

    async def test_update_source_no_changes(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Updating with values identical to current ones does not record changes."""
        source = _make_source(name="Same Name", status="active")

        with patch.object(
            manager, "get_by_id", return_value=source
        ), patch.object(manager, "_logger") as mock_logger:
            updated = await manager.update_source(1, {"name": "Same Name"})

            # info should NOT be called because no actual changes occurred
            mock_logger.info.assert_not_called()

        assert updated.name == "Same Name"
        mock_session.flush.assert_awaited_once()

    async def test_update_source_with_valid_changes_logs_info(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Updating with actual field changes logs the changes."""
        source = _make_source(name="Old Name", status="active")

        with patch.object(
            manager, "get_by_id", return_value=source
        ), patch.object(manager, "_logger") as mock_logger:
            updated = await manager.update_source(
                1, {"name": "New Name", "status": "inactive"}
            )

            # info should be called with change details
            mock_logger.info.assert_called_once()
            log_msg = mock_logger.info.call_args[0][0]
            assert "Updated source" in log_msg

        assert updated.name == "New Name"
        assert updated.status == "inactive"


# ---------------------------------------------------------------------------
# deactivate_source
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestDeactivateSource:
    """Tests for SourceManager.deactivate_source."""

    async def test_deactivate_source_success(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Deactivating an existing source returns True."""
        mock_result = _make_mock_result(rowcount=1)
        mock_session.execute.return_value = mock_result

        success = await manager.deactivate_source(1)

        assert success is True

    async def test_deactivate_source_not_found(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Deactivating a non-existent source returns False."""
        mock_result = _make_mock_result(rowcount=0)
        mock_session.execute.return_value = mock_result

        success = await manager.deactivate_source(999)

        assert success is False

    async def test_deactivate_source_logs_warning_on_failure(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Deactivating a non-existent source logs a warning."""
        mock_result = _make_mock_result(rowcount=0)
        mock_session.execute.return_value = mock_result

        with patch.object(manager, "_logger") as mock_logger:
            await manager.deactivate_source(999)

            mock_logger.warning.assert_called_once()
            assert "Failed to deactivate" in mock_logger.warning.call_args[0][0]


# ---------------------------------------------------------------------------
# get_by_id
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetById:
    """Tests for SourceManager.get_by_id."""

    async def test_get_by_id_found(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Getting an existing source by ID returns the Source."""
        source = _make_source(id=42, name="Found Source")
        mock_session.execute.return_value = _make_mock_result(scalar_one_or_none=source)

        result = await manager.get_by_id(42)

        assert result is not None
        assert result.id == 42
        assert result.name == "Found Source"

    async def test_get_by_id_not_found(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Getting a non-existent source by ID returns None."""
        mock_session.execute.return_value = _make_mock_result(scalar_one_or_none=None)

        result = await manager.get_by_id(999)

        assert result is None


# ---------------------------------------------------------------------------
# get_sources_by_domain
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetSourcesByDomain:
    """Tests for SourceManager.get_sources_by_domain."""

    async def test_get_sources_by_domain_default_status(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Getting sources by domain with default status='active' returns matching list."""
        sources = [_make_source(id=1), _make_source(id=2)]
        mock_session.execute.return_value = _make_mock_result(scalars_all=sources)

        result = await manager.get_sources_by_domain(domain_id=1)

        assert len(result) == 2

    async def test_get_sources_by_domain_with_is_active_filter(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Getting sources with is_active=True filter returns only active sources."""
        active_source = _make_source(id=1, is_active=True)
        mock_session.execute.return_value = _make_mock_result(scalars_all=[active_source])

        result = await manager.get_sources_by_domain(domain_id=1, is_active=True)

        assert len(result) == 1
        assert result[0].is_active is True

    async def test_get_sources_by_domain_with_limit(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Getting sources with a limit returns at most that many results."""
        sources = [_make_source(id=i) for i in range(5)]
        mock_session.execute.return_value = _make_mock_result(scalars_all=sources[:3])

        result = await manager.get_sources_by_domain(domain_id=1, limit=3)

        assert len(result) == 3

    async def test_get_sources_by_domain_no_status_filter(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Passing status=None omits the status filter."""
        sources = [
            _make_source(id=1, status="active"),
            _make_source(id=2, status="inactive"),
        ]
        mock_session.execute.return_value = _make_mock_result(scalars_all=sources)

        result = await manager.get_sources_by_domain(domain_id=1, status=None)

        assert len(result) == 2


# ---------------------------------------------------------------------------
# bulk_update_status
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestBulkUpdateStatus:
    """Tests for SourceManager.bulk_update_status."""

    async def test_bulk_update_status_success(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Bulk updating status for existing IDs returns the count updated."""
        mock_result = _make_mock_result(rowcount=3)
        mock_session.execute.return_value = mock_result

        count = await manager.bulk_update_status([1, 2, 3], "suspended")

        assert count == 3

    async def test_bulk_update_status_empty_list(self, manager: SourceManager) -> None:
        """Bulk updating with an empty list returns 0 without executing a query."""
        count = await manager.bulk_update_status([], "active")

        assert count == 0


# ---------------------------------------------------------------------------
# calculate_all_quality_scores
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestCalculateAllQualityScores:
    """Tests for SourceManager.calculate_all_quality_scores."""

    @patch("app.services.source_management.evaluators.InfluenceEvaluator")
    @patch("app.services.source_management.evaluators.OriginalityEvaluator")
    @patch("app.services.source_management.evaluators.AuthorityEvaluator")
    @patch("app.services.source_management.evaluators.FrequencyEvaluator")
    async def test_calculate_all_quality_scores_success(
        self,
        mock_frequency_cls: MagicMock,
        mock_authority_cls: MagicMock,
        mock_originality_cls: MagicMock,
        mock_influence_cls: MagicMock,
        manager: SourceManager,
        mock_session: AsyncMock,
    ) -> None:
        """Calculating quality scores returns correct stats for all sources."""
        source1 = _make_source(
            id=1,
            authority_score=None,
            originality_score=None,
            impact_score=None,
        )
        source2 = _make_source(
            id=2,
            authority_score=None,
            originality_score=None,
            impact_score=None,
        )

        with patch.object(
            manager, "get_sources_by_domain", return_value=[source1, source2]
        ):
            mock_auth = AsyncMock()
            mock_auth.calculate_authority_score.side_effect = [0.8, 0.6]
            mock_authority_cls.return_value = mock_auth

            mock_orig = AsyncMock()
            mock_orig.calculate_originality_score.side_effect = [0.7, 0.5]
            mock_originality_cls.return_value = mock_orig

            mock_infl = AsyncMock()
            mock_infl.calculate_influence_score.side_effect = [0.9, 0.4]
            mock_influence_cls.return_value = mock_infl

            mock_freq = AsyncMock()

            async def _fake_update(source, force=False):
                source.update_frequency = 24.0
                return source

            mock_freq.update_source_frequency.side_effect = _fake_update
            mock_frequency_cls.return_value = mock_freq

            source1.calculate_quality_score = MagicMock(return_value=0.82)
            source2.calculate_quality_score = MagicMock(return_value=0.52)

            stats = await manager.calculate_all_quality_scores(domain_id=1)

        assert stats["total"] == 2
        assert stats["updated"] == 2
        assert stats["failed"] == 0
        assert stats["average_quality"] == pytest.approx((0.82 + 0.52) / 2)

    @patch("app.services.source_management.evaluators.InfluenceEvaluator")
    @patch("app.services.source_management.evaluators.OriginalityEvaluator")
    @patch("app.services.source_management.evaluators.AuthorityEvaluator")
    @patch("app.services.source_management.evaluators.FrequencyEvaluator")
    async def test_calculate_all_quality_scores_failed_individual_source(
        self,
        mock_frequency_cls: MagicMock,
        mock_authority_cls: MagicMock,
        mock_originality_cls: MagicMock,
        mock_influence_cls: MagicMock,
        manager: SourceManager,
        mock_session: AsyncMock,
    ) -> None:
        """A source that raises during scoring is counted as failed but others proceed."""
        source_ok = _make_source(
            id=1, authority_score=None, originality_score=None, impact_score=None
        )
        source_bad = _make_source(
            id=2, authority_score=None, originality_score=None, impact_score=None
        )

        with patch.object(
            manager, "get_sources_by_domain", return_value=[source_ok, source_bad]
        ):
            mock_auth = AsyncMock()
            mock_auth.calculate_authority_score.side_effect = [0.8, RuntimeError("boom")]
            mock_authority_cls.return_value = mock_auth

            mock_orig = AsyncMock()
            mock_orig.calculate_originality_score.return_value = 0.7
            mock_originality_cls.return_value = mock_orig

            mock_infl = AsyncMock()
            mock_infl.calculate_influence_score.return_value = 0.9
            mock_influence_cls.return_value = mock_infl

            mock_freq = AsyncMock()

            async def _fake_update(source, force=False):
                source.update_frequency = 24.0
                return source

            mock_freq.update_source_frequency.side_effect = _fake_update
            mock_frequency_cls.return_value = mock_freq

            source_ok.calculate_quality_score = MagicMock(return_value=0.82)

            stats = await manager.calculate_all_quality_scores(domain_id=1)

        assert stats["total"] == 2
        assert stats["updated"] == 1
        assert stats["failed"] == 1
        assert stats["average_quality"] == pytest.approx(0.82)

    @patch("app.services.source_management.evaluators.InfluenceEvaluator")
    @patch("app.services.source_management.evaluators.OriginalityEvaluator")
    @patch("app.services.source_management.evaluators.AuthorityEvaluator")
    async def test_calculate_all_quality_scores_empty_domain(
        self,
        mock_authority_cls: MagicMock,
        mock_originality_cls: MagicMock,
        mock_influence_cls: MagicMock,
        manager: SourceManager,
        mock_session: AsyncMock,
    ) -> None:
        """Calculating scores for a domain with no sources returns zeroed stats."""
        with patch.object(manager, "get_sources_by_domain", return_value=[]):
            stats = await manager.calculate_all_quality_scores(domain_id=99)

        assert stats["total"] == 0
        assert stats["updated"] == 0
        assert stats["failed"] == 0
        assert stats["average_quality"] == 0.0


# ---------------------------------------------------------------------------
# get_healthy_sources
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetHealthySources:
    """Tests for SourceManager.get_healthy_sources."""

    async def test_get_healthy_sources_with_domain_filter(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Healthy sources filtered by domain_id returns only healthy ones."""
        healthy = _make_source(id=1, is_active=True, status="active", consecutive_failures=0)
        unhealthy = _make_source(
            id=2, is_active=True, status="active", consecutive_failures=10
        )

        mock_session.execute.return_value = _make_mock_result(
            scalars_all=[healthy, unhealthy]
        )

        result = await manager.get_healthy_sources(domain_id=1)

        assert len(result) == 1
        assert result[0].id == 1

    async def test_get_healthy_sources_without_domain_filter(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Healthy sources without domain filter returns all healthy sources."""
        healthy1 = _make_source(
            id=1, is_active=True, status="active", consecutive_failures=0
        )
        healthy2 = _make_source(
            id=2, is_active=True, status="active", consecutive_failures=2
        )

        mock_session.execute.return_value = _make_mock_result(
            scalars_all=[healthy1, healthy2]
        )

        result = await manager.get_healthy_sources(domain_id=None)

        assert len(result) == 2

    async def test_get_healthy_sources_excludes_inactive(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Sources with is_active=False are excluded by is_healthy()."""
        inactive = _make_source(
            id=1, is_active=False, status="active", consecutive_failures=0
        )

        mock_session.execute.return_value = _make_mock_result(scalars_all=[inactive])

        result = await manager.get_healthy_sources()

        assert len(result) == 0

    async def test_get_healthy_sources_excludes_suspended(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Sources with status != 'active' are excluded by is_healthy()."""
        suspended = _make_source(
            id=1, is_active=True, status="suspended", consecutive_failures=0
        )

        mock_session.execute.return_value = _make_mock_result(scalars_all=[suspended])

        result = await manager.get_healthy_sources()

        assert len(result) == 0

    async def test_get_healthy_sources_excludes_high_failures(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Sources with consecutive_failures >= 5 are excluded by is_healthy()."""
        failing = _make_source(
            id=1, is_active=True, status="active", consecutive_failures=5
        )

        mock_session.execute.return_value = _make_mock_result(scalars_all=[failing])

        result = await manager.get_healthy_sources()

        assert len(result) == 0


# ---------------------------------------------------------------------------
# record_fetch_attempt
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestRecordFetchAttempt:
    """Tests for SourceManager.record_fetch_attempt."""

    async def test_record_fetch_attempt_success(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Recording a successful fetch calls record_crawl_result and flushes."""
        source = _make_source(id=1, consecutive_failures=2, crawl_success_rate=0.5)

        with patch.object(manager, "get_by_id", return_value=source):
            await manager.record_fetch_attempt(source_id=1, success=True)

        source.record_crawl_result.assert_called_once_with(True)
        mock_session.flush.assert_awaited_once()

    async def test_record_fetch_attempt_source_not_found(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Recording a fetch for a non-existent source logs warning and returns early."""
        with patch.object(
            manager, "get_by_id", return_value=None
        ), patch.object(manager, "_logger") as mock_logger:
            await manager.record_fetch_attempt(source_id=999, success=True)

            mock_logger.warning.assert_called_once()

        # flush should NOT be called since source was not found
        mock_session.flush.assert_not_awaited()

    async def test_record_fetch_attempt_with_error_message(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Recording a failed fetch with an error message logs the error."""
        source = _make_source(id=1, consecutive_failures=0, crawl_success_rate=1.0)

        with patch.object(
            manager, "get_by_id", return_value=source
        ), patch.object(manager, "_logger") as mock_logger:
            await manager.record_fetch_attempt(
                source_id=1, success=False, error_message="Connection timeout"
            )

            mock_logger.debug.assert_called_once()
            assert "Connection timeout" in mock_logger.debug.call_args[0][0]

        source.record_crawl_result.assert_called_once_with(False)
        mock_session.flush.assert_awaited_once()


# ---------------------------------------------------------------------------
# get_sources_by_quality_range
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetSourcesByQualityRange:
    """Tests for SourceManager.get_sources_by_quality_range."""

    async def test_get_sources_by_quality_range_with_domain_filter(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Quality range query with domain_id returns filtered sources."""
        sources = [
            _make_source(id=1, quality_score=0.8),
            _make_source(id=2, quality_score=0.6),
        ]
        mock_session.execute.return_value = _make_mock_result(scalars_all=sources)

        result = await manager.get_sources_by_quality_range(
            min_quality=0.5, max_quality=1.0, domain_id=1
        )

        assert len(result) == 2

    async def test_get_sources_by_quality_range_with_limit(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Quality range query with limit returns at most that many sources."""
        sources = [_make_source(id=i, quality_score=0.5 + i * 0.1) for i in range(5)]
        mock_session.execute.return_value = _make_mock_result(scalars_all=sources[:2])

        result = await manager.get_sources_by_quality_range(
            min_quality=0.0, max_quality=1.0, limit=2
        )

        assert len(result) == 2

    async def test_get_sources_by_quality_range_default_params(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Quality range query with default min/max returns all active sources in range."""
        sources = [_make_source(id=1, quality_score=0.5)]
        mock_session.execute.return_value = _make_mock_result(scalars_all=sources)

        result = await manager.get_sources_by_quality_range()

        assert len(result) == 1


# ---------------------------------------------------------------------------
# count_by_status
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestCountByStatus:
    """Tests for SourceManager.count_by_status."""

    async def test_count_by_status_with_domain_filter(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Counting by status with domain filter returns grouped counts."""
        mock_session.execute.return_value = _make_mock_result(
            all_rows=[("active", 10), ("inactive", 3), ("suspended", 1)]
        )

        result = await manager.count_by_status(domain_id=1)

        assert result == {"active": 10, "inactive": 3, "suspended": 1}

    async def test_count_by_status_without_domain_filter(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Counting by status without domain filter returns all counts."""
        mock_session.execute.return_value = _make_mock_result(
            all_rows=[("active", 50), ("inactive", 12)]
        )

        result = await manager.count_by_status(domain_id=None)

        assert result == {"active": 50, "inactive": 12}

    async def test_count_by_status_empty_result(
        self, manager: SourceManager, mock_session: AsyncMock
    ) -> None:
        """Counting by status with no sources returns an empty dict."""
        mock_session.execute.return_value = _make_mock_result(all_rows=[])

        result = await manager.count_by_status()

        assert result == {}
