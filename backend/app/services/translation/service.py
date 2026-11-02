"""批量翻译调度：挑选待翻译文章、控配额、落库。

配额
----
翻译走同一个 LLM（``settings.scoring_provider``），但**独立配额**
（``settings.translation_daily_limit``）—— 翻译不能把评分的日配额吃光：
评分是功能链的一环，翻译是增强。

按 UTC 日计数，Redis 键 ``translation:daily:<YYYY-MM-DD>``。
"""
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update

from app.core.config import settings
from app.db.base import get_db_context
from app.models.article import Article
from app.services.llm_scoring.factory import create_llm_client
from app.services.translation.translator import needs_translation, translate_article

logger = logging.getLogger(__name__)

DAILY_COUNTER_KEY = "translation:daily:{date}"


async def _daily_count(redis_client) -> int:
    """今天已经翻译了多少篇。"""
    if redis_client is None:
        return 0
    key = DAILY_COUNTER_KEY.format(date=datetime.now(UTC).strftime("%Y-%m-%d"))
    try:
        raw = await redis_client.get(key)
        return int(raw) if raw else 0
    except Exception:
        return 0


async def _bump_daily_count(redis_client, n: int) -> None:
    if redis_client is None or n <= 0:
        return
    key = DAILY_COUNTER_KEY.format(date=datetime.now(UTC).strftime("%Y-%m-%d"))
    try:
        # 过期时间放到明天，覆盖跨时区的尾巴
        await redis_client.incrby(key, n)
        await redis_client.expire(key, 60 * 60 * 36)
    except Exception as exc:
        logger.warning(f"Failed to bump translation counter: {exc}")


async def translate_pending_articles(
    limit: int = 20,
    redis_client=None,
) -> dict[str, Any]:
    """翻译一批待翻译的文章。

    流程
    ----
    1. 取 ``title_zh IS NULL`` 且标题非中文的文章（按 id 升序，稳定的顺序）
    2. 检查日配额
    3. 逐篇调用 LLM 翻译标题 + 摘要，写回 ``title_zh`` / ``excerpt_zh``

    单篇失败不影响其它篇（失败就跳过，下轮再来）。

    Args:
        limit: 本轮最多翻译多少篇
        redis_client: 用于日配额的 Redis 客户端（可空 → 不限配额）

    Returns:
        {"success": bool, "translated": int, "failed": int, "skipped": int, ...}
    """
    limit = max(0, min(int(limit), 200))

    used = await _daily_count(redis_client)
    budget = settings.translation_daily_limit
    if budget > 0 and used >= budget:
        logger.info(
            f"Translation daily limit reached ({used}/{budget}); skipping this round"
        )
        return {
            "success": True,
            "translated": 0,
            "failed": 0,
            "skipped": 0,
            "daily_used": used,
            "daily_limit": budget,
            "message": "Daily translation limit reached",
        }

    if budget > 0:
        limit = min(limit, budget - used)

    async with get_db_context() as db:
        candidates = (
            (
                await db.execute(
                    select(Article.id, Article.title, Article.excerpt)
                    .where(
                        Article.title_zh.is_(None),
                        Article.is_deleted == False,  # noqa: E712
                        Article.is_duplicate == False,  # noqa: E712
                        # "标题含中文"没法在 SQL 里过滤 —— PostgreSQL 支持 ~ 正则
                        # 运算符但 SQLite 不支持，而测试跑 SQLite。所以在下面
                        # 用 needs_translation 过滤，这里多取一些补偿。
                    )
                    .order_by(Article.id)
                    .limit(limit * 3)
                )
            )
            .all()
        )

    todo = [
        (aid, title, excerpt)
        for aid, title, excerpt in candidates
        if needs_translation(title, None)
    ][:limit]

    if not todo:
        return {
            "success": True,
            "translated": 0,
            "failed": 0,
            "skipped": 0,
            "daily_used": used,
            "daily_limit": budget,
            "message": "Nothing to translate",
        }

    try:
        llm = create_llm_client(settings.scoring_provider)
    except Exception as exc:
        logger.error(f"Cannot create LLM client for translation: {exc}")
        return {
            "success": False,
            "error": str(exc),
            "translated": 0,
            "failed": 0,
            "skipped": 0,
        }

    translated = 0
    failed = 0
    for aid, title, excerpt in todo:
        try:
            result = await translate_article(title or "", excerpt, client=llm)
        except Exception as exc:
            failed += 1
            logger.warning(f"Translation failed for article {aid}: {exc}")
            continue

        async with get_db_context() as db:
            await db.execute(
                update(Article)
                .where(Article.id == aid)
                .values(
                    title_zh=result["title"],
                    excerpt_zh=result["excerpt"] or None,
                    translated_at=datetime.now(UTC).replace(tzinfo=None),
                    translation_source_lang=result["source_lang"],
                )
            )
            await db.commit()
        translated += 1

    await _bump_daily_count(redis_client, translated)

    logger.info(
        f"Translated {translated} articles ({failed} failed, daily limit {budget})"
    )
    return {
        "success": True,
        "translated": translated,
        "failed": failed,
        "skipped": len(candidates) - len(todo),
        "daily_used": used + translated,
        "daily_limit": budget,
    }


async def translation_coverage() -> dict[str, Any]:
    """翻译覆盖率（给监控用）。"""
    async with get_db_context() as db:
        total = (
            await db.execute(
                select(func.count())
                .select_from(Article)
                .where(Article.is_deleted == False)  # noqa: E712
            )
        ).scalar() or 0
        done = (
            await db.execute(
                select(func.count())
                .select_from(Article)
                .where(
                    Article.is_deleted == False,  # noqa: E712
                    Article.title_zh.isnot(None),
                )
            )
        ).scalar() or 0
    return {"total": total, "translated": done}
