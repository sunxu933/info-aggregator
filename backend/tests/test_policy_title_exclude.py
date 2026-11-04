"""政策域的"标题层排除"机制。

三件事必须锁住：

1. **标题层排除组**（``title_exclude_groups``）—— 白名单放行、但明确不要的
   （征求意见稿、住建系统的非房产领域）。只看标题，不参与打分惩罚。
2. **聚合期的跑题硬排除只看标题** —— 政策文件摘要里引用中央表述
   （"贯彻党中央决策部署"）是常态，用摘要判跑题会把真政策永久踢出榜单。
3. **栏目页识别** —— 标题里带换行就是"机构名 + 栏目名"拼出来的索引页，
   不是公文。
"""
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.services.policy.fields import (
    extract_policy_fields,
    hits_required_groups,
    hits_title_exclude_groups,
)
from app.tasks.scoring_tasks import _aggregate_scores_async

REQUIRED = {"政策文种": ["通知", "办法", "意见", "公告", "通告"]}

TITLE_EXCLUDE = {
    "征求意见稿": ["征求意见", "公开征求", "意见征集", "草案"],
    "非房产领域": ["施工安全", "综合管廊", "电子文件", "供热", "计价定额"],
}


def _make_db_context_patch(db_session: AsyncSession):
    @asynccontextmanager
    async def _mock_get_db_context():
        yield db_session

    return _mock_get_db_context


def patch_db_context(db_session: AsyncSession):
    from unittest.mock import patch

    return patch(
        "app.tasks.scoring_tasks.get_db_context",
        _make_db_context_patch(db_session),
    )


@pytest.fixture
async def policy_domain(db_session: AsyncSession) -> Domain:
    domain = Domain(
        name="房地产政策排除测试",
        description="policy",
        keywords={"契税": 1.5, "限购": 1.5},
        status="active",
        semantic_config={
            "required_groups": REQUIRED,
            "title_exclude_groups": TITLE_EXCLUDE,
            "off_topic_groups": {"时政党建": ["党中央", "中共中央", "全会"]},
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
    excerpt: str = "摘要",
    content: str = "x" * 300,
    published_at: datetime | None = None,
    doc_region: str | None = None,
    doc_type: str | None = None,
) -> Article:
    source = Source(
        name=f"src {url}",
        url=f"https://example.com/{url}",
        source_type="web",
        domain_id=domain.id,
        status="active",
        is_active=True,
    )
    db_session.add(source)
    await db_session.flush()
    today = datetime.now(UTC).replace(tzinfo=None)
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title=title,
        url=f"https://example.com/{url}",
        content=content,
        excerpt=excerpt,
        published_at=published_at or today,
        score_date=today.date(),
        doc_region=doc_region,
        doc_type=doc_type,
        doc_fields_extracted_at=today,
        processing_status="stage1_completed",
        p1_raw_score=0.5,
        p1_relevance_score=0.6,
        p1_timeliness_score=0.8,
        p1_importance_score=0.5,
    )
    db_session.add(article)
    await db_session.flush()
    return article


@pytest.mark.unit
class TestTitleExcludeGroups:
    """标题层排除：命中任一组即剔除，且只看标题。"""

    def test_draft_is_excluded(self) -> None:
        title = "四川省住建厅关于公开征求《XX标准（征求意见稿）》意见的通知"
        assert hits_required_groups(title, REQUIRED) is True
        assert hits_title_exclude_groups(title, TITLE_EXCLUDE) is True

    def test_non_real_estate_topic_is_excluded(self) -> None:
        assert hits_title_exclude_groups(
            "四川省住建厅关于印发《四川省城市综合管廊消防设计技术导则》的通知",
            TITLE_EXCLUDE,
        ) is True

    def test_real_policy_passes(self) -> None:
        assert hits_title_exclude_groups(
            "住房城乡建设部 自然资源部 金融监管总局 关于完善商品住房销售制度的通知",
            TITLE_EXCLUDE,
        ) is False

    def test_excerpt_is_not_consulted(self) -> None:
        """摘要里的排除词不算 —— 只有标题能决定它是公文。"""
        assert hits_title_exclude_groups(
            "关于完善商品住房销售制度的通知", TITLE_EXCLUDE
        ) is False

    def test_column_page_with_newline_is_excluded(self) -> None:
        """标题里带换行 = 抓取时拼出来的栏目页，不是公文。"""
        assert hits_title_exclude_groups(
            "重庆市住房和城乡建设委员会-\n公示公告", TITLE_EXCLUDE
        ) is True

    def test_empty_groups_only_applies_structure_rule(self) -> None:
        assert hits_title_exclude_groups("关于印发管理办法的通知", {}) is False
        assert hits_title_exclude_groups("栏目-\n公示公告", {}) is True

    def test_empty_title_is_not_excluded(self) -> None:
        assert hits_title_exclude_groups("", TITLE_EXCLUDE) is False


@pytest.mark.unit
class TestOffTopicHardExcludeUsesTitleOnly:
    """聚合期的跑题硬排除**只看标题**。

    政策文件的摘要里引用中央表述是常态（"贯彻党中央决策部署""全国两会"），
    拿摘要判跑题会把真政策永久踢出榜单 —— 硬排除一旦命中就是把
    ``final_rank_score`` 置 NULL，那篇文章从此再也进不了榜单。
    """

    @pytest.mark.asyncio
    async def test_excerpt_mentioning_party_leadership_is_kept(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        article = await _seed(
            db_session,
            policy_domain,
            title="关于完善商品住房销售制度的通知",
            url="central-ref-1",
            excerpt="深入贯彻党中央决策部署，进一步完善商品住房销售制度。",
            published_at=today,
        )
        await db_session.commit()

        with patch_db_context(db_session):
            await _aggregate_scores_async(
                policy_domain.id, None, include_stage1_only=True
            )

        await db_session.flush()
        await db_session.refresh(article)
        assert article.final_rank_score is not None, (
            "摘要里出现'党中央'就被硬排除了 —— 真政策被永久踢出榜单"
        )

    @pytest.mark.asyncio
    async def test_title_mentioning_party_leadership_is_dropped(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        """标题里就是时政文件 —— 照旧排除。"""
        today = datetime.now(UTC).replace(tzinfo=None)
        article = await _seed(
            db_session,
            policy_domain,
            title="中共中央 国务院关于发展新质生产力的意见",
            url="central-1",
            excerpt="摘要",
            published_at=today,
        )
        await db_session.commit()

        with patch_db_context(db_session):
            await _aggregate_scores_async(
                policy_domain.id, None, include_stage1_only=True
            )

        await db_session.flush()
        await db_session.refresh(article)
        assert article.final_rank_score is None


@pytest.mark.unit
class TestTitleExcludeDuringAggregation:
    """聚合期要执行标题层排除，并把分数清掉（否则旧分继续占着 Top20）。"""

    @pytest.mark.asyncio
    async def test_draft_is_dropped(self, db_session: AsyncSession, policy_domain: Domain) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        article = await _seed(
            db_session,
            policy_domain,
            title="关于公开征求《XX管理办法（征求意见稿）》意见的通知",
            url="draft-1",
            published_at=today,
        )
        await db_session.commit()

        with patch_db_context(db_session):
            await _aggregate_scores_async(
                policy_domain.id, None, include_stage1_only=True
            )

        await db_session.flush()
        await db_session.refresh(article)
        assert article.final_rank_score is None

    @pytest.mark.asyncio
    async def test_real_policy_keeps_its_score(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        article = await _seed(
            db_session,
            policy_domain,
            title="关于印发商品住房预售资金监管办法的通知",
            url="policy-keep-1",
            published_at=today,
        )
        await db_session.commit()

        with patch_db_context(db_session):
            await _aggregate_scores_async(
                policy_domain.id, None, include_stage1_only=True
            )

        await db_session.flush()
        await db_session.refresh(article)
        assert article.final_rank_score is not None


@pytest.mark.unit
class TestPolicyApiUsesSameFilterAsTop20:
    """速览接口与榜单用**同一套**过滤口径。

    两边口径不一致时，速览里会出现"榜单上没有、筛选器点了却没结果"的
    条目 —— 用户会以为数据丢了。
    """

    @pytest.mark.asyncio
    async def test_draft_and_offtopic_are_not_listed(
        self, client, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        await _seed(
            db_session,
            policy_domain,
            title="关于公开征求《XX管理办法（征求意见稿）》意见的通知",
            url="api-draft",
            published_at=today,
        )
        await _seed(
            db_session,
            policy_domain,
            title="中共中央 国务院关于发展新质生产力的意见",
            url="api-offtopic",
            published_at=today,
        )
        await _seed(
            db_session,
            policy_domain,
            title="关于印发商品住房预售资金监管办法的通知",
            url="api-real",
            published_at=today,
            doc_type="通知",
        )
        await db_session.commit()

        resp = await client.get("/api/v1/policy/documents")
        assert resp.status_code == 200
        data = resp.json()
        titles = [i["title"] for i in data["items"]]
        assert data["total"] == 1
        assert titles == ["关于印发商品住房预售资金监管办法的通知"]

    @pytest.mark.asyncio
    async def test_facets_use_the_same_filter(
        self, client, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        """筛选器不能给出"点了就没结果"的地区/文种。"""
        today = datetime.now(UTC).replace(tzinfo=None)
        await _seed(
            db_session,
            policy_domain,
            title="关于公开征求《XX管理办法（征求意见稿）》意见的通知",
            url="facets-draft",
            published_at=today,
            doc_region="征求意见地区",
            doc_type="通告",
        )
        await _seed(
            db_session,
            policy_domain,
            title="关于印发商品住房预售资金监管办法的通知",
            url="facets-real",
            published_at=today,
            doc_region="北京",
            doc_type="通知",
        )
        await db_session.commit()

        resp = await client.get("/api/v1/policy/facets")
        assert resp.status_code == 200
        data = resp.json()
        assert "北京" in data["regions"]
        assert "征求意见地区" not in data["regions"]
        assert "通告" not in data["doc_types"]


@pytest.mark.unit
class TestFiltersApplyToAllAggregationPaths:
    """白名单/排除组对**所有**聚合路径生效，不只快车道。

    日榜聚合（``include_stage1_only=False``）也会写 ``final_rank_score``，
    而 Top20 的入选条件就是"分数非空"。过滤若只在快车道执行，日榜聚合
    就会把已被排除的文件重新写上分数 —— 日榜 01:00 也要生成 Top20，
    被排除的文件就回到榜单里（快车道 30 分钟一次挡不住 01:00 的竞态）。
    """

    @pytest.mark.asyncio
    async def test_daily_path_also_drops_excluded_articles(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        article = await _seed(
            db_session,
            policy_domain,
            title="关于公开征求《XX管理办法（征求意见稿）》意见的通知",
            url="daily-draft",
            published_at=today,
        )
        # 日榜路径的候选集：跑过阶段二（p2 有分 + status=stage2_completed）
        article.p2_raw_score = 0.8
        article.processing_status = "stage2_completed"
        await db_session.commit()

        with patch_db_context(db_session):
            await _aggregate_scores_async(policy_domain.id, None)

        await db_session.flush()
        await db_session.refresh(article)
        assert article.final_rank_score is None, (
            "日榜聚合把被排除的文章又写上了分数 —— 它会在 01:00 的日榜里回来"
        )

    @pytest.mark.asyncio
    async def test_daily_path_keeps_real_policy(
        self, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        today = datetime.now(UTC).replace(tzinfo=None)
        article = await _seed(
            db_session,
            policy_domain,
            title="关于印发商品住房预售资金监管办法的通知",
            url="daily-policy",
            published_at=today,
        )
        article.p2_raw_score = 0.8
        article.processing_status = "stage2_completed"
        await db_session.commit()

        with patch_db_context(db_session):
            await _aggregate_scores_async(policy_domain.id, None)

        await db_session.flush()
        await db_session.refresh(article)
        assert article.final_rank_score is not None


@pytest.mark.unit
class TestAuthorityCodeLength:
    """文号里的机关代字不能是**机关全称**。

    新闻报道的正文里常引用部级文号（"住房城乡建设部〔2026〕xx号"），把全称
    当成代字会给一条南京的报道填上"住房城乡建设部"当发文机关 —— 填错比
    留空更糟。机关代字通常是 2-5 字（京建发 / 杭房局 / 川建行规）。
    """

    def test_long_full_name_is_not_taken_as_authority(self) -> None:
        """长全称代字被拒后，回退到信源名（而不是把全称当发文机关）。"""
        fields = extract_policy_fields(
            "南京市出台商品住房销售新政",
            content="根据住房城乡建设部〔2026〕123号 文件要求…",
            source_name="南京市住房保障和房产局-政策文件",
        )
        assert fields.issuing_authority == "南京市住房保障和房产局"

    def test_short_code_is_still_accepted(self) -> None:
        """短代字（"杭房局"）仍然被采纳为发文机关。"""
        fields = extract_policy_fields(
            "关于印发管理办法的通知",
            content="杭房局〔2026〕280号 各有关单位：",
            source_name="某个来源-政策文件",
        )
        assert fields.issuing_authority == "杭房局"
