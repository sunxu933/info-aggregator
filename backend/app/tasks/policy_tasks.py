"""政策文件的结构化字段抽取任务。

给政策域的文章补上"谁发的 / 哪发的 / 哪份文件 / 什么类型 / 何时生效"。

为什么单独一个任务
------------------
抽取是纯规则的（``app/services.policy.fields``），不花 LLM 配额，但需要
读正文 —— 正文可能很大，扫描时不能把整库正文都拉进内存，所以分批走。

和翻译任务一样用"已处理"标记（``doc_fields_extracted_at``）：没有标记的
文章会被反复扫描，永远挡在队头。
"""
import asyncio
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.db.base import get_db_context
from app.models.article import Article
from app.models.source import Source
from app.services.policy.fields import extract_policy_fields
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger

logger = get_logger(__name__)


@celery_app.task(name="app.tasks.policy_tasks.extract_policy_fields_task")
def extract_policy_fields_task(
    domain_id: int = 23, limit: int = 200, force: bool = False
) -> dict[str, Any]:
    """抽取政策文章的机构/地区/文号/文种/生效日期。

    Args:
        domain_id: 目标领域（默认 23 = 房地产政策）
        limit: 本轮最多处理多少篇
        force: True 时无视"已抽取"标记，全部重抽（规则改了之后用）

    Returns:
        {"success": bool, "processed": int, "filled": int, ...}
    """
    try:
        return asyncio.run(_extract_policy_fields_async(domain_id, limit, force))
    except Exception as e:
        logger.error(f"Error in extract_policy_fields_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "processed": 0,
            "filled": 0,
        }


async def _extract_policy_fields_async(
    domain_id: int, limit: int, force: bool = False
) -> dict[str, Any]:
    """抽取的异步实现。"""
    if limit <= 0:
        return {"success": True, "processed": 0, "filled": 0}

    now = datetime.now(UTC).replace(tzinfo=None)

    async with get_db_context() as db:
        conditions = [
            Article.domain_id == domain_id,
            Article.is_deleted == False,  # noqa: E712
            Article.is_duplicate == False,  # noqa: E712
        ]
        if not force:
            # 只取还没抽过的；已抽过的写标记，不再重复扫描
            conditions.append(Article.doc_fields_extracted_at.is_(None))

        rows = (
            (
                await db.execute(
                    select(Article, Source.name)
                    .join(Source, Source.id == Article.source_id)
                    .where(*conditions)
                    .order_by(Article.id)
                    .limit(limit)
                )
            ).all()
        )

        if not rows:
            return {
                "success": True,
                "processed": 0,
                "filled": 0,
                "message": "No articles waiting for policy field extraction",
            }

        filled = 0
        processed = 0
        for article, source_name in rows:
            fields = extract_policy_fields(
                article.title or "", article.content or "", source_name
            )
            article.doc_issuing_authority = fields.issuing_authority
            article.doc_region = fields.region
            article.doc_number = fields.doc_number
            article.doc_type = fields.doc_type
            article.doc_effective_date = fields.effective_date
            # 无论抽到没抽到都落标记 —— 否则抽不出字段的文章会永远被重扫
            article.doc_fields_extracted_at = now
            processed += 1
            if not fields.is_empty:
                filled += 1

        await db.commit()

    logger.info(
        f"Extracted policy fields for {processed} articles in domain {domain_id} "
        f"({filled} with at least one field)"
    )
    return {
        "success": True,
        "domain_id": domain_id,
        "processed": processed,
        "filled": filled,
    }


# 供 beat 使用：默认扫描量取配置
DEFAULT_EXTRACT_LIMIT = 200
