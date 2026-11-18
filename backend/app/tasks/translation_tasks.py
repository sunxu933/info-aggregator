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


@celery_app.task(name="app.tasks.translation_tasks.translate_content_batch_task")
def translate_content_batch_task(limit: int | None = None) -> dict[str, Any]:
    """批量正文翻译：非中文且 ``content_zh IS NULL`` 的文章, LLM 全文译并缓存。

    与按需翻译（详情页打开触发）同一服务端逻辑; 本任务用于夜间批处理,
    保证存量/新增英文文章在用户打开前就已完成翻译（用户诉求：打开即中文）。

    Returns:
        {"success": bool, "translated": int, "failed": int, "remaining": int}
    """
    if not settings.translation_enabled:
        return {"success": True, "translated": 0, "failed": 0, "remaining": -1}

    batch = limit if limit is not None else 60

    try:
        return asyncio.run(_run_content_translation(batch))
    except Exception as e:
        logger.error(f"Error in translate_content_batch_task: {e}", exc_info=True)
        return {"success": False, "error": str(e), "translated": 0, "failed": 0, "remaining": -1}


async def _run_content_translation(batch: int) -> dict[str, Any]:
    """逐篇翻译 content, 译文写 content_zh。

    长文 (>6000 字符) 分块逐段翻译后拼接 —— 单次调用超 max_tokens 会
    反复失败 (2026-11-17 批量事故根因), 分段后无上限。
    一篇连续失败 2 次即标记 content_zh='' (空串 = 放弃标记, 防死循环)。
    """
    from sqlalchemy import select, text

    from app.db.base import get_db_context
    from app.models.article import Article
    from app.services.translation.translator import translate_content

    translated = failed = 0
    remaining = -1
    fail_counts: dict[int, int] = {}

    async with get_db_context() as db:
        rows = (await db.execute(
            select(Article.id)
            .where(
                Article.language.isnot(None),
                Article.language != "zh",
                Article.content_zh.is_(None),
                Article.content.isnot(None),
                text("length(content) > 100"),
                Article.is_deleted.isnot(True),
            )
            .order_by(Article.id)
            .limit(batch)
        )).all()
        ids = [r[0] for r in rows]

        for aid in ids:
            article = await db.get(Article, aid)
            if article is None:
                continue
            content = article.content or ""
            try:
                zh = await translate_content(content)
                article.content_zh = zh
                await db.commit()
                translated += 1
            except Exception as exc:
                failed += 1
                fail_counts[aid] = fail_counts.get(aid, 0) + 1
                logger.warning(
                    f"content translate failed id={aid} "
                    f"(attempt {fail_counts[aid]}): {exc}"
                )
                await db.rollback()
                # 连续 2 轮失败: 标记空串跳过, 下轮 SELECT (IS NULL) 不再取到
                if fail_counts[aid] >= 2:
                    article.content_zh = ""
                    await db.commit()
                    logger.warning(f"content translate skipped id={aid} (2 strikes)")

        remaining = await db.scalar(
            text("SELECT count(*) FROM articles WHERE language != 'zh' "
                 "AND content_zh IS NULL AND content IS NOT NULL "
                 "AND length(content) > 100 AND is_deleted IS NOT TRUE")
        ) or 0

    return {
        "success": True,
        "translated": translated,
        "failed": failed,
        "remaining": remaining,
    }
