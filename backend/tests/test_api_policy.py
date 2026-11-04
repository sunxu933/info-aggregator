"""政策查询接口的测试。

覆盖三件关键事:
1. 列表按**发布时间倒序**（跟踪新政要的是"最新"，不是"最相关"）
2. 筛选（地区 / 文种 / 关键词 / 时间）与分页总数一致
3. 租户隔离 —— 别人的政策文件不能出现在结果里
"""
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source

POLICY_DOMAIN_NAME = "房地产政策测试域"

REQUIRED_GROUPS = {
    "政策文种": ["通知", "办法", "意见", "条例", "公告"],
    "新政信号": ["新政", "新规", "出台"],
}


@pytest.fixture
async def policy_domain(db_session: AsyncSession) -> Domain:
    domain = Domain(
        name=POLICY_DOMAIN_NAME,
        description="政策测试",
        keywords={"限购": 1.5},
        status="active",
        semantic_config={"required_groups": REQUIRED_GROUPS},
    )
    db_session.add(domain)
    await db_session.flush()
    return domain


async def _seed_policy(
    db_session: AsyncSession,
    domain: Domain,
    *,
    title: str,
    url: str,
    published_at: datetime | None,
    doc_type: str | None = "通知",
    doc_region: str | None = "北京",
    doc_number: str | None = "京建发〔2026〕1号",
    authority: str | None = "北京市住房和城乡建设委员会",
    is_deleted: bool = False,
    source_user_id=None,
) -> Article:
    source = Source(
        name=f"src-{url}",
        url=f"https://example.com/{url}",
        source_type="web",
        domain_id=domain.id,
        status="active",
        is_active=True,
    )
    if source_user_id is not None:
        source.user_id = source_user_id
    db_session.add(source)
    await db_session.flush()

    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title=title,
        url=url,
        content="正文",
        excerpt="摘要",
        published_at=published_at,
        doc_type=doc_type,
        doc_region=doc_region,
        doc_number=doc_number,
        doc_issuing_authority=authority,
        doc_fields_extracted_at=datetime.now(UTC).replace(tzinfo=None),
        is_deleted=is_deleted,
    )
    db_session.add(article)
    await db_session.flush()
    return article


@pytest.mark.unit
class TestPolicyDocuments:
    """GET /api/v1/policy/documents"""

    @pytest.mark.asyncio
    async def test_lists_by_published_at_desc(
        self, client: AsyncClient, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        """默认按发布时间倒序 —— 跟踪新政要的是"最新"。"""
        now = datetime.now(UTC).replace(tzinfo=None)
        await _seed_policy(
            db_session,
            policy_domain,
            title="关于印发管理办法的通知",
            url="p1",
            published_at=now - timedelta(days=1),
        )
        await _seed_policy(
            db_session,
            policy_domain,
            title="关于进一步优化调整政策的通知",
            url="p2",
            published_at=now,
        )
        await db_session.commit()

        resp = await client.get("/api/v1/policy/documents")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert data["items"][0]["title"] == "关于进一步优化调整政策的通知"
        assert data["items"][1]["title"] == "关于印发管理办法的通知"

    @pytest.mark.asyncio
    async def test_filters_by_region_and_type(
        self, client: AsyncClient, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        await _seed_policy(
            db_session,
            policy_domain,
            title="北京市关于印发管理办法的通知",
            url="p3",
            published_at=now,
            doc_region="北京",
            doc_type="通知",
        )
        await _seed_policy(
            db_session,
            policy_domain,
            title="广州市关于印发条例的通知",
            url="p4",
            published_at=now,
            doc_region="广州",
            doc_type="条例",
        )
        await db_session.commit()

        resp = await client.get("/api/v1/policy/documents", params={"region": "广州"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["doc_region"] == "广州"

        resp = await client.get("/api/v1/policy/documents", params={"doc_type": "通知"})
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["doc_region"] == "北京"

    @pytest.mark.asyncio
    async def test_excludes_non_policy_titles(
        self, client: AsyncClient, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        """标题不命中域级白名单的（宣传稿/会议稿）不进政策列表。"""
        now = datetime.now(UTC).replace(tzinfo=None)
        await _seed_policy(
            db_session,
            policy_domain,
            title="托起安居梦　筑就幸福家",
            url="p5",
            published_at=now,
            doc_type=None,
            doc_number=None,
        )
        await _seed_policy(
            db_session,
            policy_domain,
            title="关于印发管理办法的通知",
            url="p6",
            published_at=now,
        )
        await db_session.commit()

        resp = await client.get("/api/v1/policy/documents")
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "关于印发管理办法的通知"

    @pytest.mark.asyncio
    async def test_excludes_soft_deleted(
        self, client: AsyncClient, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        await _seed_policy(
            db_session,
            policy_domain,
            title="关于印发管理办法的通知",
            url="p7",
            published_at=now,
        )
        await _seed_policy(
            db_session,
            policy_domain,
            title="关于印发条例的通知",
            url="p8",
            published_at=now,
            is_deleted=True,
        )
        await db_session.commit()

        resp = await client.get("/api/v1/policy/documents")
        assert resp.json()["total"] == 1

    @pytest.mark.asyncio
    async def test_pagination_total_is_stable(
        self, client: AsyncClient, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        for i in range(5):
            await _seed_policy(
                db_session,
                policy_domain,
                title=f"关于印发管理办法的通知{i}",
                url=f"p9-{i}",
                published_at=now - timedelta(days=i),
            )
        await db_session.commit()

        resp = await client.get("/api/v1/policy/documents", params={"limit": 2, "skip": 2})
        data = resp.json()
        assert data["total"] == 5
        assert data["pages"] == 3
        assert len(data["items"]) == 2

    @pytest.mark.asyncio
    async def test_tenant_isolation(
        self, client: AsyncClient, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        """别人的政策文件不能出现在结果里。"""
        from app.models.user import User

        other = User(
            username="other-owner",
            email="other@example.com",
            password_hash="x",
            role="user",
        )
        db_session.add(other)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        await _seed_policy(
            db_session,
            policy_domain,
            title="我的关于印发管理办法的通知",
            url="p10",
            published_at=now,
        )
        await _seed_policy(
            db_session,
            policy_domain,
            title="别人的关于印发条例的通知",
            url="p11",
            published_at=now,
            source_user_id=other.id,
        )
        await db_session.commit()

        resp = await client.get("/api/v1/policy/documents")
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "我的关于印发管理办法的通知"


@pytest.mark.unit
class TestPolicyFacets:
    """GET /api/v1/policy/facets"""

    @pytest.mark.asyncio
    async def test_returns_filter_options(
        self, client: AsyncClient, db_session: AsyncSession, policy_domain: Domain
    ) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        await _seed_policy(
            db_session,
            policy_domain,
            title="关于印发管理办法的通知",
            url="f1",
            published_at=now,
            doc_region="北京",
            doc_type="通知",
            authority="北京市住房和城乡建设委员会",
        )
        await _seed_policy(
            db_session,
            policy_domain,
            title="广州市关于印发条例的通知",
            url="f2",
            published_at=now,
            doc_region="广州",
            doc_type="条例",
            authority="广州市住房和城乡建设局",
        )
        await db_session.commit()

        resp = await client.get("/api/v1/policy/facets")
        assert resp.status_code == 200
        data = resp.json()
        assert "北京" in data["regions"]
        assert "广州" in data["regions"]
        assert "通知" in data["doc_types"]
        assert "北京市住房和城乡建设委员会" in data["authorities"]
        assert any(d["name"] == POLICY_DOMAIN_NAME for d in data["domains"])
