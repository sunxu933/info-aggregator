"""
Tests for Search Supplement Strategy.

Covers search queries, rate limiting, URL normalization,
query building, and discovery workflow.
"""
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests

from app.services.source_discovery.strategies.search_supplement import (
    URL_BLACKLIST_HOSTS,
    URL_BLACKLIST_PATTERNS,
    SearchResult,
    SearchSupplementStrategy,
)


@pytest.fixture
def mock_session():
    """Mock database session."""
    return AsyncMock()


@pytest.fixture
def strategy(mock_session):
    """Create a SearchSupplementStrategy instance."""
    return SearchSupplementStrategy(
        session=mock_session,
        api_key="test-api-key",
        search_engine_id="test-engine-id",
        daily_limit=10,
        results_per_query=5,
    )


@pytest.fixture
def blacklist_strategy(mock_session):
    """Create a SearchSupplementStrategy instance for Phase 2 blacklist tests.

    Matches the current __init__ signature (no api_key/search_engine_id) and
    keeps blacklist hit counters and discovered URLs isolated.
    """
    s = SearchSupplementStrategy(
        session=mock_session,
        daily_limit=10,
        results_per_query=5,
    )
    s.clear_cache()  # ensure clean counters
    return s


# ---------------------------------------------------------------------------
# 1. SearchResult.to_dict()
# ---------------------------------------------------------------------------


class TestSearchResult:
    """Test SearchResult dataclass."""

    def test_to_dict_with_all_fields(self):
        """Test conversion to dictionary with all fields populated."""
        result = SearchResult(
            url="https://example.com",
            title="Example",
            description="A site",
            query="test query",
            rank=1,
            metadata={"display_link": "example.com"},
        )

        data = result.to_dict()
        assert data["url"] == "https://example.com"
        assert data["title"] == "Example"
        assert data["description"] == "A site"
        assert data["query"] == "test query"
        assert data["rank"] == 1
        assert data["metadata"]["display_link"] == "example.com"

    def test_to_dict_default_values(self):
        """Test default values in to_dict output."""
        result = SearchResult(url="https://example.com")

        data = result.to_dict()
        assert data["title"] is None
        assert data["description"] is None
        assert data["query"] is None
        assert data["rank"] == 0
        assert data["metadata"] == {}

    def test_to_dict_includes_all_keys(self):
        """Test that to_dict output contains all expected keys."""
        result = SearchResult(url="https://example.com")

        data = result.to_dict()
        expected_keys = {"url", "title", "description", "query", "rank", "metadata"}
        assert set(data.keys()) == expected_keys

    def test_frozen_dataclass_immutable(self):
        """Test that SearchResult is frozen and cannot be mutated."""
        result = SearchResult(url="https://example.com", rank=1)

        with pytest.raises(AttributeError):
            result.url = "https://other.com"  # type: ignore[misc]

        with pytest.raises(AttributeError):
            result.rank = 99  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 2. SearchSupplementStrategy initialization with all params
# 3. name property
# ---------------------------------------------------------------------------


class TestSearchSupplementStrategyInit:
    """Test strategy initialization."""

    def test_init_with_all_params(self, mock_session):
        """Test initialization with custom parameters.

        ``api_key`` and ``search_engine_id`` are accepted but unused (Phase 2:
        Baidu HTML scraping does not need credentials).
        """
        strategy = SearchSupplementStrategy(
            session=mock_session,
            api_key="key123",  # noqa: ARG003 — deprecated, accepted for compat
            search_engine_id="engine456",  # noqa: ARG003
            daily_limit=50,
            results_per_query=8,
        )

        assert strategy._daily_limit == 50
        assert strategy._results_per_query == 8

    def test_init_default_params(self, mock_session):
        """Test initialization with default parameters."""
        strategy = SearchSupplementStrategy(session=mock_session)

        assert strategy._daily_limit == SearchSupplementStrategy.DEFAULT_DAILY_LIMIT
        assert strategy._results_per_query == SearchSupplementStrategy.DEFAULT_RESULTS_PER_QUERY

    def test_name_property(self, strategy):
        """Test name property returns correct identifier."""
        assert strategy.name == "search_supplement"

    def test_name_is_readonly(self, strategy):
        """Test that name property is read-only."""
        with pytest.raises(AttributeError):
            strategy.name = "other"  # type: ignore[misc]

    def test_initial_state(self, strategy):
        """Test initial internal state after construction."""
        assert strategy._queries_today == 0
        assert strategy._discovered_urls == set()
        # Phase 2 (2026-07-01): blacklist hit counter starts empty.
        assert strategy._blacklist_hits == {}
        # _client was removed when we switched from Google CSE (httpx) to
        # Baidu HTML scraping (module-level ``requests.get``). See git history.


# ---------------------------------------------------------------------------
# 4. queries_remaining property (with rate limit)
# ---------------------------------------------------------------------------


class TestQueriesRemaining:
    """Test queries_remaining property."""

    def test_queries_remaining_at_zero(self, strategy):
        """Test queries_remaining when no queries have been made."""
        assert strategy.queries_remaining == 10

    def test_queries_remaining_after_some_queries(self, strategy):
        """Test queries_remaining after some queries."""
        strategy._queries_today = 3
        assert strategy.queries_remaining == 7

    def test_queries_remaining_at_limit(self, strategy):
        """Test queries_remaining at limit returns 0."""
        strategy._queries_today = 10
        assert strategy.queries_remaining == 0

    def test_queries_remaining_above_limit_clamped_to_zero(self, strategy):
        """Test queries_remaining above limit is clamped to 0 via max(0, ...)."""
        strategy._queries_today = 15
        assert strategy.queries_remaining == 0

    def test_queries_remaining_triggers_daily_reset(self, strategy):
        """Test that accessing queries_remaining triggers daily reset check."""
        strategy._queries_today = 10
        strategy._reset_time = datetime.now(UTC) - timedelta(days=2)

        # Accessing queries_remaining should trigger reset
        remaining = strategy.queries_remaining
        assert remaining == 10
        assert strategy._queries_today == 0


# ---------------------------------------------------------------------------
# 5. discovered_urls property
# ---------------------------------------------------------------------------


class TestDiscoveredUrlsProperty:
    """Test discovered_urls property."""

    def test_discovered_urls_empty_initially(self, strategy):
        """Test discovered_urls is empty initially."""
        assert strategy.discovered_urls == set()

    def test_discovered_urls_returns_copy(self, strategy):
        """Test that discovered_urls returns a copy, not the internal set."""
        strategy._discovered_urls.add("https://a.com")
        urls = strategy.discovered_urls

        # Mutating the returned copy should not affect internal state
        urls.add("https://b.com")
        assert "https://b.com" not in strategy._discovered_urls

    def test_modifying_copy_does_not_affect_internal_state(self, strategy):
        """Test that modifying the returned copy does not affect internal state."""
        strategy._discovered_urls.add("https://original.com")
        urls_copy = strategy.discovered_urls

        urls_copy.add("https://injected.com")
        urls_copy.discard("https://original.com")

        assert "https://injected.com" not in strategy._discovered_urls
        assert "https://original.com" in strategy._discovered_urls

    def test_clearing_copy_does_not_affect_internal_state(self, strategy):
        """Test that clearing the returned copy does not affect internal state."""
        strategy._discovered_urls.add("https://original.com")
        urls_copy = strategy.discovered_urls

        urls_copy.clear()

        assert "https://original.com" in strategy._discovered_urls


# ---------------------------------------------------------------------------
# 6. clear_cache()
# ---------------------------------------------------------------------------


class TestClearCache:
    """Test cache management."""

    def test_clear_cache_empties_discovered_urls(self, strategy):
        """Test clearing URL cache."""
        strategy._discovered_urls.add("https://a.com")
        strategy._discovered_urls.add("https://b.com")
        assert len(strategy._discovered_urls) == 2

        strategy.clear_cache()
        assert strategy.discovered_urls == set()

    def test_clear_cache_on_empty_set(self, strategy):
        """Test clearing cache when already empty does not raise."""
        strategy.clear_cache()
        assert strategy.discovered_urls == set()


# ---------------------------------------------------------------------------
# 7. discover() with keywords, with queries, with neither
# 8. discover() with limit
# 9. discover() with rate limit reached
# 10. discover() with existing discovery in database
# ---------------------------------------------------------------------------


class TestDiscover:
    """Test discover method."""

    @pytest.mark.asyncio
    async def test_discover_no_keywords_or_queries(self, strategy):
        """Test discover with no keywords or queries returns empty."""
        result = await strategy.discover()
        assert result == []

    @pytest.mark.asyncio
    async def test_discover_with_keywords_only(self, strategy, mock_session):
        """Test discover builds queries from keywords when no queries provided."""
        with patch.object(strategy, "_search_web") as mock_search:
            mock_search.return_value = []
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            await strategy.discover(keywords=["python"])

            # search_google should have been called with built queries
            assert mock_search.call_count > 0

    @pytest.mark.asyncio
    async def test_discover_with_prebuilt_queries(self, strategy, mock_session):
        """Test discover with pre-built queries."""
        with patch.object(strategy, "_search_web") as mock_search:
            mock_search.return_value = [
                SearchResult(
                    url="https://example.com",
                    title="Example",
                    description="A site",
                    query="test",
                    rank=1,
                )
            ]
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            result = await strategy.discover(queries=["test query"])

            assert len(result) == 1
            assert result[0]["url"] == "https://example.com"

    @pytest.mark.asyncio
    async def test_discover_queries_take_priority_over_keywords(self, strategy, mock_session):
        """Test that when both keywords and queries are provided, queries are used directly."""
        with patch.object(strategy, "_search_web") as mock_search, \
             patch.object(strategy, "_build_queries") as mock_build:
            mock_search.return_value = []
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            await strategy.discover(
                keywords=["python"],
                queries=["custom query 1", "custom query 2"],
            )

            # _build_queries should NOT be called since queries are provided
            mock_build.assert_not_called()
            # search_google should be called once per provided query
            assert mock_search.call_count == 2

    @pytest.mark.asyncio
    async def test_discover_respects_limit(self, strategy, mock_session):
        """Test discover respects the limit parameter."""
        with patch.object(strategy, "_search_web") as mock_search:
            mock_search.return_value = [
                SearchResult(url=f"https://result{i}.com", title=f"Result {i}", query="test", rank=i)
                for i in range(5)
            ]
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            result = await strategy.discover(queries=["test"], limit=2)

            assert len(result) <= 2

    @pytest.mark.asyncio
    async def test_discover_stops_when_limit_reached_mid_query(self, strategy, mock_session):
        """Test discover stops processing when limit is reached during a query's results."""
        with patch.object(strategy, "_search_web") as mock_search:
            mock_search.return_value = [
                SearchResult(
                    url=f"https://result{i}.com",
                    title=f"Result {i}",
                    description=f"Desc {i}",
                    query="test",
                    rank=i,
                )
                for i in range(5)
            ]
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            result = await strategy.discover(
                queries=["query1", "query2", "query3"],
                limit=3,
            )

            assert len(result) == 3

    @pytest.mark.asyncio
    async def test_discover_rate_limit_stops_search(self, strategy, mock_session):
        """Test discover stops when rate limit is reached."""
        strategy._queries_today = strategy._daily_limit

        result = await strategy.discover(queries=["test"])

        assert result == []

    @pytest.mark.asyncio
    async def test_discover_skips_already_discovered(self, strategy, mock_session):
        """Test discover skips already discovered URLs."""
        strategy._discovered_urls.add("https://example.com")

        with patch.object(strategy, "_search_web") as mock_search:
            mock_search.return_value = [
                SearchResult(url="https://example.com", title="Example", query="test", rank=1),
                SearchResult(url="https://other.com", title="Other", query="test", rank=2),
            ]
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            result = await strategy.discover(queries=["test"])

            urls = [d["url"] for d in result]
            assert "https://example.com" not in urls

    @pytest.mark.asyncio
    async def test_discover_skips_existing_in_db(self, strategy, mock_session):
        """Test discover skips URLs already in database and adds to cache."""
        with patch.object(strategy, "_search_web") as mock_search:
            mock_search.return_value = [
                SearchResult(url="https://existing.com", title="Existing", query="test", rank=1),
            ]
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=MagicMock())  # exists
            )

            result = await strategy.discover(queries=["test"])

            assert len(result) == 0
            # URL should still be added to internal cache to avoid re-checking
            assert "https://existing.com" in strategy._discovered_urls

    @pytest.mark.asyncio
    async def test_discover_with_site_filter(self, strategy, mock_session):
        """Test discover passes site_filter to _build_queries."""
        with patch.object(strategy, "_search_web") as mock_search, \
             patch.object(strategy, "_build_queries") as mock_build:
            mock_search.return_value = []
            mock_build.return_value = ["site:github.com python rss"]
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            await strategy.discover(keywords=["python"], site_filter="github.com")

            mock_build.assert_called_once_with(["python"], "github.com")

    @pytest.mark.asyncio
    async def test_discover_with_discovered_by_id(self, strategy, mock_session):
        """Test that discovered_by_id is included in discovery_data."""
        with patch.object(strategy, "_search_web") as mock_search:
            mock_search.return_value = [
                SearchResult(
                    url="https://example.com",
                    title="Example",
                    description="A site",
                    query="test",
                    rank=1,
                )
            ]
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            result = await strategy.discover(
                queries=["test query"],
                discovered_by_id=42,
            )

            assert len(result) == 1
            assert result[0]["discovered_by_id"] == 42

    @pytest.mark.asyncio
    async def test_discover_discovery_data_fields(self, strategy, mock_session):
        """Test that discovery_data contains all expected fields."""
        with patch.object(strategy, "_search_web") as mock_search:
            mock_search.return_value = [
                SearchResult(
                    url="https://example.com/article",
                    title="Test Article",
                    description="A description",
                    query="test query",
                    rank=3,
                    metadata={"backend": "bing", "display_link": "example.com"},
                )
            ]
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            result = await strategy.discover(queries=["test query"])

            assert len(result) == 1
            discovery = result[0]
            assert discovery["url"] == "https://example.com/article"
            assert discovery["title"] == "Test Article"
            assert discovery["description"] == "A description"
            assert discovery["discovery_method"] == "search_supplement"
            # Phase 2 (2026-07-01): discovery_source is "search_supplement".
            # 2026-11-01: the concrete engine lives in discovery_metadata.
            # "source" (bing / sogou / so360) instead of the dead baidu path.
            assert discovery["discovery_source"] == "search_supplement"
            assert discovery["confidence"] == 0.4
            assert discovery["is_validated"] is False
            assert discovery["discovered_by_id"] is None
            assert "last_checked" in discovery
            assert discovery["discovery_metadata"]["query"] == "test query"
            assert discovery["discovery_metadata"]["rank"] == 3
            assert discovery["discovery_metadata"]["source"] == "bing"
            assert discovery["discovery_metadata"]["display_link"] == "example.com"

    @pytest.mark.asyncio
    async def test_discover_continues_after_search_exception(self, strategy, mock_session):
        """Test discover continues to next query when _search_web raises an exception.

        Note: _search_web is a sync method (HTML scrape). The side_effect
        here is therefore a plain (non-async) function — it's called from
        a sync context inside ``discover``.
        """
        call_count = 0

        def side_effect(query, num_results=10):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("Search failed")
            return [
                SearchResult(
                    url="https://example.com",
                    title="Example",
                    description="A site",
                    query=query,
                    rank=1,
                )
            ]

        with patch.object(strategy, "_search_web", side_effect=side_effect):
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            result = await strategy.discover(
                queries=["failing query", "working query"],
            )

            assert len(result) == 1
            assert result[0]["url"] == "https://example.com"

    @pytest.mark.asyncio
    async def test_discover_normalizes_urls(self, strategy, mock_session):
        """Test that discover normalizes URLs before checking cache/db."""
        with patch.object(strategy, "_search_web") as mock_search:
            mock_search.return_value = [
                SearchResult(url="HTTPS://EXAMPLE.COM/path/", title="Example", query="test", rank=1),
            ]
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            result = await strategy.discover(queries=["test"])

            assert len(result) == 1
            assert result[0]["url"] == "https://example.com/path"

    @pytest.mark.asyncio
    async def test_discover_passes_num_results_to_search(self, strategy, mock_session):
        """Test that discover passes correct num_results to search_google based on limit."""
        with patch.object(strategy, "_search_web") as mock_search:
            mock_search.return_value = []
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            await strategy.discover(queries=["test"], limit=3)

            # num_results should be min(results_per_query, remaining limit)
            call_args = mock_search.call_args
            assert call_args[1]["num_results"] <= strategy._results_per_query


# 17. check_rate_limit() with daily reset
# ---------------------------------------------------------------------------


class TestCheckRateLimit:
    """Test rate limiting."""

    def test_check_rate_limit_below(self, strategy):
        """Test rate limit check when below limit."""
        strategy._queries_today = 5
        assert strategy.check_rate_limit() is True

    def test_check_rate_limit_at_limit(self, strategy):
        """Test rate limit check when at limit."""
        strategy._queries_today = 10
        assert strategy.check_rate_limit() is False

    def test_check_rate_limit_above_limit(self, strategy):
        """Test rate limit check when above limit."""
        strategy._queries_today = 15
        assert strategy.check_rate_limit() is False

    def test_rate_limit_passes_after_daily_reset(self, strategy):
        """Test that rate limit passes after daily reset."""
        strategy._queries_today = strategy._daily_limit
        strategy._reset_time = datetime.now(UTC) - timedelta(days=2)

        # After reset, queries_today should be 0 and rate limit should pass
        assert strategy.check_rate_limit() is True
        assert strategy._queries_today == 0

    def test_check_rate_limit_triggers_daily_reset(self, strategy):
        """Test that check_rate_limit triggers _check_daily_reset."""
        strategy._queries_today = 10
        strategy._reset_time = datetime.now(UTC) - timedelta(days=2)

        # check_rate_limit should trigger reset and return True
        assert strategy.check_rate_limit() is True
        assert strategy._queries_today == 0


# ---------------------------------------------------------------------------
# 18. close()
# ---------------------------------------------------------------------------


class TestClose:
    """Test close method."""

    def test_close_is_idempotent(self, strategy):
        """Close is a no-op since the strategy no longer holds an httpx client.

        Historical: the strategy used to manage an httpx.Client() and exposed
        ``self._client``. After the move to Baidu HTML scraping (which uses
        module-level ``requests.get`` directly), close() is a no-op kept for
        API compatibility with callers that previously relied on it.
        """
        # Should not raise, even though there's no underlying client to close.
        strategy.close()
        strategy.close()  # second call is also fine


# ---------------------------------------------------------------------------
# 19. _build_queries() with keywords and site_filter
# ---------------------------------------------------------------------------


class TestBuildQueries:
    """Test query building."""

    def test_build_queries_with_keywords(self, strategy):
        """Test building queries from keywords."""
        queries = strategy._build_queries(["python", "ai"])

        assert len(queries) > 0
        assert any("python" in q for q in queries)
        assert any("ai" in q for q in queries)

    def test_build_queries_with_site_filter(self, strategy):
        """Test building queries with site filter."""
        queries = strategy._build_queries(["python"], site_filter="github.com")

        assert any("site:github.com" in q for q in queries)

    def test_build_queries_includes_feed_terms(self, strategy):
        """Test that English queries include RSS/feed discovery terms.

        Phase 2 (2026-07-01) changed the strategy to focus on industry content
        rather than direct RSS discovery. The English pattern list now includes
        ``blog`` but no longer auto-emits ``rss`` / ``atom`` / ``feed`` / ``xml``
        — RSS discovery is delegated to other strategies. We verify the
        remaining term ``blog`` is still there.
        """
        queries = strategy._build_queries(["technology"])

        # English pattern list contains a "blog" term; the legacy four terms
        # (rss/atom/feed/xml) are no longer auto-emitted.
        assert any("blog" in q for q in queries)
        assert all("rss" not in q for q in queries)

    def test_build_queries_includes_blog_term(self, strategy):
        """Test that queries include blog term."""
        queries = strategy._build_queries(["technology"])

        assert any("blog" in q for q in queries)

    def test_build_queries_empty_keywords(self, strategy):
        """Test building queries with empty keywords."""
        queries = strategy._build_queries([])
        assert queries == []

    def test_multiple_keywords_with_site_filter(self, strategy):
        """Test building queries with multiple keywords and site filter."""
        queries = strategy._build_queries(
            ["python", "ai"],
            site_filter="github.com",
        )

        # All queries should contain site:github.com
        for query in queries:
            assert "site:github.com" in query

        # Should contain queries for both keywords
        python_queries = [q for q in queries if "python" in q]
        ai_queries = [q for q in queries if "ai" in q]
        assert len(python_queries) > 0
        assert len(ai_queries) > 0

    def test_exact_query_count(self, strategy):
        """Test exact number of queries for English keywords (Phase 2: 7 en patterns)."""
        keywords = ["python", "ai", "security"]
        queries = strategy._build_queries(keywords)

        # 7 en patterns * 3 keywords = 21 (Phase 2 changed from 4+1 = 5/keyword).
        expected_count = len(keywords) * 7
        assert len(queries) == expected_count

    def test_single_keyword_exact_query_count(self, strategy):
        """Test exact query count for a single English keyword."""
        queries = strategy._build_queries(["python"])

        # 7 en patterns * 1 keyword = 7 (Phase 2 changed from 5/keyword).
        assert len(queries) == 7

    def test_site_filter_prepended_to_query(self, strategy):
        """Test that site: filter is prepended (inserted at position 0) in feed queries."""
        queries = strategy._build_queries(["python"], site_filter="nytimes.com")

        # Feed-term queries should have site: at the beginning
        feed_queries = [q for q in queries if "rss" in q or "atom" in q or "feed" in q or "xml" in q]
        for q in feed_queries:
            assert q.startswith("site:nytimes.com")

    def test_blog_query_with_site_filter(self, strategy):
        """Test blog query format with site filter."""
        queries = strategy._build_queries(["python"], site_filter="nytimes.com")

        blog_queries = [q for q in queries if "blog" in q]
        assert len(blog_queries) == 1
        assert blog_queries[0] == "site:nytimes.com python blog"


# ---------------------------------------------------------------------------
# 20. _normalize_url() for various URL formats
# ---------------------------------------------------------------------------


class TestNormalizeUrl:
    """Test URL normalization."""

    def test_adds_https_scheme(self, strategy):
        """Test adding https:// to URL without scheme."""
        assert strategy._normalize_url("example.com") == "https://example.com"

    def test_removes_trailing_slash(self, strategy):
        """Test removing trailing slash."""
        assert strategy._normalize_url("https://example.com/") == "https://example.com"

    def test_strips_whitespace(self, strategy):
        """Test stripping whitespace."""
        assert strategy._normalize_url("  https://example.com  ") == "https://example.com"

    def test_lowercases_url(self, strategy):
        """Test lowercasing URL."""
        assert strategy._normalize_url("HTTPS://EXAMPLE.COM") == "https://example.com"

    def test_keeps_http_scheme(self, strategy):
        """Test that http:// scheme is kept (just lowercased)."""
        assert strategy._normalize_url("http://Example.COM") == "http://example.com"

    def test_removes_trailing_slash_with_path(self, strategy):
        """Test removing trailing slash from URL with path."""
        assert strategy._normalize_url("https://example.com/path/") == "https://example.com/path"

    def test_url_with_query_parameters(self, strategy):
        """Test URL with query parameters is preserved and lowercased."""
        result = strategy._normalize_url("HTTPS://EXAMPLE.COM/page?Param=Value&Other=2")
        assert result == "https://example.com/page?param=value&other=2"

    def test_url_with_fragment(self, strategy):
        """Test URL with fragment is preserved and lowercased."""
        result = strategy._normalize_url("HTTPS://EXAMPLE.COM/page#Section")
        assert result == "https://example.com/page#section"

    def test_url_with_port(self, strategy):
        """Test URL with port number is preserved."""
        result = strategy._normalize_url("HTTPS://EXAMPLE.COM:8080/path")
        assert result == "https://example.com:8080/path"

    def test_url_without_scheme_no_www(self, strategy):
        """Test URL without scheme and without www gets https:// prepended."""
        result = strategy._normalize_url("blog.example.com/feed")
        assert result == "https://blog.example.com/feed"

    def test_url_with_multiple_trailing_slashes(self, strategy):
        """Test URL with single trailing slash removed (only the last one)."""
        # The implementation only strips one trailing slash
        result = strategy._normalize_url("https://example.com/path//")
        assert result == "https://example.com/path/"

    def test_empty_path_no_trailing_slash(self, strategy):
        """Test URL with no path and no trailing slash stays unchanged."""
        result = strategy._normalize_url("https://example.com")
        assert result == "https://example.com"

    def test_combined_whitespace_scheme_and_slash(self, strategy):
        """Test combined normalization: whitespace, scheme, trailing slash."""
        result = strategy._normalize_url("  HTTP://EXAMPLE.COM/  ")
        assert result == "http://example.com"


# ---------------------------------------------------------------------------
# 21. _check_daily_reset() behavior
# ---------------------------------------------------------------------------


class TestCheckDailyReset:
    """Test _check_daily_reset behavior."""

    def test_daily_reset_resets_counter(self, strategy):
        """Test daily counter reset."""
        strategy._queries_today = 8
        strategy._reset_time = datetime.now(UTC) - timedelta(days=2)

        strategy._check_daily_reset()

        assert strategy._queries_today == 0

    def test_daily_reset_updates_reset_time(self, strategy):
        """Test that _check_daily_reset updates the reset_time to today's midnight."""
        strategy._queries_today = 8
        strategy._reset_time = datetime.now(UTC) - timedelta(days=2)

        strategy._check_daily_reset()

        expected_reset = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        assert strategy._reset_time == expected_reset

    def test_no_reset_within_same_day(self, strategy):
        """Test no reset within the same day."""
        strategy._queries_today = 5
        strategy._reset_time = datetime.now(UTC).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        strategy._check_daily_reset()

        assert strategy._queries_today == 5

    def test_reset_exactly_one_day_later(self, strategy):
        """Test reset when exactly one day has passed (boundary condition)."""
        strategy._queries_today = 10
        # Set reset_time to just over 1 day ago
        strategy._reset_time = datetime.now(UTC) - timedelta(days=1, seconds=1)

        strategy._check_daily_reset()

        assert strategy._queries_today == 0

    def test_no_reset_just_under_one_day(self, strategy):
        """Test no reset when just under one day has passed."""
        strategy._queries_today = 10
        # Set reset_time to just under 1 day ago
        strategy._reset_time = datetime.now(UTC) - timedelta(hours=23, minutes=59)

        strategy._check_daily_reset()

        assert strategy._queries_today == 10

    def test_queries_remaining_after_reset(self, strategy):
        """Test queries_remaining returns full limit after daily reset."""
        strategy._queries_today = strategy._daily_limit
        strategy._reset_time = datetime.now(UTC) - timedelta(days=2)

        assert strategy.queries_remaining == strategy._daily_limit


# ---------------------------------------------------------------------------
# 22. Phase 2 (2026-07-01): Discovery-time blacklist
# ---------------------------------------------------------------------------


class TestBlacklistConfigLoading:
    """Test that the YAML blacklist config loaded at module import is sane."""

    def test_hosts_loaded(self):
        """Top Phase 0 hostnames must be in the loaded blacklist."""
        required = {
            "baijiahao.baidu.com", "blog.csdn.net", "mp.weixin.qq.com",
            "zhuanlan.zhihu.com", "www.php.cn",
        }
        assert required.issubset(URL_BLACKLIST_HOSTS), (
            f"Missing Phase 0 hosts: {required - URL_BLACKLIST_HOSTS}"
        )

    def test_patterns_loaded(self):
        """Phase 0 URL patterns must be in the loaded list."""
        for p in ("/p/", "/view/", "/article/", "/post/", "/posts/"):
            assert p in URL_BLACKLIST_PATTERNS, f"Missing pattern {p!r}"

    def test_blog_pattern_excluded(self):
        """``/blog/`` is intentionally NOT blacklisted to keep legit blogs (BAIR)."""
        assert "/blog/" not in URL_BLACKLIST_PATTERNS

    def test_hosts_lowercase(self):
        """All hosts must be lowercased for case-insensitive matching."""
        for h in URL_BLACKLIST_HOSTS:
            assert h == h.lower(), f"Non-lowercase host: {h!r}"


class TestIsBlacklisted:
    """Test the ``_is_blacklisted`` method directly."""

    def test_block_baijiahao(self, blacklist_strategy):
        """Baijiahao (37 quarantined in Phase 0) must be blocked by hostname."""
        is_bl, reason = blacklist_strategy._is_blacklisted(
            "https://baijiahao.baidu.com/s?id=1701234567890"
        )
        assert is_bl is True
        assert reason == "hostname:baijiahao.baidu.com"

    def test_block_csdn_blog(self, blacklist_strategy):
        """CSDN blog (24 quarantined) must be blocked by hostname."""
        is_bl, reason = blacklist_strategy._is_blacklisted(
            "https://blog.csdn.net/username/article/details/123"
        )
        assert is_bl is True
        assert reason == "hostname:blog.csdn.net"

    def test_block_weixin_mp(self, blacklist_strategy):
        """WeChat MP article pages (10 quarantined) must be blocked."""
        is_bl, reason = blacklist_strategy._is_blacklisted(
            "https://mp.weixin.qq.com/s?__biz=MzA&mid=100&idx=1"
        )
        assert is_bl is True
        assert reason == "hostname:mp.weixin.qq.com"

    def test_block_zhihu_zhuanlan(self, blacklist_strategy):
        """Zhihu column (9 quarantined) must be blocked by hostname."""
        is_bl, reason = blacklist_strategy._is_blacklisted(
            "https://zhuanlan.zhihu.com/p/123456789"
        )
        assert is_bl is True
        # hostname wins over path pattern
        assert reason.startswith("hostname:")

    def test_block_php_cn(self, blacklist_strategy):
        """php.cn tutorial articles must be blocked."""
        is_bl, _ = blacklist_strategy._is_blacklisted(
            "https://www.php.cn/article/12345.html"
        )
        assert is_bl is True

    def test_block_pattern_p(self, blacklist_strategy):
        """``/p/`` path pattern (11 quarantined) must be blocked on any host."""
        is_bl, reason = blacklist_strategy._is_blacklisted(
            "https://random-host.example.org/p/987654"
        )
        assert is_bl is True
        assert reason == "pattern:/p/"

    def test_block_pattern_view(self, blacklist_strategy):
        """``/view/`` path pattern must be blocked."""
        is_bl, reason = blacklist_strategy._is_blacklisted(
            "https://docs.example.com/view/article/123"
        )
        assert is_bl is True
        assert reason == "pattern:/view/"

    def test_block_pattern_article(self, blacklist_strategy):
        """``/article/`` path pattern must be blocked."""
        is_bl, _ = blacklist_strategy._is_blacklisted(
            "https://news.example.com/article/foo-bar"
        )
        assert is_bl is True

    def test_block_pattern_post(self, blacklist_strategy):
        """``/post/`` and ``/posts/`` patterns must be blocked."""
        for url in (
            "https://forum.example.com/post/abc",
            "https://forum.example.com/posts/abc/1",
        ):
            is_bl, _ = blacklist_strategy._is_blacklisted(url)
            assert is_bl is True, f"Should block {url}"

    def test_allow_legit_blog(self, blacklist_strategy):
        """BAIR's ``/blog/`` path must NOT be blocked (regression guard)."""
        is_bl, reason = blacklist_strategy._is_blacklisted(
            "https://bair.berkeley.edu/blog/2024/01/some-post"
        )
        assert is_bl is False
        assert reason == ""

    def test_allow_legit_news_source(self, blacklist_strategy):
        """Generic legit news source (e.g. TechCrunch) must NOT be blocked."""
        is_bl, _ = blacklist_strategy._is_blacklisted(
            "https://techcrunch.com/2024/01/01/some-article/"
        )
        assert is_bl is False

    def test_allow_whitelisted_brand(self, blacklist_strategy):
        """11 品牌 (Phase 1 whitelisted) must NOT be blocked by hostname."""
        whitelisted_urls = [
            "https://www.autodesk.com/bim-360",
            "https://www.mohurd.gov.cn/xinwen/2024/01",
            "https://bim.szu.edu.cn/news/2024/01",
            "https://www.iot-cas.com/article/123",
            "https://www.home-touch.cn/solution/1",
            "https://www.ugreen.cn/products/1",
            "https://bair.berkeley.edu/blog",
            "https://www.glodon.com/news/1",
            "https://www.tsinghua.edu.cn/cre/news",
            "https://www.pwc.co.uk/real-estate",
            "https://www.hezhihulian.com/news/1",
        ]
        for url in whitelisted_urls:
            is_bl, reason = blacklist_strategy._is_blacklisted(url)
            assert is_bl is False, f"Whitelisted brand blocked: {url} (reason={reason})"

    def test_subdomain_match(self, blacklist_strategy):
        """``sub.example.com`` must match ``example.com`` blocklist entry."""
        # Put a known blocked host in the blocklist with a temp addition
        original = set(URL_BLACKLIST_HOSTS)
        URL_BLACKLIST_HOSTS.add("phase2test.example.com")
        try:
            is_bl, reason = blacklist_strategy._is_blacklisted(
                "https://sub.phase2test.example.com/path"
            )
            assert is_bl is True
            assert reason == "hostname:phase2test.example.com"
        finally:
            URL_BLACKLIST_HOSTS.discard("phase2test.example.com")
            URL_BLACKLIST_HOSTS.clear()
            URL_BLACKLIST_HOSTS.update(original)

    def test_exact_hostname_match(self, blacklist_strategy):
        """Exact hostname match must work (not just subdomain)."""
        is_bl, _ = blacklist_strategy._is_blacklisted("https://baijiahao.baidu.com")
        assert is_bl is True

    def test_empty_url_returns_not_blocked(self, blacklist_strategy):
        """Empty URL must not crash; returns not-blocked."""
        is_bl, reason = blacklist_strategy._is_blacklisted("")
        assert is_bl is False
        assert reason == ""

    def test_hostname_wins_over_pattern(self, blacklist_strategy):
        """When both hostname and pattern match, hostname reason is reported.

        The hostname match is the stronger signal (whole-class ban) and gives a
        more actionable log line. E.g. ``zhuanlan.zhihu.com/p/123`` matches
        both — the hostname is reported, not the path pattern.
        """
        is_bl, reason = blacklist_strategy._is_blacklisted(
            "https://zhuanlan.zhihu.com/p/123"
        )
        assert is_bl is True
        assert reason.startswith("hostname:")


class TestBlacklistHits:
    """Test the ``_blacklist_hits`` counter and ``blacklist_hits()`` accessor."""

    def test_initial_state(self, blacklist_strategy):
        """Hit counter starts empty after construction + clear_cache."""
        assert blacklist_strategy._blacklist_hits == {}
        assert blacklist_strategy.blacklist_hits() == {}

    def test_hits_increments_per_reason(self, blacklist_strategy):
        """Each call to ``_is_blacklisted`` increments the matching reason key."""
        for _ in range(3):
            blacklist_strategy._is_blacklisted("https://baijiahao.baidu.com/s?id=1")
        for _ in range(2):
            blacklist_strategy._is_blacklisted("https://example.com/p/abc")
        blacklist_strategy._is_blacklisted(
            "https://blog.csdn.net/user/article/details/1"
        )

        hits = blacklist_strategy.blacklist_hits()
        assert hits["hostname:baijiahao.baidu.com"] == 3
        assert hits["pattern:/p/"] == 2
        assert hits["hostname:blog.csdn.net"] == 1
        assert "hostname:mp.weixin.qq.com" not in hits

    def test_blacklist_hits_returns_copy(self, blacklist_strategy):
        """``blacklist_hits()`` returns a copy — mutating it does not affect internal state."""
        blacklist_strategy._is_blacklisted("https://baijiahao.baidu.com/s?id=1")
        snapshot = blacklist_strategy.blacklist_hits()
        snapshot["hostname:baijiahao.baidu.com"] = 999
        snapshot["injected:foo"] = 1
        assert blacklist_strategy._blacklist_hits["hostname:baijiahao.baidu.com"] == 1
        assert "injected:foo" not in blacklist_strategy._blacklist_hits

    def test_clear_cache_resets_hits(self, blacklist_strategy):
        """``clear_cache()`` resets the hit counter along with discovered URLs."""
        blacklist_strategy._is_blacklisted("https://baijiahao.baidu.com/s?id=1")
        assert blacklist_strategy._blacklist_hits
        blacklist_strategy.clear_cache()
        assert blacklist_strategy._blacklist_hits == {}

    def test_allow_url_does_not_increment(self, blacklist_strategy):
        """Allowed URLs must not create zero-valued entries in the hit counter."""
        blacklist_strategy._is_blacklisted("https://www.example.com/feed.xml")
        assert blacklist_strategy._blacklist_hits == {}


class TestSearchWebBlacklistIntegration:
    """Test that ``_search_web`` applies the blacklist to backend results.

    Backend parsers return raw results; the discovery-time gates (blacklist +
    single-article heuristic) live in ``_filter_results`` inside
    ``_search_web``. So a Bing SERP containing quarantined URLs must come out
    clean. Fake HTML mimics Bing's real ``<li class="b_algo">`` structure
    (verified 2026-11-01 via scripts/_probe_search_backends.py).
    """

    @staticmethod
    def _bing_block(url: str, title: str) -> str:
        return (
            '<li class="b_algo"><div class="b_title"><h2>'
            f'<a href="{url}">{title}</a></h2></div>'
            '<div class="b_caption"><p class="b_lineclamp4">Snippet text</p></div></li>'
        )

    @staticmethod
    def _bing_page(blocks: list[str]) -> str:
        return '<html><body><ol id="b_results">' + "".join(blocks) + "</ol></body></html>"

    def test_bing_html_filters_blacklisted_results(self, blacklist_strategy, monkeypatch):
        """Blacklisted URLs in Bing HTML must be filtered out."""
        # Fake SERP containing 3 b_algo blocks: 1 allowed, 2 blacklisted
        fake_html = self._bing_page([
            self._bing_block("https://www.example.com/feed.xml", "Example feed"),
            self._bing_block("https://baijiahao.baidu.com/s?id=1", "Baijiahao post"),
            self._bing_block("https://example.com/p/quarantine", "Quarantine"),
        ])

        class _FakeResp:
            text = fake_html
            url = "https://cn.bing.com/search?q=test"
            def raise_for_status(self): pass

        monkeypatch.setattr(
            "app.services.source_discovery.strategies.search_supplement.requests.get",
            lambda *_a, **_kw: _FakeResp(),
        )

        results = blacklist_strategy._search_web(query="test", num_results=10)
        urls = [r.url for r in results]

        assert "https://www.example.com/feed.xml" in urls
        assert "https://baijiahao.baidu.com/s?id=1" not in urls
        assert "https://example.com/p/quarantine" not in urls
        assert len(results) == 1

        # Hit counter must reflect the 2 blacklisted URLs
        hits = blacklist_strategy.blacklist_hits()
        assert hits.get("hostname:baijiahao.baidu.com") == 1
        assert hits.get("pattern:/p/") == 1

    def test_bing_html_keeps_legit_blog_path(self, blacklist_strategy, monkeypatch):
        """Bing results pointing to ``bair.berkeley.edu/blog/...`` must NOT be filtered."""
        fake_html = self._bing_page([
            self._bing_block("https://bair.berkeley.edu/blog/2024/01/post", "BAIR blog"),
            self._bing_block("https://www.example.com/feed", "Example feed"),
        ])

        class _FakeResp:
            text = fake_html
            url = "https://cn.bing.com/search?q=ai+research"
            def raise_for_status(self): pass

        monkeypatch.setattr(
            "app.services.source_discovery.strategies.search_supplement.requests.get",
            lambda *_a, **_kw: _FakeResp(),
        )

        results = blacklist_strategy._search_web(query="ai research", num_results=10)
        urls = [r.url for r in results]
        assert "https://bair.berkeley.edu/blog/2024/01/post" in urls
        assert "https://www.example.com/feed" in urls
        assert len(results) == 2
        assert blacklist_strategy._blacklist_hits == {}


class TestBackendChain:
    """Test ``_search_web`` orchestration: order, fallback, dead-marking."""

    def test_prefers_first_backend(self, strategy):
        """First backend with results wins; later backends are not called."""
        with patch.object(strategy, "_search_bing") as mock_bing, \
             patch.object(strategy, "_search_sogou") as mock_sogou:
            mock_bing.return_value = [
                SearchResult(url="https://bing-result.com", title="B", query="q", rank=1,
                             metadata={"backend": "bing"})
            ]
            results = strategy._search_web("q", 10)

            assert len(results) == 1
            assert results[0].url == "https://bing-result.com"
            assert results[0].metadata["backend"] == "bing"
            mock_sogou.assert_not_called()

    def test_falls_back_when_primary_empty(self, strategy):
        """Primary parsing to zero results falls through to the next backend."""
        with patch.object(strategy, "_search_bing") as mock_bing, \
             patch.object(strategy, "_search_sogou") as mock_sogou, \
             patch.object(strategy, "_search_so360") as mock_360:
            mock_bing.return_value = []
            mock_sogou.return_value = [
                SearchResult(url="https://sogou-result.com", title="S", query="q", rank=1,
                             metadata={"backend": "sogou"})
            ]
            results = strategy._search_web("q", 10)

            assert [r.url for r in results] == ["https://sogou-result.com"]
            mock_360.assert_not_called()
            assert strategy._backend_failures["bing"] == 1

    def test_marks_backend_dead_after_threshold(self, strategy):
        """After BACKEND_FAILURE_THRESHOLD consecutive failures the backend is skipped."""
        with patch.object(strategy, "_search_bing") as mock_bing, \
             patch.object(strategy, "_search_sogou") as mock_sogou:
            mock_bing.return_value = []
            mock_sogou.return_value = [
                SearchResult(url="https://s.com", title="S", query="q", rank=1)
            ]
            assert strategy.BACKEND_FAILURE_THRESHOLD == 2
            strategy._search_web("q1", 10)
            strategy._search_web("q2", 10)  # second consecutive failure → dead

            assert strategy._dead_backends == {"bing"}

            mock_bing.reset_mock()
            results = strategy._search_web("q3", 10)
            assert mock_bing.call_count == 0  # skipped: marked dead
            assert results[0].url == "https://s.com"

    def test_success_resets_failure_counter(self, strategy):
        """A success resets the consecutive failure counter."""
        with patch.object(strategy, "_search_bing") as mock_bing:
            mock_bing.return_value = []
            strategy._search_web("q1", 10)
            assert strategy._backend_failures["bing"] == 1

            mock_bing.return_value = [
                SearchResult(url="https://ok.com", title="OK", query="q2", rank=1)
            ]
            strategy._search_web("q2", 10)
            assert strategy._backend_failures["bing"] == 0

    def test_request_exception_falls_back(self, strategy):
        """A network error on the primary falls through to the next backend."""
        with patch.object(strategy, "_search_bing", side_effect=requests.ConnectionError("boom")), \
             patch.object(strategy, "_search_sogou") as mock_sogou:
            mock_sogou.return_value = [
                SearchResult(url="https://s.com", title="S", query="q", rank=1)
            ]
            results = strategy._search_web("q", 10)
            assert len(results) == 1
            assert strategy._backend_failures["bing"] == 1

    def test_parser_error_falls_back(self, strategy):
        """A non-network parser bug on the primary also falls through."""
        with patch.object(strategy, "_search_bing", side_effect=RuntimeError("regex bug")), \
             patch.object(strategy, "_search_sogou") as mock_sogou:
            mock_sogou.return_value = [
                SearchResult(url="https://s.com", title="S", query="q", rank=1)
            ]
            results = strategy._search_web("q", 10)
            assert len(results) == 1
            assert strategy._backend_failures["bing"] == 1

    def test_filters_blacklist_in_orchestrator(self, strategy):
        """Blacklist + single-article gates run inside ``_search_web`` for all backends."""
        with patch.object(strategy, "_search_bing") as mock_bing:
            mock_bing.return_value = [
                SearchResult(url="https://www.example.com/feed.xml", title="OK", query="q", rank=1),
                SearchResult(url="https://baijiahao.baidu.com/s?id=1", title="BJH", query="q", rank=2),
                SearchResult(url="https://example.com/p/xyz", title="P", query="q", rank=3),
                SearchResult(url="https://baike.baidu.com/item/smart-building", title="Wiki", query="q", rank=4),
            ]
            results = strategy._search_web("q", 10)

            assert [r.url for r in results] == ["https://www.example.com/feed.xml"]
            hits = strategy.blacklist_hits()
            assert hits.get("hostname:baijiahao.baidu.com") == 1
            assert hits.get("pattern:/p/") == 1

    def test_truncates_to_num_results_after_filter(self, strategy):
        """Results are truncated to num_results after filtering."""
        with patch.object(strategy, "_search_bing") as mock_bing:
            mock_bing.return_value = [
                SearchResult(url=f"https://r{i}.com", title=f"R{i}", query="q", rank=i)
                for i in range(5)
            ]
            results = strategy._search_web("q", 3)
            assert len(results) == 3

    def test_all_backends_dead_returns_empty(self, strategy):
        """When every backend is marked dead, ``_search_web`` returns empty."""
        strategy._dead_backends.update({"bing", "sogou", "so360"})
        assert strategy._search_web("q", 10) == []

    def test_clear_cache_resets_backend_health(self, strategy):
        """``clear_cache`` resets dead marking and failure counters."""
        strategy._dead_backends.add("bing")
        strategy._backend_failures["sogou"] = 1
        strategy.clear_cache()
        assert strategy._dead_backends == set()
        assert strategy._backend_failures == {}
        assert strategy.backend_health() == {"dead": set(), "failures": {}}


class TestBingParser:
    """Test ``_search_bing`` HTML parsing (direct + tracking URLs)."""

    @staticmethod
    def _bing_page(blocks: list[str]) -> str:
        return '<html><body><ol id="b_results">' + "".join(blocks) + "</ol></body></html>"

    @staticmethod
    def _ck_href(target: str) -> str:
        import base64 as _b64
        encoded = _b64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
        return f"https://www.bing.com/ck/a?!&&p=42&u=a1{encoded}&ntb=1"

    def _patch_serp(self, monkeypatch, html: str) -> None:
        class _FakeResp:
            text = html
            url = "https://cn.bing.com/search?q=q"
            def raise_for_status(self): pass

        monkeypatch.setattr(
            "app.services.source_discovery.strategies.search_supplement.requests.get",
            lambda *_a, **_kw: _FakeResp(),
        )

    def test_parses_direct_and_tracking_urls(self, strategy, monkeypatch):
        """Direct hrefs and bing.com/ck tracking URLs both yield real targets."""
        tracked_target = "https://www.glodon.com/news"
        fake_html = self._bing_page([
            '<li class="b_algo"><h2><a href="https://www.example.com/feed">'
            'Example Feed</a></h2><p class="b_lineclamp4">Industry news site</p></li>',
            f'<li class="b_algo"><h2><a href="{self._ck_href(tracked_target)}">'
            'Tracked Result</a></h2><p>Snippet text</p></li>',
            '<li class="b_algo"><h2><a href="https://www.bing.com/maps">'
            'Bing Maps</a></h2><p>Engine internal</p></li>',
        ])
        self._patch_serp(monkeypatch, fake_html)

        results = strategy._search_bing("q", 10)

        assert [r.url for r in results] == ["https://www.example.com/feed", tracked_target]
        assert results[0].title == "Example Feed"
        assert results[0].description == "Industry news site"
        assert results[0].metadata["backend"] == "bing"
        assert results[0].rank == 1
        assert results[1].title == "Tracked Result"

    def test_resolve_bing_url_direct_passthrough(self, strategy):
        """Non-bing URLs pass through unchanged."""
        url = "https://example.com/x?a=1&b=2"
        assert strategy._resolve_bing_url(url) == url

    def test_resolve_bing_url_decodes_tracking_wrapper(self, strategy):
        """``u=a1<base64url>`` decodes to the real target."""
        target = "https://news.example.org/tech"
        ck = self._ck_href(target)
        assert strategy._resolve_bing_url(ck) == target

    def test_resolve_bing_url_garbage_payload_passthrough(self, strategy):
        """Non-base64 ``u`` payloads pass through instead of raising."""
        ck = "https://www.bing.com/ck/a?!&&p=1&u=a1@@@@@@@&ntb=1"
        assert strategy._resolve_bing_url(ck).startswith("https://www.bing.com/ck/a")


class TestRedirectEngineBackends:
    """Test Sogou/360 parsing and redirect resolution."""

    SERP_HTML = (
        '<html><body>'
        '<div class="vrwrap"><h3 class="vr-title"><a '
        'href="/link?url=abc" target="_blank">广联达新闻</a></h3></div>'
        '<div class="vrwrap"><h3 class="vr-title"><a '
        'href="https://direct.example.com/feed" target="_blank">Direct</a></h3></div>'
        '</body></html>'
    )

    def _patch_dispatch(self, monkeypatch):
        """Stub requests.get: SERP fetch + redirect-page resolution."""
        calls: list[str] = []

        def fake_get(url, **_kw):
            calls.append(str(url))
            target = str(url)
            if "/link?url=" in target:
                class _LinkResp:
                    status_code = 200
                    url = target  # stays on-engine: tiny JS page, not a 302
                    text = (
                        '<meta content="always" name="referrer">'
                        '<script>window.location.replace("https://www.glodon.com/news")</script>'
                        '<noscript><META http-equiv="refresh" '
                        "content=\"0;URL='https://www.glodon.com/news'\"></noscript>"
                    )
                    def raise_for_status(self): pass
                return _LinkResp()

            class _SerpResp:
                status_code = 200
                url = "https://www.sogou.com/web?query=x"
                text = self.SERP_HTML
                def raise_for_status(self): pass
            return _SerpResp()

        monkeypatch.setattr(
            "app.services.source_discovery.strategies.search_supplement.requests.get",
            fake_get,
        )
        return calls

    def test_sogou_resolves_link_redirects(self, strategy, monkeypatch):
        """/link?url= hrefs resolve to real URLs; direct hrefs pass through."""
        calls = self._patch_dispatch(monkeypatch)

        results = strategy._search_sogou("q", 10)

        urls = [r.url for r in results]
        assert urls == ["https://www.glodon.com/news", "https://direct.example.com/feed"]
        assert results[0].metadata["backend"] == "sogou"
        assert results[0].title == "广联达新闻"
        # One SERP request + one redirect-resolution request
        assert len(calls) == 2

    def test_360_uses_q_param(self, strategy, monkeypatch):
        """``_search_so360`` issues the q= query param and tags metadata."""
        captured: dict = {}

        def fake_get(url, **kw):
            captured["url"] = str(url)
            captured["params"] = kw.get("params")
            class _Resp:
                status_code = 200
                url = "https://www.so.com/s?q=q"
                text = "<html><body></body></html>"
                def raise_for_status(self): pass
            return _Resp()

        monkeypatch.setattr(
            "app.services.source_discovery.strategies.search_supplement.requests.get",
            fake_get,
        )

        results = strategy._search_so360("智慧建筑", 10)
        assert results == []
        assert captured["params"] == {"q": "智慧建筑"}

    def test_unresolvable_redirect_skipped(self, strategy, monkeypatch):
        """Results whose redirect cannot be resolved are dropped, not kept."""
        html = '<html><body><h3><a href="/link?url=broken">Broken</a></h3></body></html>'

        def fake_get(url, **_kw):
            target = str(url)
            if "/link?url=" in target:
                class _LinkResp:
                    status_code = 200
                    url = target
                    text = "<html><body>no redirect info</body></html>"
                    def raise_for_status(self): pass
                return _LinkResp()
            class _SerpResp:
                status_code = 200
                url = "https://www.sogou.com/web?query=x"
                text = html
                def raise_for_status(self): pass
            return _SerpResp()

        monkeypatch.setattr(
            "app.services.source_discovery.strategies.search_supplement.requests.get",
            fake_get,
        )
        assert strategy._search_sogou("q", 10) == []

    def test_resolve_redirect_page_follows_302(self, strategy, monkeypatch):
        """A server-side redirect chain lands off-engine → return the final URL."""
        def fake_get(url, **_kw):
            class _Resp:
                status_code = 200
                url = "https://www.example.org/real"
                text = ""
                def raise_for_status(self): pass
            return _Resp()

        monkeypatch.setattr(
            "app.services.source_discovery.strategies.search_supplement.requests.get",
            fake_get,
        )
        assert strategy._resolve_redirect_page(
            "https://www.sogou.com/link?url=x"
        ) == "https://www.example.org/real"

    def test_resolve_redirect_page_request_failure_returns_none(self, strategy, monkeypatch):
        """Network errors during resolution yield None (result skipped)."""
        def fake_get(url, **_kw):
            raise requests.ConnectionError("down")

        monkeypatch.setattr(
            "app.services.source_discovery.strategies.search_supplement.requests.get",
            fake_get,
        )
        assert strategy._resolve_redirect_page(
            "https://www.sogou.com/link?url=x"
        ) is None

    def test_resolve_engine_redirect_href_forms(self, strategy, monkeypatch):
        """Relative /link?url= and /link?m= route to the right engine base."""
        resolved: list[str] = []

        def fake_get(url, **_kw):
            resolved.append(str(url))
            class _Resp:
                status_code = 200
                url = "https://www.example.org/ok"
                text = ""
                def raise_for_status(self): pass
            return _Resp()

        monkeypatch.setattr(
            "app.services.source_discovery.strategies.search_supplement.requests.get",
            fake_get,
        )
        assert strategy._resolve_engine_redirect("/link?url=abc") == "https://www.example.org/ok"
        assert strategy._resolve_engine_redirect("/link?m=xyz") == "https://www.example.org/ok"
        assert resolved == [
            "https://www.sogou.com/link?url=abc",
            "https://www.so.com/link?m=xyz",
        ]
        # Anything else is unusable
        assert strategy._resolve_engine_redirect("/other/path") is None


class TestEngineHostFilter:
    """Test the module-level engine-internal host check."""

    def test_engine_hosts(self):
        from app.services.source_discovery.strategies.search_supplement import (
            _is_engine_host,
        )
        assert _is_engine_host("https://www.bing.com/maps")
        assert _is_engine_host("https://cn.bing.com/search?q=x")
        assert _is_engine_host("https://www.so.com/link?m=1")
        assert _is_engine_host("https://www.sogou.com/link?url=1")

    def test_baidu_hosts_are_not_engine_hosts(self):
        """baidu.com is not scraped anymore; its hosts must reach the blacklist gate.

        Regression guard 2026-11-01: baijiahao.baidu.com results from Bing used
        to be silently dropped at parse time, bypassing the blacklist hit
        counter that the Phase 0 audit relies on.
        """
        from app.services.source_discovery.strategies.search_supplement import (
            _is_engine_host,
        )
        assert not _is_engine_host("https://baijiahao.baidu.com/s?id=1")
        assert not _is_engine_host("https://wappass.baidu.com/static/captcha")

    def test_non_engine_hosts(self):
        from app.services.source_discovery.strategies.search_supplement import (
            _is_engine_host,
        )
        assert not _is_engine_host("https://www.example.com")
        assert not _is_engine_host("https://bing.com.evil.example.com")
        assert not _is_engine_host("")
        assert not _is_engine_host("not a url")

