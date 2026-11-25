"""政策域榜单质量的三个机制测试。

1. **文种白名单**（``required_groups``）：真新政有公文文种，评论稿没有。
2. **滚动窗口**（``rolling_days``）：``score_date`` 记的是首次评分那天，
   严格按当天取会让时效敏感域的榜单隔天就空掉。
3. **时效闸门**（``top20_max_age_days``）：政策域存量里混着建站时抓来的
   一年前旧文，用户要的是"新政"。

另有一条更底层的约定：``_hits_required_groups`` **只看标题** ——
摘要里顺带出现"政策""措施"是常态，用摘要判定会把评论稿放进来。
"""
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.tasks.scoring_tasks import (
    _aggregate_scores_async,
    _generate_top20_async,
    _hits_required_groups,
)


def _make_db_context_patch(db_session: AsyncSession):
    @asynccontextmanager
    async def _mock_get_db_context():
        yield db_session

    return _mock_get_db_context


REQUIRED = {"政策文种": ["通知", "办法", "意见", "规定", "条例", "细则", "公告"]}


@pytest.fixture
async def policy_domain(db_session: AsyncSession) -> Domain:
    domain = Domain(
        name="房地产政策测试",
        description="policy",
        keywords={"契税": 1.5, "限购": 1.5},
        status="active",
        semantic_config={
            "required_groups": REQUIRED,
            "top20_max_age_days": 90,
            "off_topic_groups": {"人事资质": ["注册", "资质", "名单"]},
        },
    )
    db_session.add(domain)
    await db_session.flush()
    return domain


async def _seed(
    db_session: AsyncSession,
    domain: Domain,
    *,
    title: str,
    url: str,
    published_at: datetime | None,
    score_date: datetime.date,
    final_score: float = 0.5,
    content: str = "x" * 300,
) -> Article:
    source = Source(
        name=f"src {url}",
        url="https://example.com",
        source_type="web",
        domain_id=domain.id,
        status="active",
        is_active=True,
    )
    db_session.add(source)
    await db_session.flush()
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title=title,
        url=url,
        content=content,
        excerpt="摘要",
        published_at=published_at,
        score_date=score_date,
        final_rank_score=final_score,
        # 刻度统一后聚合只认精排过的文章: 种子必须是 stage2_completed + p2。
        # p1_raw = p2_raw = final_score => 重算后的 final == final_score
        processing_status="stage2_completed",
        p1_raw_score=final_score,
        p1_relevance_score=0.6,
        p1_timeliness_score=0.8,
        p1_importance_score=0.5,
        p2_raw_score=final_score,
        p2_depth_score=final_score,
        p2_uniqueness_score=final_score,
        p2_relevance_score=final_score,
    )
    db_session.add(article)
    await db_session.flush()
    return article


@pytest.mark.unit
class TestRequiredGroups:
    """文种白名单只看标题。"""

    def test_policy_title_passes(self) -> None:
        assert _hits_required_groups("关于印发管理办法的通知", REQUIRED) is True

    def test_commentary_title_fails(self) -> None:
        assert _hits_required_groups("存量时代：房地产高质量发展的新起点", REQUIRED) is False

    def test_excerpt_is_not_consulted(self) -> None:
        """摘要里有"政策"不算数 —— 标题才代表文书类型。"""
        assert _hits_required_groups("存量时代的新起点", REQUIRED) is False

    def test_empty_groups_passes(self) -> None:
        assert _hits_required_groups("任意标题", {}) is True


@pytest.mark.unit
class TestRollingWindow:
    """滚动窗口保留最近评分的文章。"""

    @pytest.mark.asyncio
    async def test_recently_scored_article_enters_top20(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        await _seed(
            db_session,
            policy_domain,
            title="关于印发管理办法的通知",
            url="https://example.com/rolling-1",
            published_at=today - timedelta(days=2),
            score_date=(today - timedelta(days=3)).date(),
        )
        await db_session.commit()

        with patch_db_context(db_session):
            result = await _generate_top20_async(
                policy_domain.id, None, rolling_days=7
            )
        assert result["success"] is True
        assert result["top20_count"] == 1

    @pytest.mark.asyncio
    async def test_old_scored_article_excluded_without_rolling(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        """不放滚动窗口时，仍按"目标日期当天评分"取（历史行为不变）。"""
        today = datetime.now(UTC).replace(tzinfo=None)
        await _seed(
            db_session,
            policy_domain,
            title="关于印发管理办法的通知",
            url="https://example.com/rolling-2",
            published_at=today - timedelta(days=2),
            score_date=(today - timedelta(days=3)).date(),
        )
        await db_session.commit()

        with patch_db_context(db_session):
            result = await _generate_top20_async(policy_domain.id, None)
        assert result["success"] is True
        assert result["top20_count"] == 0


@pytest.mark.unit
class TestAgeGate:
    """时效闸门只留最近 N 天发布的文章。"""

    @pytest.mark.asyncio
    async def test_old_article_excluded(self, db_session: AsyncSession, policy_domain: Domain) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        await _seed(
            db_session,
            policy_domain,
            title="关于印发管理办法的通知",
            url="https://example.com/old-1",
            published_at=today - timedelta(days=200),
            score_date=today.date(),
        )
        await db_session.commit()

        with patch_db_context(db_session):
            result = await _generate_top20_async(
                policy_domain.id, None, rolling_days=7
            )
        assert result["top20_count"] == 0

    @pytest.mark.asyncio
    async def test_undated_article_is_kept(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        """没有发布日期的不排除 —— 它们大多刚抓到。"""
        today = datetime.now(UTC).replace(tzinfo=None)
        await _seed(
            db_session,
            policy_domain,
            title="关于印发管理办法的通知",
            url="https://example.com/nodate-1",
            published_at=None,
            score_date=today.date(),
        )
        await db_session.commit()

        with patch_db_context(db_session):
            result = await _generate_top20_async(
                policy_domain.id, None, rolling_days=7
            )
        assert result["top20_count"] == 1


@pytest.mark.unit
class TestFastTrackExclusions:
    """快车道聚合时的两类排除。"""

    @pytest.mark.asyncio
    async def test_article_without_doc_type_is_dropped(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        article = await _seed(
            db_session,
            policy_domain,
            title="存量时代：房地产高质量发展的新起点",
            url="https://example.com/commentary-1",
            published_at=today,
            score_date=today.date(),
        )
        await db_session.commit()

        with patch_db_context(db_session):
            await _aggregate_scores_async(policy_domain.id, None)

        await db_session.flush()
        await db_session.refresh(article)
        assert article.final_rank_score is None

    @pytest.mark.asyncio
    async def test_off_topic_article_is_dropped(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        article = await _seed(
            db_session,
            policy_domain,
            title="关于一级建造师注册人员名单的公告",
            url="https://example.com/hr-1",
            published_at=today,
            score_date=today.date(),
        )
        await db_session.commit()

        with patch_db_context(db_session):
            await _aggregate_scores_async(policy_domain.id, None)

        await db_session.flush()
        await db_session.refresh(article)
        assert article.final_rank_score is None

    @pytest.mark.asyncio
    async def test_real_policy_is_kept(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        article = await _seed(
            db_session,
            policy_domain,
            title="关于印发商品房预售资金监管办法的通知",
            url="https://example.com/policy-1",
            published_at=today,
            score_date=today.date(),
            final_score=0.42,
        )
        await db_session.commit()

        with patch_db_context(db_session):
            await _aggregate_scores_async(policy_domain.id, None)

        await db_session.flush()
        await db_session.refresh(article)
        assert article.final_rank_score is not None

    @pytest.mark.asyncio
    async def test_aggregated_articles_are_re_evaluated(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        """已聚合完成(终态)的文章必须能被重新评估。

        聚合一次后状态推进到 completed，而候选集只认 stage2_completed 或
        "completed 且有人工反馈" —— 于是这类文章**从此不再被评估**，任何
        聚合期过滤（跑题组 / 文种白名单）对它们彻底失效，旧分数一直占着
        Top20 的位置（实测政策域 Top20 前 10 位是宣传稿和会议稿）。
        """
        today = datetime.now(UTC).replace(tzinfo=None)
        article = await _seed(
            db_session,
            policy_domain,
            title="托起安居梦　筑就幸福家",  # 宣传稿，没有公文文种
            url="https://example.com/propaganda-1",
            published_at=today,
            score_date=today.date(),
            final_score=0.75,
        )
        # 模拟"聚合过一次"：有 p2 分数、状态是终态 completed
        article.p2_raw_score = 0.75
        article.processing_status = "completed"
        article.human_reviewed_at = None
        await db_session.commit()

        with patch_db_context(db_session):
            await _aggregate_scores_async(policy_domain.id, None)

        await db_session.flush()
        await db_session.refresh(article)
        assert article.final_rank_score is None, (
            "已完成的文章没有被重新评估 —— 白名单对它失效了"
        )


def patch_db_context(db_session: AsyncSession):
    """返回一个可 with 的补丁上下文（get_db_context -> 测试 session）。"""
    from unittest.mock import patch

    return patch(
        "app.tasks.scoring_tasks.get_db_context",
        _make_db_context_patch(db_session),
    )
