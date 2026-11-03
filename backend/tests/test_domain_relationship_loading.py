"""领域关系（Domain.sources / Domain.articles）的加载策略回归测试。

背景
----
这两个反向集合曾经是 ``lazy="selectin"``，于是**任何** ``select(Domain)``
都会把整个域的数据自动拉进内存：

- ``articles`` 尤其致命 —— 每篇文章带着全文 content 和 768 维 embedding
  向量。实测一次 ``select(Domain).where(id=23)`` 会触发一条 200+ 列宽的
  ``SELECT articles.*``，跑 4 分半钟，整段时间持有 articles 的
  ACCESS SHARE 锁；ALTER TABLE 要 ACCESS EXCLUSIVE，于是 alembic upgrade
  被堵了 16 分钟。
- 连锁反应更糟：``select(Article)`` → selectin 加载 ``Article.domain``
  → 再 selectin 加载 ``Domain.articles`` → 把整个语料库拉回来。

业务代码没有任何一处访问 ``domain.articles`` / ``domain.sources``，
所以正确解法是让它们按需查询（dynamic），而不是自动预加载。
"""
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source


async def _make_domain(db_session: AsyncSession) -> Domain:
    domain = Domain(name="Rel Test Domain", status="active")
    db_session.add(domain)
    await db_session.flush()
    return domain


async def _make_article(db_session: AsyncSession, domain: Domain, url: str) -> Article:
    source = Source(
        domain_id=domain.id,
        name=f"src {url}",
        url="https://example.com",
        source_type="web",
        status="active",
        is_active=True,
    )
    db_session.add(source)
    await db_session.flush()
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title=f"a {url}",
        url=url,
        content="x" * 200,
    )
    db_session.add(article)
    await db_session.flush()
    return article


def _record_sql(db_session: AsyncSession, monkeypatch) -> list[str]:
    """把 session.execute 换成一个会记录 SQL 的壳。"""
    statements: list[str] = []
    original = db_session.execute

    async def _spy(statement, *args, **kwargs):
        statements.append(str(statement))
        return await original(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", _spy)
    return statements


@pytest.mark.unit
class TestDomainRelationshipLoading:
    """反向集合不能被自动预加载。"""

    def test_reverse_collections_are_not_eager(self) -> None:
        """Domain.sources / Domain.articles 必须是 dynamic（按需）。"""
        assert Domain.sources.property.lazy == "dynamic"
        assert Domain.articles.property.lazy == "dynamic"

    @pytest.mark.asyncio
    async def test_select_domain_does_not_load_articles(
        self, db_session: AsyncSession, monkeypatch
    ) -> None:
        """select(Domain) 不应触发 articles 的查询。"""
        domain = await _make_domain(db_session)
        await _make_article(db_session, domain, "https://example.com/rel-1")
        await db_session.commit()

        statements = _record_sql(db_session, monkeypatch)
        result = await db_session.execute(select(Domain))
        rows = result.scalars().all()

        assert len(rows) == 1
        assert not any("FROM articles" in s for s in statements), (
            "select(Domain) 不该去查 articles 表"
        )

    @pytest.mark.asyncio
    async def test_select_article_does_not_pull_whole_domain(
        self, db_session: AsyncSession, monkeypatch
    ) -> None:
        """select(Article) 也不该因为 domain 关系把整个域的文章拉回来。"""
        domain = await _make_domain(db_session)
        await _make_article(db_session, domain, "https://example.com/rel-2")
        await db_session.commit()

        statements = _record_sql(db_session, monkeypatch)
        result = await db_session.execute(select(Article))
        rows = result.scalars().all()

        assert len(rows) == 1
        # 只应有 articles 本身那一条，不该出现第二条 articles 查询
        article_queries = [s for s in statements if "FROM articles" in s]
        assert len(article_queries) == 1, (
            f"select(Article) 触发了 {len(article_queries)} 条 articles 查询"
        )
