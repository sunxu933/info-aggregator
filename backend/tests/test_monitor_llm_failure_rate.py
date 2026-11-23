"""LLM 空分率只算「处理过但没出分」的文章。

2026-11-23 实测的假警报: 指标的分母是「最近 24 小时内 content >= 100 字、
非重复、非删除」的文章, 只要 ``p1_raw_score`` 为空就算一次空分。而
``processing_status='pending'`` 的文章是**刚抓进来还没轮到评分**(或被选文
规则挡掉) —— 它根本不是 LLM 失败。

于是当天 24h 窗口 29 篇里有 4 篇 pending, 空分率 10.7% 刚好压过 10%
阈值 → critical → 整体监控状态被压成 "down"。可这 4 篇没有一篇带
error_message, 真正被评分过的 25 篇全部打分成功 —— LLM 链路是好的。

口径: 分母只统计评分链**真正处理过**的文章(``processing_status !=
'pending'``)。这样:
- pending 文章既不进分母也不进分子(它们还没被尝试过);
- ``stage1_completed`` 但 p1_raw_score 为空(阶段一被跳过/降级)仍然算失败;
- ``stage2_failed`` 同样算失败 —— 那才是 LLM 链路真的坏了。
"""
from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article, ProcessingStatus
from app.models.domain import Domain
from app.models.source import Source
from app.services.monitoring.orchestrator import _run_business_metrics


async def _seed(
    db: AsyncSession,
    *,
    processing_status: str,
    p1_raw_score: float | None,
    content: str = "正文内容" * 30,
    title: str = "文章",
) -> Article:
    domain = Domain(name=f"域-{processing_status}-{title}", description="d", status="active")
    db.add(domain)
    await db.flush()
    source = Source(
        domain_id=domain.id,
        name=f"源-{processing_status}-{title}",
        url=f"https://example.com/{processing_status}/{title}",
        is_active=True,
    )
    db.add(source)
    await db.flush()
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title=title,
        url=f"https://example.com/a/{processing_status}/{title}",
        content=content,
        is_duplicate=False,
        is_deleted=False,
        processing_status=processing_status,
        p1_raw_score=p1_raw_score,
    )
    db.add(article)
    await db.flush()
    return article


def _patch_db(db_session: AsyncSession):
    @asynccontextmanager
    async def _ctx():
        yield db_session

    return patch("app.services.monitoring.orchestrator.get_db_context", _ctx)


@pytest.mark.unit
@pytest.mark.asyncio
class TestLlmFailureRateCountsOnlyAttemptedArticles:
    """分母 = 处理过但没出分的比例, 不是「还没轮到评分」的比例。"""

    async def test_pending_articles_are_not_failures(
        self, db_session: AsyncSession
    ) -> None:
        """全是 pending → 没有一条被尝试过 → 不该报空分率。"""
        for i in range(5):
            await _seed(
                db_session,
                processing_status=ProcessingStatus.PENDING,
                p1_raw_score=None,
                title=f"pending-{i}",
            )
        await db_session.commit()

        with _patch_db(db_session):
            metrics = await _run_business_metrics()

        llm = metrics["llm_failure_rate"]
        assert llm["alarm"] is False
        assert llm["value"] == pytest.approx(0.0)
        assert llm["status"] == "healthy"

    async def test_pending_does_not_inflate_the_rate(
        self, db_session: AsyncSession
    ) -> None:
        """25 篇打分成功 + 4 篇 pending → 空分率 0, 不是 13.8%。"""
        for i in range(25):
            await _seed(
                db_session,
                processing_status=ProcessingStatus.STAGE2_COMPLETED,
                p1_raw_score=0.8,
                title=f"scored-{i}",
            )
        for i in range(4):
            await _seed(
                db_session,
                processing_status=ProcessingStatus.PENDING,
                p1_raw_score=None,
                title=f"pending-{i}",
            )
        await db_session.commit()

        with _patch_db(db_session):
            metrics = await _run_business_metrics()

        llm = metrics["llm_failure_rate"]
        assert llm["alarm"] is False
        assert llm["value"] == pytest.approx(0.0)

    async def test_stage1_skipped_still_counts_as_failure(
        self, db_session: AsyncSession
    ) -> None:
        """阶段一被跳过(降级)且没出分 —— 那是真的没成功, 必须算失败。"""
        for i in range(4):
            await _seed(
                db_session,
                processing_status=ProcessingStatus.STAGE1_COMPLETED,
                p1_raw_score=None,
                title=f"degraded-{i}",
            )
        for i in range(6):
            await _seed(
                db_session,
                processing_status=ProcessingStatus.STAGE2_COMPLETED,
                p1_raw_score=0.7,
                title=f"scored-{i}",
            )
        await db_session.commit()

        with _patch_db(db_session):
            metrics = await _run_business_metrics()

        llm = metrics["llm_failure_rate"]
        assert llm["value"] == pytest.approx(0.4, abs=1e-3)
        assert llm["alarm"] is True
        assert llm["status"] == "down"
        assert "空分率" in llm["message"]
