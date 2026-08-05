"""
Cross-user ownership enforcement tests.

Covers:
- C5: creating a source under another user's domain is rejected.
- C4: submitting feedback on another user's article is rejected.
- C2: content/quality endpoints never expose another user's resources.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.models.user import User


async def _seed_other_user_chain(
    db: AsyncSession,
) -> tuple[User, Domain, Source, Article]:
    """Create a second user with a domain, source and article."""
    other = User(
        username="otheruser",
        email="other@example.com",
        password_hash="x",
        role="user",
    )
    db.add(other)
    await db.flush()

    domain = Domain(name="OtherDomain", description="owned by other user")
    domain.user_id = other.id
    db.add(domain)
    await db.flush()

    source = Source(
        domain_id=domain.id,
        name="OtherSource",
        url="https://example.com/other-source",
    )
    source.user_id = other.id
    db.add(source)
    await db.flush()

    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="OtherUserArticle",
        url="https://example.com/other-article",
    )
    db.add(article)
    await db.flush()
    return other, domain, source, article


@pytest.mark.asyncio
class TestCrossUserOwnership:
    async def test_create_source_in_other_users_domain_rejected(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        other, domain, _, _ = await _seed_other_user_chain(db_session)
        await db_session.commit()

        response = await client.post(
            "/api/v1/sources/",
            json={
                "domain_id": domain.id,
                "name": "SneakySource",
                "url": "https://example.com/sneaky",
            },
        )
        assert response.status_code == 404

    async def test_feedback_on_other_users_article_rejected(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        _, _, _, article = await _seed_other_user_chain(db_session)
        await db_session.commit()

        # relevance_score=1 would hide the article from Top20 if allowed.
        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 1,
                "quality_score": 1,
                "notes": "sabotage",
            },
        )
        assert response.status_code == 404

        await db_session.refresh(article)
        assert article.hidden_by_feedback is not True

    async def test_content_feed_of_other_domain_rejected(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        _, domain, _, _ = await _seed_other_user_chain(db_session)
        await db_session.commit()

        response = await client.get(f"/api/v1/content/feed/{domain.id}")
        assert response.status_code == 404

    async def test_quality_scores_of_other_domain_rejected(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        _, domain, _, _ = await _seed_other_user_chain(db_session)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/scores/{domain.id}")
        assert response.status_code == 404

    async def test_content_items_exclude_other_users_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await _seed_other_user_chain(db_session)
        await db_session.commit()

        response = await client.get("/api/v1/content/items")
        assert response.status_code == 200
        assert response.json()["total"] == 0
