"""
Celery tasks for source discovery and validation.

These tasks handle:
- Discovering new sources using various strategies
- Validating discovered sources
- Evaluating source quality
"""
import asyncio
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError

from app.db.base import get_db_context
from app.models.domain import Domain
from app.models.source import Source
from app.models.source_discovery import SourceDiscovery
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger

logger = get_logger(__name__)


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

        aggregated = {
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
def validate_sources_task(discovery_ids: list[int] | None = None) -> dict[str, Any]:
    """
    Validate discovered sources.

    Args:
        discovery_ids: Optional list of discovery IDs to validate.
                      If None, validates all pending discoveries.

    Returns:
        Dictionary with validation results
    """
    try:
        return asyncio.run(_validate_sources_async(discovery_ids))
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
) -> dict[str, Any]:
    """
    Async implementation of source validation.

    Args:
        discovery_ids: Optional list of discovery IDs

    Returns:
        Dictionary with validation results
    """
    from app.services.source_discovery.validators import ContentValidator, URLValidator

    async with get_db_context() as db:
        # Build query
        query = select(SourceDiscovery).where(
            and_(
                SourceDiscovery.is_validated.is_not(True),
                SourceDiscovery.is_promoted.is_not(True),
            )
        )

        if discovery_ids:
            query = query.where(SourceDiscovery.id.in_(discovery_ids))

        result = await db.execute(query)
        discoveries = result.scalars().all()

        if not discoveries:
            return {
                "success": True,
                "validated": 0,
                "failed": 0,
                "message": "No discoveries to validate",
            }

        # 阶段一：并发 HTTP 校验（URL + feed），DB 写入留到阶段二串行执行。
        # 大池子（上千条）下这是关键提速点；每个协程用独立 validator 实例，
        # 避免共享 httpx.Client 线程不安全问题。
        validation_sem = asyncio.Semaphore(8)

        async def validate_one(
            discovery: SourceDiscovery,
        ) -> tuple[SourceDiscovery, Any, Any] | tuple[SourceDiscovery, Exception]:
            async with validation_sem:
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

        results = await asyncio.gather(
            *(validate_one(d) for d in discoveries),
            return_exceptions=True,
        )

        validated = 0
        failed = 0

        # 阶段二：串行应用校验结果到数据库（共享 session，必须串行）
        for item in results:
            if isinstance(item, Exception):
                failed += 1
                continue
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
                    except Exception as exc:  # noqa: BLE001
                        logger.debug(
                            f"Quality assessment skipped for discovery {discovery.id}: {exc}"
                        )

                # Validate RSS feed if available
                if discovery.rss_url:
                    if not feed_result.is_valid:
                        discovery.mark_rejected(
                            f"Feed validation failed: {feed_result.error}"
                        )
                        failed += 1
                        continue

                    # Update metadata from feed
                    if feed_result.feed_info:
                        discovery.name = feed_result.feed_info.get(
                            "title", discovery.name
                        )
                        discovery.description = feed_result.feed_info.get(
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

        await db.commit()

        return {
            "success": True,
            "validated": validated,
            "failed": failed,
            "total": len(discoveries),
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
        return asyncio.run(_evaluate_sources_async(domain_id, source_ids))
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
        # Build query
        query = select(Source).where(
            and_(
                Source.is_active,
                Source.status == "active",
            )
        )

        if domain_id:
            query = query.where(Source.domain_id == domain_id)

        if source_ids:
            query = query.where(Source.id.in_(source_ids))

        result = await db.execute(query)
        sources = result.scalars().all()

        if not sources:
            return {
                "success": True,
                "evaluated": 0,
                "message": "No sources to evaluate",
            }

        service = SourceService(db)
        evaluated = 0
        failed = 0

        for source in sources:
            try:
                await service.evaluate_source_quality(source.id)
                evaluated += 1
            except Exception as e:
                logger.error(f"Error evaluating source {source.id}: {e}")
                failed += 1

        return {
            "success": True,
            "evaluated": evaluated,
            "failed": failed,
            "total": len(sources),
        }


@celery_app.task(
    name="app.tasks.discovery_tasks.promote_sources_task",
)
def promote_sources_task(
    min_confidence: float = 0.6,
    limit: int | None = None,
) -> dict[str, Any]:
    """
    Promote validated discoveries to active sources.

    Args:
        min_confidence: Minimum confidence threshold for promotion
        limit: Optional limit on number of promotions

    Returns:
        Dictionary with promotion results
    """
    try:
        return asyncio.run(_promote_sources_async(min_confidence, limit))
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
) -> dict[str, Any]:
    """
    Async implementation of source promotion.

    Args:
        min_confidence: Minimum confidence threshold
        limit: Optional limit on promotions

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
        return asyncio.run(_cleanup_discoveries_async(days, keep_promoted))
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
