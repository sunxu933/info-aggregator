"""零贡献信源自动停用: 门槛、豁免与可逆性。

门槛的实测依据见 contribution.py 模块注释。核心回归点:
- COINOTAG 形态 (量大/零对题/零上榜) 必须停;
- 住建局形态 (对题率低但上过榜) 必须豁免 —— 相关性打分对政府站有已知短板;
- 只动 active 源, 人工停用的不被覆盖;
- 样本量不足的源不动 (刚加的源没有判决依据)。
"""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.services.source_management.contribution import suspend_ineffective_sources


def _utc(days_ago: int = 0) -> datetime:
    return datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days_ago)


async def _mk_source(db: AsyncSession, name: str, status: str = "active") -> Source:
    domain = Domain(name=f"域-{name}", description="d", status="active")
    db.add(domain)
    await db.flush()
    source = Source(
        domain_id=domain.id,
        name=name,
        url=f"https://example.com/{name}",
        status=status,
        is_active=(status == "active"),
    )
    db.add(source)
    await db.flush()
    return source


async def _mk_articles(
    db: AsyncSession,
    source: Source,
    *,
    total: int,
    on_topic: int,
    top20: int = 0,
) -> None:
    for i in range(total):
        relevant = float(0.8) if i < on_topic else float(0.05)
        db.add(Article(
            source_id=source.id,
            domain_id=source.domain_id,
            title=f"{source.name}-{i}",
            url=f"https://example.com/{source.name}/{i}",
            content="正文内容" * 50,
            fetched_at=_utc(days_ago=1),
            is_duplicate=False,
            is_deleted=False,
            p1_relevance_score=relevant,
            p1_raw_score=relevant,
            is_top20=(i < top20),
        ))
    await db.flush()


@pytest.mark.asyncio
async def test_zero_contribution_source_is_suspended(db_session):
    s = await _mk_source(db_session, "coinotag-like")
    await _mk_articles(db_session, s, total=30, on_topic=0)

    report = await suspend_ineffective_sources(db_session, dry_run=False)
    await db_session.commit()
    await db_session.refresh(s)

    assert s.status == "inactive"
    assert s.is_active is False
    assert any(item["source_id"] == s.id for item in report.suspended)
    # 原因与统计落库, 可追溯可恢复
    assert s.discovery_metadata and s.discovery_metadata.get("auto_suspended")


@pytest.mark.asyncio
async def test_top20_hit_exempts_low_relevance_source(db_session):
    """住建局形态: 对题率 5% 但上过榜 —— 豁免, 不停。"""
    s = await _mk_source(db_session, "住建局")
    await _mk_articles(db_session, s, total=30, on_topic=2, top20=2)

    report = await suspend_ineffective_sources(db_session, dry_run=False)
    await db_session.refresh(s)
    assert s.status == "active"
    assert all(item["source_id"] != s.id for item in report.suspended)


@pytest.mark.asyncio
async def test_small_sample_source_is_not_judged(db_session):
    """20 篇评分样本以下不下判决。"""
    s = await _mk_source(db_session, "刚加的源")
    await _mk_articles(db_session, s, total=10, on_topic=0)

    report = await suspend_ineffective_sources(db_session, dry_run=False)
    await db_session.refresh(s)
    assert s.status == "active"
    assert all(item["source_id"] != s.id for item in report.suspended)


@pytest.mark.asyncio
async def test_manually_suspended_source_is_not_touched(db_session):
    s = await _mk_source(db_session, "人工停用的源", status="inactive")
    await _mk_articles(db_session, s, total=30, on_topic=0)

    await suspend_ineffective_sources(db_session, dry_run=False)
    await db_session.refresh(s)
    assert s.status == "inactive"
    # 没有写入 auto_suspended 记录 —— 评估只处理 active 源
    assert not (s.discovery_metadata or {}).get("auto_suspended")


@pytest.mark.asyncio
async def test_dry_run_reports_without_touching(db_session):
    s = await _mk_source(db_session, "待评估源")
    await _mk_articles(db_session, s, total=30, on_topic=0)

    report = await suspend_ineffective_sources(db_session, dry_run=True)
    await db_session.refresh(s)
    assert s.status == "active"
    assert s.is_active is True
    assert any(item["source_id"] == s.id for item in report.suspended)
