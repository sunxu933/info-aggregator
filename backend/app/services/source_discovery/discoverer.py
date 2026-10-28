"""
Main Source Discoverer orchestrates all discovery strategies.

Coordinates multiple discovery strategies to find new information sources,
validates discoveries, and manages promotion to active sources.
"""
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.http_headers import browser_headers
from app.models.domain import Domain
from app.models.source import Source
from app.models.source_discovery import SourceDiscovery
from app.services.source_discovery.strategies import (
    LinkDiffusionStrategy,
    RSSDirectoryStrategy,
    SearchSupplementStrategy,
    SeedStrategy,
)

logger = logging.getLogger(__name__)

# Common RSS/Atom feed paths to probe when auto-detecting feeds.
# Ordered by likelihood of success on typical blog/CMS platforms.
_RSS_FEED_PATHS = [
    "/feed",
    "/rss",
    "/feed.xml",
    "/rss.xml",
    "/atom.xml",
    "/index.xml",
    "/feeds/posts/default",  # Blogger
    "/wp-feed",              # WordPress variant
    "/blog/feed",
    "/articles/feed",
]

# URL path patterns that indicate a single article/page, not a feed-worthy source.
# These should NOT be promoted as web_scrape sources (they'll never produce new content).
_ARTICLE_URL_PATTERNS = [
    "/item/",           # baike.baidu.com/item/...
    "/ans/",            # zhihu.com/tardis/bd/ans/...
    "/wiki/",           # docs.feishu.cn/v/wiki/...
    "/read/",           # vzkoo.com/read/...
    "/infoById/",       # ccpit.org/infoById/...
    "/paper/",          # academic papers
    "/hash/",           # neurips.cc/paper/.../hash/...
    "/doi/",            # dl.acm.org/doi/...
    "/pdf/",            # *.pdf links
    "/c_",              # government news articles (*.gov.cn/.../c_*.htm)
    "/t20",             # government news articles
    "/p/",              # some blog platforms (medium-style /p/ post URLs)
]


@dataclass(frozen=True)
class DiscoveryResult:
    """Immutable result from a discovery strategy."""

    url: str
    title: str | None = None
    description: str | None = None
    rss_url: str | None = None
    fetch_strategy: str = "rss"
    source_type: str = "rss"
    discovery_method: str = "unknown"
    discovery_source: str | None = None
    confidence: float = 0.5
    quality_estimate: float | None = None
    authority_estimate: float | None = None
    keywords: dict[str, Any] | None = None
    language: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "url": self.url,
            "title": self.title,
            "description": self.description,
            "rss_url": self.rss_url,
            "fetch_strategy": self.fetch_strategy,
            "source_type": self.source_type,
            "discovery_method": self.discovery_method,
            "discovery_source": self.discovery_source,
            "confidence": self.confidence,
            "quality_estimate": self.quality_estimate,
            "authority_estimate": self.authority_estimate,
            "keywords": self.keywords,
            "language": self.language,
            "metadata": self.metadata,
        }

    def to_source_discovery_fields(self) -> dict[str, Any]:
        """Convert to SourceDiscovery model fields."""
        return {
            "name": self.title or self.url,
            "url": self.url,
            "rss_url": self.rss_url,
            "fetch_strategy": self.fetch_strategy,
            "source_type": self.source_type,
            "discovery_method": self.discovery_method,
            "discovery_source": self.discovery_source,
            "confidence": self.confidence,
            "quality_estimate": self.quality_estimate,
            "authority_estimate": self.authority_estimate,
            "keywords": self.keywords,
            "language": self.language,
            "discovery_metadata": self.metadata,
            "is_validated": bool(self.rss_url) or self.fetch_strategy in ("web_scrape", "search", "api"),
            "last_checked": datetime.utcnow(),
        }


@dataclass
class DiscoveryStats:
    """Statistics for a discovery run."""

    total_processed: int = 0
    new_discoveries: int = 0
    updated_discoveries: int = 0
    skipped_duplicates: int = 0
    validation_failed: int = 0
    errors: int = 0
    strategy_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "total_processed": self.total_processed,
            "new_discoveries": self.new_discoveries,
            "updated_discoveries": self.updated_discoveries,
            "skipped_duplicates": self.skipped_duplicates,
            "validation_failed": self.validation_failed,
            "errors": self.errors,
            "strategy_counts": self.strategy_counts,
        }


class SourceDiscoverer:
    """
    Main orchestrator for source discovery.

    Manages multiple discovery strategies, validates discoveries,
    handles deduplication, and promotes qualified sources to active status.
    """

    # Default strategies to use.
    #
    # "rss_directory" and "seed" are FROZEN (2026-10-28): they have never
    # produced a single discovery row in production (source_discoveries
    # only ever contains link_diffusion / web_crawl / search_supplement /
    # manual), while their implementations cost ~1000 lines of maintenance.
    # The code is kept and can still be run explicitly
    # (discover(strategies=["rss_directory"])); it is simply no longer part
    # of the default run. Put a name back here to re-enable it.
    DEFAULT_STRATEGIES = ["link_diffusion", "search_supplement"]
    # Frozen strategies, kept for explicit invocation only.
    FROZEN_STRATEGIES = ["rss_directory", "seed"]

    # Confidence thresholds
    MIN_CONFIDENCE = 0.3
    PROMOTION_CONFIDENCE = 0.6

    def __init__(
        self,
        session: AsyncSession,
        config: dict[str, Any] | None = None,
    ) -> None:
        """
        Initialize the source discoverer.

        Args:
            session: Async database session
            config: Optional configuration dictionary
        """
        self._session = session
        self._config = config or {}

        # Initialize strategies
        self._seed_strategy = SeedStrategy(session=session)
        self._link_strategy = LinkDiffusionStrategy(session=session)
        self._rss_strategy = RSSDirectoryStrategy(session=session)

        # Search strategy: Baidu HTML scraping (single backend, no API key needed)
        # Baidu is directly accessible from corporate networks — no proxy/SSL config needed.
        self._search_strategy = SearchSupplementStrategy(
            session=session,
            daily_limit=(config.get("search_daily_limit", 100) if config else 100),
            results_per_query=(config.get("search_results_per_query", 10) if config else 10),
        )

        self._strategies = {
            "seed": self._seed_strategy,
            "link_diffusion": self._link_strategy,
            "rss_directory": self._rss_strategy,
            "search_supplement": self._search_strategy,
        }

        logger.info("Initialized SourceDiscoverer with strategies: %s", list(self._strategies.keys()))

    async def discover(
        self,
        domain_id: int | None = None,
        strategies: list[str] | None = None,
        limit: int | None = None,
        **kwargs: Any,
    ) -> DiscoveryStats:
        """
        Execute discovery process using specified strategies.

        Args:
            domain_id: Optional domain ID to filter discoveries
            strategies: List of strategy names to use (default: all)
            limit: Optional limit on total discoveries
            **kwargs: Additional strategy-specific parameters

        Returns:
            DiscoveryStats with discovery run statistics
        """
        stats = DiscoveryStats()

        # Determine which strategies to use
        strategy_names = strategies or self.DEFAULT_STRATEGIES
        active_strategies = {k: v for k, v in self._strategies.items() if k in strategy_names}

        if not active_strategies:
            logger.warning("No valid discovery strategies specified")
            return stats

        logger.info("Starting discovery with strategies: %s", list(active_strategies.keys()))

        # Get domain configuration if provided
        domain_config = await self._get_domain_config(domain_id)

        # Run each strategy
        for strategy_name, strategy in active_strategies.items():
            try:
                logger.info(f"Running {strategy_name} discovery strategy")

                strategy_kwargs = self._prepare_strategy_kwargs(
                    strategy_name, domain_config, kwargs
                )

                discoveries = await strategy.discover(**strategy_kwargs)

                logger.info(f"{strategy_name} found {len(discoveries)} potential sources")

                # Process and store discoveries
                for discovery_dict in discoveries[:limit] if limit else discoveries:
                    result = await self._process_discovery(
                        discovery_dict,
                        strategy_name,
                        domain_id,
                    )
                    stats.total_processed += 1
                    stats.strategy_counts[strategy_name] = (
                        stats.strategy_counts.get(strategy_name, 0) + 1
                    )

                    if result == "new":
                        stats.new_discoveries += 1
                    elif result == "updated":
                        stats.updated_discoveries += 1
                    elif result == "duplicate":
                        stats.skipped_duplicates += 1
                    elif result == "failed":
                        stats.validation_failed += 1

            except Exception as e:
                logger.error(f"Error in {strategy_name} discovery: {e}", exc_info=True)
                stats.errors += 1
                continue

        logger.info("Discovery complete. Stats: %s", stats.to_dict())
        return stats

    async def validate_and_store(
        self,
        discovery_results: list[DiscoveryResult],
        domain_id: int | None = None,
    ) -> DiscoveryStats:
        """
        Validate and store discovery results.

        Args:
            discovery_results: List of DiscoveryResult objects
            domain_id: Optional domain ID to associate with discoveries

        Returns:
            DiscoveryStats with validation statistics
        """
        stats = DiscoveryStats()
        stats.total_processed = len(discovery_results)

        for result in discovery_results:
            try:
                # Validate confidence threshold
                if result.confidence < self.MIN_CONFIDENCE:
                    stats.validation_failed += 1
                    logger.debug(f"Skipping {result.url} - confidence below threshold")
                    continue

                # Check for duplicates
                existing = await self._find_existing_discovery(result.url)

                if existing:
                    # Update existing discovery if newer data is better
                    if result.confidence > existing.confidence:
                        await self._update_discovery(existing, result, domain_id)
                        stats.updated_discoveries += 1
                    else:
                        stats.skipped_duplicates += 1
                    continue

                # Create new discovery
                await self._create_discovery(result, domain_id)
                stats.new_discoveries += 1

            except Exception as e:
                logger.error(f"Error storing discovery for {result.url}: {e}", exc_info=True)
                stats.errors += 1

        return stats

    async def promote_to_source(
        self,
        discovery_id: int,
    ) -> Source | None:
        """
        Promote a validated discovery to an active source.

        Args:
            discovery_id: ID of the SourceDiscovery to promote

        Returns:
            Created Source object, or None if promotion failed
        """
        # Get discovery
        result = await self._session.execute(
            select(SourceDiscovery).where(SourceDiscovery.id == discovery_id)
        )
        discovery = result.scalar_one_or_none()

        if not discovery:
            logger.warning(f"Discovery {discovery_id} not found")
            return None

        # Check if can be promoted
        if not discovery.can_promote():
            logger.warning(
                f"Discovery {discovery_id} cannot be promoted: "
                f"validated={discovery.is_validated}, rss_url={discovery.rss_url}"
            )
            return None

        # Check if source already exists
        existing = await self._session.execute(
            select(Source).where(Source.url == discovery.url)
        )
        if existing.scalar_one_or_none():
            logger.warning(f"Source already exists for URL: {discovery.url}")
            return None

        # Create new source
        source = Source(
            domain_id=discovery.domain_id,
            name=discovery.name,
            url=discovery.url,
            rss_url=discovery.rss_url,
            fetch_strategy=discovery.fetch_strategy,
            source_type=discovery.source_type,
            discovery_method=discovery.discovery_method,
            discovery_metadata=discovery.discovery_metadata,
            discovery_confidence=discovery.confidence,
            quality_score=discovery.quality_estimate,
            status="active",
            is_active=True,
        )

        self._session.add(source)
        await self._session.flush()

        # Mark discovery as promoted
        discovery.mark_promoted(source.id)

        logger.info(f"Promoted discovery {discovery_id} to source {source.id}")
        return source

    async def batch_promote(
        self,
        min_confidence: float = 0.6,
        limit: int | None = None,
    ) -> list[Source]:
        """
        Batch promote validated discoveries to active sources.

        Args:
            min_confidence: Minimum confidence threshold for promotion
            limit: Optional limit on number of promotions

        Returns:
            List of promoted Source objects
        """
        # Find discoveries ready for promotion
        query = (
            select(SourceDiscovery)
            .where(
                and_(
                    SourceDiscovery.is_validated,
                    SourceDiscovery.is_promoted.is_not(True),
                    SourceDiscovery.confidence >= min_confidence,
                    or_(
                        SourceDiscovery.rss_url.isnot(None),
                        SourceDiscovery.fetch_strategy.in_(
                            # rss：URL 本身即 feed 的发现（rss_url 为空也允许）
                            ["web_scrape", "search", "api", "rss"]
                        ),
                    ),
                )
            )
            .order_by(SourceDiscovery.confidence.desc())
        )

        if limit:
            query = query.limit(limit)

        result = await self._session.execute(query)
        discoveries = result.scalars().all()

        promoted: list[Source] = []

        for discovery in discoveries:
            try:
                # 兜底：提升前再做一次严格格式校验，拦截任何在验证阶段
                # 漏网的垃圾 URL（工具站/隐私页/黑名单域名等）。
                from app.services.source_discovery.validators.url_validator import (
                    URLValidator,
                )

                fmt = URLValidator().validate_format(discovery.url)
                if not fmt.is_valid:
                    discovery.mark_rejected(
                        f"Promotion blocked by strict URL check: {fmt.reason}"
                    )
                    logger.warning(
                        f"Blocked promotion of discovery {discovery.id}: {fmt.reason}"
                    )
                    continue

                source = await self.promote_to_source(discovery.id)
                if source:
                    promoted.append(source)
            except Exception as e:
                logger.error(f"Failed to promote discovery {discovery.id}: {e}")
                continue

        logger.info(f"Batch promoted {len(promoted)} sources")
        return promoted

    async def cleanup_old_discoveries(
        self,
        days: int = 30,
        keep_promoted: bool = True,
    ) -> int:
        """
        Clean up old, unpromoted discoveries.

        Args:
            days: Age threshold in days
            keep_promoted: Whether to keep promoted discoveries

        Returns:
            Number of discoveries deleted
        """
        from datetime import timedelta

        from sqlalchemy import delete

        cutoff = datetime.now(UTC) - timedelta(days=days)

        # Build delete query
        conditions = [
            SourceDiscovery.created_at < cutoff,
            SourceDiscovery.is_promoted.is_not(True),
        ]

        if keep_promoted:
            conditions.append(SourceDiscovery.is_promoted.is_not(True))

        stmt = delete(SourceDiscovery).where(and_(*conditions))

        result = await self._session.execute(stmt)
        deleted_count = result.rowcount

        logger.info(f"Cleaned up {deleted_count} old discoveries")
        return deleted_count

    async def close(self) -> None:
        """Close all strategy HTTP clients."""
        await self._link_strategy.close()
        await self._rss_strategy.close()
        if self._search_strategy:
            self._search_strategy.close()
        logger.info("Closed all strategy clients")

    async def _get_domain_config(self, domain_id: int | None) -> dict[str, Any]:
        """
        Get domain configuration for discovery.

        Args:
            domain_id: Optional domain ID

        Returns:
            Domain configuration dictionary
        """
        if not domain_id:
            return {}

        result = await self._session.execute(
            select(Domain).where(Domain.id == domain_id)
        )
        domain = result.scalar_one_or_none()

        if not domain:
            return {}

        return {
            "keywords": domain.keywords or {},
            "description": domain.description,
        }

    def _prepare_strategy_kwargs(
        self,
        strategy_name: str,
        domain_config: dict[str, Any],
        kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Prepare strategy-specific kwargs.

        Args:
            strategy_name: Name of the strategy
            domain_config: Domain configuration
            kwargs: Additional kwargs from discover() call

        Returns:
            Strategy-specific kwargs dictionary
        """
        base_kwargs = {
            "discovered_by_id": kwargs.get("discovered_by_id"),
            "limit": kwargs.get("limit"),
        }

        if strategy_name == "seed":
            return {**base_kwargs}

        if strategy_name == "link_diffusion":
            return {
                **base_kwargs,
                "source_urls": kwargs.get("source_urls"),
            }

        if strategy_name == "rss_directory":
            keywords = list(domain_config.get("keywords", {}).keys()) or kwargs.get("keywords", [])
            return {
                **base_kwargs,
                "keywords": keywords,
                "categories": kwargs.get("categories"),
                "directories": kwargs.get("directories"),
            }

        if strategy_name == "search_supplement":
            keywords = list(domain_config.get("keywords", {}).keys()) or kwargs.get("keywords", [])
            return {
                **base_kwargs,
                "keywords": keywords,
                "queries": kwargs.get("queries"),
                "site_filter": kwargs.get("site_filter"),
            }

        return base_kwargs

    async def _process_discovery(
        self,
        discovery_dict: dict[str, Any],
        strategy_name: str,
        domain_id: int | None,
    ) -> str:
        """
        Process a single discovery from a strategy.

        Filters out individual article pages (which never produce new content)
        and auto-detects RSS feeds for blog/website homepages.

        Args:
            discovery_dict: Discovery data from strategy
            strategy_name: Name of the strategy that found it
            domain_id: Optional domain ID

        Returns:
            Processing result: "new", "updated", "duplicate", or "failed"
        """
        url = discovery_dict.get("url")
        if not url:
            return "failed"

        # Filter 1: Skip individual article pages — they'll never produce new content
        if self._is_article_page(url):
            logger.debug(f"Skipping article page (not a feed source): {url}")
            return "failed"

        # Filter 2: If no rss_url provided, try to auto-detect RSS feed
        if not discovery_dict.get("rss_url") and discovery_dict.get("fetch_strategy") != "rss":
            rss_url = await self._try_detect_rss_feed(url)
            if rss_url:
                discovery_dict["rss_url"] = rss_url
                discovery_dict["fetch_strategy"] = "rss"
                discovery_dict["source_type"] = "rss"
                logger.info(f"Auto-detected RSS feed for {url} -> {rss_url}")

        # Check for existing discovery
        existing = await self._find_existing_discovery(url)

        if existing:
            # Update if new confidence is higher
            new_confidence = discovery_dict.get("quality_score") or 0.5
            if new_confidence > existing.confidence:
                await self._update_discovery_from_dict(existing, discovery_dict, domain_id)
                return "updated"
            return "duplicate"

        # Create new discovery
        try:
            await self._create_discovery_from_dict(discovery_dict, strategy_name, domain_id)
            return "new"
        except IntegrityError:
            # URL 唯一约束冲突（策略间归一化差异/并发竞争）：回滚本次插入，
            # 避免把共享 session 留在 failed 事务状态导致整轮发现作废。
            await self._session.rollback()
            logger.info(
                f"Discovery url already exists (unique conflict), treated as duplicate: "
                f"{discovery_dict.get('url')}"
            )
            return "duplicate"

    async def _find_existing_discovery(self, url: str) -> SourceDiscovery | None:
        """
        Find existing discovery by URL.

        Args:
            url: URL to search for

        Returns:
            Existing SourceDiscovery or None
        """
        result = await self._session.execute(
            select(SourceDiscovery).where(SourceDiscovery.url == url)
        )
        return result.scalar_one_or_none()

    @staticmethod
    def _is_article_page(url: str) -> bool:
        """
        Check if a URL looks like an individual article/page rather than
        a feed-worthy source (blog homepage, news index, etc.).

        Article pages will never produce new content on subsequent fetches,
        so they should not be added as sources.
        """
        parsed = urlparse(url)
        path = parsed.path.lower()

        # Root or very short paths are likely homepages — keep them
        if len(path) <= 1 or path == "/":
            return False

        # Check against known article URL patterns
        for pattern in _ARTICLE_URL_PATTERNS:
            if pattern in path:
                return True

        # URLs ending in .pdf, .doc, .docx are documents, not feeds
        if path.endswith((".pdf", ".doc", ".docx", ".ppt", ".pptx")):
            return True

        # URLs with date-like segments (YYYY/MM/DD or YYYY-MM-DD) are articles
        import re
        if re.search(r"/(20\d{2}[/\-]\d{1,2}[/\-]\d{1,2})/", path):
            return True

        # URLs with very long path segments (likely article slugs, not feed paths)
        segments = [s for s in path.split("/") if s]
        if segments and len(segments[-1]) > 60:
            return True

        return False

    @staticmethod
    async def _try_detect_rss_feed(url: str) -> str | None:
        """
        Try to find an RSS/Atom feed for a given URL by probing common paths.

        Checks the URL's HTML for <link rel="alternate" type="application/rss+xml">
        tags first, then falls back to probing common feed paths.

        Args:
            url: Base URL of the website

        Returns:
            RSS feed URL if found, None otherwise
        """
        parsed = urlparse(url)
        base_url = f"{parsed.scheme}://{parsed.netloc}"

        # Step 1: Fetch the page and look for <link rel="alternate"> RSS tags
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
                resp = await client.get(
                    url,
                    headers=browser_headers(),
                )
                if resp.status_code == 200:
                    # Check for RSS link tags in HTML
                    text = resp.text[:5000].lower()
                    import re
                    matches = re.findall(
                        r'<link[^>]+type=["\']application/(?:rss|atom)\+xml["\'][^>]+href=["\']([^"\']+)["\']',
                        text,
                    )
                    if matches:
                        feed_url = matches[0]
                        if not feed_url.startswith("http"):
                            feed_url = urljoin(base_url, feed_url)
                        return feed_url
        except Exception:
            pass  # Best-effort; continue to path probing

        # Step 2: Probe common RSS feed paths
        try:
            async with httpx.AsyncClient(timeout=5, follow_redirects=True) as client:
                for path in _RSS_FEED_PATHS:
                    feed_url = base_url + path
                    try:
                        resp = await client.head(
                            feed_url,
                            headers=browser_headers(),
                        )
                        content_type = resp.headers.get("content-type", "")
                        if resp.status_code == 200 and (
                            "xml" in content_type or "rss" in content_type
                        ):
                            return feed_url
                    except Exception:
                        continue
        except Exception:
            pass

        return None

    async def _create_discovery(
        self,
        result: DiscoveryResult,
        domain_id: int | None,
    ) -> SourceDiscovery:
        """
        Create a new SourceDiscovery from DiscoveryResult.

        Args:
            result: DiscoveryResult object
            domain_id: Optional domain ID

        Returns:
            Created SourceDiscovery
        """
        discovery = SourceDiscovery(
            domain_id=domain_id,
            **result.to_source_discovery_fields(),
        )

        self._session.add(discovery)
        await self._session.flush()

        logger.debug(f"Created discovery for {result.url}")
        return discovery

    async def _create_discovery_from_dict(
        self,
        discovery_dict: dict[str, Any],
        strategy_name: str,
        domain_id: int | None,
    ) -> SourceDiscovery:
        """
        Create a new SourceDiscovery from dictionary.

        Args:
            discovery_dict: Discovery data dictionary
            strategy_name: Strategy name
            domain_id: Optional domain ID

        Returns:
            Created SourceDiscovery
        """
        # Map dictionary fields to model fields
        fields = {
            "domain_id": domain_id,
            # P0 #7 (2026-06-30): 优先用对齐模型的 `name` 字段, 老 strategy
            # 仍传 `title`, 兼容读取.
            "name": (
                (discovery_dict.get("name") or discovery_dict.get("title") or discovery_dict["url"])[:200]
            ),
            "url": discovery_dict["url"][:500],
            "rss_url": discovery_dict.get("rss_url"),
            "fetch_strategy": (discovery_dict.get("fetch_strategy") or "rss")[:50],
            "source_type": (discovery_dict.get("source_type") or "rss")[:50],
            "discovery_method": discovery_dict.get(
                "discovery_method",
                strategy_name,
            ),
            "discovery_source": (
                discovery_dict.get("metadata")
                if isinstance(discovery_dict.get("metadata"), dict)
                else {}
            ).get("directory"),
            "discovery_metadata": discovery_dict.get("metadata"),
            "confidence": discovery_dict.get("quality_score", 0.5),
            "description": discovery_dict.get("description"),
            "keywords": {"tags": discovery_dict.get("suggested_tags")} if discovery_dict.get("suggested_tags") else None,
            "language": discovery_dict.get("language"),
            "is_validated": bool(discovery_dict.get("rss_url")) or discovery_dict.get("fetch_strategy") in ("web_scrape", "search", "api"),
            "last_checked": datetime.utcnow(),
        }

        discovery = SourceDiscovery(**fields)

        self._session.add(discovery)
        await self._session.flush()

        logger.debug(f"Created discovery from dict for {discovery.url}")
        return discovery

    async def _update_discovery(
        self,
        existing: SourceDiscovery,
        result: DiscoveryResult,
        domain_id: int | None,
    ) -> None:
        """
        Update existing discovery with new data.

        Args:
            existing: Existing SourceDiscovery
            result: New DiscoveryResult
            domain_id: Optional domain ID
        """
        existing.name = result.title or existing.name
        existing.description = result.description or existing.description
        existing.rss_url = result.rss_url or existing.rss_url
        existing.confidence = result.confidence
        existing.quality_estimate = result.quality_estimate or existing.quality_estimate
        existing.authority_estimate = result.authority_estimate or existing.authority_estimate
        existing.keywords = result.keywords or existing.keywords
        existing.language = result.language or existing.language
        existing.last_checked = datetime.utcnow()

        if result.metadata:
            existing.discovery_metadata = {
                **(existing.discovery_metadata or {}),
                **result.metadata,
            }

    async def _update_discovery_from_dict(
        self,
        existing: SourceDiscovery,
        discovery_dict: dict[str, Any],
        domain_id: int | None,
    ) -> None:
        """
        Update existing discovery from dictionary.

        Args:
            existing: Existing SourceDiscovery
            discovery_dict: New discovery data
            domain_id: Optional domain ID
        """
        # P0 #7 (2026-06-30): 优先用对齐模型的 `name` 字段, 老 strategy 仍传 `title`.
        new_name = (
            discovery_dict.get("name")
            or discovery_dict.get("title")
        )
        if new_name:
            existing.name = new_name

        if discovery_dict.get("description"):
            existing.description = discovery_dict["description"]

        if discovery_dict.get("rss_url"):
            existing.rss_url = discovery_dict["rss_url"]

        if discovery_dict.get("quality_score"):
            existing.confidence = discovery_dict["quality_score"]

        if discovery_dict.get("suggested_tags"):
            existing.keywords = {"tags": discovery_dict["suggested_tags"]}

        if discovery_dict.get("language"):
            existing.language = discovery_dict["language"]

        existing.last_checked = datetime.utcnow()


__all__ = [
    "SourceDiscoverer",
    "DiscoveryResult",
    "DiscoveryStats",
]
