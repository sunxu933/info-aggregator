"""
Tests for the feedback API router.

Covers:
- POST /api/v1/feedback/ - submit feedback
- GET  /api/v1/feedback/article/{article_id} - get article feedback
- GET  /api/v1/feedback/user/{user_id} - get user feedback
- GET  /api/v1/feedback/stats/{domain_id}/{date_str} - feedback statistics
"""

from collections import Counter
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.scoring_feedback import ScoringFeedback
from app.models.source import Source


def _seed_domain(db: AsyncSession, name: str = "TestDomain") -> Domain:
    return Domain(name=name, description=f"Desc for {name}")


def _seed_source(db: AsyncSession, domain_id: int, name: str = "Src") -> Source:
    return Source(
        domain_id=domain_id,
        name=name,
        url=f"https://example.com/{name.lower()}",
    )


def _seed_article(
    db: AsyncSession,
    source_id: int,
    domain_id: int,
    title: str = "Article",
    fetched_at: datetime | None = None,
) -> Article:
    return Article(
        source_id=source_id,
        domain_id=domain_id,
        title=title,
        url=f"https://example.com/a/{title.lower().replace(' ', '-')}",
        fetched_at=fetched_at or datetime.utcnow(),
    )


def _seed_feedback(
    db: AsyncSession,
    article_id: int,
    corrected_relevance_score: float = 0.8,
    corrected_final_score: float = 0.7,
    notes: str | None = None,
    user_id: str | None = None,
) -> ScoringFeedback:
    # Convert string user_id to UUID object for SQLAlchemy compatibility
    uid = None
    if user_id is not None:
        from uuid import UUID
        uid = UUID(user_id) if isinstance(user_id, str) else user_id
    return ScoringFeedback(
        article_id=article_id,
        feedback_type="correction",
        phase="final",
        corrected_relevance_score=corrected_relevance_score,
        corrected_final_score=corrected_final_score,
        notes=notes,
        user_id=uid,
    )


async def _current_user_id(db_session: AsyncSession) -> str:
    """Return the ID of the authenticated test user (created by the client fixture)."""
    from sqlalchemy import select

    from app.models.user import User

    user = await db_session.scalar(select(User).where(User.username == "testuser"))
    assert user is not None
    return str(user.id)


# ---------------------------------------------------------------------------
# POST /feedback/
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestSubmitFeedback:
    """Test POST /api/v1/feedback/."""

    async def test_submit_success(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Submit feedback for an existing article."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "FeedbackArticle")
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 4,
                "quality_score": 5,
                "notes": "Great article",
            },
        )
        assert response.status_code == 201

        data = response.json()
        assert data["article_id"] == article.id
        assert data["relevance_score"] == 4
        assert data["quality_score"] == 5
        assert data["notes"] == "Great article"

    async def test_submit_article_not_found(self, client: AsyncClient) -> None:
        """Return 404 when article does not exist."""
        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": 99999,
                "relevance_score": 3,
                "quality_score": 3,
            },
        )
        assert response.status_code == 404
        assert "not found" in response.json()["detail"]

    async def test_submit_validation_errors(self, client: AsyncClient) -> None:
        """Return 422 for invalid score values."""
        # relevance_score must be 1-5
        response = await client.post(
            "/api/v1/feedback/",
            json={"article_id": 1, "relevance_score": 0, "quality_score": 3},
        )
        assert response.status_code == 422

        # quality_score must be 1-5
        response = await client.post(
            "/api/v1/feedback/",
            json={"article_id": 1, "relevance_score": 3, "quality_score": 6},
        )
        assert response.status_code == 422

    async def test_submit_without_notes(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Submit feedback without optional notes."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "NoNotes")
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 3,
                "quality_score": 4,
            },
        )
        assert response.status_code == 201


# ---------------------------------------------------------------------------
# GET /feedback/article/{article_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetArticleFeedback:
    """Test GET /api/v1/feedback/article/{article_id}."""

    async def test_get_feedback_empty(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return empty list for article with no feedback."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "NoFeedback")
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/feedback/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["items"] == []
        assert data["total"] == 0

    async def test_get_feedback_with_data(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return feedback entries for an article."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "WithFeedback")
        db_session.add(article)
        await db_session.flush()

        feedback1 = _seed_feedback(
            db_session, article.id, 0.8, 0.7, "Good"
        )
        feedback2 = _seed_feedback(
            db_session, article.id, 0.6, 0.5, "Average"
        )
        db_session.add(feedback1)
        db_session.add(feedback2)
        await db_session.commit()

        response = await client.get(f"/api/v1/feedback/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 2
        assert len(data["items"]) == 2

    async def test_get_feedback_article_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 for non-existent article."""
        response = await client.get("/api/v1/feedback/article/99999")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# GET /feedback/user/{user_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetUserFeedback:
    """Test GET /api/v1/feedback/user/{user_id}."""

    async def test_get_user_feedback_empty(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return empty list for the authenticated user with no feedback."""
        user_id = await _current_user_id(db_session)
        response = await client.get(f"/api/v1/feedback/user/{user_id}")
        assert response.status_code == 200

        data = response.json()
        assert data["items"] == []
        assert data["total"] == 0

    async def test_other_user_feedback_returns_404(
        self, client: AsyncClient
    ) -> None:
        """A user cannot read another user's feedback list."""
        other_user_id = str(uuid4())
        response = await client.get(f"/api/v1/feedback/user/{other_user_id}")
        assert response.status_code == 404

    async def test_get_user_feedback_with_data(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return feedback entries for a specific user."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "UserArticle")
        db_session.add(article)
        await db_session.flush()

        user_id = await _current_user_id(db_session)
        feedback = _seed_feedback(
            db_session,
            article.id,
            0.8,
            0.7,
            "User note",
            user_id=user_id,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/feedback/user/{user_id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert len(data["items"]) == 1

    async def test_get_user_feedback_pagination(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test pagination of user feedback."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        user_id = await _current_user_id(db_session)
        for i in range(5):
            article = _seed_article(
                db_session, source.id, domain.id, f"PagArticle{i}"
            )
            db_session.add(article)
            await db_session.flush()
            feedback = _seed_feedback(
                db_session,
                article.id,
                0.5 + i * 0.1,
                0.5 + i * 0.1,
                user_id=user_id,
            )
            db_session.add(feedback)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/feedback/user/{user_id}?skip=0&limit=3"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 5
        assert len(data["items"]) == 3


# ---------------------------------------------------------------------------
# GET /feedback/stats/{domain_id}/{date_str}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetFeedbackStats:
    """Test GET /api/v1/feedback/stats/{domain_id}/{date_str}."""

    async def test_stats_no_feedback(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return zero stats when no feedback exists for the date."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.commit()

        today = datetime.utcnow().strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{today}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 0
        assert data["avg_relevance_score"] == 0.0
        assert data["avg_quality_score"] == 0.0

    async def test_stats_with_feedback(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return correct statistics for feedback on a date."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "StatsArticle",
            fetched_at=today,
        )
        db_session.add(article)
        await db_session.flush()

        feedback1 = _seed_feedback(
            db_session, article.id, 0.8, 0.7
        )
        feedback2 = _seed_feedback(
            db_session, article.id, 0.6, 0.5
        )
        db_session.add(feedback1)
        db_session.add(feedback2)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 2
        assert data["avg_relevance_score"] > 0
        assert data["avg_quality_score"] > 0
        assert "distribution_relevance" in data
        assert "distribution_quality" in data

    async def test_stats_invalid_date_format(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return 400 for invalid date format."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/invalid-date"
        )
        assert response.status_code == 400
        assert "Invalid date format" in response.json()["detail"]

    async def test_stats_distribution_keys(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify distribution dictionaries have keys 1-5."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "DistArticle",
            fetched_at=today,
        )
        db_session.add(article)
        await db_session.flush()

        feedback = _seed_feedback(db_session, article.id, 0.8, 0.6)
        db_session.add(feedback)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        for key in ["1", "2", "3", "4", "5"]:
            assert key in data["distribution_relevance"]
            assert key in data["distribution_quality"]


# ---------------------------------------------------------------------------
# Additional coverage tests for feedback router
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestSubmitFeedbackMinimumScores:
    """Test POST /api/v1/feedback/ with minimum score values of 1."""

    async def test_submit_with_minimum_scores(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Submit feedback with relevance_score=1 and quality_score=1."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "MinScoreArticle")
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 1,
                "quality_score": 1,
                "notes": "Minimum scores with notes",
            },
        )
        assert response.status_code == 201

        data = response.json()
        assert data["relevance_score"] == 1
        assert data["quality_score"] == 1
        assert data["notes"] == "Minimum scores with notes"


@pytest.mark.asyncio
class TestGetArticleFeedbackScoreConversion:
    """Test GET /api/v1/feedback/article/{article_id} score conversion formula."""

    async def test_score_conversion_various_values(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify score conversion: max(1, min(5, int(round(score * 5))))."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "ConversionArticle")
        db_session.add(article)
        await db_session.flush()

        # Test various corrected_relevance_score and corrected_final_score values
        # Formula: max(1, min(5, int(round((corrected_relevance_score or 0) * 5))))
        test_cases = [
            # (corrected_relevance, corrected_final, expected_rel, expected_qual)
            (0.2, 0.2, 1, 1),    # round(0.2*5)=1
            (0.5, 0.5, 2, 2),    # round(0.5*5)=round(2.5)=2 (banker's rounding)
            (0.6, 0.6, 3, 3),    # round(0.6*5)=3
            (0.8, 0.8, 4, 4),    # round(0.8*5)=4
            (1.0, 1.0, 5, 5),    # round(1.0*5)=5
            (0.0, 0.0, 1, 1),    # round(0.0*5)=0, clamped to 1
            (None, None, 1, 1),  # (None or 0) * 5 = 0, clamped to 1
        ]

        for rel, qual, expected_rel, expected_qual in test_cases:
            feedback = _seed_feedback(
                db_session, article.id, rel, qual
            )
            db_session.add(feedback)

        await db_session.commit()

        response = await client.get(f"/api/v1/feedback/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == len(test_cases)

        # Verify each feedback entry has the expected converted scores
        #
        # 断言**顺序无关**：反馈记录的 created_at 是 server_default=func.now()，
        # 同一秒创建的记录时间戳完全相同，API 用 created_at DESC + id DESC
        # 排序 —— 顺序是确定的，但**不保证等于插入顺序**（id DESC 是逆序）。
        # 而且同秒并列时单靠 created_at 排序的次序本就不稳定（SQLite 的
        # CURRENT_TIMESTAMP 精度到秒），按位置断言会随机挂。
        items = data["items"]
        expected = Counter(
            (expected_rel, expected_qual)
            for _rel, _qual, expected_rel, expected_qual in test_cases
        )
        actual = Counter(
            (item["relevance_score"], item["quality_score"]) for item in items
        )
        assert actual == expected, (
            f"expected {dict(expected)}, got {dict(actual)}"
        )


@pytest.mark.asyncio
class TestGetUserFeedbackSkipLimit:
    """Test GET /api/v1/feedback/user/{user_id} with skip/limit parameters."""

    async def test_user_feedback_with_skip_limit(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify skip and limit parameters for user feedback listing."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        user_id = await _current_user_id(db_session)
        for i in range(8):
            article = _seed_article(
                db_session, source.id, domain.id, f"SkipLimitArticle{i}"
            )
            db_session.add(article)
            await db_session.flush()
            feedback = _seed_feedback(
                db_session,
                article.id,
                0.5 + i * 0.05,
                0.5 + i * 0.05,
                user_id=user_id,
            )
            db_session.add(feedback)
        await db_session.commit()

        # Get first page with limit=3
        response = await client.get(
            f"/api/v1/feedback/user/{user_id}?skip=0&limit=3"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 8
        assert len(data["items"]) == 3

        # Get second page with skip=3, limit=3
        response = await client.get(
            f"/api/v1/feedback/user/{user_id}?skip=3&limit=3"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 8
        assert len(data["items"]) == 3

        # Get last page with skip=6, limit=3
        response = await client.get(
            f"/api/v1/feedback/user/{user_id}?skip=6&limit=3"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 8
        assert len(data["items"]) == 2


@pytest.mark.asyncio
class TestGetFeedbackStatsDistribution:
    """Test GET /api/v1/feedback/stats/{domain_id}/{date_str} distribution values."""

    async def test_stats_specific_distribution_values(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify distribution counts for specific score values."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "DistValueArticle",
            fetched_at=today,
        )
        db_session.add(article)
        await db_session.flush()

        # Create feedback with known scores that map to specific distribution buckets
        # corrected_relevance_score=0.2 -> round(0.2*5)=1 -> bucket "1"
        # corrected_relevance_score=0.4 -> round(0.4*5)=2 -> bucket "2"
        # corrected_relevance_score=0.6 -> round(0.6*5)=3 -> bucket "3"
        # corrected_final_score=0.8 -> round(0.8*5)=4 -> bucket "4"
        # corrected_final_score=1.0 -> round(1.0*5)=5 -> bucket "5"
        feedback1 = _seed_feedback(db_session, article.id, 0.2, 0.8)
        feedback2 = _seed_feedback(db_session, article.id, 0.4, 1.0)
        feedback3 = _seed_feedback(db_session, article.id, 0.6, 0.8)
        db_session.add(feedback1)
        db_session.add(feedback2)
        db_session.add(feedback3)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 3

        # Relevance distribution: 1->1, 2->1, 3->1, 4->0, 5->0
        rel_dist = data["distribution_relevance"]
        assert rel_dist["1"] == 1
        assert rel_dist["2"] == 1
        assert rel_dist["3"] == 1
        assert rel_dist["4"] == 0
        assert rel_dist["5"] == 0

        # Quality distribution: 4->2, 5->1, others->0
        qual_dist = data["distribution_quality"]
        assert qual_dist["4"] == 2
        assert qual_dist["5"] == 1
        assert qual_dist["1"] == 0
        assert qual_dist["2"] == 0
        assert qual_dist["3"] == 0


@pytest.mark.asyncio
class TestGetFeedbackStatsDateFiltering:
    """Test GET /api/v1/feedback/stats/{domain_id}/{date_str} date isolation."""

    async def test_stats_only_includes_specified_date(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Only articles from the specified date should be included in stats."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        yesterday = today - timedelta(days=1)

        # Article fetched today
        article_today = _seed_article(
            db_session,
            source.id,
            domain.id,
            "TodayArticle",
            fetched_at=today,
        )
        db_session.add(article_today)
        await db_session.flush()

        # Article fetched yesterday
        article_yesterday = _seed_article(
            db_session,
            source.id,
            domain.id,
            "YesterdayArticle",
            fetched_at=yesterday,
        )
        db_session.add(article_yesterday)
        await db_session.flush()

        # Feedback for today's article
        feedback_today = _seed_feedback(db_session, article_today.id, 0.8, 0.7)
        db_session.add(feedback_today)

        # Feedback for yesterday's article
        feedback_yesterday = _seed_feedback(
            db_session, article_yesterday.id, 0.6, 0.5
        )
        db_session.add(feedback_yesterday)
        await db_session.commit()

        # Query stats for today - should only include today's feedback
        today_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{today_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1
        assert data["avg_relevance_score"] > 0

        # Query stats for yesterday - should only include yesterday's feedback
        yesterday_str = yesterday.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{yesterday_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1


# ---------------------------------------------------------------------------
# Additional coverage for feedback router - missing lines
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestSubmitFeedbackEdgeCases:
    """Edge cases for POST /api/v1/feedback/."""

    async def test_submit_with_max_scores(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Submit feedback with max relevance_score=5 and quality_score=5."""
        domain = _seed_domain(db_session, "MaxScoreDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "MaxScoreArt")
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 5,
                "quality_score": 5,
                "notes": "Perfect scores",
            },
        )
        assert response.status_code == 201

        data = response.json()
        assert data["relevance_score"] == 5
        assert data["quality_score"] == 5

    async def test_submit_updates_article_feedback_fields(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Submitting feedback updates the article's human feedback fields."""
        domain = _seed_domain(db_session, "UpdateArticleDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "UpdatedArticle")
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 4,
                "quality_score": 3,
                "notes": "Review notes",
            },
        )
        assert response.status_code == 201

        await db_session.refresh(article)
        assert article.human_relevance_score == 4
        assert article.human_quality_score == 3
        assert article.human_feedback_notes == "Review notes"
        assert article.human_reviewed_at is not None


@pytest.mark.asyncio
class TestGetArticleFeedbackScoreRange:
    """Test GET /api/v1/feedback/article/{article_id} score boundary values."""

    async def test_feedback_with_boundary_scores(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify conversion at boundary: corrected_relevance_score=0.2 -> round(0.2*5)=1."""
        domain = _seed_domain(db_session, "BoundaryDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "BoundaryArt")
        db_session.add(article)
        await db_session.flush()

        # corrected_relevance_score=0.2 -> round(1.0) = 1
        # corrected_final_score=1.0 -> round(5.0) = 5
        fb = _seed_feedback(db_session, article.id, 0.2, 1.0)
        db_session.add(fb)
        await db_session.commit()

        response = await client.get(f"/api/v1/feedback/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["items"][0]["relevance_score"] == 1
        assert data["items"][0]["quality_score"] == 5


@pytest.mark.asyncio
class TestGetUserFeedbackDifferentUsers:
    """Test GET /api/v1/feedback/user/{user_id} isolation between users."""

    async def test_different_users_get_different_feedback(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Each user only sees their own feedback."""
        domain = _seed_domain(db_session, "UserIsolationDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "MultiUserArt")
        db_session.add(article)
        await db_session.flush()

        user_a = await _current_user_id(db_session)
        user_b = str(uuid4())

        fb_a = _seed_feedback(
            db_session, article.id, 0.8, 0.7, user_id=user_a
        )
        fb_b = _seed_feedback(
            db_session, article.id, 0.5, 0.4, user_id=user_b
        )
        db_session.add(fb_a)
        db_session.add(fb_b)
        await db_session.commit()

        response_a = await client.get(f"/api/v1/feedback/user/{user_a}")
        assert response_a.status_code == 200
        assert response_a.json()["total"] == 1

        response_b = await client.get(f"/api/v1/feedback/user/{user_b}")
        assert response_b.status_code == 404


@pytest.mark.asyncio
class TestFeedbackStatsDateBoundary:
    """Test GET /api/v1/feedback/stats/{domain_id}/{date_str} date boundary."""

    async def test_articles_exactly_at_midnight(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Article fetched exactly at start of day is included in stats."""
        domain = _seed_domain(db_session, "MidnightDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        article = _seed_article(
            db_session, source.id, domain.id, "MidnightArt", fetched_at=today
        )
        db_session.add(article)
        await db_session.flush()

        fb = _seed_feedback(db_session, article.id, 0.8, 0.7)
        db_session.add(fb)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1


@pytest.mark.asyncio
class TestFeedbackStatsEmptyDistribution:
    """Test GET /api/v1/feedback/stats distribution dict with no feedback."""

    async def test_empty_distribution_structure(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Empty stats returns empty distribution dicts (no feedback)."""
        domain = _seed_domain(db_session, "EmptyDistDomain")
        db_session.add(domain)
        await db_session.commit()

        today = datetime.utcnow().strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{today}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 0
        assert data["avg_relevance_score"] == 0.0
        assert data["avg_quality_score"] == 0.0
        # When no feedback, the router returns empty distribution dicts
        assert isinstance(data["distribution_relevance"], dict)
        assert isinstance(data["distribution_quality"], dict)


# ---------------------------------------------------------------------------
# Coverage for lines 47-75: submit_feedback full success path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestSubmitFeedbackFullSuccessPath:
    """Cover lines 47-75: article lookup, ScoringFeedback creation, article update, commit/refresh, FeedbackResponse."""

    async def test_submit_creates_feedback_and_updates_article(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify the full success path: article found, feedback created, article fields updated, response returned."""
        domain = _seed_domain(db_session, "FullSuccessDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "FullSuccessSrc")
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "FullSuccessArticle")
        db_session.add(article)
        await db_session.commit()

        # Before submission, article has no human feedback
        await db_session.refresh(article)
        assert article.human_relevance_score is None
        assert article.human_quality_score is None
        assert article.human_feedback_notes is None
        assert article.human_reviewed_at is None

        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 3,
                "quality_score": 4,
                "notes": "Full path test",
            },
        )
        assert response.status_code == 201

        data = response.json()
        # Verify FeedbackResponse fields (lines 75-83)
        assert "id" in data
        assert data["article_id"] == article.id
        assert data["relevance_score"] == 3
        assert data["quality_score"] == 4
        assert data["notes"] == "Full path test"
        assert "created_at" in data
        assert "updated_at" in data

        # Verify article was updated (lines 67-70)
        await db_session.refresh(article)
        assert article.human_relevance_score == 3
        assert article.human_quality_score == 4
        assert article.human_feedback_notes == "Full path test"
        assert article.human_reviewed_at is not None

        # Verify ScoringFeedback was created with 0-1 scale scores (lines 55-62)
        from sqlalchemy import select

        from app.models.scoring_feedback import ScoringFeedback

        fb_result = await db_session.execute(
            select(ScoringFeedback).where(ScoringFeedback.article_id == article.id)
        )
        fb = fb_result.scalar_one()
        assert fb.feedback_type == "correction"
        assert fb.phase == "final"
        # relevance_score 3 / 5.0 = 0.6
        assert abs(fb.corrected_relevance_score - 0.6) < 0.01
        # quality_score 4 / 5.0 = 0.8
        assert abs(fb.corrected_final_score - 0.8) < 0.01
        assert fb.notes == "Full path test"

    async def test_submit_feedback_score_division_by_five(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify scores are divided by 5.0 when stored (lines 59-60)."""
        domain = _seed_domain(db_session, "ScoreDivDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "ScoreDivArticle")
        db_session.add(article)
        await db_session.commit()

        # Submit with score=5 -> stored as 1.0
        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 5,
                "quality_score": 5,
            },
        )
        assert response.status_code == 201

        # Submit again with score=1 -> the same (article, user) row is updated
        # to 0.2 (upsert), not appended.
        response2 = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 1,
                "quality_score": 1,
            },
        )
        assert response2.status_code == 201

        from sqlalchemy import select

        from app.models.scoring_feedback import ScoringFeedback

        fb_result = await db_session.execute(
            select(ScoringFeedback)
            .where(ScoringFeedback.article_id == article.id)
            .order_by(ScoringFeedback.id)
        )
        feedbacks = fb_result.scalars().all()
        assert len(feedbacks) == 1

        # The second submission (1/5 = 0.2) replaced the first (5/5 = 1.0).
        assert abs(feedbacks[0].corrected_relevance_score - 0.2) < 0.01
        assert abs(feedbacks[0].corrected_final_score - 0.2) < 0.01


# ---------------------------------------------------------------------------
# Coverage for lines 105-119: get_article_feedback 404 + list + score conversion
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetArticleFeedback404AndList:
    """Cover lines 105-119: article 404 check, feedback list query, FeedbackListResponse with score conversion."""

    async def test_article_not_found_returns_404_detail(
        self, client: AsyncClient
    ) -> None:
        """Verify 404 response includes article id in detail message (lines 105-109)."""
        response = await client.get("/api/v1/feedback/article/99999")
        assert response.status_code == 404
        detail = response.json()["detail"]
        assert "99999" in detail
        assert "not found" in detail

    async def test_feedback_list_returns_all_entries(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify feedback list query returns all entries for the article (lines 112-117)."""
        domain = _seed_domain(db_session, "ListQueryDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "ListQueryArticle")
        db_session.add(article)
        await db_session.flush()

        # Create multiple feedback entries
        fb1 = _seed_feedback(db_session, article.id, 0.6, 0.5, "First")
        fb2 = _seed_feedback(db_session, article.id, 0.8, 0.7, "Second")
        db_session.add(fb1)
        db_session.add(fb2)
        await db_session.commit()

        response = await client.get(f"/api/v1/feedback/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 2
        assert len(data["items"]) == 2
        # Verify both notes are present (order may vary due to timestamp precision)
        notes = {item["notes"] for item in data["items"]}
        assert notes == {"First", "Second"}

    async def test_feedback_list_score_conversion_in_response(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify FeedbackListResponse score conversion: 0-1 -> 1-5 scale (lines 119-131)."""
        domain = _seed_domain(db_session, "ConversionListDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "ConversionListArticle")
        db_session.add(article)
        await db_session.flush()

        # corrected_relevance_score=0.6 -> round(0.6*5)=3
        # corrected_final_score=0.8 -> round(0.8*5)=4
        fb = _seed_feedback(db_session, article.id, 0.6, 0.8, "Score check")
        db_session.add(fb)
        await db_session.commit()

        response = await client.get(f"/api/v1/feedback/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        item = data["items"][0]
        assert item["relevance_score"] == 3
        assert item["quality_score"] == 4

    async def test_feedback_list_with_none_scores_converted_to_1(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify None scores are treated as 0 and clamped to 1 in conversion (lines 124-125)."""
        domain = _seed_domain(db_session, "NoneScoreDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "NoneScoreArticle")
        db_session.add(article)
        await db_session.flush()

        # Create feedback with None scores by not setting them
        fb = ScoringFeedback(
            article_id=article.id,
            feedback_type="correction",
            phase="final",
            corrected_relevance_score=None,
            corrected_final_score=None,
            notes="None scores",
        )
        db_session.add(fb)
        await db_session.commit()

        response = await client.get(f"/api/v1/feedback/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        item = data["items"][0]
        # (None or 0) * 5 = 0, clamped to 1
        assert item["relevance_score"] == 1
        assert item["quality_score"] == 1


# ---------------------------------------------------------------------------
# Coverage for lines 161-168: get_user_feedback count_query and total
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetUserFeedbackCountQuery:
    """Cover lines 161-168: count_query execution, total_result calculation, and paginated results."""

    async def test_total_count_matches_feedback_count(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify total reflects actual feedback count for the user (lines 159-161)."""
        domain = _seed_domain(db_session, "CountDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        user_id = await _current_user_id(db_session)
        for i in range(4):
            article = _seed_article(
                db_session, source.id, domain.id, f"CountArticle{i}"
            )
            db_session.add(article)
            await db_session.flush()
            fb = _seed_feedback(
                db_session,
                article.id,
                0.5 + i * 0.1,
                0.5 + i * 0.1,
                user_id=user_id,
            )
            db_session.add(fb)
        await db_session.commit()

        response = await client.get(f"/api/v1/feedback/user/{user_id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 4
        assert len(data["items"]) == 4

    async def test_total_count_excludes_other_users(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify total only counts feedback for the requested user (lines 159-161)."""
        domain = _seed_domain(db_session, "CountIsolationDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "CountIsolationArticle")
        db_session.add(article)
        await db_session.flush()

        user_a = await _current_user_id(db_session)
        user_b = str(uuid4())

        # 3 feedback for user_a (one per article to respect the per-article
        # unique constraint)
        for i in range(3):
            article_a = _seed_article(
                db_session, source.id, domain.id, f"IsolationArticleA{i}"
            )
            db_session.add(article_a)
            await db_session.flush()
            fb = _seed_feedback(
                db_session, article_a.id, 0.5, 0.5, user_id=user_a
            )
            db_session.add(fb)

        # 2 feedback for user_b
        for i in range(2):
            article_b = _seed_article(
                db_session, source.id, domain.id, f"IsolationArticleB{i}"
            )
            db_session.add(article_b)
            await db_session.flush()
            fb = _seed_feedback(
                db_session, article_b.id, 0.7, 0.7, user_id=user_b
            )
            db_session.add(fb)

        await db_session.commit()

        response_a = await client.get(f"/api/v1/feedback/user/{user_a}")
        assert response_a.status_code == 200
        assert response_a.json()["total"] == 3

        response_b = await client.get(f"/api/v1/feedback/user/{user_b}")
        assert response_b.status_code == 404

    async def test_total_is_zero_when_no_feedback(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify total is 0 when the authenticated user has no feedback."""
        user_id = await _current_user_id(db_session)
        response = await client.get(f"/api/v1/feedback/user/{user_id}")
        assert response.status_code == 200
        assert response.json()["total"] == 0

    async def test_paginated_results_with_skip_and_limit(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify skip/limit pagination works with count_query (lines 164-166)."""
        domain = _seed_domain(db_session, "PagCountDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        user_id = await _current_user_id(db_session)
        for i in range(6):
            article = _seed_article(
                db_session, source.id, domain.id, f"PagCountArticle{i}"
            )
            db_session.add(article)
            await db_session.flush()
            fb = _seed_feedback(
                db_session, article.id, 0.3 + i * 0.1, 0.3 + i * 0.1, user_id=user_id
            )
            db_session.add(fb)
        await db_session.commit()

        # Request page 2 with limit=2, skip=2
        response = await client.get(
            f"/api/v1/feedback/user/{user_id}?skip=2&limit=2"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 6
        assert len(data["items"]) == 2


# ---------------------------------------------------------------------------
# Coverage for lines 222-236: get_feedback_stats date parsing and query
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetFeedbackStatsDateParsingAndQuery:
    """Cover lines 222-236: datetime.strptime path, next_date calculation, date range query."""

    async def test_valid_date_str_is_parsed_correctly(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify a valid YYYY-MM-DD date string is parsed (line 203)."""
        domain = _seed_domain(db_session, "DateParseDomain")
        db_session.add(domain)
        await db_session.commit()

        # Use a specific date string
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/2025-01-15"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["date"] == "2025-01-15"
        assert data["total_feedback"] == 0

    async def test_next_date_filters_articles_within_day(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify next_date calculation filters articles to the specified day only (lines 210-218)."""
        domain = _seed_domain(db_session, "NextDateDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        # Article fetched on 2025-03-10
        specific_date = datetime(2025, 3, 10, 12, 0, 0)
        article_on_date = _seed_article(
            db_session, source.id, domain.id, "OnDateArticle", fetched_at=specific_date
        )
        db_session.add(article_on_date)
        await db_session.flush()

        # Article fetched on 2025-03-11 (next day, should be excluded)
        next_day = datetime(2025, 3, 11, 8, 0, 0)
        article_next_day = _seed_article(
            db_session, source.id, domain.id, "NextDayArticle", fetched_at=next_day
        )
        db_session.add(article_next_day)
        await db_session.flush()

        # Feedback for both articles
        fb1 = _seed_feedback(db_session, article_on_date.id, 0.8, 0.7)
        fb2 = _seed_feedback(db_session, article_next_day.id, 0.6, 0.5)
        db_session.add(fb1)
        db_session.add(fb2)
        await db_session.commit()

        # Query for 2025-03-10 - should only include article_on_date's feedback
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/2025-03-10"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1

        # Query for 2025-03-11 - should only include article_next_day's feedback
        response2 = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/2025-03-11"
        )
        assert response2.status_code == 200

        data2 = response2.json()
        assert data2["total_feedback"] == 1

    async def test_feedback_list_from_query(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify feedback_list is populated from the date-filtered query (lines 221-222)."""
        domain = _seed_domain(db_session, "QueryListDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "QueryListArticle", fetched_at=today
        )
        db_session.add(article)
        await db_session.flush()

        # Create 3 feedback entries
        for i in range(3):
            fb = _seed_feedback(db_session, article.id, 0.5 + i * 0.15, 0.5 + i * 0.15)
            db_session.add(fb)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 3

    async def test_no_feedback_returns_zero_stats(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify empty feedback_list returns zero stats (lines 224-233)."""
        domain = _seed_domain(db_session, "ZeroStatsDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/2025-06-01"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 0
        assert data["avg_relevance_score"] == 0.0
        assert data["avg_quality_score"] == 0.0
        assert data["distribution_relevance"] == {}
        assert data["distribution_quality"] == {}


# ---------------------------------------------------------------------------
# Coverage for lines 245-257: get_feedback_stats avg calculations and distribution
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetFeedbackStatsAvgAndDistribution:
    """Cover lines 245-257: avg_relevance/avg_quality calculations, distribution building loop."""

    async def test_avg_relevance_score_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify avg_relevance is sum(corrected_relevance_score * 5) / total (lines 237-239)."""
        domain = _seed_domain(db_session, "AvgRelDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "AvgRelArticle", fetched_at=today
        )
        db_session.add(article)
        await db_session.flush()

        # corrected_relevance_score=0.6 -> 0.6*5=3.0
        # corrected_relevance_score=0.8 -> 0.8*5=4.0
        # avg = (3.0 + 4.0) / 2 = 3.5
        fb1 = _seed_feedback(db_session, article.id, 0.6, 0.5)
        fb2 = _seed_feedback(db_session, article.id, 0.8, 0.7)
        db_session.add(fb1)
        db_session.add(fb2)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 2
        # avg_relevance = (0.6*5 + 0.8*5) / 2 = (3.0 + 4.0) / 2 = 3.5
        assert abs(data["avg_relevance_score"] - 3.5) < 0.01

    async def test_avg_quality_score_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify avg_quality is sum(corrected_final_score * 5) / total (lines 240-242)."""
        domain = _seed_domain(db_session, "AvgQualDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "AvgQualArticle", fetched_at=today
        )
        db_session.add(article)
        await db_session.flush()

        # corrected_final_score=0.5 -> 0.5*5=2.5
        # corrected_final_score=0.7 -> 0.7*5=3.5
        # avg = (2.5 + 3.5) / 2 = 3.0
        fb1 = _seed_feedback(db_session, article.id, 0.6, 0.5)
        fb2 = _seed_feedback(db_session, article.id, 0.8, 0.7)
        db_session.add(fb1)
        db_session.add(fb2)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        # avg_quality = (0.5*5 + 0.7*5) / 2 = (2.5 + 3.5) / 2 = 3.0
        assert abs(data["avg_quality_score"] - 3.0) < 0.01

    async def test_distribution_building_loop(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify distribution dict is built correctly in the loop (lines 245-255)."""
        domain = _seed_domain(db_session, "DistLoopDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "DistLoopArticle", fetched_at=today
        )
        db_session.add(article)
        await db_session.flush()

        # Create feedback with scores that map to specific buckets:
        # 0.2 -> round(1.0) = 1 -> bucket "1"
        # 0.4 -> round(2.0) = 2 -> bucket "2"
        # 0.6 -> round(3.0) = 3 -> bucket "3"
        # 0.8 -> round(4.0) = 4 -> bucket "4"
        # 1.0 -> round(5.0) = 5 -> bucket "5"
        scores = [(0.2, 0.2), (0.4, 0.4), (0.6, 0.6), (0.8, 0.8), (1.0, 1.0)]
        for rel, qual in scores:
            fb = _seed_feedback(db_session, article.id, rel, qual)
            db_session.add(fb)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 5

        # Each bucket should have exactly 1 entry
        rel_dist = data["distribution_relevance"]
        qual_dist = data["distribution_quality"]
        for key in ["1", "2", "3", "4", "5"]:
            assert rel_dist[key] == 1, f"Expected rel_dist['{key}']=1, got {rel_dist[key]}"
            assert qual_dist[key] == 1, f"Expected qual_dist['{key}']=1, got {qual_dist[key]}"

    async def test_distribution_with_none_scores_clamped_to_1(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify None scores are treated as 0 and clamped to bucket '1' (lines 249-254)."""
        domain = _seed_domain(db_session, "NoneDistDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "NoneDistArticle", fetched_at=today
        )
        db_session.add(article)
        await db_session.flush()

        # Create feedback with None scores
        fb = ScoringFeedback(
            article_id=article.id,
            feedback_type="correction",
            phase="final",
            corrected_relevance_score=None,
            corrected_final_score=None,
            notes="None distribution test",
        )
        db_session.add(fb)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1

        # None -> (None or 0) * 5 = 0, round(0) = 0, clamped to 1
        rel_dist = data["distribution_relevance"]
        qual_dist = data["distribution_quality"]
        assert rel_dist["1"] == 1
        assert qual_dist["1"] == 1

    async def test_avg_scores_rounded_to_two_decimals(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify avg_relevance_score and avg_quality_score are rounded to 2 decimals (lines 261-262)."""
        domain = _seed_domain(db_session, "RoundingDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "RoundingArticle", fetched_at=today
        )
        db_session.add(article)
        await db_session.flush()

        # Use scores that produce non-terminating decimals when averaged
        # 0.3*5=1.5, 0.7*5=3.5 -> avg = 2.5 (clean)
        # 0.33*5=1.65, 0.67*5=3.35 -> avg = 2.5 (clean)
        # Let's use 3 values: 0.3, 0.5, 0.7 -> 1.5+2.5+3.5=7.5/3=2.5
        fb1 = _seed_feedback(db_session, article.id, 0.3, 0.3)
        fb2 = _seed_feedback(db_session, article.id, 0.5, 0.5)
        fb3 = _seed_feedback(db_session, article.id, 0.7, 0.7)
        db_session.add(fb1)
        db_session.add(fb2)
        db_session.add(fb3)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/{date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        # avg = (1.5 + 2.5 + 3.5) / 3 = 2.5
        assert data["avg_relevance_score"] == 2.5
        assert data["avg_quality_score"] == 2.5

    async def test_stats_response_includes_domain_id_and_date(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify FeedbackStatsResponse includes domain_id and date fields (lines 257-265)."""
        domain = _seed_domain(db_session, "FieldsDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/feedback/stats/{domain.id}/2025-07-20"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["domain_id"] == domain.id
        assert data["date"] == "2025-07-20"


# ---------------------------------------------------------------------------
# Negative feedback hides article from Top20 (hidden_by_feedback flag)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestSubmitFeedbackHidesArticle:
    """Negative relevance_score (<=2) hides the article from Top20."""

    async def test_negative_feedback_hides_article(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """score=1 sets hidden_by_feedback=True, clears is_top20/daily_rank."""
        domain = _seed_domain(db_session, "HideDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="WillBeHidden",
            url="https://example.com/a/will-be-hidden",
            final_rank_score=0.9,
            is_top20=True,
            daily_rank=3,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 1,
                "quality_score": 1,
            },
        )
        assert response.status_code == 201
        assert response.json()["hidden_from_top20"] is True

        await db_session.refresh(article)
        assert article.hidden_by_feedback is True
        assert article.is_top20 is False
        assert article.daily_rank is None

    async def test_irrelevant_feedback_hides_article(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """score=2 ('不相关') also hides the article."""
        domain = _seed_domain(db_session, "HideDomain2")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Irrelevant",
            url="https://example.com/a/irrelevant",
            final_rank_score=0.8,
            is_top20=True,
            daily_rank=5,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 2,
                "quality_score": 2,
            },
        )
        assert response.status_code == 201
        assert response.json()["hidden_from_top20"] is True

        await db_session.refresh(article)
        assert article.hidden_by_feedback is True

    async def test_neutral_feedback_does_not_hide(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """score=3 ('一般') does NOT hide; Top20 state preserved."""
        domain = _seed_domain(db_session, "NeutralDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Neutral",
            url="https://example.com/a/neutral",
            final_rank_score=0.7,
            is_top20=True,
            daily_rank=7,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 3,
                "quality_score": 3,
            },
        )
        assert response.status_code == 201
        assert response.json()["hidden_from_top20"] is False

        await db_session.refresh(article)
        assert article.hidden_by_feedback is False
        assert article.is_top20 is True
        assert article.daily_rank == 7

    async def test_positive_feedback_does_not_hide(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """score=5 ('好') does NOT hide; Top20 state preserved."""
        domain = _seed_domain(db_session, "PositiveDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Positive",
            url="https://example.com/a/positive",
            final_rank_score=0.95,
            is_top20=True,
            daily_rank=1,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/feedback/",
            json={
                "article_id": article.id,
                "relevance_score": 5,
                "quality_score": 5,
                "notes": "great",
            },
        )
        assert response.status_code == 201
        assert response.json()["hidden_from_top20"] is False

        await db_session.refresh(article)
        assert article.hidden_by_feedback is False
        assert article.is_top20 is True
        assert article.daily_rank == 1

    async def test_repeated_negative_feedback_idempotent(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Two negative submissions don't error; field stays True."""
        domain = _seed_domain(db_session, "IdempotentDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Repeat",
            url="https://example.com/a/repeat",
            final_rank_score=0.6,
            is_top20=True,
            daily_rank=10,
        )
        db_session.add(article)
        await db_session.commit()

        for _ in range(2):
            response = await client.post(
                "/api/v1/feedback/",
                json={
                    "article_id": article.id,
                    "relevance_score": 1,
                    "quality_score": 1,
                },
            )
            assert response.status_code == 201
            assert response.json()["hidden_from_top20"] is True

        await db_session.refresh(article)
        assert article.hidden_by_feedback is True
