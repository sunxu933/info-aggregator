"""Celery task: translate non-Chinese articles into Chinese."""
import asyncio
import logging
from typing import Any

from app.core.config import settings
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.translation_tasks.translate_pending_articles_task")
def translate_pending_articles_task(limit: int | None = None) -> dict[str, Any]:
    """把非中文文章翻译成中文（标题 + 摘要）。

    译文另存到 ``articles.title_zh`` / ``articles.excerpt_zh``，原文保留。

    Args:
        limit: 本轮最多翻译多少篇（默认取 settings.translation_batch_size）

    Returns:
        {"success": bool, "translated": int, "failed": int, ...}
    """
    if not settings.translation_enabled:
        return {
            "success": True,
            "translated": 0,
            "failed": 0,
            "message": "Translation disabled by configuration",
        }

    batch = limit if limit is not None else settings.translation_batch_size

    try:
        return asyncio.run(_run_translation(batch))
    except Exception as e:
        logger.error(f"Error in translate_pending_articles_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "translated": 0,
            "failed": 0,
        }


async def _run_translation(batch: int) -> dict[str, Any]:
    """实际执行翻译（Redis 只用于日配额，拿不到就等于不限配额）。"""
    from app.services.translation import translate_pending_articles

    redis_client = None
    try:
        from redis.asyncio import from_url

        redis_client = from_url(settings.redis_url, decode_responses=True, protocol=2)
        await asyncio.wait_for(redis_client.ping(), timeout=2.0)
    except Exception:
        redis_client = None

    try:
        return await translate_pending_articles(
            limit=batch, redis_client=redis_client
        )
    finally:
        if redis_client is not None:
            await redis_client.aclose()
