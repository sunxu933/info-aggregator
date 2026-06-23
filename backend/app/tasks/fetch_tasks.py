"""
Celery tasks for content fetching from sources.

These tasks handle:
- Fetching content from individual sources
- Batch fetching from multiple sources
- Scheduled fetching for all active sources
"""
import asyncio
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import get_db_context
from app.models.article import Article
from app.models.source import Source
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger

logger = get_logger(__name__)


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
    try:
        # Run async fetch in sync context
        return asyncio.run(_fetch_source_async(source_id))
    except Exception as e:
        logger.error(f"Error in fetch_source_task for source {source_id}: {e}", exc_info=True)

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
    Async implementation of source fetching.

    Args:
        source_id: ID of the source to fetch

    Returns:
        Dictionary with fetch results
    """
    async with get_db_context() as db:
        # Get source
        result = await db.execute(
            select(Source).where(Source.id == source_id)
        )
        source = result.scalar_one_or_none()

        if not source:
            logger.warning(f"Source {source_id} not found")
            return {
                "success": False,
                "source_id": source_id,
                "error": "Source not found",
                "articles_found": 0,
                "articles_added": 0,
                "articles_skipped": 0,
            }

        if not source.is_healthy():
            logger.warning(f"Source {source_id} is not healthy for crawling")
            return {
                "success": False,
                "source_id": source_id,
                "error": "Source is not healthy",
                "articles_found": 0,
                "articles_added": 0,
                "articles_skipped": 0,
            }

        logger.info(f"Fetching content from source: {source.name} (ID: {source_id})")

        # Select worker based on source type
        fetcher = _get_fetcher_for_source(source)

        if not fetcher:
            logger.warning(f"No fetcher available for source type: {source.source_type}")
            return {
                "success": False,
                "source_id": source_id,
                "error": f"No fetcher for source type: {source.source_type}",
                "articles_found": 0,
                "articles_added": 0,
                "articles_skipped": 0,
            }

        # Execute fetch
        try:
            entries = await fetcher.fetch(source)

            # Deduplicate and store
            added, skipped = await _store_articles(db, source, entries)

            # Record success
            source.record_crawl_result(success=True)
            source.last_fetch_at = datetime.now(UTC)

            await db.commit()
            await db.refresh(source)

            logger.info(
                f"Fetch complete for {source.name}: "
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
            source.last_fetch_at = datetime.now(UTC)

            await db.commit()

            logger.error(f"Fetch failed for {source.name}: {e}", exc_info=True)
            raise


def _get_fetcher_for_source(source: Source):
    """
    Get appropriate fetcher for source type.

    Args:
        source: Source instance

    Returns:
        Fetcher instance or None
    """
    from app.services.content_fetcher.fetchers import HTMLFetcher, RSSFetcher

    if source.source_type == "rss" and source.rss_url:
        return RSSFetcher()
    elif source.source_type in ("blog", "news"):
        return HTMLFetcher()

    return None


async def _store_articles(
    db: AsyncSession,
    source: Source,
    entries: list[dict[str, Any]],
) -> tuple[int, int]:
    """
    Store articles from fetched entries, deduplicating by URL.

    Args:
        db: Database session
        source: Source instance
        entries: List of article entries

    Returns:
        Tuple of (articles_added, articles_skipped)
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
            published_at=entry.get("published"),
            fetched_at=datetime.now(UTC),
            metadata={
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
                Source.status == "active",
                Source.consecutive_failures < 5,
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

        # Execute group
        result = job.apply_async()

        # Wait for completion
        results = result.get(timeout=3600)  # 1 hour timeout

        # Aggregate results
        successful = sum(1 for r in results if r.get("success"))
        failed = len(results) - successful
        total_articles = sum(r.get("articles_added", 0) for r in results)

        return {
            "success": True,
            "total_sources": len(sources),
            "successful_fetches": successful,
            "failed_fetches": failed,
            "total_articles": total_articles,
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

    Returns:
        Dictionary with scheduling results
    """
    async with get_db_context() as db:
        # Get all healthy active sources that haven't been fetched today
        today_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)

        query = select(Source).where(
            and_(
                Source.is_active,
                Source.status == "active",
                or_(
                    Source.last_fetch_at.is_(None),
                    Source.last_fetch_at < today_start,
                ),
                Source.consecutive_failures < 5,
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

        logger.info(f"Scheduling fetch for {len(sources)} sources")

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

    cutoff = datetime.now(UTC) - timedelta(days=days)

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

    cutoff = datetime.now(UTC) - timedelta(hours=hours)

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
