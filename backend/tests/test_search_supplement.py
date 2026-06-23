"""
Tests for Search Supplement Strategy.

Covers search queries, rate limiting, URL normalization,
query building, and discovery workflow.
"""
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services.source_discovery.strategies.search_supplement import (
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
        """Test initialization with custom parameters."""
        strategy = SearchSupplementStrategy(
            session=mock_session,
            api_key="key123",
            search_engine_id="engine456",
            daily_limit=50,
            results_per_query=8,
        )

        assert strategy._api_key == "key123"
        assert strategy._search_engine_id == "engine456"
        assert strategy._daily_limit == 50
        assert strategy._results_per_query == 8

    def test_init_default_params(self, mock_session):
        """Test initialization with default parameters."""
        strategy = SearchSupplementStrategy(
            session=mock_session,
            api_key="key",
            search_engine_id="engine",
        )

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
        assert strategy._client is not None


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
        with patch.object(strategy, "search_google") as mock_search:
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
        with patch.object(strategy, "search_google") as mock_search:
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
        with patch.object(strategy, "search_google") as mock_search, \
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
        with patch.object(strategy, "search_google") as mock_search:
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
        with patch.object(strategy, "search_google") as mock_search:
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

        with patch.object(strategy, "search_google") as mock_search:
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
        with patch.object(strategy, "search_google") as mock_search:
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
        with patch.object(strategy, "search_google") as mock_search, \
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
        with patch.object(strategy, "search_google") as mock_search:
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
        with patch.object(strategy, "search_google") as mock_search:
            mock_search.return_value = [
                SearchResult(
                    url="https://example.com/article",
                    title="Test Article",
                    description="A description",
                    query="test query",
                    rank=3,
                    metadata={"display_link": "example.com"},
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
            assert discovery["discovery_source"] == "google_search"
            assert discovery["confidence"] == 0.4
            assert discovery["is_validated"] is False
            assert discovery["discovered_by_id"] is None
            assert "last_checked" in discovery
            assert discovery["discovery_metadata"]["query"] == "test query"
            assert discovery["discovery_metadata"]["rank"] == 3
            assert discovery["discovery_metadata"]["display_link"] == "example.com"

    @pytest.mark.asyncio
    async def test_discover_continues_after_search_exception(self, strategy, mock_session):
        """Test discover continues to next query when search_google raises an exception."""
        call_count = 0

        async def side_effect(query, num_results=10):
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

        with patch.object(strategy, "search_google", side_effect=side_effect):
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
        with patch.object(strategy, "search_google") as mock_search:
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
        with patch.object(strategy, "search_google") as mock_search:
            mock_search.return_value = []
            mock_session.execute.return_value = MagicMock(
                scalar_one_or_none=MagicMock(return_value=None)
            )

            await strategy.discover(queries=["test"], limit=3)

            # num_results should be min(results_per_query, remaining limit)
            call_args = mock_search.call_args
            assert call_args[1]["num_results"] <= strategy._results_per_query


# ---------------------------------------------------------------------------
# 11. search_google() with successful response
# 12. search_google() with 429 rate limit error
# 13. search_google() with 403 auth error
# 14. search_google() with other HTTP error
# 15. search_google() with generic exception
# 16. search_google() with no API credentials
# ---------------------------------------------------------------------------


class TestSearchGoogle:
    """Test Google search functionality."""

    @pytest.mark.asyncio
    async def test_search_google_success(self, strategy):
        """Test successful Google search."""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "items": [
                {
                    "link": "https://example.com/article1",
                    "title": "Article 1",
                    "snippet": "Description 1",
                    "displayLink": "example.com",
                    "formattedUrl": "https://example.com/article1",
                    "htmlTitle": "<b>Article 1</b>",
                    "htmlSnippet": "<b>Description</b> 1",
                },
                {
                    "link": "https://example.com/article2",
                    "title": "Article 2",
                    "snippet": "Description 2",
                },
            ]
        }
        mock_response.raise_for_status = MagicMock()

        with patch.object(strategy._client, "get", return_value=mock_response):
            results = await strategy.search_google("test query", num_results=5)

            assert len(results) == 2
            assert results[0].url == "https://example.com/article1"
            assert results[0].title == "Article 1"
            assert results[0].description == "Description 1"
            assert results[0].query == "test query"
            assert results[0].rank == 1
            assert results[0].metadata["display_link"] == "example.com"
            assert results[0].metadata["formatted_url"] == "https://example.com/article1"
            assert results[0].metadata["html_title"] == "<b>Article 1</b>"
            assert results[1].rank == 2

    @pytest.mark.asyncio
    async def test_search_google_no_results(self, strategy):
        """Test Google search with no results."""
        mock_response = MagicMock()
        mock_response.json.return_value = {}
        mock_response.raise_for_status = MagicMock()

        with patch.object(strategy._client, "get", return_value=mock_response):
            results = await strategy.search_google("obscure query")

            assert results == []

    @pytest.mark.asyncio
    async def test_search_google_no_credentials(self, mock_session):
        """Test Google search with no API credentials returns empty and does not increment counter."""
        strategy = SearchSupplementStrategy(
            session=mock_session,
            api_key="",
            search_engine_id="",
        )

        initial_count = strategy._queries_today
        results = await strategy.search_google("test")
        assert results == []
        # Counter should NOT increment when credentials are missing
        assert strategy._queries_today == initial_count

    @pytest.mark.asyncio
    async def test_search_google_increments_counter(self, strategy):
        """Test that search_google increments the query counter."""
        mock_response = MagicMock()
        mock_response.json.return_value = {}
        mock_response.raise_for_status = MagicMock()

        initial_count = strategy._queries_today

        with patch.object(strategy._client, "get", return_value=mock_response):
            await strategy.search_google("test")

        assert strategy._queries_today == initial_count + 1

    @pytest.mark.asyncio
    async def test_search_google_rate_limit_429(self, strategy):
        """Test Google search with rate limit error (429)."""
        mock_response = MagicMock()
        mock_response.status_code = 429

        with patch.object(strategy._client, "get") as mock_get:
            mock_get.side_effect = httpx.HTTPStatusError(
                "Rate limited",
                request=MagicMock(),
                response=mock_response,
            )

            results = await strategy.search_google("test")
            assert results == []

    @pytest.mark.asyncio
    async def test_search_google_auth_error_403(self, strategy):
        """Test Google search with authentication error (403)."""
        mock_response = MagicMock()
        mock_response.status_code = 403

        with patch.object(strategy._client, "get") as mock_get:
            mock_get.side_effect = httpx.HTTPStatusError(
                "Forbidden",
                request=MagicMock(),
                response=mock_response,
            )

            results = await strategy.search_google("test")
            assert results == []

    @pytest.mark.asyncio
    async def test_search_google_other_http_error(self, strategy):
        """Test Google search with a generic HTTP error (not 429 or 403)."""
        mock_response = MagicMock()
        mock_response.status_code = 500

        with patch.object(strategy._client, "get") as mock_get:
            mock_get.side_effect = httpx.HTTPStatusError(
                "Internal Server Error",
                request=MagicMock(),
                response=mock_response,
            )

            results = await strategy.search_google("test")
            assert results == []

    @pytest.mark.asyncio
    async def test_search_google_generic_exception(self, strategy):
        """Test Google search with a non-HTTP generic exception."""
        with patch.object(strategy._client, "get") as mock_get:
            mock_get.side_effect = ConnectionError("Network unreachable")

            results = await strategy.search_google("test")
            assert results == []

    @pytest.mark.asyncio
    async def test_search_google_sends_correct_params(self, strategy):
        """Test that search_google sends correct parameters to the API."""
        mock_response = MagicMock()
        mock_response.json.return_value = {}
        mock_response.raise_for_status = MagicMock()

        with patch.object(strategy._client, "get", return_value=mock_response) as mock_get:
            await strategy.search_google("python rss", num_results=7)

            mock_get.assert_called_once()
            call_kwargs = mock_get.call_args
            assert call_kwargs[0][0] == SearchSupplementStrategy.GOOGLE_API_ENDPOINT
            params = call_kwargs[1]["params"]
            assert params["key"] == "test-api-key"
            assert params["cx"] == "test-engine-id"
            assert params["q"] == "python rss"
            assert params["num"] == 7

    @pytest.mark.asyncio
    async def test_search_google_counter_increments_even_on_error(self, strategy):
        """Test that query counter increments even when HTTP error occurs."""
        initial_count = strategy._queries_today

        with patch.object(strategy._client, "get") as mock_get:
            mock_get.side_effect = httpx.HTTPStatusError(
                "Error",
                request=MagicMock(),
                response=MagicMock(status_code=500),
            )

            await strategy.search_google("test")

        # Counter increments before the try block's API call
        assert strategy._queries_today == initial_count + 1

    @pytest.mark.asyncio
    async def test_search_google_item_missing_link(self, strategy):
        """Test handling of search result item with missing link field."""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "items": [
                {
                    "title": "No Link Article",
                    "snippet": "Description",
                },
            ]
        }
        mock_response.raise_for_status = MagicMock()

        with patch.object(strategy._client, "get", return_value=mock_response):
            results = await strategy.search_google("test")

            assert len(results) == 1
            assert results[0].url == ""


# ---------------------------------------------------------------------------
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

    def test_close_calls_client_close(self, strategy):
        """Test closing HTTP client."""
        with patch.object(strategy._client, "close") as mock_close:
            strategy.close()
            mock_close.assert_called_once()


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
        """Test that queries include RSS/Atom feed terms."""
        queries = strategy._build_queries(["technology"])

        assert any("rss" in q for q in queries)
        assert any("atom" in q for q in queries)
        assert any("feed" in q for q in queries)
        assert any("xml" in q for q in queries)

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
        """Test exact number of queries: 4 feed_terms * num_keywords + num_keywords blog terms."""
        keywords = ["python", "ai", "security"]
        queries = strategy._build_queries(keywords)

        # 4 feed terms * 3 keywords + 3 blog terms = 12 + 3 = 15
        expected_count = len(keywords) * 4 + len(keywords)
        assert len(queries) == expected_count

    def test_single_keyword_exact_query_count(self, strategy):
        """Test exact query count for a single keyword."""
        queries = strategy._build_queries(["python"])

        # 4 feed terms * 1 keyword + 1 blog term = 5
        assert len(queries) == 5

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
