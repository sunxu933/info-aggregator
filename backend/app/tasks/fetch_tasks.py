"""
Celery tasks for content fetching from sources.

These tasks handle:
- Fetching content from individual sources
- Batch fetching from multiple sources
- Scheduled fetching for all active sources
"""
import asyncio
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import from_url
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.base import get_db_context
from app.models.article import Article
from app.models.fetch_task import FetchTask
from app.models.source import Source
from app.services.content_fetcher import ContentFetcher
from app.services.content_fetcher.models import FetchStatus
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _create_fetch_task_record(
    source_id: int,
    retry_count: int = 0,
    max_retries: int = 3,
) -> int | None:
    """创建 FetchTask 记录（任务统计/管理页面的数据来源）。

    记录创建失败不影响抓取本身；只负责让 /tasks/stats、/admin/stats、
    /analytics 等任务统计功能有真实数据可读。
    """
    try:
        async def _create() -> int:
            async with get_db_context() as db:
                source = await db.get(Source, source_id)
                row = FetchTask(
                    source_id=source_id,
                    domain_id=source.domain_id if source else None,
                    task_type="incremental",
                    status="running",
                    scheduled_at=datetime.now(UTC).replace(tzinfo=None),
                    started_at=datetime.now(UTC).replace(tzinfo=None),
                    retry_count=retry_count,
                    max_retries=max_retries,
                )
                db.add(row)
                await db.flush()
                return row.id

        return asyncio.run(_create())
    except Exception as exc:
        logger.warning(f"Failed to create FetchTask record for source {source_id}: {exc}")
        return None


def _finish_fetch_task_record(
    task_id: int | None,
    *,
    success: bool,
    articles_fetched: int = 0,
    articles_failed: int = 0,
    error_message: str | None = None,
    summary: dict[str, Any] | None = None,
) -> None:
    """将 FetchTask 记录更新为完成/失败状态。"""
    if task_id is None:
        return
    try:
        async def _update() -> None:
            async with get_db_context() as db:
                row = await db.get(FetchTask, task_id)
                if row is None:
                    return
                row.record_completion(
                    success=success,
                    articles_fetched=articles_fetched,
                    articles_failed=articles_failed,
                    error_message=error_message,
                )
                row.result_summary = summary
                await db.commit()

        asyncio.run(_update())
    except Exception as exc:
        logger.warning(f"Failed to update FetchTask record {task_id}: {exc}")


def _crawlable_filter():
    """Construct crawlable-source filter, supporting suspended retry on cooldown expiry."""
    cooldown_cutoff = datetime.utcnow() - timedelta(
        hours=Source.SUSPEND_COOLDOWN_HOURS
    )
    return or_(
        and_(
            Source.status == "active",
            Source.consecutive_failures < Source.SUSPEND_FAILURE_THRESHOLD,
        ),
        and_(
            Source.status == "suspended",
            or_(
                Source.last_fetch_at.is_(None),
                Source.last_fetch_at < cooldown_cutoff,
            ),
        ),
    )



# 紧急回滚开关: 设 USE_LEGACY_FETCHER=true 可秒切回 task 内置 fallback 链路
USE_LEGACY_FETCHER = os.getenv("USE_LEGACY_FETCHER", "false").lower() == "true"


def _to_naive_utc(dt: datetime | None) -> datetime | None:
    """Convert a timezone-aware datetime to naive UTC (remove tzinfo).

    Args:
        dt: Datetime object, possibly timezone-aware

    Returns:
        Naive datetime in UTC, or None if input was None
    """
    if dt is None:
        return None
    if dt.tzinfo is not None:
        # Convert to UTC first, then strip tzinfo
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=300,  # 5 minutes
    name="app.tasks.fetch_tasks.fetch_source_task",
)
def fetch_source_task(self, source_id: int) -> dict[str, Any]:
    """
    Fetch content from a single source.

    This task:
    1. Retrieves the source from database
    2. Selects appropriate fetcher based on source type
    3. Executes fetch operation
    4. Deduplicates content
    5. Stores articles
    6. Records success/failure

    Args:
        source_id: ID of the source to fetch

    Returns:
        Dictionary with fetch results:
            - success: bool indicating success
            - articles_found: number of articles found
            - articles_added: number of new articles added
            - articles_skipped: number of duplicates skipped
            - error: error message if failed
    """
    task_row_id = _create_fetch_task_record(
        source_id,
        retry_count=self.request.retries,
        max_retries=self.max_retries,
    )
    try:
        # Run async fetch in sync context
        result = asyncio.run(_fetch_source_async(source_id))
        _finish_fetch_task_record(
            task_row_id,
            success=bool(result.get("success", True)),
            articles_fetched=result.get("articles_added", 0),
            articles_failed=result.get("articles_failed", 0) or 0,
            summary=result,
        )
        return result
    except Exception as e:
        logger.error(f"Error in fetch_source_task for source {source_id}: {e}", exc_info=True)
        _finish_fetch_task_record(
            task_row_id,
            success=False,
            error_message=str(e),
            summary={"error": str(e)},
        )

        # Retry on transient errors
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e, countdown=300 * (2 ** self.request.retries))

        return {
            "success": False,
            "source_id": source_id,
            "error": str(e),
            "articles_found": 0,
            "articles_added": 0,
            "articles_skipped": 0,
        }


async def _fetch_source_async(source_id: int) -> dict[str, Any]:
    """
    调度入口: 根据 USE_LEGACY_FETCHER 开关选择 service 链或 fallback 链.

    Args:
        source_id: ID of the source to fetch

    Returns:
        Dictionary with fetch results
    """
    if USE_LEGACY_FETCHER:
        logger.warning(
            "USE_LEGACY_FETCHER=true, 回退到 task 内置 fallback 链路 "
            "(URL 唯一性 dedup, 无 4-layer dedup, 无 vector)"
        )
        return await _legacy_fetch_source_async(source_id)
    return await _service_fetch_source_async(source_id)


async def _service_fetch_source_async(source_id: int) -> dict[str, Any]:
    """
    Service 层实现: 委托 ContentFetcher 走完整链路 (4-layer dedup + vector + ArticleStorage).

    Args:
        source_id: ID of the source to fetch

    Returns:
        Dictionary with fetch results
    """
    redis_client = None
    try:
        redis_client = from_url(settings.redis_url, decode_responses=True, protocol=2)
        # Quick health check - if Redis is down, proceed without it
        await asyncio.wait_for(redis_client.ping(), timeout=2.0)
    except Exception as redis_err:
        logger.warning(f"Redis unavailable ({redis_err}), proceeding without Redis cache")
        redis_client = None
    try:
        async with get_db_context() as db:
            # 1. 加载 source
            result = await db.execute(
                select(Source).where(Source.id == source_id)
            )
            source = result.scalar_one_or_none()

            if not source:
                logger.warning(f"Source {source_id} not found")
                return _empty_result(source_id, "Source not found")

            if not source.is_healthy():
                logger.warning(f"Source {source_id} is not healthy for crawling")
                return _empty_result(source_id, "Source is not healthy")

            logger.info(
                f"Fetching via ContentFetcher service: {source.name} (ID: {source_id})"
            )

            # 2. 构造 fetcher + 初始化 Playwright (web worker)
            fetcher = ContentFetcher(db_session=db, redis_client=redis_client)
            await fetcher.init_workers()

            try:
                # 3. 调用 service.fetch_source (内部已 record_crawl_result)
                fetch_result = await fetcher.fetch_source(source)
                articles = fetch_result.articles

                # 4. 跨源 4-layer dedup
                unique_articles: list = []
                skipped_dedup = 0
                if articles:
                    unique_articles = await fetcher.deduplicator.deduplicate_articles(
                        articles
                    )
                    skipped_dedup = len(articles) - len(unique_articles)

                # 5. 落库 (ArticleStorage 内部会再 URL 唯一一次)
                added = 0
                store_errors: list[str] = []
                for article_data in unique_articles:
                    try:
                        stored = await fetcher.storage.store_article(article_data)
                        if stored is not None:
                            added += 1
                    except Exception as store_exc:
                        logger.warning(
                            f"store_article failed for "
                            f"{getattr(article_data, 'url', '<no-url>')}: {store_exc}"
                        )
                        store_errors.append(str(store_exc))

                await db.commit()
                await db.refresh(source)

                success = fetch_result.status in (
                    FetchStatus.SUCCESS,
                    FetchStatus.PARTIAL,
                )
                logger.info(
                    f"Service fetch complete for {source.name}: "
                    f"{len(articles)} found, {added} added, "
                    f"{skipped_dedup} dedup-skipped "
                    f"(status={fetch_result.status.value})"
                )

                return {
                    "success": success,
                    "source_id": source_id,
                    "source_name": source.name,
                    "articles_found": len(articles),
                    "articles_added": added,
                    "articles_skipped": skipped_dedup,
                    "fetch_status": fetch_result.status.value,
                    "errors": (fetch_result.errors + store_errors)[:5],
                }

            finally:
                # 6. 必走 shutdown_workers (释放 Playwright 资源)
                try:
                    await fetcher.shutdown_workers()
                except Exception as shutdown_exc:
                    logger.warning(
                        f"fetcher.shutdown_workers() raised: {shutdown_exc}"
                    )
    finally:
        # 7. 释放 redis 连接
        if redis_client is not None:
            try:
                await redis_client.close()
            except Exception as redis_close_exc:
                # Redis teardown is best-effort; never mask the fetch result.
                logger.debug("Redis client close failed: %s", redis_close_exc)


def _empty_result(source_id: int, error: str) -> dict[str, Any]:
    """构造一个标准空结果 (用于 early return)."""
    return {
        "success": False,
        "source_id": source_id,
        "error": error,
        "articles_found": 0,
        "articles_added": 0,
        "articles_skipped": 0,
    }


async def _legacy_fetch_source_async(source_id: int) -> dict[str, Any]:
    """
    Fallback 链路 (仅 USE_LEGACY_FETCHER=true 时启用).

    保留原 task 内置实现, 仅做 URL 唯一性 dedup, 不接入 service 层.
    主要用途: 当 service 层引入回归时快速回滚.
    """
    async with get_db_context() as db:
        # Get source
        result = await db.execute(
            select(Source).where(Source.id == source_id)
        )
        source = result.scalar_one_or_none()

        if not source:
            logger.warning(f"Source {source_id} not found")
            return _empty_result(source_id, "Source not found")

        if not source.is_healthy():
            logger.warning(f"Source {source_id} is not healthy for crawling")
            return _empty_result(source_id, "Source is not healthy")

        logger.info(
            f"[LEGACY] Fetching content from source: {source.name} (ID: {source_id})"
        )

        # Select worker based on source type
        fetcher = _legacy_get_fetcher_for_source(source)

        if not fetcher:
            logger.warning(
                f"No fetcher available for source type: {source.source_type}"
            )
            return _empty_result(
                source_id, f"No fetcher for source type: {source.source_type}"
            )

        # Execute fetch
        try:
            entries = await fetcher.fetch(source)

            # Deduplicate and store (URL-only)
            added, skipped = await _legacy_store_articles(db, source, entries)

            # Record success
            source.record_crawl_result(success=True)
            # Use naive datetime for TIMESTAMP WITHOUT TIME ZONE column
            source.last_fetch_at = datetime.utcnow()

            await db.commit()
            await db.refresh(source)

            logger.info(
                f"[LEGACY] Fetch complete for {source.name}: "
                f"{len(entries)} found, {added} added, {skipped} skipped"
            )

            return {
                "success": True,
                "source_id": source_id,
                "source_name": source.name,
                "articles_found": len(entries),
                "articles_added": added,
                "articles_skipped": skipped,
            }

        except Exception as e:
            # Record failure
            source.record_crawl_result(success=False)
            # Use naive datetime to match database expectations
            source.last_fetch_at = datetime.utcnow()

            await db.commit()

            logger.error(f"[LEGACY] Fetch failed for {source.name}: {e}", exc_info=True)
            raise


def _legacy_get_fetcher_for_source(source: Source):
    """
    Legacy fetcher 选择 (仅 fallback 链路使用).
    """
    from app.services.content_fetcher.fetchers import HTMLFetcher, RSSFetcher

    # fetch_strategy takes priority
    if source.fetch_strategy == "rss" and source.rss_url:
        return RSSFetcher()
    elif source.fetch_strategy == "web_scrape":
        return HTMLFetcher()
    elif source.fetch_strategy == "api":
        return None

    # Legacy routing by source_type
    if source.source_type == "rss" and source.rss_url:
        return RSSFetcher()
    elif source.source_type in ("blog", "news", "web", "report"):
        return HTMLFetcher()

    return None


async def _legacy_store_articles(
    db: AsyncSession,
    source: Source,
    entries: list[dict[str, Any]],
) -> tuple[int, int]:
    """
    Legacy 存储 (URL 唯一性 dedup only).
    """
    added = 0
    skipped = 0

    for entry in entries:
        url = entry.get("link") or entry.get("url")

        if not url:
            skipped += 1
            continue

        # Check for duplicate
        existing = await db.execute(
            select(Article).where(Article.url == url)
        )
        if existing.scalar_one_or_none():
            skipped += 1
            continue

        # Create article
        article = Article(
            source_id=source.id,
            domain_id=source.domain_id,
            title=entry.get("title", "")[:500],
            url=url,
            content=entry.get("content", "") or entry.get("summary", ""),
            excerpt=entry.get("excerpt") or entry.get("summary", "")[:1000] if entry.get("summary") else None,
            author=entry.get("author", ""),
            published_at=_to_naive_utc(entry.get("published")),
            fetched_at=datetime.utcnow(),
            extra_metadata={
                "entry_tags": entry.get("tags", []),
                "language": entry.get("language"),
                "word_count": entry.get("word_count"),
            },
            word_count=entry.get("word_count"),
            language=entry.get("language"),
            processing_status="pending",
        )

        # Calculate reading time
        if article.word_count:
            article.reading_time_minutes = article.calculate_reading_time()

        db.add(article)
        added += 1

    return added, skipped


@celery_app.task(name="app.tasks.fetch_tasks.batch_fetch_task")
def batch_fetch_task(domain_id: int | None = None, source_ids: list[int] | None = None) -> dict[str, Any]:
    """
    Batch fetch from multiple sources.

    Args:
        domain_id: Optional domain ID to filter sources
        source_ids: Optional list of specific source IDs to fetch

    Returns:
        Dictionary with batch fetch results
    """
    try:
        return asyncio.run(_batch_fetch_async(domain_id, source_ids))
    except Exception as e:
        logger.error(f"Error in batch_fetch_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "total_sources": 0,
            "successful_fetches": 0,
            "failed_fetches": 0,
            "total_articles": 0,
        }


async def _batch_fetch_async(
    domain_id: int | None = None,
    source_ids: list[int] | None = None,
) -> dict[str, Any]:
    """
    Async implementation of batch fetching.

    Args:
        domain_id: Optional domain ID to filter sources
        source_ids: Optional list of specific source IDs to fetch

    Returns:
        Dictionary with batch fetch results
    """
    async with get_db_context() as db:
        # Build query
        query = select(Source).where(
            and_(
                Source.is_active,
                _crawlable_filter(),
            )
        )

        if domain_id:
            query = query.where(Source.domain_id == domain_id)

        if source_ids:
            query = query.where(Source.id.in_(source_ids))

        # Get sources ordered by last fetch time
        query = query.order_by(Source.last_fetch_at.asc().nullsfirst())

        result = await db.execute(query)
        sources = result.scalars().all()

        if not sources:
            return {
                "success": True,
                "total_sources": 0,
                "successful_fetches": 0,
                "failed_fetches": 0,
                "total_articles": 0,
                "message": "No sources found for batch fetching",
            }

        logger.info(f"Starting batch fetch for {len(sources)} sources")

        # Dispatch individual fetch tasks
        from celery import group

        job = group(
            fetch_source_task.s(source.id)
            for source in sources
        )

        # Execute group — fire-and-forget pattern.
        # NOTE: Calling `result.get()` inside a Celery task deadlocks the worker
        # event loop ("Never call result.get() within a task!").
        # Strategy: dispatch all sub-tasks, then return immediately. The fetch
        # tasks update source/article records on success themselves. To get a
        # summary later, inspect the source rows' last_fetch_at / updated_at.
        async_result = job.apply_async()

        logger.info(
            f"Batch fetch dispatched: {len(sources)} sub-tasks, group_id={async_result.id}"
        )

        # Give sub-tasks a head start and let some finish for a quick summary.
        # join() polls without blocking the worker event loop (unlike get()).
        try:
            results = async_result.join(timeout=60, propagate=False)
        except Exception:
            results = None

        if results is None or not isinstance(results, list):
            # Either timed out (>60s) or sub-tasks still running. Return
            # immediately with a fire-and-forget acknowledgment.
            return {
                "success": True,
                "total_sources": len(sources),
                "successful_fetches": 0,
                "failed_fetches": 0,
                "total_articles": 0,
                "group_id": str(async_result.id),
                "message": (
                    f"Dispatched {len(sources)} fetch tasks "
                    f"(group_id={async_result.id}); will populate in background"
                ),
                "completed_inline": False,
            }

        # Aggregate inline results
        successful = sum(
            1 for r in results if isinstance(r, dict) and r.get("success")
        )
        failed = len(results) - successful
        total_articles = sum(
            r.get("articles_added", 0) for r in results if isinstance(r, dict)
        )

        return {
            "success": True,
            "total_sources": len(sources),
            "successful_fetches": successful,
            "failed_fetches": failed,
            "total_articles": total_articles,
            "group_id": str(async_result.id),
            "completed_inline": True,
            "message": f"Batch fetch complete: {successful}/{len(sources)} succeeded, {total_articles} new articles",
        }


@celery_app.task(name="app.tasks.fetch_tasks.schedule_fetch_task")
def schedule_fetch_task() -> dict[str, Any]:
    """
    Scheduled task to fetch content from all active sources.

    This task is designed to be run by Celery Beat on a schedule.
    It dispatches individual fetch tasks for all healthy sources.

    Returns:
        Dictionary with scheduling results
    """
    try:
        return asyncio.run(_schedule_fetch_async())
    except Exception as e:
        logger.error(f"Error in schedule_fetch_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "sources_queued": 0,
        }


async def _schedule_fetch_async() -> dict[str, Any]:
    """
    Async implementation of scheduled fetch.

    Fetch frequency by strategy:
      - RSS sources: checked every hour (last_fetch_at < 1h ago)
      - web_scrape sources: checked once per day (last_fetch_at < today_start)
      - Never-fetched sources: always included
      - Suspended sources: included for cooldown retry
    """
    async with get_db_context() as db:
        today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        one_hour_ago = datetime.utcnow() - timedelta(hours=1)

        query = select(Source).where(
            and_(
                Source.is_active,
                _crawlable_filter(),
                or_(
                    # Suspended sources retrying after cooldown
                    Source.status == "suspended",
                    # Never fetched yet
                    Source.last_fetch_at.is_(None),
                    # RSS: hourly check
                    and_(
                        Source.fetch_strategy == "rss",
                        Source.last_fetch_at < one_hour_ago,
                    ),
                    # web_scrape / others: daily check
                    and_(
                        Source.fetch_strategy != "rss",
                        Source.last_fetch_at < today_start,
                    ),
                ),
            )
        )

        result = await db.execute(query)
        sources = result.scalars().all()

        if not sources:
            return {
                "success": True,
                "sources_queued": 0,
                "message": "No sources ready for fetching",
            }

        rss_count = sum(1 for s in sources if s.fetch_strategy == "rss")
        scrape_count = len(sources) - rss_count
        logger.info(
            f"Scheduling fetch for {len(sources)} sources "
            f"(rss={rss_count}, web_scrape={scrape_count})"
        )

        # Dispatch fetch tasks
        for source in sources:
            fetch_source_task.delay(source.id)

        return {
            "success": True,
            "sources_queued": len(sources),
            "message": f"Queued {len(sources)} sources for fetching",
        }


@celery_app.task(name="app.tasks.fetch_tasks.cleanup_old_articles")
def cleanup_old_articles(days: int = 90) -> dict[str, Any]:
    """
    Clean up old articles to manage storage.

    Args:
        days: Age threshold in days for deletion

    Returns:
        Dictionary with cleanup results
    """
    try:
        return asyncio.run(_cleanup_old_articles_async(days))
    except Exception as e:
        logger.error(f"Error in cleanup_old_articles: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "articles_deleted": 0,
        }


async def _cleanup_old_articles_async(days: int) -> dict[str, Any]:
    """
    Async implementation of old article cleanup.

    Args:
        days: Age threshold in days

    Returns:
        Dictionary with cleanup results
    """
    from datetime import timedelta

    from sqlalchemy import delete

    cutoff = datetime.utcnow() - timedelta(days=days)

    async with get_db_context() as db:
        # Delete old articles that are not duplicates
        stmt = delete(Article).where(
            and_(
                Article.fetched_at < cutoff,
                Article.is_duplicate.is_not(True),
                Article.processing_status == "completed",
            )
        )

        result = await db.execute(stmt)
        deleted_count = result.rowcount

        await db.commit()

        logger.info(f"Cleaned up {deleted_count} old articles older than {days} days")

        return {
            "success": True,
            "articles_deleted": deleted_count,
            "days_threshold": days,
        }


@celery_app.task(name="app.tasks.fetch_tasks.recent_fetch_task")
def recent_fetch_task(hours: int = 24) -> dict[str, Any]:
    """
    Fetch from sources that were recently updated.

    Args:
        hours: Hours threshold for recent updates

    Returns:
        Dictionary with fetch results
    """
    try:
        return asyncio.run(_recent_fetch_async(hours))
    except Exception as e:
        logger.error(f"Error in recent_fetch_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "sources_queued": 0,
        }


async def _recent_fetch_async(hours: int) -> dict[str, Any]:
    """
    Async implementation of recent sources fetch.

    Args:
        hours: Hours threshold

    Returns:
        Dictionary with fetch results
    """
    from datetime import timedelta

    cutoff = datetime.utcnow() - timedelta(hours=hours)

    async with get_db_context() as db:
        # Get sources with recent successful crawls
        query = select(Source).where(
            and_(
                Source.is_active,
                Source.status == "active",
                Source.last_crawl_at >= cutoff,
                Source.consecutive_failures < 3,
            )
        ).order_by(Source.quality_score.desc())

        result = await db.execute(query)
        sources = result.scalars().all()

        if not sources:
            return {
                "success": True,
                "sources_queued": 0,
                "message": f"No sources with recent activity in {hours} hours",
            }

        logger.info(f"Scheduling recent fetch for {len(sources)} sources")

        # Dispatch fetch tasks
        for source in sources[:50]:  # Limit to 50 most recent
            fetch_source_task.delay(source.id)

        return {
            "success": True,
            "sources_queued": len(sources[:50]),
            "message": f"Queued {len(sources[:50])} recent sources for fetching",
        }


__all__ = [
    "fetch_source_task",
    "batch_fetch_task",
    "schedule_fetch_task",
    "cleanup_old_articles",
    "recent_fetch_task",
]
