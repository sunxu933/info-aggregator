"""
Search Supplement Strategy for source discovery.

Uses search engines (Google Programmable Search API) to discover
additional sources beyond those found by other strategies.
"""
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source_discovery import SourceDiscovery

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SearchResult:
    """Immutable result from search engine."""

    url: str
    title: str | None = None
    description: str | None = None
    query: str | None = None
    rank: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "url": self.url,
            "title": self.title,
            "description": self.description,
            "query": self.query,
            "rank": self.rank,
            "metadata": self.metadata,
        }


class SearchSupplementStrategy:
    """
    Source discovery strategy using search engines.

    Discovers sources via:
    - Google Programmable Search API
    - Rate-limited to manage quota (100 queries/day free tier)
    - Site-specific queries for known domains
    """

    # Search API endpoints
    GOOGLE_API_ENDPOINT = "https://customsearch.googleapis.com/customsearch/v1"

    # Default rate limits
    DEFAULT_DAILY_LIMIT = 100
    DEFAULT_RESULTS_PER_QUERY = 10

    # User agent for search requests
    USER_AGENT = "Mozilla/5.0 (compatible; SearchSupplement/1.0; +https://info-aggregator.bot)"

    def __init__(
        self,
        session: AsyncSession,
        api_key: str,
        search_engine_id: str,
        daily_limit: int = DEFAULT_DAILY_LIMIT,
        results_per_query: int = DEFAULT_RESULTS_PER_QUERY,
    ) -> None:
        """
        Initialize the search supplement strategy.

        Args:
            session: Async database session
            api_key: Google Programmable Search API key
            search_engine_id: Google Custom Search Engine ID
            daily_limit: Daily query limit
            results_per_query: Number of results per query
        """
        self._session = session
        self._api_key = api_key
        self._search_engine_id = search_engine_id
        self._daily_limit = daily_limit
        self._results_per_query = results_per_query

        self._queries_today = 0
        self._reset_time = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        self._discovered_urls: set[str] = set()

        # Configure HTTP client
        self._client = httpx.Client(
            headers={"User-Agent": self.USER_AGENT},
            timeout=30,
            follow_redirects=True,
        )

        logger.info(
            "Initialized SearchSupplementStrategy with "
            f"daily_limit={daily_limit}, results_per_query={results_per_query}"
        )

    @property
    def name(self) -> str:
        """Strategy name for identification."""
        return "search_supplement"

    @property
    def queries_remaining(self) -> int:
        """Get remaining queries for today."""
        self._check_daily_reset()
        return max(0, self._daily_limit - self._queries_today)

    @property
    def discovered_urls(self) -> set[str]:
        """Get set of discovered URLs."""
        return self._discovered_urls.copy()

    def clear_cache(self) -> None:
        """Clear internal URL cache."""
        self._discovered_urls.clear()
        logger.info("Cleared URL cache")

    async def discover(
        self,
        keywords: list[str] | None = None,
        queries: list[str] | None = None,
        site_filter: str | None = None,
        limit: int | None = None,
        discovered_by_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        Discover sources using search engine queries.

        Args:
            keywords: Keywords to build queries from
            queries: Pre-built search queries
            site_filter: Optional site: filter (e.g., "nytimes.com")
            limit: Optional limit on discoveries to return
            discovered_by_id: Optional user ID who initiated discovery

        Returns:
            List of discovery dictionaries
        """
        if not keywords and not queries:
            logger.warning("No keywords or queries provided for search discovery")
            return []

        # Build queries
        if queries is None:
            queries = self._build_queries(keywords or [], site_filter)

        discoveries: list[dict[str, Any]] = []

        for query in queries:
            if limit and len(discoveries) >= limit:
                break

            # Check rate limit
            if not self.check_rate_limit():
                logger.warning("Rate limit reached for search API")
                break

            try:
                results = await self.search_google(
                    query=query,
                    num_results=min(self._results_per_query, limit - len(discoveries) if limit else self._results_per_query),
                )

                for result in results:
                    if limit and len(discoveries) >= limit:
                        break

                    # Skip if already discovered
                    normalized_url = self._normalize_url(result.url)
                    if normalized_url in self._discovered_urls:
                        continue

                    # Check database for existing discovery
                    existing = await self._session.execute(
                        select(SourceDiscovery).where(SourceDiscovery.url == normalized_url)
                    )
                    if existing.scalar_one_or_none():
                        self._discovered_urls.add(normalized_url)
                        continue

                    self._discovered_urls.add(normalized_url)

                    # Create discovery record
                    discovery_data = {
                        "url": normalized_url,
                        "title": result.title,
                        "description": result.description,
                        "discovery_method": "search_supplement",
                        "discovered_by_id": discovered_by_id,
                        "discovery_source": "google_search",
                        "discovery_metadata": {
                            "query": result.query,
                            "rank": result.rank,
                            **result.metadata,
                        },
                        "confidence": 0.4,  # Base confidence for search results
                        "is_validated": False,
                        "last_checked": datetime.now(UTC),
                    }

                    discoveries.append(discovery_data)
                    logger.info(f"Created discovery from search: {normalized_url}")

            except Exception as e:
                logger.error(f"Error searching for '{query}': {e}")
                continue

        return discoveries

    async def search_google(
        self,
        query: str,
        num_results: int = 10,
    ) -> list[SearchResult]:
        """
        Search Google using Programmable Search API.

        Args:
            query: Search query string
            num_results: Number of results to return

        Returns:
            List of SearchResult objects
        """
        if not self._api_key or not self._search_engine_id:
            logger.error("Google API credentials not configured")
            return []

        # Increment query counter
        self._queries_today += 1

        results: list[SearchResult] = []

        try:
            params = {
                "key": self._api_key,
                "cx": self._search_engine_id,
                "q": query,
                "num": num_results,
            }

            response = self._client.get(
                self.GOOGLE_API_ENDPOINT,
                params=params,
            )
            response.raise_for_status()

            data = response.json()

            # Parse search results
            for idx, item in enumerate(data.get("items", []), start=1):
                results.append(
                    SearchResult(
                        url=item.get("link", ""),
                        title=item.get("title"),
                        description=item.get("snippet"),
                        query=query,
                        rank=idx,
                        metadata={
                            "display_link": item.get("displayLink"),
                            "formatted_url": item.get("formattedUrl"),
                            "html_title": item.get("htmlTitle"),
                            "html_snippet": item.get("htmlSnippet"),
                        },
                    )
                )

            logger.info(f"Google search for '{query}' returned {len(results)} results")

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                logger.warning("Google API rate limit exceeded")
            elif e.response.status_code == 403:
                logger.error("Google API authentication failed")
            else:
                logger.error(f"Google API error: {e.response.status_code}")

        except Exception as e:
            logger.error(f"Google search failed: {e}")

        return results

    def check_rate_limit(self) -> bool:
        """
        Check if rate limit allows for more queries.

        Returns:
            True if queries can be made
        """
        self._check_daily_reset()
        return self._queries_today < self._daily_limit

    def close(self) -> None:
        """Close HTTP client."""
        self._client.close()
        logger.info("Closed search supplement HTTP client")

    def _build_queries(
        self,
        keywords: list[str],
        site_filter: str | None = None,
    ) -> list[str]:
        """
        Build search queries from keywords.

        Args:
            keywords: Keywords to build from
            site_filter: Optional site: filter

        Returns:
            List of query strings
        """
        queries: list[str] = []

        # RSS/Atom feed specific queries
        feed_terms = ["rss", "atom", "feed", "xml"]

        for keyword in keywords:
            for feed_term in feed_terms:
                query_parts = [keyword, feed_term]

                if site_filter:
                    query_parts.insert(0, f"site:{site_filter}")

                queries.append(" ".join(query_parts))

        # Add general queries without feed terms
        for keyword in keywords:
            query = f"{keyword} blog"
            if site_filter:
                query = f"site:{site_filter} {keyword} blog"
            queries.append(query)

        return queries

    def _check_daily_reset(self) -> None:
        """Check and reset daily counters if needed."""
        now = datetime.now(UTC)
        if now > self._reset_time + timedelta(days=1):
            self._queries_today = 0
            self._reset_time = now.replace(hour=0, minute=0, second=0, microsecond=0)
            logger.info("Reset daily search query counter")

    def _normalize_url(self, url: str) -> str:
        """
        Normalize URL for consistent comparison.

        Args:
            url: URL to normalize

        Returns:
            Normalized URL
        """
        url = url.strip().lower()

        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"

        if url.endswith("/"):
            url = url[:-1]

        return url


from datetime import timedelta

__all__ = ["SearchSupplementStrategy", "SearchResult"]
