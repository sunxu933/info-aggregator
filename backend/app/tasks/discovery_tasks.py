"""
Celery tasks for source discovery and validation.

These tasks handle:
- Discovering new sources using various strategies
- Validating discovered sources
- Evaluating source quality
"""
import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import noload

from app.db.base import get_db_context
from app.models.domain import Domain
from app.models.source import Source
from app.models.source_discovery import SourceDiscovery
from app.services.source_discovery.domain_relevance import (
    DOMAIN_RELEVANCE_PROMOTE_THRESHOLD,
    QUALITY_PROMOTE_THRESHOLD,
    score_domain_relevance,
)
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger

if TYPE_CHECKING:
    from app.services.source_discovery.validators.content_validator import (
        ContentValidationResult,
    )
    from app.services.source_discovery.validators.url_validator import (
        ValidationResult,
    )

logger = get_logger(__name__)

# Every candidate costs one HTTP request, so a scheduled run is bounded.
# The legacy pool holds ~6,800 candidates that were never quality-assessed;
# at this rate a full backfill takes ~3 days of scheduled runs.
VALIDATE_BATCH_LIMIT = 200

# How many candidates are assessed (and committed) per database transaction.
# Keeping this small bounds how long the write lock on source_discoveries is
# held: an earlier version assessed the whole pool in one transaction, which
# blocked DDL for the whole run and lost everything if it failed midway.
VALIDATE_BATCH_SIZE = 200

# How many sources are evaluated (and committed) per database transaction.
# Same reason as VALIDATE_BATCH_SIZE: evaluating one source issues several HTTP
# requests (10s timeout each), so evaluating the whole pool of 1,600+ sources
# in one transaction holds locks for hours -- which blocks DDL migrations and
# loses every result if the task fails midway.
EVALUATE_BATCH_SIZE = 25


def _relevance_text(discovery: SourceDiscovery) -> str:
    """Text used for topical relevance scoring (name + description + url)."""
    parts = [discovery.name or "", discovery.description or "", discovery.url or ""]
    return " ".join(p for p in parts if p)


@celery_app.task(
    name="app.tasks.discovery_tasks.discover_sources_task",
)
def discover_sources_task(
    domain_id: int | None = None,
    strategies: list[str] | None = None,
) -> dict[str, Any]:
    """
    Discover new information sources using configured strategies.

    Args:
        domain_id: Optional domain ID to focus discovery
        strategies: Optional list of strategy names to use

    Returns:
        Dictionary with discovery results
    """
    try:
        return asyncio.run(_discover_sources_async(domain_id, strategies))
    except Exception as e:
        logger.error(f"Error in discover_sources_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "sources_found": 0,
            "sources_validated": 0,
        }


async def _discover_sources_async(
    domain_id: int | None = None,
    strategies: list[str] | None = None,
) -> dict[str, Any]:
    """
    Async implementation of source discovery.

    Args:
        domain_id: Optional domain ID
        strategies: Optional list of strategy names

    Returns:
        Dictionary with discovery results
    """
    from app.services.source_discovery.discoverer import SourceDiscoverer

    async with get_db_context() as db:
        # When no domain_id is provided, iterate over ALL domains so that
        # rss_directory and search_supplement strategies receive per-domain
        # keywords.  Without this, the global scheduled discovery run finds 0
        # sources because those strategies have no keywords to work with.
        if domain_id is None:
            domain_result = await db.execute(select(Domain.id).order_by(Domain.id))
            domain_ids = [row[0] for row in domain_result]
        else:
            domain_ids = [domain_id]

        # 事务边界 (P0-2): 域清单读取后立即提交。否则这条只读事务会一直
        # 挂着, 覆盖后续所有域的策略 HTTP 与写入 —— 整个发现任务就是
        # 一个多小时的长事务 (曾实测 73 分钟, 阻塞 DDL 迁移与回收)。
        await db.commit()

        # 显式 dict[str, Any]：字面量混合 int/str/dict 会让 mypy 推断成
        # dict[str, object]，后续 `+=` 与嵌套 dict 操作全部报错。
        aggregated: dict[str, Any] = {
            "success": True,
            "sources_found": 0,
            "new_discoveries": 0,
            "updated_discoveries": 0,
            "skipped_duplicates": 0,
            "validation_failed": 0,
            "errors": 0,
            "strategy_counts": {},
            "domains_processed": len(domain_ids),
        }

        for did in domain_ids:
            discoverer = SourceDiscoverer(session=db, config={})
            try:
                stats = await discoverer.discover(
                    domain_id=did,
                    strategies=strategies,
                )
                # Persist per-domain so a single duplicate-URL failure (or any
                # other commit error) does not poison the whole batch.
                await db.commit()

                aggregated["sources_found"] += stats.total_processed
                aggregated["new_discoveries"] += stats.new_discoveries
                aggregated["updated_discoveries"] += stats.updated_discoveries
                aggregated["skipped_duplicates"] += stats.skipped_duplicates
                aggregated["validation_failed"] += stats.validation_failed
                aggregated["errors"] += stats.errors
                for k, v in stats.strategy_counts.items():
                    aggregated["strategy_counts"][k] = (
                        aggregated["strategy_counts"].get(k, 0) + v
                    )

                logger.info(
                    f"Discovery for domain {did} completed: {stats.to_dict()}"
                )
            except IntegrityError as e:
                await db.rollback()
                logger.error(
                    f"Integrity error discovering for domain {did} "
                    f"(duplicate URL or constraint violation): {e}",
                    exc_info=True,
                )
                aggregated["errors"] += 1
            except Exception as e:
                await db.rollback()
                logger.error(f"Error discovering for domain {did}: {e}", exc_info=True)
                aggregated["errors"] += 1
            finally:
                await discoverer.close()

        logger.info(f"Discovery completed (all domains): {aggregated}")
        return aggregated


@celery_app.task(
    name="app.tasks.discovery_tasks.validate_sources_task",
)
def validate_sources_task(
    discovery_ids: list[int] | None = None,
    domain_id: int | None = None,
    limit: int | None = VALIDATE_BATCH_LIMIT,
) -> dict[str, Any]:
    """
    Validate discovered sources.

    Args:
        discovery_ids: Optional list of discovery IDs to validate.
                      If None, validates all pending discoveries.
        domain_id: Optional domain ID to restrict the run to.
        limit: Maximum number of candidates to process in this run
               (None = no limit). The pool is bounded because every
               candidate costs one HTTP request.

    Returns:
        Dictionary with validation results
    """
    try:
        return asyncio.run(
            _validate_sources_async(discovery_ids, domain_id, limit)
        )
    except Exception as e:
        logger.error(f"Error in validate_sources_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "validated": 0,
            "failed": 0,
        }


async def _validate_sources_async(
    discovery_ids: list[int] | None = None,
    domain_id: int | None = None,
    limit: int | None = VALIDATE_BATCH_LIMIT,
) -> dict[str, Any]:
    """
    Async implementation of source validation.

    Two kinds of candidates are picked up:

    1. Never validated (``is_validated IS NOT TRUE``) -- freshly discovered.
    2. Validated but never *quality assessed* (``quality_estimate IS NULL``)
       -- the legacy pool. Strategies mark a candidate as validated as soon
       as it is reachable (and often because an RSS feed was auto-detected),
       so before 2026-11-01 these rows were never re-examined: 6,832 of them
       sat at confidence 0.5 forever, unable to pass the 0.6 promotion gate
       and unable to be promoted even if they were excellent sources.

    Args:
        discovery_ids: Optional list of discovery IDs
        domain_id: Optional domain ID to restrict the run to
        limit: Maximum number of candidates to process

    Returns:
        Dictionary with validation results
    """
    from app.services.source_discovery.validators import ContentValidator, URLValidator

    async with get_db_context() as db:
        # 分批处理,每批提交一次。
        #
        # 为什么必须分批: 每个候选都要发一次 HTTP(最多 10 秒超时),6,800 条
        # 候选意味着一次几十分钟的等待。如果全程只提交一次,这个事务会一直
        # 挂在 source_discoveries 上 —— 既挡住 DDL 迁移,又让中途失败时
        # 前面所有评估全部白做。分批提交把锁的持有时间压到一批(200 条)。
        last_id = 0
        total_seen = 0
        validated = 0
        failed = 0
        off_topic = 0
        quality_assessed = 0
        relevant = 0

        while True:
            remaining = None
            if limit is not None:
                remaining = limit - total_seen
                if remaining <= 0:
                    break

            chunk_limit = remaining if remaining is not None else VALIDATE_BATCH_SIZE
            chunk_limit = min(chunk_limit, VALIDATE_BATCH_SIZE)

            query = (
                select(SourceDiscovery)
                .options(
                    noload(SourceDiscovery.domain),
                    noload(SourceDiscovery.promoted_source),
                )
                .where(
                    and_(
                        SourceDiscovery.id > last_id,
                        SourceDiscovery.is_promoted.is_not(True),
                        # 已经被判定为不合格的行不再重复评估: 它们的质量分
                        # 本来就只能是 NULL, 否则每轮任务都会把同一批死链
                        # 再抓一遍。
                        SourceDiscovery.rejection_reason.is_(None),
                        or_(
                            SourceDiscovery.is_validated.is_not(True),
                            SourceDiscovery.quality_estimate.is_(None),
                        ),
                    )
                )
                .order_by(SourceDiscovery.id)
                .limit(chunk_limit)
            )

            if discovery_ids:
                query = query.where(SourceDiscovery.id.in_(discovery_ids))
            if domain_id is not None:
                query = query.where(SourceDiscovery.domain_id == domain_id)

            result = await db.execute(query)
            discoveries = result.scalars().all()
            if not discoveries:
                break

            last_id = discoveries[-1].id
            total_seen += len(discoveries)

            # Domain keyword vocabulary, used to score topical relevance.
            # A candidate can be a perfectly good source and still be useless
            # for this domain -- relevance is the gate that keeps the pool on
            # topic.
            relevant_domain_ids = {d.domain_id for d in discoveries if d.domain_id}
            # key 放宽为 int | None：下方 get(discovery.domain_id) 的实参类型
            # 是 int | None（None 只会 miss，行为不变）。
            domain_keywords: dict[int | None, dict[str, Any] | None] = {}
            if relevant_domain_ids:
                domain_rows = await db.execute(
                    select(Domain).where(Domain.id.in_(relevant_domain_ids))
                )
                domain_keywords = {
                    d.id: d.keywords for d in domain_rows.scalars().all()
                }

            # 事务边界 (P0-2): 候选块与关键词都是只读, 读完立即提交。
            # 阶段一的并发 HTTP (每候选最多 6 次请求 × 10s 超时, 200 条/批)
            # 必须在无事务状态下执行, 否则整批校验都罩在一个长事务里。
            # expire_on_commit=False, ORM 对象属性在提交后仍可读写。
            await db.commit()

            # 阶段零：主题体检（不花 HTTP）。
            #
            # 相关性只需要「候选的名字 + 描述 + URL」和「领域关键词表」,
            # 全是库里已有的数据 —— 不需要请求对方就能算出来。
            #
            # 为什么先做这一步: 每个候选的质量评估要打多次 HTTP
            # (URL 校验含重定向链,最多 6 次请求,每次 10 秒超时)。
            # 实测 6,800 条存量候选里 **6,400 条相关性为 0** —— 它们是
            # 新浪 SEO 农场之类的泛资讯页, 再高质量也进不了这个领域。
            # 先体检再评估, 把 HTTP 预算集中到真正可能合格的候选上:
            # 同样一轮从 6,800 次请求降到 ~400 次。
            to_assess: list[SourceDiscovery] = []
            relevance_by_id: dict[int, float] = {}
            for discovery in discoveries:
                relevance = score_domain_relevance(
                    _relevance_text(discovery),
                    domain_keywords.get(discovery.domain_id),
                )
                if relevance is None:
                    # 这个领域没有关键词表 → 无法判断跑题,只能照常评估。
                    to_assess.append(discovery)
                    continue
                if relevance < DOMAIN_RELEVANCE_PROMOTE_THRESHOLD:
                    discovery.mark_rejected(
                        f"Off-topic for domain (relevance {relevance:.3f} < "
                        f"{DOMAIN_RELEVANCE_PROMOTE_THRESHOLD})"
                    )
                    off_topic += 1
                    continue
                relevance_by_id[discovery.id] = relevance
                to_assess.append(discovery)

            # 阶段一：并发 HTTP 校验（URL + feed），DB 写入留到阶段二串行执行。
            # 大池子（上千条）下这是关键提速点；每个协程用独立 validator 实例，
            # 避免共享 httpx.Client 线程不安全问题。
            validation_sem = asyncio.Semaphore(8)

            async def validate_one(
                discovery: SourceDiscovery,
                sem: asyncio.Semaphore = validation_sem,
            ) -> (
                tuple[
                    SourceDiscovery,
                    "ValidationResult",
                    "ContentValidationResult | None",
                ]
                | tuple[SourceDiscovery, Exception]
            ):
                async with sem:
                    uv = URLValidator()
                    try:
                        url_result = await uv.validate(discovery.url)
                        feed_result = None
                        if discovery.rss_url:
                            cv = ContentValidator()
                            try:
                                feed_result = await cv.validate_feed(discovery.rss_url)
                            finally:
                                cv.close()
                        return discovery, url_result, feed_result
                    except Exception as exc:
                        return discovery, exc
                    finally:
                        uv.close()

            # validate_one 自己 try/except 了所有 Exception，gather 的
            # return_exceptions=True 实际只会收集这两类元组（非 Exception 的
            # BaseException 会被 gather 直接抛出，不会落到 results 里），
            # cast 仅为收窄 asyncio.gather 的宽返回类型。
            results = cast(
                "list[tuple[SourceDiscovery, ValidationResult, ContentValidationResult | None] | tuple[SourceDiscovery, Exception]]",
                await asyncio.gather(
                    *(validate_one(d) for d in to_assess),
                    return_exceptions=True,
                ),
            )

            # 阶段二：串行应用校验结果到数据库（共享 session，必须串行）
            for item in results:
                if isinstance(item, Exception):
                    failed += 1
                    continue
                # 预先声明联合类型：两种元组形状解包出的变量类型不同，
                # 不声明的话 mypy 会把首分支的类型钉死给整个循环。
                url_result: ValidationResult | Exception
                feed_result: ContentValidationResult | None
                if len(item) == 2:
                    # validate_one 在 HTTP 校验抛异常时返回 (discovery, exc)
                    discovery, url_result = item
                    feed_result = None
                else:
                    discovery, url_result, feed_result = item
                if isinstance(url_result, Exception):
                    logger.error(
                        f"Error validating discovery {discovery.id}: {url_result}"
                    )
                    failed += 1
                    continue
                if feed_result is None and discovery.rss_url:
                    # 理论上不会发生：rss_url 存在时 validate_one 一定会返回 feed_result。
                    discovery.mark_rejected("Feed validation not performed")
                    failed += 1
                    continue

                try:
                    if not url_result.is_valid:
                        discovery.mark_rejected(
                            f"URL validation failed: {url_result.reason}"
                        )
                        failed += 1
                        continue

                    # 质量评估：URL 校验通过后，用校验元数据计算置信度/质量分。
                    # 置信度是后续 promote 的硬门槛（>=0.6）；创建时的基础置信度
                    # 通常只有 0.4-0.5，若不在此处提升，永远无法晋升为新信源。
                    from app.services.source_discovery.validators.quality_validator import (
                        QualityValidator,
                    )

                    # 质量评估是增强项：元数据缺失/异常时跳过，不应阻断验证。
                    if isinstance(url_result.metadata, dict):
                        try:
                            quality = QualityValidator().assess_from_metadata(
                                url_result.metadata,
                                discovery.url,
                            )
                            if quality.confidence is not None and quality.confidence > (
                                discovery.confidence or 0
                            ):
                                discovery.confidence = quality.confidence
                            discovery.quality_estimate = quality.overall_score
                            discovery.authority_estimate = quality.authority_score
                            quality_assessed += 1
                        except Exception as exc:  # noqa: BLE001
                            logger.debug(
                                f"Quality assessment skipped for discovery {discovery.id}: {exc}"
                            )

                    # 主题相关性：阶段零已经算过(只有达标的候选才会走到这里)。
                    relevance = relevance_by_id.get(discovery.id)
                    if relevance is not None:
                        discovery.domain_relevance = relevance
                        if relevance >= DOMAIN_RELEVANCE_PROMOTE_THRESHOLD:
                            relevant += 1

                    # Validate RSS feed if available
                    if discovery.rss_url:
                        # 上方 "Feed validation not performed" 分支已保证：
                        # rss_url 存在时 feed_result 必非 None（否则 continue），
                        # cast 仅为类型收窄，不改运行时行为。
                        feed = cast("ContentValidationResult", feed_result)
                        if not feed.is_valid:
                            discovery.mark_rejected(
                                f"Feed validation failed: {feed.error}"
                            )
                            failed += 1
                            continue

                        # Update metadata from feed
                        if feed.feed_info:
                            discovery.name = feed.feed_info.get(
                                "title", discovery.name
                            )
                            discovery.description = feed.feed_info.get(
                                "description", discovery.description
                            )

                    # Mark as validated
                    discovery.is_validated = True
                    # last_checked 列为 TIMESTAMP WITHOUT TIME ZONE，写入 naive UTC
                    discovery.last_checked = datetime.now(UTC).replace(tzinfo=None)
                    validated += 1

                except Exception as e:
                    logger.error(f"Error validating discovery {discovery.id}: {e}")
                    failed += 1

            # 每批提交一次：锁的持有时间被压到一批，而不是整轮。
            await db.commit()

        if total_seen == 0:
            return {
                "success": True,
                "validated": 0,
                "failed": 0,
                "message": "No discoveries to validate",
            }

        return {
            "success": True,
            "validated": validated,
            "failed": failed,
            "off_topic": off_topic,
            "total": total_seen,
            "quality_assessed": quality_assessed,
            "relevant": relevant,
        }


@celery_app.task(
    name="app.tasks.discovery_tasks.evaluate_sources_task",
)
def evaluate_sources_task(
    domain_id: int | None = None,
    source_ids: list[int] | None = None,
) -> dict[str, Any]:
    """
    Evaluate quality of existing sources.

    Args:
        domain_id: Optional domain ID to filter sources
        source_ids: Optional list of specific source IDs to evaluate

    Returns:
        Dictionary with evaluation results
    """
    try:
        from app.tasks.celery_app import mark_daily_task_completed

        result = asyncio.run(_evaluate_sources_async(domain_id, source_ids))
        if result.get("success"):
            mark_daily_task_completed("evaluate-sources-daily")
        return result
    except Exception as e:
        logger.error(f"Error in evaluate_sources_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "evaluated": 0,
        }


async def _evaluate_sources_async(
    domain_id: int | None = None,
    source_ids: list[int] | None = None,
) -> dict[str, Any]:
    """
    Async implementation of source evaluation.

    Args:
        domain_id: Optional domain ID
        source_ids: Optional list of source IDs

    Returns:
        Dictionary with evaluation results
    """
    from app.services.source_management.services.source_service import SourceService

    async with get_db_context() as db:
        # 分批处理,每批提交一次。
        #
        # 为什么必须分批: 评估一个源要发多次 HTTP(RDAP / /author / /about /
        # schema.org, 每次 10 秒超时), 全库 1,600+ 个源意味着一次几小时的
        # 等待。如果整个循环只提交一次, 这个事务会一直挂在 sources 和
        # articles 上 —— 既挡住 DDL 迁移, 又让中途失败时前面所有评估全部
        # 白做。分批提交把锁的持有时间压到一批。
        service = SourceService(db)
        evaluated = 0
        failed = 0
        total = 0
        last_id = 0

        while True:
            query = (
                select(Source)
                .where(
                    and_(
                        Source.id > last_id,
                        Source.is_active,
                        Source.status == "active",
                    )
                )
                .order_by(Source.id)
                .limit(EVALUATE_BATCH_SIZE)
            )

            if domain_id:
                query = query.where(Source.domain_id == domain_id)

            if source_ids:
                query = query.where(Source.id.in_(source_ids))

            result = await db.execute(query)
            sources = result.scalars().all()
            if not sources:
                break

            last_id = sources[-1].id
            total += len(sources)

            for source in sources:
                try:
                    await service.evaluate_source_quality(source.id)
                    evaluated += 1
                except Exception as e:
                    logger.error(f"Error evaluating source {source.id}: {e}")
                    failed += 1

            # 每批提交一次：锁的持有时间被压到一批，而不是整轮。
            await db.commit()

        if total == 0:
            return {
                "success": True,
                "evaluated": 0,
                "message": "No sources to evaluate",
            }

        return {
            "success": True,
            "evaluated": evaluated,
            "failed": failed,
            "total": total,
        }


@celery_app.task(
    name="app.tasks.discovery_tasks.promote_sources_task",
)
def promote_sources_task(
    min_confidence: float = 0.6,
    limit: int | None = None,
    min_quality: float = QUALITY_PROMOTE_THRESHOLD,
    min_relevance: float = DOMAIN_RELEVANCE_PROMOTE_THRESHOLD,
) -> dict[str, Any]:
    """
    Promote validated discoveries to active sources.

    Args:
        min_confidence: Minimum confidence threshold for promotion
        limit: Optional limit on number of promotions
        min_quality: Minimum composite quality score
        min_relevance: Minimum topical relevance to the domain

    Returns:
        Dictionary with promotion results
    """
    try:
        return asyncio.run(
            _promote_sources_async(min_confidence, limit, min_quality, min_relevance)
        )
    except Exception as e:
        logger.error(f"Error in promote_sources_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "promoted": 0,
        }


async def _promote_sources_async(
    min_confidence: float,
    limit: int | None,
    min_quality: float = QUALITY_PROMOTE_THRESHOLD,
    min_relevance: float = DOMAIN_RELEVANCE_PROMOTE_THRESHOLD,
) -> dict[str, Any]:
    """
    Async implementation of source promotion.

    Args:
        min_confidence: Minimum confidence threshold
        limit: Optional limit on promotions
        min_quality: Minimum composite quality score
        min_relevance: Minimum topical relevance to the domain

    Returns:
        Dictionary with promotion results
    """
    from app.services.source_discovery.discoverer import SourceDiscoverer

    async with get_db_context() as db:
        discoverer = SourceDiscoverer(session=db)

        try:
            promoted = await discoverer.batch_promote(
                min_confidence=min_confidence,
                limit=limit,
                min_quality=min_quality,
                min_relevance=min_relevance,
            )

            await db.commit()

            return {
                "success": True,
                "promoted": len(promoted),
                "source_ids": [s.id for s in promoted],
            }

        finally:
            await discoverer.close()


@celery_app.task(
    name="app.tasks.discovery_tasks.cleanup_discoveries_task",
)
def cleanup_discoveries_task(
    days: int = 30,
    keep_promoted: bool = True,
) -> dict[str, Any]:
    """
    Clean up old, unpromoted discoveries.

    Args:
        days: Age threshold in days
        keep_promoted: Whether to keep promoted discoveries

    Returns:
        Dictionary with cleanup results
    """
    try:
        from app.tasks.celery_app import mark_daily_task_completed

        result = asyncio.run(_cleanup_discoveries_async(days, keep_promoted))
        if result.get("success"):
            mark_daily_task_completed("cleanup-discoveries")
        return result
    except Exception as e:
        logger.error(f"Error in cleanup_discoveries_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "deleted": 0,
        }


async def _cleanup_discoveries_async(
    days: int,
    keep_promoted: bool,
) -> dict[str, Any]:
    """
    Async implementation of discovery cleanup.

    Args:
        days: Age threshold in days
        keep_promoted: Whether to keep promoted

    Returns:
        Dictionary with cleanup results
    """
    from app.services.source_discovery.discoverer import SourceDiscoverer

    async with get_db_context() as db:
        discoverer = SourceDiscoverer(session=db)

        try:
            deleted = await discoverer.cleanup_old_discoveries(
                days=days,
                keep_promoted=keep_promoted,
            )

            await db.commit()

            return {
                "success": True,
                "deleted": deleted,
                "days_threshold": days,
            }

        finally:
            await discoverer.close()


__all__ = [
    "discover_sources_task",
    "validate_sources_task",
    "evaluate_sources_task",
    "promote_sources_task",
    "cleanup_discoveries_task",
]
