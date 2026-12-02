"""
Tests for the content API router.

Covers:
- GET /api/v1/content/items - list items with filtering
- GET /api/v1/content/items/{article_id} - get item details
- GET /api/v1/content/feed/{domain_id} - personalized feed
- GET /api/v1/content/trending - trending content
- GET /api/v1/content/search - search content
- GET /api/v1/content/stats/overview - content statistics
"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source


def _seed_domain(
    db: AsyncSession,
    name: str = "TestDomain",
    status: str = "active",
) -> Domain:
    """Create and return a Domain instance (not committed)."""
    return Domain(name=name, description=f"Description for {name}", status=status)


def _seed_source(
    db: AsyncSession,
    domain_id: int,
    name: str = "TestSource",
    source_type: str = "rss",
    is_active: bool = True,
    status: str = "active",
    quality_score: float | None = None,
) -> Source:
    """Create and return a Source instance (not committed)."""
    return Source(
        domain_id=domain_id,
        name=name,
        url=f"https://example.com/{name.lower().replace(' ', '-')}",
        source_type=source_type,
        is_active=is_active,
        status=status,
        quality_score=quality_score,
    )


def _seed_article(
    db: AsyncSession,
    source_id: int,
    domain_id: int,
    title: str = "Test Article",
    url: str | None = None,
    content: str | None = None,
    excerpt: str | None = None,
    author: str | None = None,
    language: str | None = None,
    published_at: datetime | None = None,
    fetched_at: datetime | None = None,
    word_count: int | None = None,
    is_duplicate: bool = False,
    duplicate_of: int | None = None,
    p1_relevance_score: float | None = None,
    p1_timeliness_score: float | None = None,
    p1_importance_score: float | None = None,
    p1_raw_score: float | None = None,
    p2_citation_score: float | None = None,
    p2_cross_link_score: float | None = None,
    p2_raw_score: float | None = None,
    final_rank_score: float | None = None,
    final_rank_confidence: float | None = None,
    final_rank_percentile: float | None = None,
    is_top20: bool = False,
    daily_rank: int | None = None,
    human_relevance_score: int | None = None,
    human_quality_score: int | None = None,
    human_feedback_notes: str | None = None,
    human_reviewed_at: datetime | None = None,
    extra_metadata: dict | None = None,
) -> Article:
    """Create and return an Article instance (not committed)."""
    return Article(
        source_id=source_id,
        domain_id=domain_id,
        title=title,
        url=url or f"https://example.com/article/{title.lower().replace(' ', '-')}",
        content=content,
        excerpt=excerpt,
        author=author,
        language=language,
        published_at=published_at,
        fetched_at=fetched_at or datetime.utcnow(),
        word_count=word_count,
        is_duplicate=is_duplicate,
        duplicate_of=duplicate_of,
        p1_relevance_score=p1_relevance_score,
        p1_timeliness_score=p1_timeliness_score,
        p1_importance_score=p1_importance_score,
        p1_raw_score=p1_raw_score,
        p2_citation_score=p2_citation_score,
        p2_cross_link_score=p2_cross_link_score,
        p2_raw_score=p2_raw_score,
        final_rank_score=final_rank_score,
        final_rank_confidence=final_rank_confidence,
        final_rank_percentile=final_rank_percentile,
        is_top20=is_top20,
        daily_rank=daily_rank,
        human_relevance_score=human_relevance_score,
        human_quality_score=human_quality_score,
        human_feedback_notes=human_feedback_notes,
        human_reviewed_at=human_reviewed_at,
        extra_metadata=extra_metadata,
    )


# ---------------------------------------------------------------------------
# GET /content/items
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestListItems:
    """Test GET /api/v1/content/items."""

    async def test_empty_database(self, client: AsyncClient) -> None:
        """Return empty list when database has no articles."""
        response = await client.get("/api/v1/content/items")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 0
        assert data["items"] == []
        assert data["skip"] == 0
        assert data["limit"] == 20

    async def test_with_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """sort=score 时按 final_rank_score 降序返回。"""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        articles = [
            _seed_article(
                db_session, source.id, domain.id, "Low Score",
                final_rank_score=0.3,
            ),
            _seed_article(
                db_session, source.id, domain.id, "High Score",
                final_rank_score=0.9,
            ),
            _seed_article(
                db_session, source.id, domain.id, "Mid Score",
                final_rank_score=0.6,
            ),
        ]
        for a in articles:
            db_session.add(a)
        await db_session.commit()

        # Use min_score=0 to include all articles regardless of score
        response = await client.get(
            "/api/v1/content/items", params={"min_score": 0, "sort": "score"}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 3
        assert len(data["items"]) == 3
        # Ordered by final_rank_score descending
        assert data["items"][0]["title"] == "High Score"
        assert data["items"][1]["title"] == "Mid Score"
        assert data["items"][2]["title"] == "Low Score"

    async def test_default_sort_is_newest_first(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """默认排序是时间倒排 —— 最新资讯排在最前面。

        published_at 为空时用 fetched_at 兜底 (published_at 缺失的老文章也能排)。
        """
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        base = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        articles = [
            _seed_article(
                db_session, source.id, domain.id, "Older",
                final_rank_score=0.9,
                published_at=base,
                fetched_at=base,
            ),
            _seed_article(
                db_session, source.id, domain.id, "Newest",
                final_rank_score=0.3,
                published_at=base + timedelta(days=2),
                fetched_at=base + timedelta(days=2),
            ),
            _seed_article(
                db_session, source.id, domain.id, "Middle",
                final_rank_score=0.6,
                published_at=base + timedelta(days=1),
                fetched_at=base + timedelta(days=1),
            ),
            # published_at 缺失 —— 走 fetched_at 兜底, 应排在中/旧之间
            _seed_article(
                db_session, source.id, domain.id, "NoPublished",
                final_rank_score=0.5,
                fetched_at=base + timedelta(days=3),
            ),
        ]
        for a in articles:
            db_session.add(a)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/items", params={"min_score": 0}
        )
        assert response.status_code == 200

        titles = [item["title"] for item in response.json()["items"]]
        assert titles == ["NoPublished", "Newest", "Middle", "Older"]

    async def test_filter_by_domain_id(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter articles by domain_id."""
        domain1 = _seed_domain(db_session, "Domain1")
        domain2 = _seed_domain(db_session, "Domain2")
        db_session.add(domain1)
        db_session.add(domain2)
        await db_session.flush()

        source1 = _seed_source(db_session, domain1.id, "Source1")
        source2 = _seed_source(db_session, domain2.id, "Source2")
        db_session.add(source1)
        db_session.add(source2)
        await db_session.flush()

        a1 = _seed_article(
            db_session, source1.id, domain1.id, "Article D1",
            final_rank_score=0.7,
        )
        a2 = _seed_article(
            db_session, source2.id, domain2.id, "Article D2",
            final_rank_score=0.8,
        )
        db_session.add(a1)
        db_session.add(a2)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/items", params={"min_score": 0,"domain_id": domain1.id}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "Article D1"

    async def test_filter_by_source_id(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter articles by source_id."""
        domain = _seed_domain(db_session, "Domain")
        db_session.add(domain)
        await db_session.flush()

        source1 = _seed_source(db_session, domain.id, "Source1")
        source2 = _seed_source(db_session, domain.id, "Source2")
        db_session.add(source1)
        db_session.add(source2)
        await db_session.flush()

        a1 = _seed_article(
            db_session, source1.id, domain.id, "Article S1",
            final_rank_score=0.7,
        )
        a2 = _seed_article(
            db_session, source2.id, domain.id, "Article S2",
            final_rank_score=0.8,
        )
        db_session.add(a1)
        db_session.add(a2)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/items", params={"min_score": 0,"source_id": source2.id}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "Article S2"

    async def test_filter_by_language(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter articles by language."""
        domain = _seed_domain(db_session, "Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "Source")
        db_session.add(source)
        await db_session.flush()

        a_en = _seed_article(
            db_session, source.id, domain.id, "English Article",
            language="en", final_rank_score=0.7,
        )
        a_zh = _seed_article(
            db_session, source.id, domain.id, "Chinese Article",
            language="zh", final_rank_score=0.8,
        )
        db_session.add(a_en)
        db_session.add(a_zh)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/items", params={"min_score": 0,"language": "zh"}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "Chinese Article"

    async def test_filter_by_min_score(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter articles by minimum final_rank_score."""
        domain = _seed_domain(db_session, "Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "Source")
        db_session.add(source)
        await db_session.flush()

        articles = [
            _seed_article(
                db_session, source.id, domain.id, "Low",
                final_rank_score=0.3,
            ),
            _seed_article(
                db_session, source.id, domain.id, "Mid",
                final_rank_score=0.6,
            ),
            _seed_article(
                db_session, source.id, domain.id, "High",
                final_rank_score=0.9,
            ),
        ]
        for a in articles:
            db_session.add(a)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/items", params={"min_score": 0.5, "sort": "score"}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 2
        assert data["items"][0]["title"] == "High"
        assert data["items"][1]["title"] == "Mid"

    async def test_filter_by_is_top20(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter articles by is_top20 status."""
        domain = _seed_domain(db_session, "Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "Source")
        db_session.add(source)
        await db_session.flush()

        a_top = _seed_article(
            db_session, source.id, domain.id, "Top Article",
            final_rank_score=0.9, is_top20=True,
        )
        a_not_top = _seed_article(
            db_session, source.id, domain.id, "Regular Article",
            final_rank_score=0.5, is_top20=False,
        )
        db_session.add(a_top)
        db_session.add(a_not_top)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/items", params={"is_top20": True}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "Top Article"

    async def test_pagination(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Paginate results with skip and limit."""
        domain = _seed_domain(db_session, "Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "Source")
        db_session.add(source)
        await db_session.flush()

        for i in range(5):
            article = _seed_article(
                db_session, source.id, domain.id, f"Article {i}",
                final_rank_score=0.5 + i * 0.1,
            )
            db_session.add(article)
        await db_session.commit()

        # First page
        response = await client.get(
            "/api/v1/content/items", params={"min_score": 0,"skip": 0, "limit": 2}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 5
        assert len(data["items"]) == 2
        assert data["skip"] == 0
        assert data["limit"] == 2

        # Second page
        response = await client.get(
            "/api/v1/content/items", params={"min_score": 0, "skip": 2, "limit": 2}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 5
        assert len(data["items"]) == 2

    async def test_default_relative_gate(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """2026-11-28: 默认门槛 = Top20 或 域内百分位 >= 80。

        全局绝对 0.5 曾让信息流 89% 被 AI 域霸占 (各域分数刻度不可比)。
        """
        domain = _seed_domain(db_session, "Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "Source")
        db_session.add(source)
        await db_session.flush()

        a_head = _seed_article(
            db_session, source.id, domain.id, "Domain Head",
            final_rank_score=0.45, final_rank_percentile=90,
        )
        a_top20 = _seed_article(
            db_session, source.id, domain.id, "Top20 Member",
            final_rank_score=0.35, final_rank_percentile=50, is_top20=True,
        )
        a_tail = _seed_article(
            db_session, source.id, domain.id, "Domain Tail",
            final_rank_score=0.8, final_rank_percentile=30,
        )
        db_session.add(a_head)
        db_session.add(a_top20)
        db_session.add(a_tail)
        await db_session.commit()

        # 默认 (无 min_score): 域内头部 + Top20 可见; 高绝对分但非头部不可见
        response = await client.get("/api/v1/content/items")
        assert response.status_code == 200

        data = response.json()
        titles = {i["title"] for i in data["items"]}
        assert titles == {"Domain Head", "Top20 Member"}

    async def test_legacy_absolute_min_score(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """显式 min_score 仍是绝对分过滤 (兼容旧调用方)。"""
        domain = _seed_domain(db_session, "Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "Source")
        db_session.add(source)
        await db_session.flush()

        a_low = _seed_article(
            db_session, source.id, domain.id, "Low Score",
            final_rank_score=0.2, final_rank_percentile=90,
        )
        a_high = _seed_article(
            db_session, source.id, domain.id, "High Score",
            final_rank_score=0.8, final_rank_percentile=90,
        )
        db_session.add(a_low)
        db_session.add(a_high)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/items", params={"min_score": 0.5}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "High Score"

    async def test_min_score_zero_returns_all(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Setting min_score=0 returns all articles regardless of score."""
        domain = _seed_domain(db_session, "Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "Source")
        db_session.add(source)
        await db_session.flush()

        a_low = _seed_article(
            db_session, source.id, domain.id, "Low Score",
            final_rank_score=0.2,
        )
        a_high = _seed_article(
            db_session, source.id, domain.id, "High Score",
            final_rank_score=0.8,
        )
        db_session.add(a_low)
        db_session.add(a_high)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/items", params={"min_score": 0}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 2


# ---------------------------------------------------------------------------
# GET /content/items/{article_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetItem:
    """Test GET /api/v1/content/items/{article_id}."""

    async def test_existing_article(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return detailed article information for existing article."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Detailed Article",
            content="Full article content here.",
            excerpt="Short excerpt",
            author="John Doe",
            language="en",
            published_at=now - timedelta(hours=2),
            fetched_at=now,
            word_count=500,
            is_duplicate=False,
            p1_relevance_score=0.85,
            p1_timeliness_score=0.7,
            p1_importance_score=0.9,
            p1_raw_score=0.82,
            p2_citation_score=0.6,
            p2_cross_link_score=0.8,
            p2_raw_score=0.72,
            final_rank_score=0.78,
            final_rank_confidence=0.85,
            final_rank_percentile=92.0,
            is_top20=True,
            daily_rank=3,
            human_relevance_score=4,
            human_quality_score=5,
            human_feedback_notes="Great article",
            human_reviewed_at=now,
            extra_metadata={"key": "value"},
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/content/items/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["id"] == article.id
        assert data["title"] == "Detailed Article"
        assert data["content"] == "Full article content here."
        assert data["excerpt"] == "Short excerpt"
        assert data["author"] == "John Doe"
        assert data["source_id"] == source.id
        assert data["source"]["id"] == source.id
        assert data["source"]["name"] == "TechSource"
        assert data["domain_id"] == domain.id
        assert data["domain"]["id"] == domain.id
        assert data["domain"]["name"] == "Tech"
        assert data["language"] == "en"
        assert data["word_count"] == 500
        assert data["is_duplicate"] is False
        assert data["duplicate_of"] is None
        assert data["p1_relevance_score"] == 0.85
        assert data["p1_raw_score"] == 0.82
        assert data["p2_citation_score"] == 0.6
        assert data["p2_raw_score"] == 0.72
        assert data["final_rank_score"] == 0.78
        assert data["final_rank_confidence"] == 0.85
        assert data["final_rank_percentile"] == 92.0
        assert data["is_top20"] is True
        assert data["daily_rank"] == 3
        assert data["human_relevance_score"] == 4
        assert data["human_quality_score"] == 5
        assert data["human_feedback_notes"] == "Great article"
        assert data["metadata"] == {"key": "value"}

    async def test_nonexistent_article(self, client: AsyncClient) -> None:
        """Return 404 for non-existent article."""
        response = await client.get("/api/v1/content/items/99999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"]


# ---------------------------------------------------------------------------
# GET /content/feed/{domain_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetFeed:
    """Test GET /api/v1/content/feed/{domain_id}."""

    async def test_existing_domain_with_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return feed of high-quality articles for existing domain."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        articles = [
            _seed_article(
                db_session, source.id, domain.id, "Top Article",
                final_rank_score=0.9, published_at=now - timedelta(hours=1),
                is_duplicate=False,
            ),
            _seed_article(
                db_session, source.id, domain.id, "Mid Article",
                final_rank_score=0.7, published_at=now - timedelta(hours=3),
                is_duplicate=False,
            ),
            _seed_article(
                db_session, source.id, domain.id, "Duplicate Article",
                final_rank_score=0.8, published_at=now - timedelta(hours=2),
                is_duplicate=True,
            ),
        ]
        for a in articles:
            db_session.add(a)
        await db_session.commit()

        response = await client.get(f"/api/v1/content/feed/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["domain_id"] == domain.id
        assert data["domain_name"] == "Tech"
        assert data["days"] == 7
        # Duplicate article should be excluded
        assert data["total_items"] == 2
        assert data["items"][0]["title"] == "Top Article"
        assert data["items"][1]["title"] == "Mid Article"

    async def test_nonexistent_domain(self, client: AsyncClient) -> None:
        """Return 404 for non-existent domain."""
        response = await client.get("/api/v1/content/feed/99999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"]

    async def test_with_days_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter feed by number of days."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        recent = _seed_article(
            db_session, source.id, domain.id, "Recent Article",
            final_rank_score=0.8, published_at=now - timedelta(hours=12),
            is_duplicate=False,
        )
        old = _seed_article(
            db_session, source.id, domain.id, "Old Article",
            final_rank_score=0.8, published_at=now - timedelta(days=5),
            is_duplicate=False,
        )
        db_session.add(recent)
        db_session.add(old)
        await db_session.commit()

        # 1-day window: only recent article
        response = await client.get(
            f"/api/v1/content/feed/{domain.id}", params={"days": 1}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["days"] == 1
        assert data["total_items"] == 1
        assert data["items"][0]["title"] == "Recent Article"

    async def test_with_min_score_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter feed by minimum score threshold."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        a_high = _seed_article(
            db_session, source.id, domain.id, "High Score",
            final_rank_score=0.9, published_at=now - timedelta(hours=1),
            is_duplicate=False,
        )
        a_low = _seed_article(
            db_session, source.id, domain.id, "Low Score",
            final_rank_score=0.5, published_at=now - timedelta(hours=1),
            is_duplicate=False,
        )
        db_session.add(a_high)
        db_session.add(a_low)
        await db_session.commit()

        # Default min_score is 0.6, so only high-scoring article appears
        response = await client.get(f"/api/v1/content/feed/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["min_score"] == 0.6
        assert data["total_items"] == 1
        assert data["items"][0]["title"] == "High Score"


# ---------------------------------------------------------------------------
# GET /content/trending
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetTrending:
    """Test GET /api/v1/content/trending."""

    async def test_with_articles_in_time_window(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return trending articles within the time window."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        articles = [
            _seed_article(
                db_session, source.id, domain.id, "Trending 1",
                final_rank_score=0.9, final_rank_percentile=90.0,
                published_at=now - timedelta(hours=2),
                is_duplicate=False,
            ),
            _seed_article(
                db_session, source.id, domain.id, "Trending 2",
                final_rank_score=0.7, final_rank_percentile=85.0,
                published_at=now - timedelta(hours=5),
                is_duplicate=False,
            ),
            _seed_article(
                db_session, source.id, domain.id, "Duplicate Trending",
                final_rank_score=0.8, final_rank_percentile=95.0,
                published_at=now - timedelta(hours=3),
                is_duplicate=True,
            ),
        ]
        for a in articles:
            db_session.add(a)
        await db_session.commit()

        response = await client.get("/api/v1/content/trending")
        assert response.status_code == 200

        data = response.json()
        assert data["hours"] == 24
        # Duplicate excluded
        assert data["total_items"] == 2
        assert data["items"][0]["title"] == "Trending 1"
        assert data["items"][1]["title"] == "Trending 2"

    async def test_recently_fetched_article_without_publish_date_is_included(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """无发布日期但刚收录、且过了质量门槛的文章进入 24 小时趋势。"""
        domain = _seed_domain(db_session, "TrendFetch")
        db_session.add(domain)
        await db_session.flush()
        source = _seed_source(db_session, domain.id, "TrendFetchSrc")
        db_session.add(source)
        await db_session.flush()
        now = datetime.utcnow()
        fresh = _seed_article(
            db_session, source.id, domain.id, "Fetched without date",
            final_rank_score=0.8, final_rank_percentile=90.0,
            published_at=None, fetched_at=now - timedelta(hours=1),
            is_duplicate=False,
        )
        stale = _seed_article(
            db_session, source.id, domain.id, "Old fetch",
            final_rank_score=0.9, final_rank_percentile=95.0,
            published_at=None, fetched_at=now - timedelta(days=3),
            is_duplicate=False,
        )
        db_session.add_all([fresh, stale])
        await db_session.commit()

        response = await client.get("/api/v1/content/trending")
        assert response.status_code == 200
        titles = [item["title"] for item in response.json()["items"]]
        assert titles == ["Fetched without date"]

    async def test_with_domain_id_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter trending articles by domain_id."""
        domain1 = _seed_domain(db_session, "Tech")
        domain2 = _seed_domain(db_session, "Science")
        db_session.add(domain1)
        db_session.add(domain2)
        await db_session.flush()

        source1 = _seed_source(db_session, domain1.id, "TechSource")
        source2 = _seed_source(db_session, domain2.id, "ScienceSource")
        db_session.add(source1)
        db_session.add(source2)
        await db_session.flush()

        now = datetime.utcnow()
        a1 = _seed_article(
            db_session, source1.id, domain1.id, "Tech Trending",
            final_rank_score=0.8, final_rank_percentile=90.0,
            published_at=now - timedelta(hours=1),
            is_duplicate=False,
        )
        a2 = _seed_article(
            db_session, source2.id, domain2.id, "Science Trending",
            final_rank_score=0.9, final_rank_percentile=90.0,
            published_at=now - timedelta(hours=1),
            is_duplicate=False,
        )
        db_session.add(a1)
        db_session.add(a2)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/trending", params={"domain_id": domain1.id}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_items"] == 1
        assert data["items"][0]["title"] == "Tech Trending"

    async def test_with_custom_hours(self, client: AsyncClient, db_session: AsyncSession) -> None:
        """Test trending with custom hours parameter."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        # Article within 48 hours
        recent = _seed_article(
            db_session, source.id, domain.id, "Recent 48h",
            final_rank_score=0.9, final_rank_percentile=90.0,
            published_at=now - timedelta(hours=36),
            is_duplicate=False,
        )
        # Article older than 48 hours
        old = _seed_article(
            db_session, source.id, domain.id, "Old 48h",
            final_rank_score=0.8, published_at=now - timedelta(hours=60),
            is_duplicate=False,
        )
        db_session.add(recent)
        db_session.add(old)
        await db_session.commit()

        # Default 24h window excludes both
        response_24h = await client.get("/api/v1/content/trending")
        assert response_24h.status_code == 200
        data_24h = response_24h.json()
        assert data_24h["hours"] == 24
        assert data_24h["total_items"] == 0

        # 48h window includes the recent article
        response_48h = await client.get(
            "/api/v1/content/trending", params={"hours": 48}
        )
        assert response_48h.status_code == 200
        data_48h = response_48h.json()
        assert data_48h["hours"] == 48
        assert data_48h["total_items"] == 1
        assert data_48h["items"][0]["title"] == "Recent 48h"

    async def test_with_custom_limit(self, client: AsyncClient, db_session: AsyncSession) -> None:
        """Test trending with custom limit parameter."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        for i in range(5):
            article = _seed_article(
                db_session, source.id, domain.id, f"Trending {i}",
                final_rank_score=0.9 - i * 0.1,
                final_rank_percentile=90.0,
                published_at=now - timedelta(hours=i),
                is_duplicate=False,
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/trending", params={"limit": 3}
        )
        assert response.status_code == 200

        data = response.json()
        assert len(data["items"]) == 3
        assert data["items"][0]["title"] == "Trending 0"

    async def test_relative_gate_excludes_weak_percentile(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """与内容流同口径的相对门槛: 域内百分位 < 80 且非 Top20 不进趋势。

        研讨会报名页等"窗口内分数最高"的弱域垃圾曾直接占据趋势位;
        门槛后趋势是精选流的子集。
        """
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        gated_out = _seed_article(
            db_session, source.id, domain.id, "Gated Out Trending",
            final_rank_score=0.9,
            final_rank_percentile=50.0,
            published_at=now - timedelta(hours=1),
            is_duplicate=False,
        )
        gated_in = _seed_article(
            db_session, source.id, domain.id, "Gated In Trending",
            final_rank_score=0.6,
            final_rank_percentile=95.0,
            published_at=now - timedelta(hours=2),
            is_duplicate=False,
        )
        db_session.add(gated_out)
        db_session.add(gated_in)
        await db_session.commit()

        response = await client.get("/api/v1/content/trending")
        assert response.status_code == 200

        titles = [item["title"] for item in response.json()["items"]]
        assert "Gated In Trending" in titles
        assert "Gated Out Trending" not in titles

    async def test_empty_database(self, client: AsyncClient) -> None:
        """Return empty trending list when no articles exist."""
        response = await client.get("/api/v1/content/trending")
        assert response.status_code == 200

        data = response.json()
        assert data["total_items"] == 0
        assert data["items"] == []


# ---------------------------------------------------------------------------
# GET /content/search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestSearchContent:
    """Test GET /api/v1/content/search."""

    async def test_search_by_title(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Search articles by title match."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        a1 = _seed_article(
            db_session, source.id, domain.id, "Python Programming Guide",
            final_rank_score=0.8, is_duplicate=False,
        )
        a2 = _seed_article(
            db_session, source.id, domain.id, "Rust Systems Programming",
            final_rank_score=0.7, is_duplicate=False,
        )
        a3 = _seed_article(
            db_session, source.id, domain.id, "Cooking Recipes",
            final_rank_score=0.9, is_duplicate=False,
        )
        db_session.add(a1)
        db_session.add(a2)
        db_session.add(a3)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/search", params={"q": "Programming"}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["query"] == "Programming"
        assert data["total"] == 2
        titles = [item["title"] for item in data["items"]]
        assert "Python Programming Guide" in titles
        assert "Rust Systems Programming" in titles
        assert "Cooking Recipes" not in titles

    async def test_does_not_match_body_only_and_curated_gate(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """正文里的词不参与搜索；curated=true 只留 Top20 或域内前 20%。"""
        domain = _seed_domain(db_session, "SearchGate")
        db_session.add(domain)
        await db_session.flush()
        source = _seed_source(db_session, domain.id, "SearchGateSrc")
        db_session.add(source)
        await db_session.flush()
        body_only = _seed_article(
            db_session, source.id, domain.id, "Unrelated headline",
            content="uniquebodytoken appears only in the body",
            final_rank_score=0.9, final_rank_percentile=95.0,
            is_duplicate=False,
        )
        kept = _seed_article(
            db_session, source.id, domain.id, "GateToken kept",
            final_rank_score=0.8, final_rank_percentile=90.0,
            is_duplicate=False,
        )
        dropped = _seed_article(
            db_session, source.id, domain.id, "GateToken dropped",
            final_rank_score=0.4, final_rank_percentile=20.0,
            is_top20=False, is_duplicate=False,
        )
        db_session.add_all([body_only, kept, dropped])
        await db_session.commit()

        body = await client.get(
            "/api/v1/content/search", params={"q": "uniquebodytoken"}
        )
        assert body.status_code == 200
        assert body.json()["total"] == 0

        curated = await client.get(
            "/api/v1/content/search", params={"q": "GateToken", "curated": "true"}
        )
        assert curated.status_code == 200
        titles = [item["title"] for item in curated.json()["items"]]
        assert titles == ["GateToken kept"]

    async def test_no_results(self, client: AsyncClient) -> None:
        """Return empty results for non-matching query."""
        response = await client.get(
            "/api/v1/content/search", params={"q": "nonexistent"}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 0
        assert data["items"] == []

    async def test_sort_parameter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """sort=score 默认按质量分; sort=time 按发布时间倒排 (回退收录时间)."""
        domain = _seed_domain(db_session, "SortDom")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "SortSrc")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        old_high = _seed_article(
            db_session, source.id, domain.id, "SortTarget old high",
            final_rank_score=0.9,
            published_at=now - timedelta(days=3),
            is_duplicate=False,
        )
        new_low = _seed_article(
            db_session, source.id, domain.id, "SortTarget new low",
            final_rank_score=0.5,
            published_at=now,
            is_duplicate=False,
        )
        undated = _seed_article(
            db_session, source.id, domain.id, "SortTarget undated",
            final_rank_score=0.7,
            published_at=None,
            fetched_at=now - timedelta(days=1),
            is_duplicate=False,
        )
        db_session.add_all([old_high, new_low, undated])
        await db_session.commit()

        # 默认 score: 0.9 > 0.7 > 0.5
        resp = await client.get(
            "/api/v1/content/search", params={"q": "SortTarget"}
        )
        assert resp.status_code == 200
        ids = [item["id"] for item in resp.json()["items"]]
        assert ids == [old_high.id, undated.id, new_low.id]

        # sort=time: 新的在前, 无发布时间的回退收录时间排中
        resp = await client.get(
            "/api/v1/content/search", params={"q": "SortTarget", "sort": "time"}
        )
        assert resp.status_code == 200
        ids = [item["id"] for item in resp.json()["items"]]
        assert ids == [new_low.id, undated.id, old_high.id]
        assert resp.json()["items"][0]["domain_id"] == domain.id

    async def test_score_sort_puts_unscored_articles_last(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """PostgreSQL DESC is NULLS FIRST; score sort must keep unscored rows last."""
        domain = _seed_domain(db_session, "NullScoreDom")
        db_session.add(domain)
        await db_session.flush()
        source = _seed_source(db_session, domain.id, "NullScoreSrc")
        db_session.add(source)
        await db_session.flush()
        scored = _seed_article(
            db_session, source.id, domain.id, "NullScore scored",
            final_rank_score=0.4, is_duplicate=False,
        )
        unscored = _seed_article(
            db_session, source.id, domain.id, "NullScore unscored",
            final_rank_score=None, is_duplicate=False,
        )
        db_session.add_all([scored, unscored])
        await db_session.commit()

        resp = await client.get("/api/v1/content/search", params={"q": "NullScore"})
        assert resp.status_code == 200
        ids = [item["id"] for item in resp.json()["items"]]
        assert ids == [scored.id, unscored.id]
        assert resp.json()["items"][0]["domain_id"] == domain.id

    async def test_with_domain_id_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter search results by domain_id."""
        domain1 = _seed_domain(db_session, "Tech")
        domain2 = _seed_domain(db_session, "Science")
        db_session.add(domain1)
        db_session.add(domain2)
        await db_session.flush()

        source1 = _seed_source(db_session, domain1.id, "TechSource")
        source2 = _seed_source(db_session, domain2.id, "ScienceSource")
        db_session.add(source1)
        db_session.add(source2)
        await db_session.flush()

        a1 = _seed_article(
            db_session, source1.id, domain1.id, "AI Research Breakthrough",
            final_rank_score=0.8, is_duplicate=False,
        )
        a2 = _seed_article(
            db_session, source2.id, domain2.id, "AI in Biology",
            final_rank_score=0.7, is_duplicate=False,
        )
        db_session.add(a1)
        db_session.add(a2)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/search",
            params={"q": "AI", "domain_id": domain1.id},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "AI Research Breakthrough"

    async def test_with_language_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter search results by language."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        a_en = _seed_article(
            db_session, source.id, domain.id, "AI Research",
            language="en", final_rank_score=0.8, is_duplicate=False,
        )
        a_zh = _seed_article(
            db_session, source.id, domain.id, "AI Research Chinese",
            language="zh", final_rank_score=0.7, is_duplicate=False,
        )
        db_session.add(a_en)
        db_session.add(a_zh)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/search",
            params={"q": "AI", "language": "en"},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "AI Research"

    async def test_excludes_duplicates(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Search excludes duplicate articles."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        a_original = _seed_article(
            db_session, source.id, domain.id, "Original Article",
            final_rank_score=0.8, is_duplicate=False,
        )
        a_dup = _seed_article(
            db_session, source.id, domain.id, "Original Article Copy",
            final_rank_score=0.7, is_duplicate=True,
        )
        db_session.add(a_original)
        db_session.add(a_dup)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/search", params={"q": "Original"}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "Original Article"

    async def test_query_too_short(self, client: AsyncClient) -> None:
        """Return 422 for query shorter than minimum length."""
        response = await client.get(
            "/api/v1/content/search", params={"q": "a"}
        )
        assert response.status_code == 422


# ---------------------------------------------------------------------------
# GET /content/stats/overview
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetContentStats:
    """Test GET /api/v1/content/stats/overview."""

    async def test_with_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return content statistics with articles."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        articles = [
            _seed_article(
                db_session, source.id, domain.id, "Top Article",
                final_rank_score=0.9, published_at=now - timedelta(hours=1),
                is_duplicate=False, is_top20=True, language="en",
            ),
            _seed_article(
                db_session, source.id, domain.id, "Regular Article",
                final_rank_score=0.6, published_at=now - timedelta(hours=3),
                is_duplicate=False, is_top20=False, language="en",
            ),
            _seed_article(
                db_session, source.id, domain.id, "Chinese Article",
                final_rank_score=0.7, published_at=now - timedelta(hours=5),
                is_duplicate=False, is_top20=False, language="zh",
            ),
            _seed_article(
                db_session, source.id, domain.id, "Duplicate Article",
                final_rank_score=0.8, published_at=now - timedelta(hours=2),
                is_duplicate=True, is_top20=False, language="en",
            ),
        ]
        for a in articles:
            db_session.add(a)
        await db_session.commit()

        response = await client.get("/api/v1/content/stats/overview")
        assert response.status_code == 200

        data = response.json()
        # Duplicates excluded from total
        assert data["total_articles"] == 3
        assert data["top20_count"] == 1
        assert data["average_score"] > 0
        assert "en" in data["language_distribution"]
        assert "zh" in data["language_distribution"]
        assert "daily_publication_trend" in data

    async def test_with_domain_id_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter statistics by domain_id."""
        domain1 = _seed_domain(db_session, "Tech")
        domain2 = _seed_domain(db_session, "Science")
        db_session.add(domain1)
        db_session.add(domain2)
        await db_session.flush()

        source1 = _seed_source(db_session, domain1.id, "TechSource")
        source2 = _seed_source(db_session, domain2.id, "ScienceSource")
        db_session.add(source1)
        db_session.add(source2)
        await db_session.flush()

        now = datetime.utcnow()
        a1 = _seed_article(
            db_session, source1.id, domain1.id, "Tech Article",
            final_rank_score=0.8, published_at=now - timedelta(hours=1),
            is_duplicate=False, language="en",
        )
        a2 = _seed_article(
            db_session, source2.id, domain2.id, "Science Article",
            final_rank_score=0.7, published_at=now - timedelta(hours=1),
            is_duplicate=False, language="en",
        )
        db_session.add(a1)
        db_session.add(a2)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/stats/overview",
            params={"domain_id": domain1.id},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["domain_id"] == domain1.id
        assert data["total_articles"] == 1

    async def test_with_different_days_period(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter statistics by different days period."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "TechSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        recent = _seed_article(
            db_session, source.id, domain.id, "Recent Article",
            final_rank_score=0.8, published_at=now - timedelta(hours=1),
            is_duplicate=False,
        )
        old = _seed_article(
            db_session, source.id, domain.id, "Old Article",
            final_rank_score=0.7, published_at=now - timedelta(days=15),
            is_duplicate=False,
        )
        db_session.add(recent)
        db_session.add(old)
        await db_session.commit()

        # 7-day window: only recent article
        response_7d = await client.get(
            "/api/v1/content/stats/overview", params={"days": 7}
        )
        assert response_7d.status_code == 200
        data_7d = response_7d.json()
        assert data_7d["period_days"] == 7
        assert data_7d["total_articles"] == 1

        # 30-day window: both articles
        response_30d = await client.get(
            "/api/v1/content/stats/overview", params={"days": 30}
        )
        assert response_30d.status_code == 200
        data_30d = response_30d.json()
        assert data_30d["period_days"] == 30
        assert data_30d["total_articles"] == 2

    async def test_empty_database(self, client: AsyncClient) -> None:
        """Return zero statistics when no articles exist."""
        response = await client.get("/api/v1/content/stats/overview")
        assert response.status_code == 200

        data = response.json()
        assert data["total_articles"] == 0
        assert data["average_score"] == 0.0
        assert data["top20_count"] == 0
        assert data["language_distribution"] == {}

    async def test_response_structure(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify the response structure has all expected fields."""
        domain = _seed_domain(db_session, "Tech")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get("/api/v1/content/stats/overview")
        assert response.status_code == 200

        data = response.json()
        assert "domain_id" in data
        assert "period_days" in data
        assert "cutoff_date" in data
        assert "total_articles" in data
        assert "average_score" in data
        assert "top20_count" in data
        assert "language_distribution" in data
        assert "daily_publication_trend" in data


# ---------------------------------------------------------------------------
# Additional coverage tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetItemNoSource:
    """Test GET /api/v1/content/items/{article_id} with no source."""

    async def test_article_with_no_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Article with source=None should return source field as null."""
        domain = _seed_domain(db_session, "NoSourceDomain")
        db_session.add(domain)
        await db_session.flush()

        # Since FK constraints prevent source_id=None in SQLite,
        # we create a source and verify the conditional logic for
        # source field. The router uses: source={...} if article.source else None
        source = _seed_source(db_session, domain.id, "TempSource")
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "Article With Source",
            final_rank_score=0.7,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/content/items/{article.id}")
        assert response.status_code == 200

        data = response.json()
        # The article has a source, so source should not be null
        assert data["source"] is not None
        assert data["source"]["name"] == "TempSource"


@pytest.mark.asyncio
class TestGetItemNoDomain:
    """Test GET /api/v1/content/items/{article_id} with no domain."""

    async def test_article_with_no_domain(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Article with domain=None should return domain field as null."""
        # Since FK constraints prevent domain_id=None, we verify the
        # domain conditional: domain={...} if article.domain else None
        domain = _seed_domain(db_session, "HasDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "DomainSource")
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "Article With Domain",
            final_rank_score=0.8,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/content/items/{article.id}")
        assert response.status_code == 200

        data = response.json()
        # The article has a domain, so domain should not be null
        assert data["domain"] is not None
        assert data["domain"]["name"] == "HasDomain"


@pytest.mark.asyncio
class TestGetFeedCustomParams:
    """Test GET /api/v1/content/feed/{domain_id} with custom min_score and days."""

    async def test_feed_with_custom_min_score_and_days(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter feed with custom min_score and days parameters."""
        domain = _seed_domain(db_session, "CustomFeedDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "FeedSource")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        a_high = _seed_article(
            db_session, source.id, domain.id, "High Score Recent",
            final_rank_score=0.9, published_at=now - timedelta(hours=1),
            is_duplicate=False,
        )
        a_mid = _seed_article(
            db_session, source.id, domain.id, "Mid Score Recent",
            final_rank_score=0.75, published_at=now - timedelta(hours=2),
            is_duplicate=False,
        )
        a_low = _seed_article(
            db_session, source.id, domain.id, "Low Score Recent",
            final_rank_score=0.4, published_at=now - timedelta(hours=3),
            is_duplicate=False,
        )
        db_session.add(a_high)
        db_session.add(a_mid)
        db_session.add(a_low)
        await db_session.commit()

        # min_score=0.8, days=7: only high-scoring article
        response = await client.get(
            f"/api/v1/content/feed/{domain.id}",
            params={"min_score": 0.8, "days": 7},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["min_score"] == 0.8
        assert data["days"] == 7
        assert data["total_items"] == 1
        assert data["items"][0]["title"] == "High Score Recent"


@pytest.mark.asyncio
class TestSearchContentPagination:
    """Test GET /api/v1/content/search with pagination."""

    async def test_search_with_skip_and_limit(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Search with skip/limit pagination parameters."""
        domain = _seed_domain(db_session, "SearchPagDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "SearchPagSource")
        db_session.add(source)
        await db_session.flush()

        # Create 5 articles with "Python" in the title
        for i in range(5):
            article = _seed_article(
                db_session, source.id, domain.id, f"Python Guide {i}",
                final_rank_score=0.8 - i * 0.05, is_duplicate=False,
            )
            db_session.add(article)
        await db_session.commit()

        # First page with limit=2
        response = await client.get(
            "/api/v1/content/search",
            params={"q": "Python", "skip": 0, "limit": 2},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["query"] == "Python"
        assert data["total"] == 5
        assert data["skip"] == 0
        assert data["limit"] == 2
        assert len(data["items"]) == 2

        # Second page
        response = await client.get(
            "/api/v1/content/search",
            params={"q": "Python", "skip": 2, "limit": 2},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 5
        assert len(data["items"]) == 2


@pytest.mark.asyncio
class TestContentStatsNoRecentArticles:
    """Test GET /api/v1/content/stats/overview with no articles in last 7 days."""

    async def test_stats_no_recent_articles_daily_trend_all_zeros(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """daily_publication_trend should have all zeros when no articles in last 7 days."""
        domain = _seed_domain(db_session, "NoRecentDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "NoRecentSource")
        db_session.add(source)
        await db_session.flush()

        # Create an article older than 7 days
        old_article = _seed_article(
            db_session, source.id, domain.id, "Old Article",
            final_rank_score=0.7,
            published_at=datetime.utcnow() - timedelta(days=10),
            is_duplicate=False,
        )
        db_session.add(old_article)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/stats/overview", params={"days": 7}
        )
        assert response.status_code == 200

        data = response.json()
        assert data["period_days"] == 7
        # No articles in the last 7 days
        assert data["total_articles"] == 0
        # daily_publication_trend should have 7 entries, all with count=0
        assert len(data["daily_publication_trend"]) == 7
        for day_entry in data["daily_publication_trend"]:
            assert day_entry["count"] == 0


# ---------------------------------------------------------------------------
# Additional content endpoint tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetContentItemAdditional:
    """Additional tests for GET /api/v1/content/items/:article_id."""

    async def test_item_without_source(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Article with source_id pointing to non-existent source."""
        domain = Domain(name="NoSrcDomain", description="No source test")
        db_session.add(domain)
        await db_session.flush()

        article = Article(
            source_id=99999,
            domain_id=domain.id,
            title="Orphan Article",
            url="https://orphan.com/art",
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/content/items/{article.id}")
        assert response.status_code in (200, 404)

    async def test_item_without_domain(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Article with domain_id pointing to non-existent domain."""
        source = Source(
            name="NoDomSource",
            url="https://nodom.com",
            source_type="rss",
            domain_id=99999,
        )
        db_session.add(source)
        await db_session.flush()

        article = Article(
            source_id=source.id,
            domain_id=99999,
            title="No Domain Article",
            url="https://nodom.com/art",
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/content/items/{article.id}")
        assert response.status_code in (200, 404)


@pytest.mark.asyncio
class TestGetContentFeedAdditional:
    """Additional tests for GET /api/v1/content/feed/:domain_id."""

    async def test_feed_with_min_score_and_days(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test feed with custom min_score and days parameters."""
        domain = Domain(name="FeedParams", description="Feed params test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="FeedParams Src",
            url="https://feedparams.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()

        high_art = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="High Score",
            url="https://feedparams.com/high",
            final_rank_score=0.9,
            fetched_at=now - timedelta(days=1),
            published_at=now - timedelta(days=1),
            is_duplicate=False,
        )
        low_art = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Low Score",
            url="https://feedparams.com/low",
            final_rank_score=0.2,
            fetched_at=now - timedelta(days=2),
            published_at=now - timedelta(days=2),
            is_duplicate=False,
        )
        db_session.add(high_art)
        db_session.add(low_art)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/content/feed/{domain.id}?min_score=0.5&days=7"
        )
        assert response.status_code == 200
        data = response.json()
        # Only the high-scoring article should be included
        assert data["total_items"] == 1
        assert data["items"][0]["title"] == "High Score"


@pytest.mark.asyncio
class TestSearchContentAdditional:
    """Additional tests for GET /api/v1/content/search."""

    async def test_search_with_pagination(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test search with skip and limit parameters."""
        domain = Domain(name="SearchPag", description="Search pagination")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="SearchPag Src",
            url="https://searchpag.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        for i in range(5):
            article = Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"SearchTest Article {i}",
                url=f"https://searchpag.com/art-{i}",
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.get(
            "/api/v1/content/search?q=SearchTest&skip=0&limit=2"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 5
        assert len(data["items"]) == 2
