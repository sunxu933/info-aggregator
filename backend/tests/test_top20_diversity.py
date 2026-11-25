"""Top20 多样性约束: 单源上限 + 同题去重。

实测背景 (2026-11-25, 生产): 全局榜 20 篇里 11 篇来自同一个英文博客;
AI 热点域 20/20 单源; 低空经济 20 篇里 NASA 占 16。设计目标是
"20 件不同的事", 所以候选池多取一批, 施加:
- 单源最多 TOP20_MAX_PER_SOURCE 篇;
- 标题前 30 字相同视为同一事件, 只留分最高的一篇。
"""
from contextlib import asynccontextmanager
from datetime import date as date_cls
from datetime import datetime
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.tasks.scoring_tasks import (
    TOP20_MAX_PER_SOURCE,
    _generate_top20_async,
)


def _patch_db_context(db_session):
    """把 scoring_tasks 的 get_db_context 指向测试会话（与 fast-track 测试同法）。"""

    @asynccontextmanager
    async def _mock():
        yield db_session

    return patch("app.tasks.scoring_tasks.get_db_context", _mock)


async def _mk_source(db_session, domain_id: int, source_id: int, name: str) -> Source:
    db_session.add(Source(
        id=source_id,
        domain_id=domain_id,
        name=name,
        url=f"https://example.com/src/{source_id}",
        source_type="rss",
        status="active",
        is_active=True,
    ))
    await db_session.flush()
    return Source  # noqa: RET501 - 仅为类型提示


@pytest.mark.asyncio
async def test_top20_caps_single_source(db_session):
    """一个源灌 6 篇最高分, 榜上最多 TOP20_MAX_PER_SOURCE 篇, 空位由别的源补。"""
    db_session.add(Domain(id=800, name="多样性测试域"))
    await _mk_source(db_session, 800, 8101, "高分霸榜源")
    await _mk_source(db_session, 800, 8102, "普通源")
    await db_session.flush()

    score_date = date_cls(2026, 11, 25)
    base = datetime(2026, 11, 25, 8, 0)
    # 霸榜源 6 篇 0.9 分
    for i in range(6):
        db_session.add(Article(
            id=80001 + i,
            source_id=8101,
            domain_id=800,
            title=f"霸榜源文章{i}",
            url=f"https://example.com/80001/{i}",
            content="内容",
            fetched_at=base,
            is_duplicate=False,
            is_deleted=False,
            final_rank_score=0.9,
            score_date=score_date,
        ))
    # 普通源 4 篇 0.5 分
    for i in range(4):
        db_session.add(Article(
            id=80101 + i,
            source_id=8102,
            domain_id=800,
            title=f"普通源文章{i}",
            url=f"https://example.com/80101/{i}",
            content="内容",
            fetched_at=base,
            is_duplicate=False,
            is_deleted=False,
            final_rank_score=0.5,
            score_date=score_date,
        ))
    await db_session.commit()

    with _patch_db_context(db_session):
        result = await _generate_top20_async(800, "2026-11-25")
    assert result["success"]

    ranked = (await db_session.execute(
        select(Article).where(
            Article.domain_id == 800,
            Article.is_top20.is_(True),
        ).order_by(Article.daily_rank)
    )).scalars().all()

    from_src_8101 = [a for a in ranked if a.source_id == 8101]
    assert len(from_src_8101) == TOP20_MAX_PER_SOURCE
    # 上限对所有源生效: B 源 4 篇也只能进 3 篇, 分数再低也不会凑满 20
    from_src_8102 = [a for a in ranked if a.source_id == 8102]
    assert len(from_src_8102) == TOP20_MAX_PER_SOURCE
    assert all(a.id != 80104 for a in ranked)
    # 榜首仍是全场最高分
    assert ranked[0].source_id == 8101


@pytest.mark.asyncio
async def test_top20_dedups_same_title(db_session):
    """同题 (标题前 30 字相同) 只留分最高的一篇。"""
    db_session.add(Domain(id=801, name="同题测试域"))
    await _mk_source(db_session, 801, 8201, "转载源A")
    await _mk_source(db_session, 801, 8202, "转载源B")
    await db_session.flush()

    score_date = date_cls(2026, 11, 25)
    base = datetime(2026, 11, 25, 8, 0)
    same_title = "OpenAI 发布全新旗舰模型并同步开放接口与工具链供开发者使用"
    db_session.add(Article(
        id=80301,
        source_id=8201,
        domain_id=801,
        title=same_title + "（首发）",
        url="https://example.com/80301",
        content="内容",
        fetched_at=base,
        is_duplicate=False,
        is_deleted=False,
        final_rank_score=0.9,
        score_date=score_date,
    ))
    db_session.add(Article(
        id=80302,
        source_id=8202,
        domain_id=801,
        title=same_title + "（转载）",
        url="https://example.com/80302",
        content="内容",
        fetched_at=base,
        is_duplicate=False,
        is_deleted=False,
        final_rank_score=0.85,
        score_date=score_date,
    ))
    await db_session.commit()

    with _patch_db_context(db_session):
        result = await _generate_top20_async(801, "2026-11-25")
    assert result["success"]
    assert result["top20_count"] == 1

    ranked = (await db_session.execute(
        select(Article).where(Article.domain_id == 801, Article.is_top20.is_(True))
    )).scalars().all()
    assert [a.id for a in ranked] == [80301]
