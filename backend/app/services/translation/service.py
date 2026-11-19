"""批量翻译调度：挑选待翻译文章、控配额、落库。

配额
----
翻译走同一个 LLM（``settings.scoring_provider``），但**独立配额**
（``settings.translation_daily_limit``）—— 翻译不能把评分的日配额吃光：
评分是功能链的一环，翻译是增强。

按 UTC 日计数，Redis 键 ``translation:daily:<YYYY-MM-DD>``。
"""
import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, or_, select, update

from app.core.config import settings
from app.db.base import get_db_context
from app.models.article import Article
from app.services.llm_scoring.factory import create_llm_client
from app.services.translation.translator import needs_translation, translate_article

if TYPE_CHECKING:
    from redis.asyncio import Redis

logger = logging.getLogger(__name__)

DAILY_COUNTER_KEY = "translation:daily:{date}"


async def _daily_count(redis_client: "Redis | None") -> int:
    """今天已经翻译了多少篇。"""
    if redis_client is None:
        return 0
    key = DAILY_COUNTER_KEY.format(date=datetime.now(UTC).strftime("%Y-%m-%d"))
    try:
        raw = await redis_client.get(key)
        return int(raw) if raw else 0
    except Exception:
        return 0


async def _bump_daily_count(redis_client: "Redis | None", n: int) -> None:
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
    redis_client: "Redis | None" = None,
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
                        # 只看"还没被决定过"的文章 —— 中文文章也要标记一次，
                        # 否则它们会永远挡在扫描队列前面（早期几千篇中文
                        # 文章把英文的全堵死了）。
                        Article.translation_checked == False,  # noqa: E712
                        Article.is_deleted == False,  # noqa: E712
                        Article.is_duplicate == False,  # noqa: E712
                        or_(
                            Article.translation_attempted_at.is_(None),
                            Article.translation_attempted_at
                            <= datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=1),
                        ),
                    )
                    .order_by(
                        Article.translation_attempted_at.asc().nullsfirst(),
                        Article.id,
                    )
                    # 扫描范围比翻译数大得多：确认一篇中文只要一次 UPDATE，
                    # 而翻译一篇要花一次 LLM 调用（成本差一个数量级）。
                    # 扫描倍数放大到能一轮消化掉存量中文 —— 实测 8000 篇中文
                    # 按 limit*10 每小时只消化 450 篇，要 18 小时；放大后 4 轮够。
                    .limit(max(limit * 40, 2000))
                )
            )
            .all()
        )

    todo = [
        (aid, title, excerpt)
        for aid, title, excerpt in candidates
        if needs_translation(title, None)
    ][:limit]

    # 已经确认是中文、不需要翻译的文章：直接标记 decided，别让它们下一轮
    # 又被取出来挡路。
    decided_chinese = 0
    if candidates:
        chinese_ids = [
            aid
            for aid, title, _ in candidates
            if not needs_translation(title, None)
        ]
        if chinese_ids:
            async with get_db_context() as db:
                await db.execute(
                    update(Article)
                    .where(Article.id.in_(chinese_ids))
                    .values(translation_checked=True)
                )
                await db.commit()
            decided_chinese = len(chinese_ids)

    if not todo:
        return {
            "success": True,
            "translated": 0,
            "failed": 0,
            "skipped": decided_chinese,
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
            "skipped": decided_chinese,
        }

    translated = 0
    failed = 0
    try:
        for aid, title, excerpt in todo:
            try:
                result = await translate_article(title or "", excerpt, client=llm)
            except Exception as exc:
                failed += 1
                logger.warning(f"Translation failed for article {aid}: {exc}")
                async with get_db_context() as db:
                    await db.execute(
                        update(Article)
                        .where(Article.id == aid)
                        .values(
                            translation_attempted_at=datetime.now(UTC).replace(tzinfo=None),
                            translation_retry_count=func.coalesce(
                                Article.translation_retry_count, 0
                            ) + 1,
                        )
                    )
                    await db.commit()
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
                        translation_checked=True,
                        translation_attempted_at=datetime.now(UTC).replace(tzinfo=None),
                    )
                )
                await db.commit()
            translated += 1
    finally:
        await llm.close()

    await _bump_daily_count(redis_client, translated + failed)

    logger.info(
        f"Translated {translated} articles "
        f"({failed} failed, {decided_chinese} confirmed Chinese, "
        f"daily limit {budget})"
    )
    return {
        "success": True,
        "translated": translated,
        "failed": failed,
        "skipped": decided_chinese,
        "daily_used": used + translated + failed,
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
