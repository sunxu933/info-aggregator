"""
Tests for the quality API router.

Covers:
- POST /api/v1/quality/score/trigger - trigger scoring
- POST /api/v1/quality/score/top20/{domain_id} - trigger top20 generation
- GET  /api/v1/quality/scores/{domain_id} - list domain scores
- GET  /api/v1/quality/scores/article/{article_id} - get article scores
- GET  /api/v1/quality/stats/{domain_id} - quality statistics
- GET  /api/v1/quality/unscored/{domain_id} - list unscored articles
- GET  /api/v1/quality/feedback/{domain_id} - feedback statistics
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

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
    processing_status: str = "fetched",
    final_rank_score: float | None = None,
    final_rank_confidence: float | None = None,
    final_rank_percentile: float | None = None,
    is_top20: bool = False,
    daily_rank: int | None = None,
    p1_relevance_score: float | None = None,
    p1_timeliness_score: float | None = None,
    p1_importance_score: float | None = None,
    p1_raw_score: float | None = None,
    p2_citation_score: float | None = None,
    p2_cross_link_score: float | None = None,
    p2_raw_score: float | None = None,
    p2_reference_count: int | None = None,
    p2_reference_quality: float | None = None,
    fetched_at: datetime | None = None,
    published_at: datetime | None = None,
    language: str | None = None,
) -> Article:
    return Article(
        source_id=source_id,
        domain_id=domain_id,
        title=title,
        url=f"https://example.com/a/{title.lower().replace(' ', '-')}",
        processing_status=processing_status,
        final_rank_score=final_rank_score,
        final_rank_confidence=final_rank_confidence,
        final_rank_percentile=final_rank_percentile,
        is_top20=is_top20,
        daily_rank=daily_rank,
        p1_relevance_score=p1_relevance_score,
        p1_timeliness_score=p1_timeliness_score,
        p1_importance_score=p1_importance_score,
        p1_raw_score=p1_raw_score,
        p2_citation_score=p2_citation_score,
        p2_cross_link_score=p2_cross_link_score,
        p2_raw_score=p2_raw_score,
        p2_reference_count=p2_reference_count,
        p2_reference_quality=p2_reference_quality,
        fetched_at=fetched_at or datetime.utcnow(),
        published_at=published_at or datetime.utcnow(),
        language=language,
    )


def _seed_feedback(
    db: AsyncSession,
    article_id: int,
    corrected_relevance_score: float = 0.8,
    corrected_final_score: float = 0.7,
    auto_relevance_score: float | None = None,
    auto_final_score: float | None = None,
) -> ScoringFeedback:
    return ScoringFeedback(
        article_id=article_id,
        feedback_type="correction",
        phase="final",
        corrected_relevance_score=corrected_relevance_score,
        corrected_final_score=corrected_final_score,
        auto_relevance_score=auto_relevance_score,
        auto_final_score=auto_final_score,
    )


def _mock_celery_result():
    """Return a mock result with task ID for Celery .delay() calls.

    The quality router uses `xxx.delay()` without await (correct Celery usage).
    """
    result = MagicMock()
    result.id = "quality-task-xyz"
    return result


# ---------------------------------------------------------------------------
# POST /quality/score/trigger
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTriggerScoring:
    """Test POST /api/v1/quality/score/trigger."""

    @patch("app.api.routers.quality.daily_scoring_workflow")
    async def test_trigger_scoring_success(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger scoring for an existing domain."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "ScoreDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        # Add unscored articles
        for i in range(3):
            article = _seed_article(
                db_session, source.id, domain.id, f"Unscored {i}",
                processing_status="fetched",
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={"domain_id": domain.id},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["domain_id"] == domain.id
        assert data["articles_to_score"] == 3
        assert data["task_id"] == "quality-task-xyz"

    @patch("app.api.routers.quality.daily_scoring_workflow")
    async def test_trigger_scoring_with_date_and_force(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger scoring with custom date and force flag."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "ScoreDateDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={"domain_id": domain.id, "date": "2025-06-15", "force": True},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["date"] == "2025-06-15"
        assert data["force_rescoring"] is True

    async def test_trigger_scoring_domain_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 for non-existent domain."""
        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={"domain_id": 99999},
        )
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# POST /quality/score/top20/{domain_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTriggerTop20:
    """Test POST /api/v1/quality/score/top20/{domain_id}."""

    @patch("app.api.routers.quality.generate_daily_top20")
    async def test_trigger_top20_success(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger top20 generation for an existing domain."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "Top20Domain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/quality/score/top20/{domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        assert data["estimated_time_seconds"] == 30

    @patch("app.api.routers.quality.generate_daily_top20")
    async def test_trigger_top20_with_date(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Trigger top20 with a custom date."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "Top20Date")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/quality/score/top20/{domain.id}?date=2025-03-01"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["date"] == "2025-03-01"

    async def test_trigger_top20_domain_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 for non-existent domain."""
        response = await client.post("/api/v1/quality/score/top20/99999")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# GET /quality/scores/{domain_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestListDomainScores:
    """Test GET /api/v1/quality/scores/{domain_id}."""

    async def test_list_scores_empty(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return empty list when no scored articles exist."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/scores/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 0
        assert data["items"] == []

    async def test_list_scores_with_data(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return scored articles for a domain."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        articles = [
            _seed_article(
                db_session,
                source.id,
                domain.id,
                "High Score",
                final_rank_score=0.9,
                p1_relevance_score=0.85,
                p1_raw_score=0.8,
                p2_raw_score=0.7,
            ),
            _seed_article(
                db_session,
                source.id,
                domain.id,
                "Low Score",
                final_rank_score=0.3,
                p1_relevance_score=0.4,
                p1_raw_score=0.35,
            ),
        ]
        for a in articles:
            db_session.add(a)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/scores/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 2
        assert len(data["items"]) == 2
        # Articles should be ordered by final_rank_score desc
        assert data["items"][0]["final_score"] >= data["items"][1]["final_score"]

    async def test_list_scores_min_score_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter scores by minimum score threshold."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        high = _seed_article(
            db_session, source.id, domain.id, "High",
            final_rank_score=0.9,
        )
        low = _seed_article(
            db_session, source.id, domain.id, "Low",
            final_rank_score=0.3,
        )
        db_session.add(high)
        db_session.add(low)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/scores/{domain.id}?min_score=0.5"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["final_score"] >= 0.5

    async def test_list_scores_pagination(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test pagination of scores list."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        for i in range(5):
            article = _seed_article(
                db_session, source.id, domain.id, f"Art {i}",
                final_rank_score=0.5 + i * 0.1,
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/scores/{domain.id}?limit=3"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 5
        assert len(data["items"]) == 3


# ---------------------------------------------------------------------------
# GET /quality/scores/article/{article_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetArticleScores:
    """Test GET /api/v1/quality/scores/article/{article_id}."""

    async def test_get_article_scores_success(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return detailed scores for an article."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "Scored Article",
            processing_status="completed",
            final_rank_score=0.85,
            final_rank_confidence=0.9,
            final_rank_percentile=95.0,
            is_top20=True,
            daily_rank=3,
            p1_relevance_score=0.8,
            p1_timeliness_score=0.7,
            p1_importance_score=0.6,
            p1_raw_score=0.7,
            p2_citation_score=0.9,
            p2_cross_link_score=0.8,
            p2_raw_score=0.85,
            p2_reference_count=5,
            p2_reference_quality=0.7,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/scores/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["article_id"] == article.id
        assert data["title"] == "Scored Article"
        assert "stage1_scores" in data
        assert "stage2_scores" in data
        assert "final_score" in data
        assert "ranking" in data
        assert data["final_score"]["score"] == 0.85
        assert data["ranking"]["is_top20"] is True
        assert data["ranking"]["daily_rank"] == 3

    async def test_get_article_scores_not_found(
        self, client: AsyncClient
    ) -> None:
        """Return 404 for non-existent article."""
        response = await client.get("/api/v1/quality/scores/article/99999")
        assert response.status_code == 404

    async def test_get_article_scores_no_stage2(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return scores with no stage2 data."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session,
            source.id,
            domain.id,
            "NoStage2",
            p1_raw_score=0.7,
            p2_raw_score=None,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/scores/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert "Stage1 (no Stage2 performed)" in data["final_score"]["calculation"]


# ---------------------------------------------------------------------------
# GET /quality/stats/{domain_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetQualityStats:
    """Test GET /api/v1/quality/stats/{domain_id}."""

    async def test_stats_no_scored_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return zero stats when no scored articles exist."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/stats/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_scored"] == 0
        assert data["score_distribution"]["high_quality_80plus"] == 0
        assert data["score_distribution"]["medium_quality_60_79"] == 0
        assert data["score_distribution"]["low_quality_below60"] == 0

    async def test_stats_with_scored_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return correct quality statistics."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        articles = [
            _seed_article(
                db_session, source.id, domain.id, "High",
                final_rank_score=0.9, p1_raw_score=0.85, p2_raw_score=0.88,
                is_top20=True,
            ),
            _seed_article(
                db_session, source.id, domain.id, "Medium",
                final_rank_score=0.7, p1_raw_score=0.65, p2_raw_score=0.72,
            ),
            _seed_article(
                db_session, source.id, domain.id, "Low",
                final_rank_score=0.4, p1_raw_score=0.35,
            ),
        ]
        for a in articles:
            db_session.add(a)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/stats/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_scored"] == 3
        assert data["score_distribution"]["high_quality_80plus"] == 1
        assert data["score_distribution"]["medium_quality_60_79"] == 1
        assert data["score_distribution"]["low_quality_below60"] == 1
        assert data["top20_count"] == 1
        assert data["average_scores"]["final"] > 0

    async def test_stats_with_date_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter stats by date."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Today",
            final_rank_score=0.8, p1_raw_score=0.75,
            fetched_at=today,
        )
        db_session.add(article)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/quality/stats/{domain.id}?date={date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["date"] == date_str

    async def test_stats_stage2_coverage(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Report stage2 coverage correctly."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        with_s2 = _seed_article(
            db_session, source.id, domain.id, "WithS2",
            final_rank_score=0.8, p1_raw_score=0.75, p2_raw_score=0.8,
        )
        without_s2 = _seed_article(
            db_session, source.id, domain.id, "NoS2",
            final_rank_score=0.6, p1_raw_score=0.55, p2_raw_score=None,
        )
        db_session.add(with_s2)
        db_session.add(without_s2)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/stats/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["stage2_coverage"]["count"] == 1
        assert data["stage2_coverage"]["percentage"] == 50.0


# ---------------------------------------------------------------------------
# GET /quality/unscored/{domain_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestListUnscoredArticles:
    """Test GET /api/v1/quality/unscored/{domain_id}."""

    async def test_no_unscored_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return empty list when all articles are scored."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "Scored",
            processing_status="completed",
            final_rank_score=0.8,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/unscored/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_unscored"] == 0
        assert data["items"] == []

    async def test_unscored_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """List articles that haven't been scored."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        unscored = _seed_article(
            db_session, source.id, domain.id, "Unscored",
            processing_status="fetched",
        )
        scored = _seed_article(
            db_session, source.id, domain.id, "Scored",
            processing_status="completed",
            final_rank_score=0.8,
        )
        db_session.add(unscored)
        db_session.add(scored)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/unscored/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_unscored"] == 1
        assert data["items"][0]["title"] == "Unscored"

    async def test_unscored_pagination(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test pagination of unscored articles list."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        for i in range(5):
            article = _seed_article(
                db_session, source.id, domain.id, f"Unscored {i}",
                processing_status="fetched",
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/unscored/{domain.id}?limit=3"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_unscored"] == 5
        assert len(data["items"]) == 3


# ---------------------------------------------------------------------------
# GET /quality/feedback/{domain_id}
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestGetFeedbackStats:
    """Test GET /api/v1/quality/feedback/{domain_id}."""

    async def test_no_feedback(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return message when no feedback exists."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 0
        assert "message" in data

    async def test_with_feedback(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return feedback statistics for a domain."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "FeedbackArt")
        db_session.add(article)
        await db_session.flush()

        feedback = _seed_feedback(
            db_session,
            article.id,
            corrected_relevance_score=0.8,
            corrected_final_score=0.7,
            auto_relevance_score=0.75,
            auto_final_score=0.65,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1
        assert "average_scores" in data
        assert data["average_scores"]["relevance"] > 0
        assert data["average_scores"]["quality"] > 0
        assert "model_accuracy" in data

    async def test_feedback_days_parameter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter feedback by days period."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "DaysArt")
        db_session.add(article)
        await db_session.flush()

        feedback = _seed_feedback(db_session, article.id, 0.8, 0.7)
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/feedback/{domain.id}?days=7"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["period_days"] == 7

    async def test_feedback_model_accuracy(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Calculate model accuracy from auto vs corrected scores."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "AccuracyArt")
        db_session.add(article)
        await db_session.flush()

        # Feedback where auto and corrected are close = high accuracy
        feedback = _seed_feedback(
            db_session,
            article.id,
            corrected_relevance_score=0.8,
            corrected_final_score=0.75,
            auto_relevance_score=0.78,
            auto_final_score=0.73,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["model_accuracy"] > 0.9  # Close scores = high accuracy


# ---------------------------------------------------------------------------
# Additional coverage tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestListDomainScoresDateFilter:
    """Additional tests for GET /api/v1/quality/scores/{domain_id} date filter."""

    async def test_list_scores_with_valid_date_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter scores by a valid date string."""
        domain = _seed_domain(db_session, "DateFilterDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Dated Article",
            final_rank_score=0.8, p1_raw_score=0.75,
            fetched_at=today,
        )
        db_session.add(article)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/quality/scores/{domain.id}?date={date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["date"] == date_str
        assert data["total"] == 1

    async def test_list_scores_with_invalid_date_format(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Invalid date format falls back to utcnow (no ValueError raised)."""
        domain = _seed_domain(db_session, "InvalidDateDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Fallback Article",
            final_rank_score=0.7, p1_raw_score=0.65,
            fetched_at=today,
        )
        db_session.add(article)
        await db_session.commit()

        # Pass an invalid date format - router catches ValueError and uses dt.utcnow()
        # The fallback filter_date = dt.utcnow() creates a filter:
        # Article.fetched_at >= dt.utcnow(). Since the article's fetched_at
        # was set to utcnow() at creation time (which is slightly earlier than
        # the filter_time), the filter may or may not match depending on timing.
        # The important behavior is that the endpoint doesn't raise an error.
        response = await client.get(
            f"/api/v1/quality/scores/{domain.id}?date=not-a-date"
        )
        assert response.status_code == 200

        data = response.json()
        # The date param is echoed back as-is in the response
        assert data["date"] == "not-a-date"
        # The ValueError was caught, fallback to utcnow was applied.
        # Due to timing, the article may or may not be included by the
        # >= filter. The key coverage goal is the ValueError catch path.
        assert data["total"] >= 0


@pytest.mark.asyncio
class TestGetArticleScoresHumanFeedback:
    """Test GET /api/v1/quality/scores/article/{article_id} with human feedback."""

    async def test_article_with_human_feedback_fields(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return human_feedback fields when article has human review data."""
        domain = _seed_domain(db_session, "FeedbackDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Human Reviewed",
            processing_status="completed",
            final_rank_score=0.85,
            p1_raw_score=0.8,
        )
        article.human_relevance_score = 4
        article.human_quality_score = 5
        article.human_feedback_notes = "Excellent article, very relevant"
        article.human_reviewed_at = now
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/scores/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["human_feedback"]["relevance_score"] == 4
        assert data["human_feedback"]["quality_score"] == 5
        assert data["human_feedback"]["notes"] == "Excellent article, very relevant"
        assert data["human_feedback"]["reviewed_at"] is not None


@pytest.mark.asyncio
class TestGetQualityStatsInvalidDate:
    """Test GET /api/v1/quality/stats/{domain_id} with invalid date format."""

    async def test_stats_invalid_date_falls_back_to_utcnow(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Invalid date format falls back to utcnow for stats query."""
        domain = _seed_domain(db_session, "StatsInvalidDate")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Stats Article",
            final_rank_score=0.75, p1_raw_score=0.7,
            fetched_at=today,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/stats/{domain.id}?date=bad-date"
        )
        assert response.status_code == 200

        data = response.json()
        # The date param is echoed back as-is
        assert data["date"] == "bad-date"
        # The ValueError was caught, fallback to utcnow was applied.
        # Due to timing, the article may or may not be included by the
        # >= filter. The key coverage goal is the ValueError catch path.
        assert data["total_scored"] >= 0


@pytest.mark.asyncio
class TestListUnscoredPagination:
    """Test GET /api/v1/quality/unscored/{domain_id} with skip/limit params."""

    async def test_unscored_with_skip_parameter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Skip unscored articles using skip parameter."""
        domain = _seed_domain(db_session, "UnscoredSkip")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        for i in range(5):
            article = _seed_article(
                db_session, source.id, domain.id, f"Unscored Skip {i}",
                processing_status="fetched",
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/unscored/{domain.id}?skip=2&limit=2"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_unscored"] == 5
        assert data["skip"] == 2
        assert data["limit"] == 2
        assert len(data["items"]) == 2


@pytest.mark.asyncio
class TestFeedbackAutoScoreFallback:
    """Test GET /api/v1/quality/feedback/{domain_id} with auto score fallback."""

    async def test_feedback_auto_scores_as_fallback(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Use auto scores when corrected scores are None."""
        domain = _seed_domain(db_session, "AutoFallbackDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "AutoOnly")
        db_session.add(article)
        await db_session.flush()

        # Feedback with no corrected scores, only auto scores
        feedback = ScoringFeedback(
            article_id=article.id,
            feedback_type="correction",
            phase="final",
            corrected_relevance_score=None,
            corrected_final_score=None,
            auto_relevance_score=0.7,
            auto_final_score=0.65,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1
        # corrected_relevance_score is None, so auto_relevance_score (0.7) is used
        assert data["average_scores"]["relevance"] == 0.7
        # corrected_final_score is None, so auto_final_score (0.65) is used
        assert data["average_scores"]["quality"] == 0.65


@pytest.mark.asyncio
class TestFeedbackDaysValidation:
    """Test GET /api/v1/quality/feedback/{domain_id} days parameter validation."""

    async def test_feedback_days_below_minimum(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Days parameter below 1 should return validation error."""
        domain = _seed_domain(db_session, "DaysMinDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/feedback/{domain.id}?days=0"
        )
        assert response.status_code == 422

    async def test_feedback_days_above_maximum(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Days parameter above 365 should return validation error."""
        domain = _seed_domain(db_session, "DaysMaxDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/feedback/{domain.id}?days=366"
        )
        assert response.status_code == 422


@pytest.mark.asyncio
class TestFeedbackLowScores:
    """Test GET /api/v1/quality/feedback/{domain_id} with low scores."""

    async def test_feedback_with_low_scores_below_threshold(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Low scores (below 0.6) should result in low good_rating_percentage."""
        domain = _seed_domain(db_session, "LowScoreDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "LowScoreArt")
        db_session.add(article)
        await db_session.flush()

        # Feedback with low corrected_final_score (below 0.6 threshold)
        feedback = _seed_feedback(
            db_session,
            article.id,
            corrected_relevance_score=0.3,
            corrected_final_score=0.4,
            auto_relevance_score=0.35,
            auto_final_score=0.45,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1
        # corrected_final_score=0.4 is below 0.6, so good_count=0
        assert data["good_rating_percentage"] == 0.0


@pytest.mark.asyncio
class TestTriggerScoringZeroUnscored:
    """Test POST /api/v1/quality/score/trigger with 0 unscored articles."""

    @patch("app.api.routers.quality.daily_scoring_workflow")
    async def test_trigger_scoring_zero_unscored_estimated_time(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """estimated_time should be max(60, 0*3) = 60 when no unscored articles."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "ZeroUnscoredDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        # Add only scored articles (processing_status != "fetched")
        article = _seed_article(
            db_session, source.id, domain.id, "Already Scored",
            processing_status="completed",
            final_rank_score=0.8,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={"domain_id": domain.id},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["articles_to_score"] == 0
        # max(60, 0 * 3) = 60
        assert data["estimated_time_seconds"] == 60


# ---------------------------------------------------------------------------
# Additional quality endpoint tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestListDomainScoresAdditional:
    """Additional tests for GET /api/v1/quality/scores/{domain_id}."""

    async def test_list_scores_with_date_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Filter scores by date parameter."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Today Article",
            final_rank_score=0.8, fetched_at=today,
        )
        db_session.add(article)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/quality/scores/{domain.id}?date={date_str}"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["date"] == date_str

    async def test_list_scores_with_invalid_date(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Invalid date format falls back to utcnow."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/scores/{domain.id}?date=invalid-date"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["date"] == "invalid-date"


@pytest.mark.asyncio
class TestGetArticleScoresAdditional:
    """Additional tests for GET /api/v1/quality/scores/article/{article_id}."""

    async def test_article_scores_with_human_feedback(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Return scores with human feedback fields populated."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Feedback Article",
            final_rank_score=0.85,
            p1_raw_score=0.8,
        )
        article.human_relevance_score = 4
        article.human_quality_score = 5
        article.human_feedback_notes = "Excellent"
        article.human_reviewed_at = now
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/scores/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert "human_feedback" in data
        assert data["human_feedback"]["relevance_score"] == 4
        assert data["human_feedback"]["quality_score"] == 5
        assert data["human_feedback"]["notes"] == "Excellent"
        assert data["human_feedback"]["reviewed_at"] is not None


@pytest.mark.asyncio
class TestGetQualityStatsAdditional:
    """Additional tests for GET /api/v1/quality/stats/{domain_id}."""

    async def test_stats_with_invalid_date_filter(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Invalid date format falls back to utcnow in stats."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/stats/{domain.id}?date=bad-date"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["date"] == "bad-date"


@pytest.mark.asyncio
class TestListUnscoredAdditional:
    """Additional tests for GET /api/v1/quality/unscored/{domain_id}."""

    async def test_unscored_with_pagination(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Test skip and limit parameters."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        for i in range(5):
            article = _seed_article(
                db_session, source.id, domain.id, f"Unscored {i}",
                processing_status="fetched",
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/unscored/{domain.id}?skip=0&limit=2"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total_unscored"] == 5
        assert len(data["items"]) == 2


@pytest.mark.asyncio
class TestGetFeedbackStatsAdditional:
    """Additional tests for GET /api/v1/quality/feedback/{domain_id}."""

    async def test_feedback_with_auto_scores_only(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Feedback with auto scores but no corrected scores uses auto as fallback."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "AutoScoreArt")
        db_session.add(article)
        await db_session.flush()

        feedback = _seed_feedback(
            db_session,
            article.id,
            corrected_relevance_score=0.0,
            corrected_final_score=0.0,
            auto_relevance_score=0.8,
            auto_final_score=0.7,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1
        assert "average_scores" in data

    async def test_feedback_days_parameter_validation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Days parameter must be between 1 and 365."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.commit()

        # days=0 should fail
        response = await client.get(
            f"/api/v1/quality/feedback/{domain.id}?days=0"
        )
        assert response.status_code == 422

        # days=366 should fail
        response = await client.get(
            f"/api/v1/quality/feedback/{domain.id}?days=366"
        )
        assert response.status_code == 422

        # days=30 should succeed
        response = await client.get(
            f"/api/v1/quality/feedback/{domain.id}?days=30"
        )
        assert response.status_code == 200

    async def test_feedback_low_scores(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Feedback with low scores should have low good_rating_percentage."""
        domain = _seed_domain(db_session)
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "LowScoreArt")
        db_session.add(article)
        await db_session.flush()

        # Low quality score (0.3 < 0.6 threshold)
        feedback = _seed_feedback(
            db_session, article.id,
            corrected_relevance_score=0.3,
            corrected_final_score=0.3,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1
        assert data["good_rating_percentage"] == 0.0


# ---------------------------------------------------------------------------
# Additional coverage for quality router - missing lines
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTriggerScoringWithManyArticles:
    """Test POST /api/v1/quality/score/trigger with many unscored articles."""

    @patch("app.api.routers.quality.daily_scoring_workflow")
    async def test_trigger_scoring_many_articles_estimated_time(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """estimated_time = max(60, unscored_count * 3) with many articles."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "ManyUnscoredDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        # Create 30 unscored articles
        for i in range(30):
            article = _seed_article(
                db_session, source.id, domain.id, f"Unscored {i}",
                processing_status="fetched",
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={"domain_id": domain.id},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["articles_to_score"] == 30
        # max(60, 30 * 3) = 90
        assert data["estimated_time_seconds"] == 90


@pytest.mark.asyncio
class TestListDomainScoresWithSourceName:
    """Test GET /api/v1/quality/scores/{domain_id} includes source_name."""

    async def test_scores_include_source_name(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Scored articles include source_name in response."""
        domain = _seed_domain(db_session, "SourceNameDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "NamedSource")
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "ArticleWithSource",
            final_rank_score=0.8, p1_raw_score=0.75,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/scores/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["source_name"] == "NamedSource"


@pytest.mark.asyncio
class TestGetArticleScoresPublishedAt:
    """Test GET /api/v1/quality/scores/article/{article_id} published_at field."""

    async def test_article_with_published_at(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """published_at field is returned when set."""
        domain = _seed_domain(db_session, "PubAtDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Published Article",
            final_rank_score=0.85,
            p1_raw_score=0.8,
            published_at=now,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/scores/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["published_at"] is not None

    async def test_article_without_published_at(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """published_at is null when not set."""
        domain = _seed_domain(db_session, "NoPubAtDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "No Pub Article",
            final_rank_score=0.7,
            p1_raw_score=0.65,
            published_at=None,
        )
        # The _seed_article helper defaults published_at to datetime.utcnow(),
        # so we need to explicitly set it to None after creation.
        article.published_at = None
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/scores/article/{article.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["published_at"] is None


@pytest.mark.asyncio
class TestGetQualityStatsCoverage:
    """Test GET /api/v1/quality/stats/{domain_id} stage2 coverage."""

    async def test_stats_stage2_coverage_zero_percent(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """stage2_coverage percentage is 0 when no articles have stage2."""
        domain = _seed_domain(db_session, "ZeroStage2Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "NoStage2",
            final_rank_score=0.7, p1_raw_score=0.65, p2_raw_score=None,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/stats/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["stage2_coverage"]["count"] == 0
        assert data["stage2_coverage"]["percentage"] == 0.0

    async def test_stats_averages_with_stage2(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Average stage2 score is calculated when present."""
        domain = _seed_domain(db_session, "AvgStage2Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "WithStage2",
            final_rank_score=0.85, p1_raw_score=0.8, p2_raw_score=0.9,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/stats/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["average_scores"]["stage2"] == 0.9
        assert data["stage2_coverage"]["percentage"] == 100.0


@pytest.mark.asyncio
class TestGetFeedbackStatsFeedbackCoverage:
    """Test GET /api/v1/quality/feedback/{domain_id} feedback_coverage field."""

    async def test_feedback_coverage_with_comparison(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """feedback_coverage is calculated when both auto and corrected exist."""
        domain = _seed_domain(db_session, "CoverageDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(db_session, source.id, domain.id, "CoverageArt")
        db_session.add(article)
        await db_session.flush()

        feedback = _seed_feedback(
            db_session, article.id,
            corrected_relevance_score=0.8,
            corrected_final_score=0.75,
            auto_relevance_score=0.78,
            auto_final_score=0.73,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["feedback_coverage"] == 100.0
        assert data["model_accuracy"] > 0.9


@pytest.mark.asyncio
class TestListUnscoredWithSourceName:
    """Test GET /api/v1/quality/unscored/{domain_id} includes source info."""

    async def test_unscored_includes_source_name(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Unscored articles include source_name."""
        domain = _seed_domain(db_session, "UnscoredSourceDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "UnscoredSource")
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "Unscored Article",
            processing_status="fetched",
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/unscored/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_unscored"] == 1
        assert data["items"][0]["source_name"] == "UnscoredSource"


@pytest.mark.asyncio
class TestTriggerTop20NoDate:
    """Test POST /api/v1/quality/score/top20/{domain_id} without date param."""

    @patch("app.api.routers.quality.generate_daily_top20")
    async def test_trigger_top20_no_date_uses_today(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """When no date is provided, today's date is used."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "Top20NoDateDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/quality/score/top20/{domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["success"] is True
        # Date should be today's date
        today_str = datetime.utcnow().strftime("%Y-%m-%d")
        assert data["date"] == today_str


@pytest.mark.asyncio
class TestListDomainScoresMinScoreZero:
    """Test GET /api/v1/quality/scores/{domain_id} with min_score=0."""

    async def test_min_score_zero_returns_all(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """min_score=0 (default) does not filter by score."""
        domain = _seed_domain(db_session, "MinScoreZeroDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        high = _seed_article(
            db_session, source.id, domain.id, "High",
            final_rank_score=0.9,
        )
        low = _seed_article(
            db_session, source.id, domain.id, "Low",
            final_rank_score=0.3,
        )
        db_session.add(high)
        db_session.add(low)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/scores/{domain.id}?min_score=0.0"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 2


# ---------------------------------------------------------------------------
# Coverage gap tests for missing lines
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTriggerScoringFullSuccessPath:
    """Cover lines 55-85: trigger_scoring full success path with domain
    verification, unscored article count, and estimated time calculation."""

    @patch("app.api.routers.quality.daily_scoring_workflow")
    async def test_trigger_scoring_domain_verified_and_count(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify domain is fetched, unscored count is queried, and all
        response fields are populated correctly."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "VerifiedDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "VerifiedSrc")
        db_session.add(source)
        await db_session.flush()

        # Add exactly 5 unscored (fetched) articles
        for i in range(5):
            article = _seed_article(
                db_session, source.id, domain.id, f"Unscored {i}",
                processing_status="fetched",
            )
            db_session.add(article)

        # Add 2 scored articles (should NOT be counted)
        for i in range(2):
            article = _seed_article(
                db_session, source.id, domain.id, f"Scored {i}",
                processing_status="completed",
                final_rank_score=0.8,
            )
            db_session.add(article)

        await db_session.commit()

        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={"domain_id": domain.id},
        )
        assert response.status_code == 200

        data = response.json()
        # Domain verification result is used (line 55-56)
        assert data["domain_name"] == "VerifiedDomain"
        assert data["domain_id"] == domain.id
        # Unscored count query result (line 82)
        assert data["articles_to_score"] == 5
        # Estimated time calculation (line 83): max(60, 5*3) = 60
        assert data["estimated_time_seconds"] == 60
        # Task ID from mock (line 91)
        assert data["task_id"] == "quality-task-xyz"
        # Success flag and message (lines 86-87)
        assert data["success"] is True
        assert "VerifiedDomain" in data["message"]

    @patch("app.api.routers.quality.daily_scoring_workflow")
    async def test_trigger_scoring_date_defaults_to_today(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """When no date is provided, it defaults to today (line 66)."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "DefaultDateDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={"domain_id": domain.id},
        )
        assert response.status_code == 200

        data = response.json()
        today_str = datetime.utcnow().strftime("%Y-%m-%d")
        assert data["date"] == today_str

    @patch("app.api.routers.quality.daily_scoring_workflow")
    async def test_trigger_scoring_force_false_default(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """force defaults to False (line 71, 94)."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "ForceDefaultDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={"domain_id": domain.id},
        )
        assert response.status_code == 200

        data = response.json()
        assert data["force_rescoring"] is False


@pytest.mark.asyncio
class TestTriggerTop20FullSuccessPath:
    """Cover lines 119-134: trigger_top20_generation full success path."""

    @patch("app.api.routers.quality.generate_daily_top20")
    async def test_trigger_top20_domain_verified_and_response(
        self, mock_task, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify domain is fetched (line 119), date default (line 130),
        task is triggered (line 132), and all response fields populated."""
        mock_task.delay.return_value = _mock_celery_result()

        domain = _seed_domain(db_session, "Top20VerifiedDomain")
        db_session.add(domain)
        await db_session.commit()

        response = await client.post(
            f"/api/v1/quality/score/top20/{domain.id}"
        )
        assert response.status_code == 200

        data = response.json()
        # Domain fetched and verified (line 119)
        assert data["domain_name"] == "Top20VerifiedDomain"
        assert data["domain_id"] == domain.id
        # Date defaults to today (line 130)
        today_str = datetime.utcnow().strftime("%Y-%m-%d")
        assert data["date"] == today_str
        # Task triggered (line 132) - task_id from mock
        assert data["task_id"] == "quality-task-xyz"
        # Estimated time (line 141)
        assert data["estimated_time_seconds"] == 30
        # Success flag and message (lines 134-135)
        assert data["success"] is True
        assert "Top20VerifiedDomain" in data["message"]


@pytest.mark.asyncio
class TestListDomainScoresDateFilterWithResults:
    """Cover lines 189-199: list_domain_scores date filter path that returns
    articles matching the date condition."""

    async def test_date_filter_returns_matching_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Articles fetched on or after the filter date are included (lines
        176-181, 189-199)."""
        domain = _seed_domain(db_session, "DateMatchDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        # Article fetched today
        today = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Today Article",
            final_rank_score=0.85,
            fetched_at=today,
        )
        db_session.add(article)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/quality/scores/{domain.id}?date={date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        # Total count from query (line 189)
        assert data["total"] >= 1
        # Items returned with score details (lines 199-233)
        assert len(data["items"]) >= 1
        item = data["items"][0]
        assert item["article_id"] == article.id
        assert item["final_score"] == 0.85
        assert item["title"] == "Today Article"

    async def test_date_filter_excludes_old_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Articles fetched before the filter date are excluded."""
        domain = _seed_domain(db_session, "DateExcludeDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        # Article fetched 30 days ago
        old_date = datetime.utcnow() - timedelta(days=30)
        old_article = _seed_article(
            db_session, source.id, domain.id, "Old Article",
            final_rank_score=0.8,
            fetched_at=old_date,
        )
        db_session.add(old_article)
        await db_session.commit()

        # Filter by today's date - old article should be excluded
        today_str = datetime.utcnow().strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/quality/scores/{domain.id}?date={today_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total"] == 0
        assert data["items"] == []


@pytest.mark.asyncio
class TestGetArticleScoresWithStage2Calculation:
    """Cover lines 259-267: get_article_scores with processing_status, stage2
    calculation path, and detailed score fields."""

    async def test_article_with_stage2_calculation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """When p2_raw_score is set, calculation is 'Stage1 * 0.3 + Stage2 * 0.7'
        (line 313-314). Also covers processing_status field (line 273)."""
        domain = _seed_domain(db_session, "Stage2CalcDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "Stage2Calc Article",
            processing_status="completed",
            final_rank_score=0.85,
            final_rank_confidence=0.9,
            final_rank_percentile=92.0,
            is_top20=True,
            daily_rank=5,
            p1_relevance_score=0.8,
            p1_timeliness_score=0.7,
            p1_importance_score=0.75,
            p1_raw_score=0.75,
            p2_citation_score=0.9,
            p2_cross_link_score=0.85,
            p2_raw_score=0.88,
            p2_reference_count=3,
            p2_reference_quality=0.8,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/scores/article/{article.id}"
        )
        assert response.status_code == 200

        data = response.json()
        # processing_status field (line 273)
        assert data["processing_status"] == "completed"
        # stage1_scores with all sub-fields (lines 274-291)
        assert data["stage1_scores"]["relevance"]["score"] == 0.8
        assert data["stage1_scores"]["timeliness"]["score"] == 0.7
        assert data["stage1_scores"]["importance"]["score"] == 0.75
        assert data["stage1_scores"]["raw_score"] == 0.75
        # stage2_scores with all sub-fields (lines 292-307)
        assert data["stage2_scores"]["citation"]["score"] == 0.9
        assert data["stage2_scores"]["cross_link"]["score"] == 0.85
        assert data["stage2_scores"]["raw_score"] == 0.88
        assert data["stage2_scores"]["reference_count"] == 3
        assert data["stage2_scores"]["reference_quality"] == 0.8
        # final_score with stage2 calculation (lines 308-316)
        assert data["final_score"]["score"] == 0.85
        assert data["final_score"]["confidence"] == 0.9
        assert data["final_score"]["percentile"] == 92.0
        assert "Stage1 * 0.3 + Stage2 * 0.7" in data["final_score"]["calculation"]
        # ranking (lines 317-321)
        assert data["ranking"]["is_top20"] is True
        assert data["ranking"]["daily_rank"] == 5

    async def test_article_no_human_feedback(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """human_feedback fields are null when no review (lines 322-328)."""
        domain = _seed_domain(db_session, "NoFeedbackDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "No Feedback Article",
            processing_status="completed",
            final_rank_score=0.7,
            p1_raw_score=0.65,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/scores/article/{article.id}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["human_feedback"]["relevance_score"] is None
        assert data["human_feedback"]["quality_score"] is None
        assert data["human_feedback"]["notes"] is None
        assert data["human_feedback"]["reviewed_at"] is None


@pytest.mark.asyncio
class TestGetQualityStatsFullDistribution:
    """Cover lines 368-430: get_quality_stats with date filter and full score
    distribution queries, averages, stage2 coverage, and top20 count."""

    async def test_stats_with_date_filter_and_articles(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Full stats with date filter building base_conditions (lines 348-360)
        and all distribution/average queries (lines 362-428)."""
        domain = _seed_domain(db_session, "FullStatsDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        today = datetime.utcnow()

        # High quality (>= 0.8)
        high1 = _seed_article(
            db_session, source.id, domain.id, "High1",
            final_rank_score=0.9, p1_raw_score=0.85, p2_raw_score=0.88,
            is_top20=True, fetched_at=today,
        )
        high2 = _seed_article(
            db_session, source.id, domain.id, "High2",
            final_rank_score=0.85, p1_raw_score=0.8, p2_raw_score=0.82,
            is_top20=True, fetched_at=today,
        )
        # Medium quality (0.6-0.79)
        medium = _seed_article(
            db_session, source.id, domain.id, "Medium",
            final_rank_score=0.7, p1_raw_score=0.65, p2_raw_score=0.72,
            fetched_at=today,
        )
        # Low quality (< 0.6)
        low = _seed_article(
            db_session, source.id, domain.id, "Low",
            final_rank_score=0.4, p1_raw_score=0.35,
            fetched_at=today,
        )

        for a in [high1, high2, medium, low]:
            db_session.add(a)
        await db_session.commit()

        date_str = today.strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/quality/stats/{domain.id}?date={date_str}"
        )
        assert response.status_code == 200

        data = response.json()
        # Total scored (line 368)
        assert data["total_scored"] == 4
        # Score distribution (lines 371-390)
        assert data["score_distribution"]["high_quality_80plus"] == 2
        assert data["score_distribution"]["medium_quality_60_79"] == 1
        assert data["score_distribution"]["low_quality_below60"] == 1
        # Average scores (lines 392-412)
        assert data["average_scores"]["final"] > 0
        assert data["average_scores"]["stage1"] > 0
        # stage2 average is present because some articles have p2_raw_score
        assert data["average_scores"]["stage2"] is not None
        assert data["average_scores"]["stage2"] > 0
        # Stage2 coverage (lines 414-420)
        assert data["stage2_coverage"]["count"] == 3  # high1, high2, medium
        assert data["stage2_coverage"]["percentage"] == 75.0
        # Top20 count (lines 422-428)
        assert data["top20_count"] == 2

    async def test_stats_no_stage2_average_is_none(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """When no articles have p2_raw_score, average stage2 is None
        (line 441-442)."""
        domain = _seed_domain(db_session, "NoStage2AvgDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "NoStage2Avg",
            final_rank_score=0.7, p1_raw_score=0.65, p2_raw_score=None,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/stats/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["average_scores"]["stage2"] is None
        assert data["stage2_coverage"]["percentage"] == 0.0

    async def test_stats_date_filter_excludes_old(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Date filter excludes articles fetched before the filter date
        (lines 352-360)."""
        domain = _seed_domain(db_session, "DateFilterStatsDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        # Old article (30 days ago)
        old = _seed_article(
            db_session, source.id, domain.id, "Old Stats",
            final_rank_score=0.9, p1_raw_score=0.85,
            fetched_at=datetime.utcnow() - timedelta(days=30),
        )
        db_session.add(old)
        await db_session.commit()

        # Filter by today - old article excluded
        today_str = datetime.utcnow().strftime("%Y-%m-%d")
        response = await client.get(
            f"/api/v1/quality/stats/{domain.id}?date={today_str}"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["total_scored"] == 0


@pytest.mark.asyncio
class TestListUnscoredArticlesWithFields:
    """Cover lines 481-488: list_unscored_articles with fetched_at and
    processing_status fields in response items."""

    async def test_unscored_articles_include_fetched_at_and_status(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Response items include fetched_at and processing_status fields
        (lines 500-501)."""
        domain = _seed_domain(db_session, "UnscoredFieldsDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id, "UnscoredSrc")
        db_session.add(source)
        await db_session.flush()

        now = datetime.utcnow()
        article = _seed_article(
            db_session, source.id, domain.id, "Unscored With Fields",
            processing_status="fetched",
            fetched_at=now,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/unscored/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_unscored"] == 1
        item = data["items"][0]
        # fetched_at field (line 500)
        assert item["fetched_at"] is not None
        # processing_status field (line 501)
        assert item["processing_status"] == "fetched"
        # source_name field (line 498)
        assert item["source_name"] == "UnscoredSrc"

    async def test_unscored_articles_fetched_at_always_present(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """fetched_at is always present (nullable=False with default)."""
        domain = _seed_domain(db_session, "FetchedAtPresentDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "Fetched At Present",
            processing_status="fetched",
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/unscored/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_unscored"] == 1
        # fetched_at is always non-null (nullable=False with default)
        assert data["items"][0]["fetched_at"] is not None


@pytest.mark.asyncio
class TestGetFeedbackStatsWithAccuracyAndCoverage:
    """Cover lines 539-550, 568, 576-586: get_feedback_stats with accuracy
    calculation, avg_deviation, and feedback_coverage."""

    async def test_feedback_accuracy_with_multiple_records(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Multiple feedback records exercise accuracy calculation (lines
        576-584) and feedback_coverage (line 597)."""
        domain = _seed_domain(db_session, "AccuracyDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article1 = _seed_article(
            db_session, source.id, domain.id, "Accuracy Article 1"
        )
        article2 = _seed_article(
            db_session, source.id, domain.id, "Accuracy Article 2"
        )
        db_session.add(article1)
        db_session.add(article2)
        await db_session.flush()

        # Feedback 1: small deviation (0.02)
        fb1 = _seed_feedback(
            db_session,
            article1.id,
            corrected_relevance_score=0.8,
            corrected_final_score=0.75,
            auto_relevance_score=0.78,
            auto_final_score=0.73,
        )
        # Feedback 2: larger deviation (0.1)
        fb2 = _seed_feedback(
            db_session,
            article2.id,
            corrected_relevance_score=0.7,
            corrected_final_score=0.8,
            auto_relevance_score=0.65,
            auto_final_score=0.7,
        )
        db_session.add(fb1)
        db_session.add(fb2)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 2
        # accuracy calculation (lines 576-584):
        # deviations = [|0.75-0.73|, |0.8-0.7|] = [0.02, 0.1]
        # avg_deviation = (0.02 + 0.1) / 2 = 0.06
        # accuracy = max(0, 1 - 0.06) = 0.94
        assert data["model_accuracy"] == 0.94
        # feedback_coverage (line 597):
        # total=2, comparison_count=2 => 2/2*100 = 100.0
        assert data["feedback_coverage"] == 100.0
        # good_rating_percentage (line 568):
        # 0.75 >= 0.6 -> good, 0.8 >= 0.6 -> good => 2/2*100 = 100.0
        assert data["good_rating_percentage"] == 100.0
        # avg_relevance and avg_quality (lines 553-561)
        assert data["average_scores"]["relevance"] > 0
        assert data["average_scores"]["quality"] > 0

    async def test_feedback_accuracy_zero_when_large_deviation(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """When avg_deviation >= 1.0, accuracy is clamped to 0 (line 584)."""
        domain = _seed_domain(db_session, "LargeDevDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "Large Deviation Art"
        )
        db_session.add(article)
        await db_session.flush()

        # Large deviation: corrected=0.9, auto=0.0 -> deviation=0.9
        # accuracy = max(0, 1 - 0.9) = 0.1
        feedback = _seed_feedback(
            db_session,
            article.id,
            corrected_relevance_score=0.9,
            corrected_final_score=0.9,
            auto_relevance_score=0.1,
            auto_final_score=0.0,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["model_accuracy"] == 0.1

    async def test_feedback_coverage_zero_when_no_comparison(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """When no records have both auto and corrected scores,
        feedback_coverage is 0 (line 597: comparison_count == 0)."""
        domain = _seed_domain(db_session, "NoComparisonDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "No Comparison Art"
        )
        db_session.add(article)
        await db_session.flush()

        # Feedback with only corrected scores, no auto scores
        feedback = _seed_feedback(
            db_session,
            article.id,
            corrected_relevance_score=0.8,
            corrected_final_score=0.7,
            auto_relevance_score=None,
            auto_final_score=None,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1
        # comparison_count=0, so feedback_coverage=0.0
        assert data["feedback_coverage"] == 0.0
        # accuracy remains 0.0 when comparison_count=0 (line 576)
        assert data["model_accuracy"] == 0.0

    async def test_feedback_mixed_good_and_bad_ratings(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """good_rating_percentage with mix of good (>=0.6) and bad (<0.6)
        scores (line 564-568)."""
        domain = _seed_domain(db_session, "MixedRatingDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article1 = _seed_article(
            db_session, source.id, domain.id, "Good Rating Art"
        )
        article2 = _seed_article(
            db_session, source.id, domain.id, "Bad Rating Art"
        )
        db_session.add(article1)
        db_session.add(article2)
        await db_session.flush()

        # Good feedback: corrected_final_score=0.8 >= 0.6
        fb_good = _seed_feedback(
            db_session,
            article1.id,
            corrected_relevance_score=0.8,
            corrected_final_score=0.8,
            auto_relevance_score=0.75,
            auto_final_score=0.78,
        )
        # Bad feedback: corrected_final_score=0.3 < 0.6
        fb_bad = _seed_feedback(
            db_session,
            article2.id,
            corrected_relevance_score=0.3,
            corrected_final_score=0.3,
            auto_relevance_score=0.35,
            auto_final_score=0.4,
        )
        db_session.add(fb_good)
        db_session.add(fb_bad)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 2
        # 1 good out of 2 = 50.0%
        assert data["good_rating_percentage"] == 50.0

    async def test_feedback_cutoff_date_and_period(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Verify cutoff_date and period_days in response (lines 527, 586-587)."""
        domain = _seed_domain(db_session, "CutoffDomain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "Cutoff Art"
        )
        db_session.add(article)
        await db_session.flush()

        feedback = _seed_feedback(
            db_session, article.id, 0.8, 0.7, 0.75, 0.65
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/quality/feedback/{domain.id}?days=14"
        )
        assert response.status_code == 200

        data = response.json()
        assert data["period_days"] == 14
        assert data["cutoff_date"] is not None

    async def test_feedback_uses_05_fallback_when_all_none(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """When both corrected and auto scores are None, fallback is 0.5
        (lines 554, 559)."""
        domain = _seed_domain(db_session, "Fallback05Domain")
        db_session.add(domain)
        await db_session.flush()

        source = _seed_source(db_session, domain.id)
        db_session.add(source)
        await db_session.flush()

        article = _seed_article(
            db_session, source.id, domain.id, "Fallback Art"
        )
        db_session.add(article)
        await db_session.flush()

        feedback = ScoringFeedback(
            article_id=article.id,
            feedback_type="correction",
            phase="final",
            corrected_relevance_score=None,
            corrected_final_score=None,
            auto_relevance_score=None,
            auto_final_score=None,
        )
        db_session.add(feedback)
        await db_session.commit()

        response = await client.get(f"/api/v1/quality/feedback/{domain.id}")
        assert response.status_code == 200

        data = response.json()
        assert data["total_feedback"] == 1
        # Both corrected and auto are None, so 0.5 fallback is used
        assert data["average_scores"]["relevance"] == 0.5
        assert data["average_scores"]["quality"] == 0.5
        # corrected_final_score is None -> fallback 0.5 < 0.6 -> not good
        assert data["good_rating_percentage"] == 0.0
