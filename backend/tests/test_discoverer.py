"""
Tests for SourceDiscoverer, DiscoveryResult, and DiscoveryStats.

Covers initialization, discovery orchestration, validation, promotion,
cleanup, and all internal helper methods.
"""
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.source_discovery.discoverer import (
    DiscoveryResult,
    DiscoveryStats,
    SourceDiscoverer,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_SENTINEL = object()


def _make_mock_session() -> AsyncMock:
    """Create a mock AsyncSession with commonly used methods."""
    # commit/rollback: P0-2 事务边界改造后 discoverer 会按策略提交/回滚
    session = AsyncMock(spec=["execute", "add", "flush", "close", "commit", "rollback"])
    session.execute = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    # AsyncMock(spec=[列表]) 的子属性默认是 MagicMock, 必须显式赋 AsyncMock 才能 await
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    return session


def _make_mock_discovery(
    id: int = 1,
    url: str = "https://example.com",
    name: str = "Example",
    confidence: float = 0.7,
    rss_url: str | None = "https://example.com/rss",
    is_validated: bool = True,
    is_promoted: bool = False,
    domain_id: int | None = None,
    source_type: str = "rss",
    fetch_strategy: str = "rss",
    discovery_method: str = "seed",
    discovery_source: str | None = None,
    discovery_metadata: dict[str, Any] | None = None,
    quality_estimate: float | None = None,
    authority_estimate: float | None = None,
    domain_relevance: float | None = None,
    description: str | None = None,
    keywords: dict[str, Any] | None = None,
    language: str | None = None,
    promoted_source_id: int | None = None,
) -> MagicMock:
    """Create a mock SourceDiscovery object."""
    disc = MagicMock(spec=[
        "id", "url", "name", "confidence", "rss_url", "is_validated",
        "is_promoted", "domain_id", "source_type", "fetch_strategy",
        "discovery_method", "discovery_source", "discovery_metadata",
        "quality_estimate", "authority_estimate", "domain_relevance",
        "description", "keywords",
        "language", "promoted_source_id", "can_promote", "mark_promoted",
        "last_checked", "created_at",
    ])
    disc.id = id
    disc.url = url
    disc.name = name
    disc.confidence = confidence
    disc.rss_url = rss_url
    disc.is_validated = is_validated
    disc.is_promoted = is_promoted
    disc.domain_id = domain_id
    disc.source_type = source_type
    disc.fetch_strategy = fetch_strategy
    disc.discovery_method = discovery_method
    disc.discovery_source = discovery_source
    disc.discovery_metadata = discovery_metadata
    disc.quality_estimate = quality_estimate
    disc.authority_estimate = authority_estimate
    disc.domain_relevance = domain_relevance
    disc.description = description
    disc.keywords = keywords
    disc.language = language
    disc.promoted_source_id = promoted_source_id
    disc.can_promote = MagicMock(return_value=True)
    disc.mark_promoted = MagicMock()
    return disc


def _make_mock_source(
    id: int = 1,
    url: str = "https://example.com",
    name: str = "Example",
    domain_id: int | None = None,
) -> MagicMock:
    """Create a mock Source object."""
    source = MagicMock(spec=["id", "url", "name", "domain_id"])
    source.id = id
    source.url = url
    source.name = name
    source.domain_id = domain_id
    return source


def _make_mock_domain(
    id: int = 1,
    name: str = "Tech",
    description: str | None = "Technology domain",
    keywords: dict | None | object = _SENTINEL,
) -> MagicMock:
    """Create a mock Domain object."""
    domain = MagicMock(spec=["id", "name", "description", "keywords"])
    domain.id = id
    domain.name = name
    domain.description = description
    if keywords is _SENTINEL:
        domain.keywords = {"AI": 1.0, "ML": 0.8}
    else:
        domain.keywords = keywords
    return domain


def _make_discoverer_with_mock_strategies(
    session: AsyncMock | None = None,
    config: dict[str, Any] | None = None,
) -> SourceDiscoverer:
    """Create a SourceDiscoverer with mocked strategy objects."""
    session = session or _make_mock_session()
    with patch.object(SourceDiscoverer, "__init__", lambda _self, *_a, **_kw: None):
        discoverer = SourceDiscoverer.__new__(SourceDiscoverer)
    discoverer._session = session
    discoverer._config = config or {}
    discoverer._seed_strategy = AsyncMock()
    discoverer._link_strategy = AsyncMock()
    discoverer._rss_strategy = AsyncMock()
    discoverer._search_strategy = None
    discoverer._strategies = {
        "seed": discoverer._seed_strategy,
        "link_diffusion": discoverer._link_strategy,
        "rss_directory": discoverer._rss_strategy,
    }
    return discoverer


# ===========================================================================
# DiscoveryResult
# ===========================================================================


@pytest.mark.unit
class TestDiscoveryResultToDict:
    """Tests for DiscoveryResult.to_dict()."""

    def test_returns_all_fields_with_values(self) -> None:
        """Test to_dict includes all fields with explicit values."""
        result = DiscoveryResult(
            url="https://example.com",
            title="Example",
            description="A site",
            rss_url="https://example.com/rss",
            source_type="blog",
            discovery_method="seed",
            discovery_source="manual",
            confidence=0.9,
            quality_estimate=0.8,
            authority_estimate=75.0,
            keywords={"ai": 1.0},
            language="en",
            metadata={"extra": "data"},
        )
        d = result.to_dict()
        assert d["url"] == "https://example.com"
        assert d["title"] == "Example"
        assert d["description"] == "A site"
        assert d["rss_url"] == "https://example.com/rss"
        assert d["source_type"] == "blog"
        assert d["discovery_method"] == "seed"
        assert d["discovery_source"] == "manual"
        assert d["confidence"] == 0.9
        assert d["quality_estimate"] == 0.8
        assert d["authority_estimate"] == 75.0
        assert d["keywords"] == {"ai": 1.0}
        assert d["language"] == "en"
        assert d["metadata"] == {"extra": "data"}

    def test_defaults(self) -> None:
        """Test to_dict with default values."""
        result = DiscoveryResult(url="https://example.com")
        d = result.to_dict()
        assert d["title"] is None
        assert d["description"] is None
        assert d["rss_url"] is None
        assert d["source_type"] == "rss"
        assert d["discovery_method"] == "unknown"
        assert d["discovery_source"] is None
        assert d["confidence"] == 0.5
        assert d["quality_estimate"] is None
        assert d["authority_estimate"] is None
        assert d["keywords"] is None
        assert d["language"] is None
        assert d["metadata"] == {}

    def test_frozen_immutability(self) -> None:
        """Test DiscoveryResult is frozen and cannot be modified."""
        import dataclasses

        result = DiscoveryResult(url="https://example.com")
        with pytest.raises(dataclasses.FrozenInstanceError):
            result.url = "https://other.com"  # type: ignore[misc]


@pytest.mark.unit
class TestDiscoveryResultToSourceDiscoveryFields:
    """Tests for DiscoveryResult.to_source_discovery_fields()."""

    def test_name_uses_title_when_present(self) -> None:
        """Test name field uses title when available."""
        result = DiscoveryResult(url="https://example.com", title="My Site")
        fields = result.to_source_discovery_fields()
        assert fields["name"] == "My Site"

    def test_name_falls_back_to_url(self) -> None:
        """Test name field falls back to url when title is absent."""
        result = DiscoveryResult(url="https://example.com")
        fields = result.to_source_discovery_fields()
        assert fields["name"] == "https://example.com"

    def test_is_validated_true_with_rss(self) -> None:
        """Test is_validated is True when rss_url is present."""
        result = DiscoveryResult(
            url="https://example.com", rss_url="https://example.com/rss"
        )
        fields = result.to_source_discovery_fields()
        assert fields["is_validated"] is True

    def test_is_validated_false_without_rss(self) -> None:
        """Test is_validated is False when rss_url is absent."""
        result = DiscoveryResult(url="https://example.com")
        fields = result.to_source_discovery_fields()
        assert fields["is_validated"] is False

    def test_metadata_maps_to_discovery_metadata(self) -> None:
        """Test metadata field maps to discovery_metadata."""
        result = DiscoveryResult(
            url="https://example.com", metadata={"key": "value"}
        )
        fields = result.to_source_discovery_fields()
        assert fields["discovery_metadata"] == {"key": "value"}

    def test_last_checked_is_datetime(self) -> None:
        """Test last_checked is set to current datetime."""
        result = DiscoveryResult(url="https://example.com")
        fields = result.to_source_discovery_fields()
        assert isinstance(fields["last_checked"], datetime)

    def test_all_fields_present(self) -> None:
        """Test all expected fields are present in output."""
        result = DiscoveryResult(url="https://example.com")
        fields = result.to_source_discovery_fields()
        expected_keys = {
            "name", "url", "rss_url", "fetch_strategy", "source_type",
            "discovery_method", "discovery_source", "confidence",
            "quality_estimate", "authority_estimate", "keywords", "language",
            "discovery_metadata", "is_validated", "last_checked",
        }
        assert set(fields.keys()) == expected_keys

    def test_empty_rss_url_string_is_not_validated(self) -> None:
        """Test is_validated is False when rss_url is empty string."""
        result = DiscoveryResult(url="https://example.com", rss_url="")
        fields = result.to_source_discovery_fields()
        assert fields["is_validated"] is False


# ===========================================================================
# DiscoveryStats
# ===========================================================================


@pytest.mark.unit
class TestDiscoveryStatsToDict:
    """Tests for DiscoveryStats.to_dict()."""

    def test_defaults(self) -> None:
        """Test default values are all zero/empty."""
        stats = DiscoveryStats()
        assert stats.total_processed == 0
        assert stats.new_discoveries == 0
        assert stats.updated_discoveries == 0
        assert stats.skipped_duplicates == 0
        assert stats.validation_failed == 0
        assert stats.errors == 0
        assert stats.strategy_counts == {}

    def test_to_dict_with_values(self) -> None:
        """Test to_dict returns all fields with explicit values."""
        stats = DiscoveryStats(
            total_processed=10,
            new_discoveries=5,
            updated_discoveries=2,
            skipped_duplicates=2,
            validation_failed=1,
            errors=0,
            strategy_counts={"seed": 5, "link_diffusion": 5},
        )
        d = stats.to_dict()
        assert d["total_processed"] == 10
        assert d["new_discoveries"] == 5
        assert d["updated_discoveries"] == 2
        assert d["skipped_duplicates"] == 2
        assert d["validation_failed"] == 1
        assert d["errors"] == 0
        assert d["strategy_counts"] == {"seed": 5, "link_diffusion": 5}

    def test_to_dict_defaults(self) -> None:
        """Test to_dict with default values."""
        stats = DiscoveryStats()
        d = stats.to_dict()
        assert d["total_processed"] == 0
        assert d["strategy_counts"] == {}

    def test_mutable_strategy_counts(self) -> None:
        """Test strategy_counts can be updated (DiscoveryStats is not frozen)."""
        stats = DiscoveryStats()
        stats.strategy_counts["seed"] = 3
        assert stats.strategy_counts["seed"] == 3


# ===========================================================================
# SourceDiscoverer.__init__
# ===========================================================================


@pytest.mark.unit
class TestSourceDiscovererInit:
    """Tests for SourceDiscoverer initialization."""

    @patch("app.services.source_discovery.discoverer.SearchSupplementStrategy")
    @patch("app.services.source_discovery.discoverer.RSSDirectoryStrategy")
    @patch("app.services.source_discovery.discoverer.LinkDiffusionStrategy")
    @patch("app.services.source_discovery.discoverer.SeedStrategy")
    def test_init_always_creates_search_strategy(
        self,
        mock_seed: MagicMock,
        mock_link: MagicMock,
        mock_rss: MagicMock,
        mock_search: MagicMock,
    ) -> None:
        """Test init always creates search strategy (Phase 2: Baidu needs no API key)."""
        session = _make_mock_session()
        discoverer = SourceDiscoverer(session=session, config={})
        assert discoverer._search_strategy is mock_search.return_value
        assert "search_supplement" in discoverer._strategies
        assert "seed" in discoverer._strategies
        assert "link_diffusion" in discoverer._strategies
        assert "rss_directory" in discoverer._strategies

    @patch("app.services.source_discovery.discoverer.SearchSupplementStrategy")
    @patch("app.services.source_discovery.discoverer.RSSDirectoryStrategy")
    @patch("app.services.source_discovery.discoverer.LinkDiffusionStrategy")
    @patch("app.services.source_discovery.discoverer.SeedStrategy")
    def test_init_with_search_config(
        self,
        mock_seed: MagicMock,
        mock_link: MagicMock,
        mock_rss: MagicMock,
        mock_search_cls: MagicMock,
    ) -> None:
        """Test init creates search strategy with config-overridden limits."""
        session = _make_mock_session()
        config = {"search_daily_limit": 25, "search_results_per_query": 4}
        mock_search_instance = MagicMock()
        mock_search_cls.return_value = mock_search_instance

        discoverer = SourceDiscoverer(session=session, config=config)
        assert discoverer._search_strategy is mock_search_instance
        assert "search_supplement" in discoverer._strategies

    @patch("app.services.source_discovery.discoverer.SearchSupplementStrategy")
    @patch("app.services.source_discovery.discoverer.RSSDirectoryStrategy")
    @patch("app.services.source_discovery.discoverer.LinkDiffusionStrategy")
    @patch("app.services.source_discovery.discoverer.SeedStrategy")
    def test_init_passes_daily_limit_and_results_per_query(
        self,
        mock_seed: MagicMock,
        mock_link: MagicMock,
        mock_rss: MagicMock,
        mock_search_cls: MagicMock,
    ) -> None:
        """Test init passes daily_limit and results_per_query to search strategy."""
        session = _make_mock_session()
        config = {
            "search_daily_limit": 50,
            "search_results_per_query": 5,
        }
        SourceDiscoverer(session=session, config=config)
        mock_search_cls.assert_called_once_with(
            session=session,
            daily_limit=50,
            results_per_query=5,
        )

    @patch("app.services.source_discovery.discoverer.SearchSupplementStrategy")
    @patch("app.services.source_discovery.discoverer.RSSDirectoryStrategy")
    @patch("app.services.source_discovery.discoverer.LinkDiffusionStrategy")
    @patch("app.services.source_discovery.discoverer.SeedStrategy")
    def test_init_with_none_config(
        self,
        mock_seed: MagicMock,
        mock_link: MagicMock,
        mock_rss: MagicMock,
        mock_search: MagicMock,
    ) -> None:
        """Test init with None config defaults to empty dict."""
        session = _make_mock_session()
        discoverer = SourceDiscoverer(session=session, config=None)
        assert discoverer._config == {}
        # Phase 2: search strategy is always created
        assert discoverer._search_strategy is not None

    @patch("app.services.source_discovery.discoverer.SearchSupplementStrategy")
    @patch("app.services.source_discovery.discoverer.RSSDirectoryStrategy")
    @patch("app.services.source_discovery.discoverer.LinkDiffusionStrategy")
    @patch("app.services.source_discovery.discoverer.SeedStrategy")
    def test_init_with_arbitrary_extra_config(
        self,
        mock_seed: MagicMock,
        mock_link: MagicMock,
        mock_rss: MagicMock,
        mock_search: MagicMock,
    ) -> None:
        """Test init ignores legacy/irrelevant config keys (Phase 2: no Google CSE)."""
        session = _make_mock_session()
        config = {"google_api_key": "key"}  # legacy key, no longer used
        discoverer = SourceDiscoverer(session=session, config=config)
        # Phase 2: Search strategy always created regardless of legacy keys
        assert discoverer._search_strategy is not None

    @patch("app.services.source_discovery.discoverer.SearchSupplementStrategy")
    @patch("app.services.source_discovery.discoverer.RSSDirectoryStrategy")
    @patch("app.services.source_discovery.discoverer.LinkDiffusionStrategy")
    @patch("app.services.source_discovery.discoverer.SeedStrategy")
    def test_init_default_search_params(
        self,
        mock_seed: MagicMock,
        mock_link: MagicMock,
        mock_rss: MagicMock,
        mock_search_cls: MagicMock,
    ) -> None:
        """Test init uses default daily_limit (100) and results_per_query (10)."""
        session = _make_mock_session()
        SourceDiscoverer(session=session, config={})
        mock_search_cls.assert_called_once_with(
            session=session,
            daily_limit=100,
            results_per_query=10,
        )

    @patch("app.services.source_discovery.discoverer.SearchSupplementStrategy")
    @patch("app.services.source_discovery.discoverer.RSSDirectoryStrategy")
    @patch("app.services.source_discovery.discoverer.LinkDiffusionStrategy")
    @patch("app.services.source_discovery.discoverer.SeedStrategy")
    def test_init_stores_session(
        self,
        mock_seed: MagicMock,
        mock_link: MagicMock,
        mock_rss: MagicMock,
        mock_search: MagicMock,
    ) -> None:
        """Test init stores the session reference."""
        session = _make_mock_session()
        discoverer = SourceDiscoverer(session=session, config={})
        assert discoverer._session is session

    @patch("app.services.source_discovery.discoverer.SearchSupplementStrategy")
    @patch("app.services.source_discovery.discoverer.RSSDirectoryStrategy")
    @patch("app.services.source_discovery.discoverer.LinkDiffusionStrategy")
    @patch("app.services.source_discovery.discoverer.SeedStrategy")
    def test_init_partial_search_keys_ignored(
        self,
        mock_seed: MagicMock,
        mock_link: MagicMock,
        mock_rss: MagicMock,
        mock_search: MagicMock,
    ) -> None:
        """Test init ignores partial legacy Google CSE keys (Phase 2: Baidu scrapes HTML)."""
        session = _make_mock_session()
        config = {"google_search_engine_id": "engine"}  # legacy key only
        discoverer = SourceDiscoverer(session=session, config=config)
        # Phase 2: Search strategy always created regardless of legacy keys
        assert discoverer._search_strategy is not None


# ===========================================================================
# SourceDiscoverer.discover
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererDiscover:
    """Tests for SourceDiscoverer.discover method."""

    async def test_discover_with_default_strategies(self) -> None:
        """Test discover uses DEFAULT_STRATEGIES when none specified.

        "rss_directory" and "seed" are frozen (they never produced a single
        discovery row in production), so they are no longer part of the
        default run.
        """
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(return_value=[])
        discoverer._link_strategy.discover = AsyncMock(return_value=[])
        discoverer._rss_strategy.discover = AsyncMock(return_value=[])

        await discoverer.discover()
        discoverer._link_strategy.discover.assert_called_once()
        discoverer._seed_strategy.discover.assert_not_called()
        discoverer._rss_strategy.discover.assert_not_called()

    async def test_discover_frozen_strategies_still_invokable(self) -> None:
        """Frozen strategies keep working when named explicitly."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(return_value=[])
        discoverer._rss_strategy.discover = AsyncMock(return_value=[])

        await discoverer.discover(strategies=["seed"])
        discoverer._seed_strategy.discover.assert_called_once()
        discoverer._link_strategy.discover.assert_not_called()
        discoverer._rss_strategy.discover.assert_not_called()

    async def test_default_strategies_exclude_frozen(self) -> None:
        """The frozen strategies are not part of the default schedule."""
        assert "seed" not in SourceDiscoverer.DEFAULT_STRATEGIES
        assert "rss_directory" not in SourceDiscoverer.DEFAULT_STRATEGIES
        assert set(SourceDiscoverer.FROZEN_STRATEGIES) == {"seed", "rss_directory"}

    async def test_discover_with_specified_strategies(self) -> None:
        """Test discover only runs specified strategies."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(return_value=[])

        await discoverer.discover(strategies=["seed"])
        discoverer._seed_strategy.discover.assert_called_once()
        discoverer._link_strategy.discover.assert_not_called()
        discoverer._rss_strategy.discover.assert_not_called()

    async def test_discover_no_valid_strategies(self) -> None:
        """Test discover with no matching strategies returns empty stats."""
        discoverer = _make_discoverer_with_mock_strategies()
        stats = await discoverer.discover(strategies=["nonexistent"])
        assert stats.total_processed == 0
        assert stats.new_discoveries == 0

    async def test_discover_with_domain_id(self) -> None:
        """Test discover passes domain_id to _get_domain_config."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(return_value=[])
        discoverer._get_domain_config = AsyncMock(return_value={})

        await discoverer.discover(domain_id=1)
        discoverer._get_domain_config.assert_called_once_with(1)

    async def test_discover_with_limit(self) -> None:
        """Test discover respects limit parameter."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoveries = [
            {"url": f"https://example{i}.com", "title": f"Site {i}"}
            for i in range(5)
        ]
        discoverer._seed_strategy.discover = AsyncMock(return_value=discoveries)
        discoverer._process_discovery = AsyncMock(return_value="new")

        stats = await discoverer.discover(strategies=["seed"], limit=2)
        assert discoverer._process_discovery.call_count == 2
        assert stats.total_processed == 2

    async def test_discover_stats_new(self) -> None:
        """Test discover counts new discoveries correctly."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(
            return_value=[{"url": "https://a.com"}]
        )
        discoverer._process_discovery = AsyncMock(return_value="new")

        stats = await discoverer.discover(strategies=["seed"])
        assert stats.new_discoveries == 1
        assert stats.total_processed == 1

    async def test_discover_stats_updated(self) -> None:
        """Test discover counts updated discoveries correctly."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(
            return_value=[{"url": "https://a.com"}]
        )
        discoverer._process_discovery = AsyncMock(return_value="updated")

        stats = await discoverer.discover(strategies=["seed"])
        assert stats.updated_discoveries == 1

    async def test_discover_stats_duplicate(self) -> None:
        """Test discover counts duplicate discoveries correctly."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(
            return_value=[{"url": "https://a.com"}]
        )
        discoverer._process_discovery = AsyncMock(return_value="duplicate")

        stats = await discoverer.discover(strategies=["seed"])
        assert stats.skipped_duplicates == 1

    async def test_discover_stats_failed(self) -> None:
        """Test discover counts failed discoveries correctly."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(
            return_value=[{"url": "https://a.com"}]
        )
        discoverer._process_discovery = AsyncMock(return_value="failed")

        stats = await discoverer.discover(strategies=["seed"])
        assert stats.validation_failed == 1

    async def test_discover_strategy_error_increments_errors(self) -> None:
        """Test discover increments errors when a strategy raises."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(
            side_effect=RuntimeError("API error")
        )
        discoverer._link_strategy.discover = AsyncMock(return_value=[])

        stats = await discoverer.discover(strategies=["seed", "link_diffusion"])
        assert stats.errors == 1
        assert stats.total_processed == 0

    async def test_discover_strategy_counts(self) -> None:
        """Test discover tracks per-strategy counts."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(
            return_value=[{"url": "https://a.com"}, {"url": "https://b.com"}]
        )
        discoverer._process_discovery = AsyncMock(return_value="new")

        stats = await discoverer.discover(strategies=["seed"])
        assert stats.strategy_counts["seed"] == 2

    async def test_discover_passes_kwargs_to_prepare(self) -> None:
        """Test discover passes kwargs through to _prepare_strategy_kwargs."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(return_value=[])
        discoverer._get_domain_config = AsyncMock(return_value={})

        await discoverer.discover(
            strategies=["seed"],
            discovered_by_id=42,
            limit=5,
        )
        discoverer._seed_strategy.discover.assert_called_once()

    async def test_discover_with_search_supplement_strategy(self) -> None:
        """Test discover runs search_supplement strategy when available."""
        discoverer = _make_discoverer_with_mock_strategies()
        search_mock = AsyncMock()
        search_mock.discover = AsyncMock(return_value=[])
        discoverer._search_strategy = search_mock
        discoverer._strategies["search_supplement"] = search_mock

        await discoverer.discover(strategies=["search_supplement"])
        search_mock.discover.assert_called_once()

    async def test_discover_limit_none_processes_all(self) -> None:
        """Test discover with no limit processes all discoveries."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoveries = [
            {"url": f"https://example{i}.com"} for i in range(10)
        ]
        discoverer._seed_strategy.discover = AsyncMock(return_value=discoveries)
        discoverer._process_discovery = AsyncMock(return_value="new")

        stats = await discoverer.discover(strategies=["seed"], limit=None)
        assert stats.total_processed == 10

    async def test_discover_multiple_strategies_error_continues(self) -> None:
        """Test discover continues with next strategy after error."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._seed_strategy.discover = AsyncMock(
            side_effect=RuntimeError("fail")
        )
        discoverer._link_strategy.discover = AsyncMock(
            return_value=[{"url": "https://a.com"}]
        )
        discoverer._process_discovery = AsyncMock(return_value="new")

        stats = await discoverer.discover(strategies=["seed", "link_diffusion"])
        assert stats.errors == 1
        assert stats.new_discoveries == 1


# ===========================================================================
# SourceDiscoverer.validate_and_store
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererValidateAndStore:
    """Tests for SourceDiscoverer.validate_and_store method."""

    async def test_below_confidence_threshold(self) -> None:
        """Test results below MIN_CONFIDENCE are rejected."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = DiscoveryResult(url="https://low.com", confidence=0.1)
        stats = await discoverer.validate_and_store([result])
        assert stats.validation_failed == 1
        assert stats.new_discoveries == 0

    async def test_at_exact_min_confidence(self) -> None:
        """Test result at exactly MIN_CONFIDENCE is not rejected."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._find_existing_discovery = AsyncMock(return_value=None)
        discoverer._create_discovery = AsyncMock()

        result = DiscoveryResult(
            url="https://exact.com", confidence=SourceDiscoverer.MIN_CONFIDENCE
        )
        stats = await discoverer.validate_and_store([result])
        assert stats.validation_failed == 0
        assert stats.new_discoveries == 1

    async def test_existing_discovery_update(self) -> None:
        """Test existing discovery with higher new confidence is updated."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.5)
        discoverer._find_existing_discovery = AsyncMock(return_value=existing)
        discoverer._update_discovery = AsyncMock()

        result = DiscoveryResult(url="https://example.com", confidence=0.8)
        stats = await discoverer.validate_and_store([result])
        assert stats.updated_discoveries == 1
        discoverer._update_discovery.assert_called_once()

    async def test_existing_discovery_duplicate(self) -> None:
        """Test existing discovery with lower new confidence is skipped."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.9)
        discoverer._find_existing_discovery = AsyncMock(return_value=existing)

        result = DiscoveryResult(url="https://example.com", confidence=0.6)
        stats = await discoverer.validate_and_store([result])
        assert stats.skipped_duplicates == 1
        assert stats.updated_discoveries == 0

    async def test_existing_discovery_equal_confidence_is_duplicate(self) -> None:
        """Test existing discovery with equal confidence is skipped as duplicate."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.7)
        discoverer._find_existing_discovery = AsyncMock(return_value=existing)

        result = DiscoveryResult(url="https://example.com", confidence=0.7)
        stats = await discoverer.validate_and_store([result])
        assert stats.skipped_duplicates == 1
        assert stats.updated_discoveries == 0

    async def test_new_discovery(self) -> None:
        """Test new discovery is created when no existing found."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._find_existing_discovery = AsyncMock(return_value=None)
        discoverer._create_discovery = AsyncMock()

        result = DiscoveryResult(url="https://new.com", confidence=0.7)
        stats = await discoverer.validate_and_store([result])
        assert stats.new_discoveries == 1
        discoverer._create_discovery.assert_called_once()

    async def test_error_during_processing(self) -> None:
        """Test errors during processing are counted."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._find_existing_discovery = AsyncMock(
            side_effect=RuntimeError("DB error")
        )

        result = DiscoveryResult(url="https://fail.com", confidence=0.7)
        stats = await discoverer.validate_and_store([result])
        assert stats.errors == 1

    async def test_total_processed(self) -> None:
        """Test total_processed equals number of input results."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._find_existing_discovery = AsyncMock(return_value=None)
        discoverer._create_discovery = AsyncMock()

        results = [
            DiscoveryResult(url=f"https://s{i}.com", confidence=0.7)
            for i in range(3)
        ]
        stats = await discoverer.validate_and_store(results)
        assert stats.total_processed == 3

    async def test_empty_input_list(self) -> None:
        """Test validate_and_store with empty list returns zero stats."""
        discoverer = _make_discoverer_with_mock_strategies()
        stats = await discoverer.validate_and_store([])
        assert stats.total_processed == 0
        assert stats.new_discoveries == 0

    async def test_mixed_results(self) -> None:
        """Test validate_and_store with mix of new, duplicate, and failed."""
        discoverer = _make_discoverer_with_mock_strategies()

        low_result = DiscoveryResult(url="https://low.com", confidence=0.1)
        new_result = DiscoveryResult(url="https://new.com", confidence=0.7)
        dup_result = DiscoveryResult(url="https://dup.com", confidence=0.6)

        call_count = 0

        async def mock_find(url: str, domain_id: int | None = None):
            nonlocal call_count
            call_count += 1
            if url == "https://dup.com":
                return _make_mock_discovery(confidence=0.9)
            return None

        discoverer._find_existing_discovery = mock_find
        discoverer._create_discovery = AsyncMock()

        stats = await discoverer.validate_and_store(
            [low_result, new_result, dup_result]
        )
        assert stats.validation_failed == 1
        assert stats.new_discoveries == 1
        assert stats.skipped_duplicates == 1

    async def test_domain_id_passed_to_create(self) -> None:
        """Test domain_id is passed to _create_discovery."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._find_existing_discovery = AsyncMock(return_value=None)
        discoverer._create_discovery = AsyncMock()

        result = DiscoveryResult(url="https://new.com", confidence=0.7)
        await discoverer.validate_and_store([result], domain_id=5)
        discoverer._create_discovery.assert_called_once_with(result, 5)

    async def test_domain_id_passed_to_update(self) -> None:
        """Test domain_id is passed to _update_discovery."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.3)
        discoverer._find_existing_discovery = AsyncMock(return_value=existing)
        discoverer._update_discovery = AsyncMock()

        result = DiscoveryResult(url="https://example.com", confidence=0.8)
        await discoverer.validate_and_store([result], domain_id=3)
        discoverer._update_discovery.assert_called_once_with(existing, result, 3)


# ===========================================================================
# SourceDiscoverer.promote_to_source
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererPromoteToSource:
    """Tests for SourceDiscoverer.promote_to_source method."""

    async def test_discovery_not_found(self) -> None:
        """Test returns None when discovery not found."""
        discoverer = _make_discoverer_with_mock_strategies()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        result = await discoverer.promote_to_source(discovery_id=999)
        assert result is None

    async def test_discovery_cannot_promote(self) -> None:
        """Test returns None when discovery can_promote() is False."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery = _make_mock_discovery(rss_url=None)
        discovery.can_promote.return_value = False

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = discovery
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        result = await discoverer.promote_to_source(discovery_id=1)
        assert result is None

    async def test_source_already_exists(self) -> None:
        """Test returns None when source with same URL already exists."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery = _make_mock_discovery()
        discovery.can_promote.return_value = True

        existing_source = _make_mock_source()

        call_count = 0

        async def mock_execute(stmt):
            nonlocal call_count
            call_count += 1
            mock_res = MagicMock()
            if call_count == 1:
                mock_res.scalar_one_or_none.return_value = discovery
            else:
                mock_res.scalar_one_or_none.return_value = existing_source
            return mock_res

        discoverer._session.execute = mock_execute

        result = await discoverer.promote_to_source(discovery_id=1)
        assert result is None

    async def test_promote_success(self) -> None:
        """Test successful promotion creates Source and marks discovery."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery = _make_mock_discovery(
            id=1, url="https://new.com", name="New Source",
            domain_id=5, rss_url="https://new.com/rss",
            source_type="rss", discovery_method="seed",
            discovery_metadata={"key": "val"}, confidence=0.8,
            quality_estimate=0.7,
        )
        discovery.can_promote.return_value = True

        call_count = 0

        async def mock_execute(stmt):
            nonlocal call_count
            call_count += 1
            mock_res = MagicMock()
            if call_count == 1:
                mock_res.scalar_one_or_none.return_value = discovery
            elif call_count == 3:
                # 第 3 次: select(Domain) 归属查询 (N3: 晋升必须带 user_id)
                mock_domain = MagicMock()
                mock_domain.user_id = 99
                mock_res.scalar_one_or_none.return_value = mock_domain
            else:
                mock_res.scalar_one_or_none.return_value = None
            return mock_res

        discoverer._session.execute = mock_execute
        discoverer._session.add = MagicMock()
        discoverer._session.flush = AsyncMock()

        with patch(
            "app.services.source_discovery.discoverer.select"
        ) as mock_select, patch(
            "app.services.source_discovery.discoverer.Source"
        ) as mock_source_cls:
            mock_stmt = MagicMock()
            mock_select.return_value.where.return_value = mock_stmt

            created_source = MagicMock()
            created_source.id = 10
            mock_source_cls.return_value = created_source

            result = await discoverer.promote_to_source(discovery_id=1)

            assert result is created_source
            mock_source_cls.assert_called_once_with(
                domain_id=discovery.domain_id,
                user_id=99,
                name=discovery.name,
                url=discovery.url,
                rss_url=discovery.rss_url,
                fetch_strategy=discovery.fetch_strategy,
                source_type=discovery.source_type,
                discovery_method=discovery.discovery_method,
                discovery_metadata={
                    "key": "val",
                    "domain_relevance": None,
                    "quality_estimate": 0.7,
                },
                discovery_confidence=discovery.confidence,
                quality_score=discovery.quality_estimate,
                status="active",
                is_active=True,
            )
            discovery.mark_promoted.assert_called_once_with(10)
            discoverer._session.add.assert_called_once_with(created_source)
            discoverer._session.flush.assert_called_once()

    async def test_promote_empty_rss_url_cannot_promote(self) -> None:
        """Test returns None when discovery has empty string rss_url."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery = _make_mock_discovery(rss_url="")
        discovery.can_promote.return_value = False

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = discovery
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        result = await discoverer.promote_to_source(discovery_id=1)
        assert result is None


# ===========================================================================
# SourceDiscoverer.batch_promote
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererBatchPromote:
    """Tests for SourceDiscoverer.batch_promote method."""

    async def test_batch_promote_with_limit(self) -> None:
        """Test batch_promote respects limit parameter."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery = _make_mock_discovery(id=1)

        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [discovery]
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        discoverer.promote_to_source = AsyncMock(
            return_value=_make_mock_source()
        )

        promoted = await discoverer.batch_promote(limit=1)
        assert len(promoted) == 1

    async def test_batch_promote_various_confidence(self) -> None:
        """Test batch_promote with custom min_confidence."""
        discoverer = _make_discoverer_with_mock_strategies()

        # Different hosts: promotion de-duplicates by site.
        disc1 = _make_mock_discovery(id=1, url="https://one.example.com")
        disc2 = _make_mock_discovery(id=2, url="https://two.example.com")

        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [disc1, disc2]
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        discoverer.promote_to_source = AsyncMock(
            return_value=_make_mock_source()
        )

        promoted = await discoverer.batch_promote(min_confidence=0.8)
        assert len(promoted) == 2

    async def test_batch_promote_skips_failed_promotions(self) -> None:
        """Test batch_promote continues when individual promotion fails."""
        discoverer = _make_discoverer_with_mock_strategies()
        disc1 = _make_mock_discovery(id=1)
        disc2 = _make_mock_discovery(id=2)

        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [disc1, disc2]
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        call_count = 0

        async def mock_promote(discovery_id):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("DB error")
            return _make_mock_source()

        discoverer.promote_to_source = mock_promote

        promoted = await discoverer.batch_promote()
        assert len(promoted) == 1

    async def test_batch_promote_returns_none_skipped(self) -> None:
        """Test batch_promote skips when promote_to_source returns None."""
        discoverer = _make_discoverer_with_mock_strategies()
        disc1 = _make_mock_discovery(id=1)
        disc2 = _make_mock_discovery(id=2)

        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = [disc1, disc2]
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        call_count = 0

        async def mock_promote(discovery_id):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return None
            return _make_mock_source()

        discoverer.promote_to_source = mock_promote

        promoted = await discoverer.batch_promote()
        assert len(promoted) == 1

    async def test_batch_promote_empty_result(self) -> None:
        """Test batch_promote with no discoveries returns empty list."""
        discoverer = _make_discoverer_with_mock_strategies()

        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = []
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        promoted = await discoverer.batch_promote()
        assert promoted == []

    async def test_batch_promote_default_confidence(self) -> None:
        """Test batch_promote uses default min_confidence of 0.6."""
        discoverer = _make_discoverer_with_mock_strategies()

        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = []
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        await discoverer.batch_promote()
        discoverer._session.execute.assert_called()


# ===========================================================================
# SourceDiscoverer.cleanup_old_discoveries
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererCleanup:
    """Tests for SourceDiscoverer.cleanup_old_discoveries method."""

    async def test_cleanup_with_days_parameter(self) -> None:
        """Test cleanup passes days parameter to query."""
        discoverer = _make_discoverer_with_mock_strategies()
        mock_result = MagicMock()
        mock_result.rowcount = 5
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        deleted = await discoverer.cleanup_old_discoveries(days=7)
        assert deleted == 5

    async def test_cleanup_keep_promoted(self) -> None:
        """Test cleanup with keep_promoted=True adds extra condition."""
        discoverer = _make_discoverer_with_mock_strategies()
        mock_result = MagicMock()
        mock_result.rowcount = 3
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        deleted = await discoverer.cleanup_old_discoveries(
            days=30, keep_promoted=True
        )
        assert deleted == 3
        discoverer._session.execute.assert_called()

    async def test_cleanup_default_days(self) -> None:
        """Test cleanup defaults to 30 days."""
        discoverer = _make_discoverer_with_mock_strategies()
        mock_result = MagicMock()
        mock_result.rowcount = 0
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        deleted = await discoverer.cleanup_old_discoveries()
        assert deleted == 0

    async def test_cleanup_zero_deleted(self) -> None:
        """Test cleanup returns 0 when nothing to delete."""
        discoverer = _make_discoverer_with_mock_strategies()
        mock_result = MagicMock()
        mock_result.rowcount = 0
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        deleted = await discoverer.cleanup_old_discoveries(days=1)
        assert deleted == 0


# ===========================================================================
# SourceDiscoverer.close
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererClose:
    """Tests for SourceDiscoverer.close method."""

    async def test_close_without_search_strategy(self) -> None:
        """Test close calls close on link and rss strategies."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._search_strategy = None

        await discoverer.close()
        discoverer._link_strategy.close.assert_called_once()
        discoverer._rss_strategy.close.assert_called_once()

    async def test_close_with_search_strategy(self) -> None:
        """Test close also calls close on search strategy when present."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._search_strategy = MagicMock()
        discoverer._search_strategy.close = MagicMock()

        await discoverer.close()
        discoverer._link_strategy.close.assert_called_once()
        discoverer._rss_strategy.close.assert_called_once()
        discoverer._search_strategy.close.assert_called_once()

    async def test_close_does_not_call_seed_close(self) -> None:
        """Test close does not call close on seed strategy."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._search_strategy = None

        await discoverer.close()
        discoverer._seed_strategy.close.assert_not_called()


# ===========================================================================
# SourceDiscoverer._get_domain_config
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererGetDomainConfig:
    """Tests for SourceDiscoverer._get_domain_config method."""

    async def test_no_domain_id(self) -> None:
        """Test returns empty dict when no domain_id provided."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = await discoverer._get_domain_config(None)
        assert result == {}

    async def test_domain_not_found(self) -> None:
        """Test returns empty dict when domain not found in database."""
        discoverer = _make_discoverer_with_mock_strategies()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        result = await discoverer._get_domain_config(999)
        assert result == {}

    async def test_domain_found(self) -> None:
        """Test returns domain keywords and description when found."""
        discoverer = _make_discoverer_with_mock_strategies()
        domain = _make_mock_domain(
            keywords={"AI": 1.0}, description="Tech domain"
        )
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = domain
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        result = await discoverer._get_domain_config(1)
        assert result["keywords"] == {"AI": 1.0}
        assert result["description"] == "Tech domain"

    async def test_domain_with_none_keywords(self) -> None:
        """Test handles domain with None keywords."""
        discoverer = _make_discoverer_with_mock_strategies()
        domain = _make_mock_domain(keywords=None)
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = domain
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        result = await discoverer._get_domain_config(1)
        assert result["keywords"] == {}

    async def test_domain_with_empty_keywords(self) -> None:
        """Test handles domain with empty keywords dict."""
        discoverer = _make_discoverer_with_mock_strategies()
        domain = _make_mock_domain(keywords={})
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = domain
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        result = await discoverer._get_domain_config(1)
        assert result["keywords"] == {}

    async def test_zero_domain_id(self) -> None:
        """Test returns empty dict when domain_id is 0 (falsy)."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = await discoverer._get_domain_config(0)
        assert result == {}


# ===========================================================================
# SourceDiscoverer._prepare_strategy_kwargs
# ===========================================================================


@pytest.mark.unit
class TestSourceDiscovererPrepareStrategyKwargs:
    """Tests for SourceDiscoverer._prepare_strategy_kwargs method."""

    def test_seed_strategy(self) -> None:
        """Test seed strategy returns base kwargs only."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = discoverer._prepare_strategy_kwargs(
            "seed", {}, {"discovered_by_id": 1, "limit": 10}
        )
        assert result == {"discovered_by_id": 1, "limit": 10}

    def test_link_diffusion_strategy(self) -> None:
        """Test link_diffusion strategy includes source_urls."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = discoverer._prepare_strategy_kwargs(
            "link_diffusion",
            {},
            {"source_urls": ["https://a.com"], "limit": 5},
        )
        assert result["source_urls"] == ["https://a.com"]
        assert result["limit"] == 5

    def test_rss_directory_strategy_with_domain_keywords(self) -> None:
        """Test rss_directory strategy uses domain keywords when available."""
        discoverer = _make_discoverer_with_mock_strategies()
        domain_config = {"keywords": {"AI": 1.0, "ML": 0.8}}
        result = discoverer._prepare_strategy_kwargs(
            "rss_directory", domain_config, {"categories": ["tech"]}
        )
        assert result["keywords"] == ["AI", "ML"]
        assert result["categories"] == ["tech"]

    def test_rss_directory_strategy_fallback_to_kwargs(self) -> None:
        """Test rss_directory strategy falls back to kwargs keywords."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = discoverer._prepare_strategy_kwargs(
            "rss_directory",
            {},
            {"keywords": ["python", "data"], "directories": ["dir1"]},
        )
        assert result["keywords"] == ["python", "data"]
        assert result["directories"] == ["dir1"]

    def test_rss_directory_empty_domain_keywords_falls_back(self) -> None:
        """Test rss_directory falls back when domain keywords are empty."""
        discoverer = _make_discoverer_with_mock_strategies()
        domain_config = {"keywords": {}}
        result = discoverer._prepare_strategy_kwargs(
            "rss_directory",
            domain_config,
            {"keywords": ["fallback"]},
        )
        assert result["keywords"] == ["fallback"]

    def test_search_supplement_strategy_with_domain_keywords(self) -> None:
        """Test search_supplement strategy uses domain keywords."""
        discoverer = _make_discoverer_with_mock_strategies()
        domain_config = {"keywords": {"AI": 1.0}}
        result = discoverer._prepare_strategy_kwargs(
            "search_supplement",
            domain_config,
            {"queries": ["AI news"], "site_filter": "example.com"},
        )
        assert result["keywords"] == ["AI"]
        assert result["queries"] == ["AI news"]
        assert result["site_filter"] == "example.com"

    def test_search_supplement_strategy_fallback(self) -> None:
        """Test search_supplement strategy falls back to kwargs keywords."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = discoverer._prepare_strategy_kwargs(
            "search_supplement",
            {},
            {"keywords": ["test"], "queries": ["q1"]},
        )
        assert result["keywords"] == ["test"]

    def test_unknown_strategy(self) -> None:
        """Test unknown strategy returns base kwargs."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = discoverer._prepare_strategy_kwargs(
            "unknown", {}, {"limit": 5}
        )
        assert result == {"discovered_by_id": None, "limit": 5}

    def test_base_kwargs_defaults(self) -> None:
        """Test base kwargs default to None for discovered_by_id."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = discoverer._prepare_strategy_kwargs("seed", {}, {})
        assert result["discovered_by_id"] is None
        assert result["limit"] is None

    def test_rss_directory_no_keywords_anywhere(self) -> None:
        """Test rss_directory with no keywords in domain or kwargs."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = discoverer._prepare_strategy_kwargs(
            "rss_directory", {}, {}
        )
        assert result["keywords"] == []

    def test_search_supplement_no_keywords_anywhere(self) -> None:
        """Test search_supplement with no keywords in domain or kwargs."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = discoverer._prepare_strategy_kwargs(
            "search_supplement", {}, {}
        )
        assert result["keywords"] == []

    def test_link_diffusion_no_source_urls(self) -> None:
        """Test link_diffusion with no source_urls in kwargs."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = discoverer._prepare_strategy_kwargs(
            "link_diffusion", {}, {}
        )
        assert result["source_urls"] is None


# ===========================================================================
# SourceDiscoverer._process_discovery
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererProcessDiscovery:
    """Tests for SourceDiscoverer._process_discovery method."""

    async def test_no_url_returns_failed(self) -> None:
        """Test returns 'failed' when discovery dict has no url."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = await discoverer._process_discovery({}, "seed", None)
        assert result == "failed"

    async def test_url_key_missing_returns_failed(self) -> None:
        """Test returns 'failed' when url key is absent from dict."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = await discoverer._process_discovery(
            {"title": "No URL"}, "seed", None
        )
        assert result == "failed"

    async def test_existing_update(self) -> None:
        """Test updates existing discovery when new confidence is higher."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.3)
        discoverer._find_existing_discovery = AsyncMock(return_value=existing)
        discoverer._update_discovery_from_dict = AsyncMock()

        result = await discoverer._process_discovery(
            {"url": "https://example.com", "quality_score": 0.8},
            "seed",
            None,
        )
        assert result == "updated"
        discoverer._update_discovery_from_dict.assert_called_once()

    async def test_existing_duplicate(self) -> None:
        """Test returns 'duplicate' when existing confidence is higher."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.9)
        discoverer._find_existing_discovery = AsyncMock(return_value=existing)
        discoverer._update_discovery_from_dict = AsyncMock()

        result = await discoverer._process_discovery(
            {"url": "https://example.com", "quality_score": 0.5},
            "seed",
            None,
        )
        assert result == "duplicate"
        discoverer._update_discovery_from_dict.assert_not_called()

    async def test_new_discovery(self) -> None:
        """Test creates new discovery when no existing found."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._find_existing_discovery = AsyncMock(return_value=None)
        discoverer._create_discovery_from_dict = AsyncMock()

        result = await discoverer._process_discovery(
            {"url": "https://new.com"}, "seed", domain_id=1
        )
        assert result == "new"
        discoverer._create_discovery_from_dict.assert_called_once_with(
            {"url": "https://new.com"}, "seed", 1
        )

    async def test_default_confidence_when_missing(self) -> None:
        """Test uses 0.5 as default confidence when quality_score missing."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.3)
        discoverer._find_existing_discovery = AsyncMock(return_value=existing)
        discoverer._update_discovery_from_dict = AsyncMock()

        result = await discoverer._process_discovery(
            {"url": "https://example.com"}, "seed", None
        )
        assert result == "updated"

    async def test_existing_equal_confidence_is_duplicate(self) -> None:
        """Test returns 'duplicate' when confidence is equal."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.5)
        discoverer._find_existing_discovery = AsyncMock(return_value=existing)
        discoverer._update_discovery_from_dict = AsyncMock()

        result = await discoverer._process_discovery(
            {"url": "https://example.com"}, "seed", None
        )
        assert result == "duplicate"

    async def test_domain_id_passed_to_create(self) -> None:
        """Test domain_id is passed to _create_discovery_from_dict."""
        discoverer = _make_discoverer_with_mock_strategies()
        discoverer._find_existing_discovery = AsyncMock(return_value=None)
        discoverer._create_discovery_from_dict = AsyncMock()

        await discoverer._process_discovery(
            {"url": "https://new.com"}, "seed", domain_id=42
        )
        discoverer._create_discovery_from_dict.assert_called_once_with(
            {"url": "https://new.com"}, "seed", 42
        )

    async def test_domain_id_passed_to_update(self) -> None:
        """Test domain_id is passed to _update_discovery_from_dict."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.3)
        discoverer._find_existing_discovery = AsyncMock(return_value=existing)
        discoverer._update_discovery_from_dict = AsyncMock()

        await discoverer._process_discovery(
            {"url": "https://example.com", "quality_score": 0.8},
            "seed",
            domain_id=7,
        )
        discoverer._update_discovery_from_dict.assert_called_once_with(
            existing, {"url": "https://example.com", "quality_score": 0.8}, 7
        )


# ===========================================================================
# SourceDiscoverer._find_existing_discovery
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererFindExistingDiscovery:
    """Tests for SourceDiscoverer._find_existing_discovery method."""

    async def test_returns_discovery_when_found(self) -> None:
        """Test returns discovery when URL exists in database."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery = _make_mock_discovery()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = discovery
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        result = await discoverer._find_existing_discovery("https://example.com")
        assert result is discovery

    async def test_returns_none_when_not_found(self) -> None:
        """Test returns None when URL does not exist."""
        discoverer = _make_discoverer_with_mock_strategies()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        discoverer._session.execute = AsyncMock(return_value=mock_result)

        result = await discoverer._find_existing_discovery("https://missing.com")
        assert result is None


# ===========================================================================
# SourceDiscoverer._create_discovery
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererCreateDiscovery:
    """Tests for SourceDiscoverer._create_discovery method."""

    async def test_create_discovery(self) -> None:
        """Test creates SourceDiscovery from DiscoveryResult."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = DiscoveryResult(
            url="https://new.com",
            title="New Site",
            confidence=0.8,
            rss_url="https://new.com/rss",
        )

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery(result, domain_id=1)

            mock_cls.assert_called_once()
            call_kwargs = mock_cls.call_args
            assert call_kwargs[1]["domain_id"] == 1
            discoverer._session.add.assert_called_once_with(mock_discovery)
            discoverer._session.flush.assert_called_once()

    async def test_create_discovery_without_domain(self) -> None:
        """Test creates SourceDiscovery with None domain_id."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = DiscoveryResult(url="https://new.com")

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery(result, domain_id=None)

            call_kwargs = mock_cls.call_args
            assert call_kwargs[1]["domain_id"] is None

    async def test_create_discovery_uses_to_source_discovery_fields(self) -> None:
        """Test _create_discovery passes to_source_discovery_fields output."""
        discoverer = _make_discoverer_with_mock_strategies()
        result = DiscoveryResult(
            url="https://new.com",
            title="Test Site",
            confidence=0.9,
        )

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery(result, domain_id=2)

            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["name"] == "Test Site"
            assert call_kwargs["url"] == "https://new.com"
            assert call_kwargs["confidence"] == 0.9
            assert call_kwargs["domain_id"] == 2


# ===========================================================================
# SourceDiscoverer._create_discovery_from_dict
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererCreateDiscoveryFromDict:
    """Tests for SourceDiscoverer._create_discovery_from_dict method."""

    async def test_create_from_dict_minimal(self) -> None:
        """Test creates discovery from dict with minimal fields."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {"url": "https://new.com"}

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://new.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "seed", None
            )

            mock_cls.assert_called_once()
            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["url"] == "https://new.com"
            assert call_kwargs["discovery_method"] == "seed"
            assert call_kwargs["name"] == "https://new.com"

    async def test_create_from_dict_full(self) -> None:
        """Test creates discovery from dict with all fields."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {
            "url": "https://full.com",
            "title": "Full Site",
            "description": "A full site",
            "rss_url": "https://full.com/rss",
            "source_type": "blog",
            "quality_score": 0.9,
            "language": "en",
            "suggested_tags": ["AI", "ML"],
            "metadata": {"directory": "rss-dirs"},
        }

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://full.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "rss_directory", domain_id=2
            )

            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["name"] == "Full Site"
            assert call_kwargs["rss_url"] == "https://full.com/rss"
            assert call_kwargs["source_type"] == "blog"
            assert call_kwargs["confidence"] == 0.9
            assert call_kwargs["language"] == "en"
            assert call_kwargs["keywords"] == {"tags": ["AI", "ML"]}
            assert call_kwargs["discovery_source"] == "rss-dirs"
            assert call_kwargs["is_validated"] is True
            assert call_kwargs["domain_id"] == 2

    async def test_create_from_dict_name_fallback(self) -> None:
        """Test name falls back to url when title is absent."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {"url": "https://no-title.com"}

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://no-title.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "seed", None
            )

            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["name"] == "https://no-title.com"

    async def test_create_from_dict_no_rss_means_not_validated(self) -> None:
        """Test is_validated is False when rss_url is absent."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {"url": "https://no-rss.com"}

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://no-rss.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "seed", None
            )

            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["is_validated"] is False

    async def test_create_from_dict_default_confidence(self) -> None:
        """Test default confidence is 0.5 when quality_score absent."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {"url": "https://default.com"}

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://default.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "seed", None
            )

            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["confidence"] == 0.5

    async def test_create_from_dict_no_tags_means_no_keywords(self) -> None:
        """Test keywords is None when suggested_tags absent."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {"url": "https://notags.com"}

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://notags.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "seed", None
            )

            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["keywords"] is None

    async def test_create_from_dict_discovery_method_from_strategy(self) -> None:
        """Test discovery_method uses strategy_name as default."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {"url": "https://test.com"}

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://test.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "link_diffusion", None
            )

            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["discovery_method"] == "link_diffusion"

    async def test_create_from_dict_discovery_method_from_dict(self) -> None:
        """Test discovery_method uses dict value when present."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {
            "url": "https://test.com",
            "discovery_method": "custom_method",
        }

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://test.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "seed", None
            )

            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["discovery_method"] == "custom_method"

    async def test_create_from_dict_metadata_without_directory(self) -> None:
        """Test discovery_source is None when metadata has no directory."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {
            "url": "https://test.com",
            "metadata": {"other_key": "value"},
        }

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://test.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "seed", None
            )

            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["discovery_source"] is None

    async def test_create_from_dict_default_source_type(self) -> None:
        """Test default source_type is 'rss' when absent."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {"url": "https://test.com"}

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://test.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "seed", None
            )

            call_kwargs = mock_cls.call_args[1]
            assert call_kwargs["source_type"] == "rss"

    async def test_create_from_dict_last_checked_is_datetime(self) -> None:
        """Test last_checked is set to current datetime."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {"url": "https://test.com"}

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://test.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "seed", None
            )

            call_kwargs = mock_cls.call_args[1]
            assert isinstance(call_kwargs["last_checked"], datetime)

    async def test_create_from_dict_adds_and_flushes(self) -> None:
        """Test session.add and session.flush are called."""
        discoverer = _make_discoverer_with_mock_strategies()
        discovery_dict = {"url": "https://test.com"}

        with patch(
            "app.services.source_discovery.discoverer.SourceDiscovery"
        ) as mock_cls:
            mock_discovery = MagicMock()
            mock_discovery.url = "https://test.com"
            mock_cls.return_value = mock_discovery
            await discoverer._create_discovery_from_dict(
                discovery_dict, "seed", None
            )

            discoverer._session.add.assert_called_once_with(mock_discovery)
            discoverer._session.flush.assert_called_once()


# ===========================================================================
# SourceDiscoverer._update_discovery
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererUpdateDiscovery:
    """Tests for SourceDiscoverer._update_discovery method."""

    async def test_update_with_result(self) -> None:
        """Test updates existing discovery fields from DiscoveryResult."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(
            name="Old", description="Old desc", rss_url=None,
            confidence=0.3, quality_estimate=None, authority_estimate=None,
            keywords=None, language=None, discovery_metadata=None,
        )
        result = DiscoveryResult(
            url="https://example.com",
            title="New Title",
            description="New desc",
            rss_url="https://example.com/rss",
            confidence=0.9,
            quality_estimate=0.8,
            authority_estimate=75.0,
            keywords={"ai": 1.0},
            language="en",
            metadata={"extra": "data"},
        )

        await discoverer._update_discovery(existing, result, domain_id=1)

        assert existing.name == "New Title"
        assert existing.description == "New desc"
        assert existing.rss_url == "https://example.com/rss"
        assert existing.confidence == 0.9
        assert existing.quality_estimate == 0.8
        assert existing.authority_estimate == 75.0
        assert existing.keywords == {"ai": 1.0}
        assert existing.language == "en"
        assert existing.discovery_metadata == {"extra": "data"}

    async def test_update_preserves_existing_when_result_is_none(self) -> None:
        """Test existing fields preserved when result fields are None."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(
            name="Old Name", description="Old Desc",
            rss_url="https://old.com/rss",
            quality_estimate=0.5, authority_estimate=50.0,
            keywords={"old": True}, language="de",
            discovery_metadata={"old": "meta"},
        )
        result = DiscoveryResult(
            url="https://example.com",
            title=None,
            description=None,
            rss_url=None,
            confidence=0.9,
            quality_estimate=None,
            authority_estimate=None,
            keywords=None,
            language=None,
            metadata=None,
        )

        await discoverer._update_discovery(existing, result, None)

        assert existing.name == "Old Name"
        assert existing.description == "Old Desc"
        assert existing.rss_url == "https://old.com/rss"
        assert existing.quality_estimate == 0.5
        assert existing.authority_estimate == 50.0
        assert existing.keywords == {"old": True}
        assert existing.language == "de"
        assert existing.discovery_metadata == {"old": "meta"}

    async def test_update_merges_metadata(self) -> None:
        """Test metadata is merged with existing discovery_metadata."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(
            discovery_metadata={"existing": "val"},
        )
        result = DiscoveryResult(
            url="https://example.com",
            confidence=0.7,
            metadata={"new_key": "new_val"},
        )

        await discoverer._update_discovery(existing, result, None)

        assert existing.discovery_metadata == {
            "existing": "val",
            "new_key": "new_val",
        }

    async def test_update_sets_last_checked(self) -> None:
        """Test update sets last_checked to current time."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery()
        result = DiscoveryResult(
            url="https://example.com", confidence=0.7
        )

        await discoverer._update_discovery(existing, result, None)

        assert existing.last_checked is not None
        assert isinstance(existing.last_checked, datetime)

    async def test_update_metadata_overwrites_same_key(self) -> None:
        """Test metadata merge overwrites existing keys with new values."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(
            discovery_metadata={"key": "old_val", "other": "keep"},
        )
        result = DiscoveryResult(
            url="https://example.com",
            confidence=0.7,
            metadata={"key": "new_val"},
        )

        await discoverer._update_discovery(existing, result, None)

        assert existing.discovery_metadata == {
            "key": "new_val",
            "other": "keep",
        }

    async def test_update_with_none_existing_metadata(self) -> None:
        """Test metadata merge when existing discovery_metadata is None."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(discovery_metadata=None)
        result = DiscoveryResult(
            url="https://example.com",
            confidence=0.7,
            metadata={"new_key": "new_val"},
        )

        await discoverer._update_discovery(existing, result, None)

        assert existing.discovery_metadata == {"new_key": "new_val"}

    async def test_update_confidence_always_updated(self) -> None:
        """Test confidence is always updated regardless of value."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.9)
        result = DiscoveryResult(
            url="https://example.com", confidence=0.3
        )

        await discoverer._update_discovery(existing, result, None)

        assert existing.confidence == 0.3


# ===========================================================================
# SourceDiscoverer._update_discovery_from_dict
# ===========================================================================


@pytest.mark.unit
@pytest.mark.asyncio
class TestSourceDiscovererUpdateDiscoveryFromDict:
    """Tests for SourceDiscoverer._update_discovery_from_dict method."""

    async def test_update_from_dict_full(self) -> None:
        """Test updates all fields from dictionary."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery()
        discovery_dict = {
            "title": "Updated Title",
            "description": "Updated desc",
            "rss_url": "https://updated.com/rss",
            "quality_score": 0.95,
            "suggested_tags": ["tech", "AI"],
            "language": "fr",
        }

        await discoverer._update_discovery_from_dict(
            existing, discovery_dict, None
        )

        assert existing.name == "Updated Title"
        assert existing.description == "Updated desc"
        assert existing.rss_url == "https://updated.com/rss"
        assert existing.confidence == 0.95
        assert existing.keywords == {"tags": ["tech", "AI"]}
        assert existing.language == "fr"

    async def test_update_from_dict_skips_none_fields(self) -> None:
        """Test does not update fields that are absent from dict."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(
            name="Original", description="Original desc",
            rss_url="https://original.com/rss",
            confidence=0.5, language="en", keywords={"old": True},
        )
        discovery_dict = {"quality_score": 0.9}

        await discoverer._update_discovery_from_dict(
            existing, discovery_dict, None
        )

        assert existing.name == "Original"
        assert existing.description == "Original desc"
        assert existing.rss_url == "https://original.com/rss"
        assert existing.confidence == 0.9
        assert existing.language == "en"
        assert existing.keywords == {"old": True}

    async def test_update_from_dict_sets_last_checked(self) -> None:
        """Test update sets last_checked to current time."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery()
        discovery_dict = {"title": "New Title"}

        await discoverer._update_discovery_from_dict(
            existing, discovery_dict, None
        )

        assert existing.last_checked is not None
        assert isinstance(existing.last_checked, datetime)

    async def test_update_from_dict_empty_dict(self) -> None:
        """Test update with empty dict only updates last_checked."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(name="Keep Me")
        discovery_dict = {}

        await discoverer._update_discovery_from_dict(
            existing, discovery_dict, None
        )

        assert existing.name == "Keep Me"
        assert existing.last_checked is not None

    async def test_update_from_dict_zero_quality_score_not_updated(self) -> None:
        """Test quality_score of 0 is falsy and does not update confidence."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(confidence=0.5)
        discovery_dict = {"quality_score": 0}

        await discoverer._update_discovery_from_dict(
            existing, discovery_dict, None
        )

        assert existing.confidence == 0.5

    async def test_update_from_dict_empty_title_not_updated(self) -> None:
        """Test empty string title is falsy and does not update name."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(name="Original")
        discovery_dict = {"title": ""}

        await discoverer._update_discovery_from_dict(
            existing, discovery_dict, None
        )

        assert existing.name == "Original"

    async def test_update_from_dict_empty_suggested_tags_not_updated(self) -> None:
        """Test empty list suggested_tags is falsy and does not update keywords."""
        discoverer = _make_discoverer_with_mock_strategies()
        existing = _make_mock_discovery(keywords={"old": True})
        discovery_dict = {"suggested_tags": []}

        await discoverer._update_discovery_from_dict(
            existing, discovery_dict, None
        )

        assert existing.keywords == {"old": True}
