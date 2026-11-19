"""
Main Source Discoverer orchestrates all discovery strategies.

Coordinates multiple discovery strategies to find new information sources,
validates discoveries, and manages promotion to active sources.
"""
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast
from urllib.parse import urljoin, urlparse

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.http_headers import browser_headers
from app.core.ssrf import ssrf_guarded_client
from app.models.domain import Domain
from app.models.source import Source
from app.models.source_discovery import SourceDiscovery
from app.services.source_discovery.domain_relevance import (
    DOMAIN_RELEVANCE_PROMOTE_THRESHOLD,
    QUALITY_PROMOTE_THRESHOLD,
)
from app.services.source_discovery.strategies import (
    LinkDiffusionStrategy,
    RSSDirectoryStrategy,
    SearchSupplementStrategy,
    SeedStrategy,
)
from app.utils.timeutils import utcnow_naive

logger = logging.getLogger(__name__)


def _extract_discovery_metadata(discovery_dict: dict[str, Any]) -> Any:
    """Pull the provenance blob out of a strategy's discovery dict.

    Strategies disagree on the key name: ``link_diffusion`` uses
    ``metadata`` (it has to, because it serialises to a JSON string), while
    ``seed`` and ``search_supplement`` use ``discovery_metadata``. The
    translator used to read ``metadata`` only, which silently dropped the
    query/rank provenance of every search and seed candidate.
    """
    for key in ("metadata", "discovery_metadata"):
        value = discovery_dict.get(key)
        if value is not None:
            return value
    return None


def _resolve_confidence(discovery_dict: dict[str, Any]) -> float:
    """Resolve the confidence value for a newly created discovery.

    Priority: explicit ``confidence`` -> legacy ``quality_score`` -> 0.5.
    Never returns None: ``SourceDiscovery.confidence`` is NOT NULL, and a
    strategy that passes ``quality_score: None`` used to write NULL.
    """
    for key in ("confidence", "quality_score"):
        value = discovery_dict.get(key)
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
    return 0.5


def _host_of(url: str | None) -> str:
    """Normalised host of a URL ("www." stripped) for de-duplication."""
    if not url:
        return ""
    host = urlparse(url).netloc.lower().split("@")[-1]
    if host.startswith("www."):
        host = host[4:]
    return host


# Query parameters that mean "this URL just proxies to another URL":
# redirect handlers, link shorteners, CGI endpoints. A page a human reads
# never names its target like that.
_PROXY_QUERY_PARAMS = (
    "url=",
    "target=",
    "redirect=",
    "redir=",
    "goto=",
    "qurl=",
    "target_url=",
    "return_url=",
)


def _is_proxy_endpoint(url: str | None) -> bool:
    """True for redirect/handler endpoints that are not sources themselves."""
    if not url:
        return False
    query = urlparse(url).query.lower()
    return any(param in query for param in _PROXY_QUERY_PARAMS)


def _source_discovery_metadata(discovery: SourceDiscovery) -> dict[str, Any]:
    """Build the metadata blob stored on the promoted Source.

    ``link_diffusion`` serialises its metadata to a JSON *string* (the
    column used to be TEXT), while ``Source.discovery_metadata`` is declared
    as a JSON object in the API schema. Normalising here keeps promoted
    sources schema-valid and lets us carry the topical relevance score
    alongside the provenance.
    """
    meta: Any = discovery.discovery_metadata
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except (TypeError, ValueError):
            meta = None
    if not isinstance(meta, dict):
        meta = {}

    meta = dict(meta)
    meta["domain_relevance"] = discovery.domain_relevance
    meta["quality_estimate"] = discovery.quality_estimate
    # meta 上面经过 Any → dict[Any, Any] 的收窄链，cast 对齐声明的返回类型
    return cast("dict[str, Any]", meta)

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
    "/article_",        # SEO article farms (k.sina.com.cn/article_<id>_<hash>.html)
    "/article/",        # generic article permalinks
    "/abs/",            # arXiv abstract pages (arxiv.org/abs/2509.00997)
    "/thread/",         # forum threads
    "/showforum.php",   # Discuz! forum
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
            "last_checked": utcnow_naive(),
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

        # 四个策略没有公共基类，用具体类型的联合标注（否则推断成 object，
        # strategy.discover 会报 no attribute）
        self._strategies: dict[
            str,
            SeedStrategy
            | LinkDiffusionStrategy
            | RSSDirectoryStrategy
            | SearchSupplementStrategy,
        ] = {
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
        # 事务边界 (P0-2): 配置读取后立即提交 —— 策略的 HTTP 抓取(可能数分钟)
        # 必须在事务外执行, 否则整个发现流程都罩在一个挂起的事务里, 长时间
        # 持有连接与锁 (曾实测 73 分钟 idle in transaction, 阻塞 DDL 与回收)。
        await self._session.commit()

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

                # 每个策略提交一次: 写入窗口 = 单策略的 INSERT, 下一个策略的
                # HTTP 在无事务状态下执行。
                await self._session.commit()

            except Exception as e:
                # 回滚本策略的半成品, 避免中断的事务毒化会话 (PG 下 IntegrityError
                # 会令后续语句全部失败), 下一个策略照常运行。
                await self._session.rollback()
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
                existing = await self._find_existing_discovery(result.url, domain_id)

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
            select(Source).where(
                Source.url == discovery.url,
                Source.domain_id == discovery.domain_id,
            )
        )
        if existing.scalar_one_or_none():
            logger.warning(f"Source already exists for URL: {discovery.url}")
            return None

        # Create new source
        # 归属域的 owner: 自动晋升同样必须带 user_id, 否则产出孤儿源
        # (抓回的文章对所有人不可见)。域已删除等异常场景允许 NULL 兜底。
        domain_row = (
            await self._session.execute(
                select(Domain).where(Domain.id == discovery.domain_id)
            )
        ).scalar_one_or_none()

        source = Source(
            domain_id=discovery.domain_id,
            user_id=domain_row.user_id if domain_row else None,
            name=discovery.name,
            url=discovery.url,
            rss_url=discovery.rss_url,
            fetch_strategy=discovery.fetch_strategy,
            source_type=discovery.source_type,
            discovery_method=discovery.discovery_method,
            discovery_metadata=_source_discovery_metadata(discovery),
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
        min_quality: float = QUALITY_PROMOTE_THRESHOLD,
        min_relevance: float = DOMAIN_RELEVANCE_PROMOTE_THRESHOLD,
    ) -> list[Source]:
        """
        Batch promote validated discoveries to active sources.

        Three independent gates must pass:

        1. ``confidence >= min_confidence`` -- the assessment itself is
           trustworthy (enough metadata was available).
        2. ``quality_estimate >= min_quality`` -- the site is actually good:
           authority/originality/impact blend, not just reachable.
        3. ``domain_relevance >= min_relevance`` -- the site is about the
           domain it was discovered for.

        Gate 3 is what stops the pool from filling up with generic news
        sites, which is exactly how the PropTech pool got polluted. Rows
        whose score is NULL are excluded by the comparison itself (SQL
        NULL comparisons are never true), so candidates that were never
        quality-assessed can never be promoted.

        Args:
            min_confidence: Minimum confidence threshold for promotion
            limit: Optional limit on number of promotions
            min_quality: Minimum composite quality score
            min_relevance: Minimum topical relevance to the domain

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
                    # 拒绝是终态：验证阶段 mark_rejected 过的行（URL 死链、
                    # feed 太短、off-topic、host 已覆盖、文章页、复核下线……）
                    # 一律不再提升。
                    #
                    # 为什么必须有这道过滤：mark_rejected 会把 is_validated
                    # 置回 True，而质量/相关性分数在拒绝前可能已经写入 ——
                    # 没有这道过滤，被拒行照样满足全部三个数值门槛。
                    # 实测后果（2026-11-01 六域实测）：deepseeek.org
                    # （DeepSeek typosquat 假官网）、darden.virginia.edu 文章页、
                    # bibsonomy.org API 端点三条已拒行被提升成信源。
                    SourceDiscovery.rejection_reason.is_(None),
                    SourceDiscovery.confidence >= min_confidence,
                    SourceDiscovery.quality_estimate >= min_quality,
                    SourceDiscovery.domain_relevance >= min_relevance,
                    or_(
                        SourceDiscovery.rss_url.isnot(None),
                        SourceDiscovery.fetch_strategy.in_(
                            # rss：URL 本身即 feed 的发现（rss_url 为空也允许）
                            ["web_scrape", "search", "api", "rss"]
                        ),
                    ),
                )
            )
            .order_by(
                SourceDiscovery.quality_estimate.desc(),
                SourceDiscovery.confidence.desc(),
            )
        )

        if limit:
            query = query.limit(limit)

        result = await self._session.execute(query)
        discoveries = result.scalars().all()

        # 同一站点只提升一次。
        #
        # 候选池里同一个站常常有好几条 URL(带 ?from= 参数、带子路径、
        # 同一篇文章的不同链接),而 sources.url 是唯一键,拦不住它们 ——
        # 实测 41 条候选里有 3 条是 platform.kimi.com、3 条是
        # bibsonomy.org 的 API 端点。提升它们等于把同一个站收三遍。
        known_hosts = await self._known_source_hosts()

        promoted: list[Source] = []
        promoted_hosts: set[str] = set()

        for discovery in discoveries:
            try:
                host = _host_of(discovery.url)
                if host and (host in known_hosts or host in promoted_hosts):
                    discovery.mark_rejected(
                        f"Promotion blocked: host {host} already covered"
                    )
                    logger.warning(
                        f"Blocked promotion of discovery {discovery.id}: "
                        f"host {host} already covered"
                    )
                    continue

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

                # 文章页不是信源：它只会有这一篇文章, 抓多少次都不会有新内容。
                # 这道过滤在"创建候选"时就有, 但存量候选(6,832 条)是更早创建的,
                # 混着大量 SEO 文章页 —— 提升前必须再挡一次。
                # 例外: 候选自带 rss_url 时, 它的 URL 就是 feed 地址 ——
                # feed 按定义就是信源, 不看路径像不像文章。
                if discovery.rss_url is None and self._is_article_page(discovery.url):
                    discovery.mark_rejected(
                        "Promotion blocked: URL is an individual article page"
                    )
                    logger.warning(
                        f"Blocked promotion of discovery {discovery.id}: article page"
                    )
                    continue

                # 跳转/代理端点不是信源: 它自己没有内容, 只是把请求转到别处。
                if _is_proxy_endpoint(discovery.url):
                    discovery.mark_rejected(
                        "Promotion blocked: URL is a redirect/handler endpoint"
                    )
                    logger.warning(
                        f"Blocked promotion of discovery {discovery.id}: proxy endpoint"
                    )
                    continue

                source = await self.promote_to_source(discovery.id)
                if source:
                    promoted.append(source)
                    if host:
                        promoted_hosts.add(host)
            except Exception as e:
                logger.error(f"Failed to promote discovery {discovery.id}: {e}")
                continue

        logger.info(f"Batch promoted {len(promoted)} sources")
        return promoted

    async def _known_source_hosts(self) -> set[str]:
        """Hosts that already have a Source row (any status)."""
        result = await self._session.execute(select(Source.url))
        hosts: set[str] = set()
        for row in result.all():
            # SQLAlchemy 2.0 的 Row 不是 tuple 子类, isinstance 判断会把
            # 真实行全部漏掉 —— 只能按“可下标”取第一列。
            try:
                url = row[0]
            except (TypeError, KeyError, IndexError):
                url = row
            if not isinstance(url, str):
                continue
            host = _host_of(url)
            if host:
                hosts.add(host)
        return hosts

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
        ]

        # A8: 只有 keep_promoted=True 才排除已晋升的候选。之前
        # is_promoted.is_not(True) 被无条件加入，keep_promoted=False
        # （连已晋升的一起清）的语义永远无法实现。
        if keep_promoted:
            conditions.append(SourceDiscovery.is_promoted.is_not(True))

        stmt = delete(SourceDiscovery).where(and_(*conditions))

        result = await self._session.execute(stmt)
        # execute() 的静态签名返回 Result（无 rowcount 属性）；运行时 DELETE
        # 语句返回 CursorResult，rowcount 为 int —— 类型层面用 cast+ignore 处理
        deleted_count = cast(int, result.rowcount)  # type: ignore[attr-defined]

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
        existing = await self._find_existing_discovery(url, domain_id)

        if existing:
            # Update if new confidence is higher
            new_confidence = _resolve_confidence(discovery_dict)
            if new_confidence > (existing.confidence or 0):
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

    async def _find_existing_discovery(
        self, url: str, domain_id: int | None = None
    ) -> SourceDiscovery | None:
        conditions = [SourceDiscovery.url == url]
        if domain_id is not None:
            conditions.append(SourceDiscovery.domain_id == domain_id)
        result = await self._session.execute(
            select(SourceDiscovery).where(*conditions)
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
        if segments:
            last = segments[-1]
            # Numeric item ids are entries, not sources: news tickers
            # (wap.cj.sina.cn/pc/7x24/5180758), item pages, archive entries.
            if last.isdigit() and len(last) >= 3:
                return True
            # Slug-shaped permalinks: long enough and hyphenated, i.e.
            # "/blog/llm-monitoring-the-key-to-successfully-running-llm".
            if len(last) >= 25 and "-" in last:
                return True
            if len(last) > 60:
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
            async with ssrf_guarded_client(timeout=10, follow_redirects=True) as client:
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
                        # 正则只有一个捕获组，运行时返回 str（typeshed 因无法
                        # 判断分组数声明为 list[str] | list[tuple]，cast 收窄）
                        feed_url = cast(str, matches[0])
                        if not feed_url.startswith("http"):
                            feed_url = urljoin(base_url, feed_url)
                        return feed_url
        except Exception:
            pass  # Best-effort; continue to path probing

        # Step 2: Probe common RSS feed paths
        try:
            async with ssrf_guarded_client(timeout=5, follow_redirects=True) as client:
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
                _extract_discovery_metadata(discovery_dict)
                if isinstance(_extract_discovery_metadata(discovery_dict), dict)
                else {}
            ).get("directory"),
            "discovery_metadata": _extract_discovery_metadata(discovery_dict),
            # 置信度与质量分是两个不同的量: confidence 是"这个判断有多可信",
            # quality_estimate 是"这个源本身有多好"。以前只有 quality_score
            # 一个键, 被直接塞进 confidence 列, 于是所有策略产出的候选都
            # 停在 0.5, 永远够不到 0.6 的提升门槛。
            "confidence": _resolve_confidence(discovery_dict),
            "quality_estimate": discovery_dict.get("quality_estimate"),
            "description": discovery_dict.get("description"),
            "keywords": {"tags": discovery_dict.get("suggested_tags")} if discovery_dict.get("suggested_tags") else None,
            "language": discovery_dict.get("language"),
            "is_validated": bool(discovery_dict.get("rss_url")) or discovery_dict.get("fetch_strategy") in ("web_scrape", "search", "api"),
            "last_checked": utcnow_naive(),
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
        existing.last_checked = utcnow_naive()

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

        if discovery_dict.get("quality_score") or discovery_dict.get("quality_estimate"):
            new_confidence = _resolve_confidence(discovery_dict)
            if new_confidence > (existing.confidence or 0):
                existing.confidence = new_confidence
            if discovery_dict.get("quality_estimate") is not None:
                existing.quality_estimate = discovery_dict["quality_estimate"]

        if discovery_dict.get("suggested_tags"):
            existing.keywords = {"tags": discovery_dict["suggested_tags"]}

        if discovery_dict.get("language"):
            existing.language = discovery_dict["language"]

        new_metadata = _extract_discovery_metadata(discovery_dict)
        if isinstance(new_metadata, dict):
            merged = dict(existing.discovery_metadata or {})
            merged.update(new_metadata)
            existing.discovery_metadata = merged

        existing.last_checked = utcnow_naive()


__all__ = [
    "SourceDiscoverer",
    "DiscoveryResult",
    "DiscoveryStats",
]
