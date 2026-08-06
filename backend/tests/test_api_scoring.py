"""
Quality scoring API endpoint tests.

Tests for scoring-related endpoints including:
- Triggering quality scoring for articles/sources
- Getting scoring status and results
- Submitting human feedback
- Batch scoring operations
"""

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.scoring_feedback import ScoringFeedback
from app.models.source import Source


@pytest.mark.asyncio
async def test_trigger_scoring_success(db_session: AsyncSession, client: AsyncClient):
    """Test POST /api/v1/quality/score/trigger with valid domain."""
    # Create test domain and source
    domain = Domain(name="Technology", description="Tech news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Tech Blog",
        url="https://techblog.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    # Create test articles with fetched status
    now = datetime.utcnow()
    articles = [
        Article(
            source_id=source.id,
            domain_id=domain.id,
            title=f"Article {i}",
            url=f"https://techblog.com/article-{i}",
            fetched_at=now - timedelta(hours=i),
            processing_status="fetched",
        )
        for i in range(5)
    ]
    for article in articles:
        db_session.add(article)
    await db_session.commit()

    # Mock the Celery task
    with patch("app.api.routers.quality.daily_scoring_workflow.delay") as mock_delay:
        mock_task = MagicMock()
        mock_task.id = "test-task-id-123"
        mock_delay.return_value = mock_task

        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={
                "domain_id": domain.id,
                "date": "2024-01-15",
                "force": False,
            },
        )

        assert response.status_code == 200
        data = response.json()

        assert data["success"] is True
        assert data["domain_id"] == domain.id
        assert data["domain_name"] == "Technology"
        assert data["date"] == "2024-01-15"
        assert data["task_id"] == "test-task-id-123"
        assert data["articles_to_score"] == 5
        assert data["force_rescoring"] is False
        assert "estimated_time_seconds" in data


@pytest.mark.asyncio
async def test_trigger_scoring_domain_not_found(db_session: AsyncSession, client: AsyncClient):
    """Test POST /api/v1/quality/score/trigger with non-existent domain."""
    response = await client.post(
        "/api/v1/quality/score/trigger",
        json={
            "domain_id": 99999,
            "date": "2024-01-15",
        },
    )

    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_trigger_scoring_default_date(db_session: AsyncSession, client: AsyncClient):
    """Test POST /api/v1/quality/score/trigger with default date (today)."""
    domain = Domain(name="News", description="News")
    db_session.add(domain)
    await db_session.commit()

    with patch("app.api.routers.quality.daily_scoring_workflow.delay") as mock_delay:
        mock_task = MagicMock()
        mock_task.id = "task-456"
        mock_delay.return_value = mock_task

        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={
                "domain_id": domain.id,
            },
        )

        assert response.status_code == 200
        data = response.json()

        # Should use today's date
        today = datetime.utcnow().strftime("%Y-%m-%d")
        assert data["date"] == today


@pytest.mark.asyncio
async def test_trigger_scoring_force_rescoring(db_session: AsyncSession, client: AsyncClient):
    """Test POST /api/v1/quality/score/trigger with force=true."""
    domain = Domain(name="Science", description="Science news")
    db_session.add(domain)
    await db_session.commit()

    with patch("app.api.routers.quality.daily_scoring_workflow.delay") as mock_delay:
        mock_task = MagicMock()
        mock_task.id = "force-task-789"
        mock_delay.return_value = mock_task

        response = await client.post(
            "/api/v1/quality/score/trigger",
            json={
                "domain_id": domain.id,
                "force": True,
            },
        )

        assert response.status_code == 200
        data = response.json()

        assert data["force_rescoring"] is True


@pytest.mark.asyncio
async def test_trigger_top20_generation(db_session: AsyncSession, client: AsyncClient):
    """Test POST /api/v1/quality/score/top20/:domain_id."""
    domain = Domain(name="Finance", description="Finance news")
    db_session.add(domain)
    await db_session.commit()

    with patch("app.api.routers.quality.generate_daily_top20.delay") as mock_delay:
        mock_task = MagicMock()
        mock_task.id = "top20-task-abc"
        mock_delay.return_value = mock_task

        response = await client.post(
            f"/api/v1/quality/score/top20/{domain.id}",
            params={"date": "2024-01-15"},
        )

        assert response.status_code == 200
        data = response.json()

        assert data["success"] is True
        assert data["domain_id"] == domain.id
        assert data["domain_name"] == "Finance"
        assert data["date"] == "2024-01-15"
        assert data["task_id"] == "top20-task-abc"
        assert data["estimated_time_seconds"] == 30


@pytest.mark.asyncio
async def test_list_domain_scores(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/quality/scores/:domain_id."""
    # Create test domain and source
    domain = Domain(name="Sports", description="Sports news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Sports News",
        url="https://sportsnews.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    # Create articles with scores
    now = datetime.utcnow()
    articles = [
        Article(
            source_id=source.id,
            domain_id=domain.id,
            title=f"Sports Article {i}",
            url=f"https://sportsnews.com/article-{i}",
            fetched_at=now - timedelta(hours=i),
            processing_status="completed",

            p1_relevance_score=0.8 - (i * 0.05),
            p1_timeliness_score=0.7 - (i * 0.03),
            p1_importance_score=0.9 - (i * 0.04),
            p1_raw_score=0.8 - (i * 0.04),
            p2_citation_score=0.85 - (i * 0.06),
            p2_cross_link_score=0.75 - (i * 0.05),
            p2_raw_score=0.82 - (i * 0.05),
            final_rank_score=0.9 - (i * 0.08),
            final_rank_confidence=0.85,
            final_rank_percentile=95.0 - (i * 5),
            is_top20=(i < 3),
            daily_rank=i + 1,
        )
        for i in range(5)
    ]
    for article in articles:
        db_session.add(article)
    await db_session.commit()

    response = await client.get(f"/api/v1/quality/scores/{domain.id}")

    assert response.status_code == 200
    data = response.json()

    assert data["domain_id"] == domain.id
    assert data["total"] == 5
    assert len(data["items"]) == 5

    # Verify ordering by final_rank_score descending
    assert data["items"][0]["final_score"] >= data["items"][1]["final_score"]

    # Verify score structure
    first_item = data["items"][0]
    assert "article_id" in first_item
    assert "title" in first_item
    assert "p1_scores" in first_item
    assert "p2_scores" in first_item
    assert "final_score" in first_item
    assert "confidence" in first_item


@pytest.mark.asyncio
async def test_list_domain_scores_with_filters(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/quality/scores/:domain_id with filters."""
    domain = Domain(name="Health", description="Health news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Health Daily",
        url="https://healthdaily.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    now = datetime.utcnow()
    # High quality article
    article1 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="High Quality Article",
        url="https://healthdaily.com/high",
        fetched_at=now,
        processing_status="completed",

        final_rank_score=0.9,
    )
    # Low quality article
    article2 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Low Quality Article",
        url="https://healthdaily.com/low",
        fetched_at=now,
        processing_status="completed",

        final_rank_score=0.5,
    )
    db_session.add_all([article1, article2])
    await db_session.commit()

    # Filter by minimum score
    response = await client.get(
        f"/api/v1/quality/scores/{domain.id}?min_score=0.7"
    )

    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "High Quality Article"

    # Filter by date (fetched_at >= date)
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    response = await client.get(
        f"/api/v1/quality/scores/{domain.id}?date={today_str}"
    )

    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 2


@pytest.mark.asyncio
async def test_get_article_scores(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/quality/scores/article/:article_id."""
    domain = Domain(name="Arts", description="Arts news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Arts Magazine",
        url="https://artsmag.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Modern Art Review",
        url="https://artsmag.com/modern-art",
        fetched_at=datetime.utcnow(),
        processing_status="completed",

        p1_relevance_score=0.85,
        p1_timeliness_score=0.80,
        p1_importance_score=0.90,
        p1_raw_score=0.85,
        p2_citation_score=0.88,
        p2_cross_link_score=0.82,
        p2_raw_score=0.86,
        final_rank_score=0.88,
        final_rank_confidence=0.90,
        final_rank_percentile=92.5,
        is_top20=True,
        daily_rank=5,
        human_relevance_score=4,
        human_quality_score=5,
        human_feedback_notes="Excellent article",
        human_reviewed_at=datetime.utcnow(),
    )
    db_session.add(article)
    await db_session.commit()

    response = await client.get(f"/api/v1/quality/scores/article/{article.id}")

    assert response.status_code == 200
    data = response.json()

    assert data["article_id"] == article.id
    assert data["title"] == "Modern Art Review"
    assert "stage1_scores" in data
    assert "stage2_scores" in data
    assert "final_score" in data
    assert "ranking" in data
    assert "human_feedback" in data

    # Verify stage1 scores
    assert data["stage1_scores"]["relevance"]["score"] == 0.85
    assert data["stage1_scores"]["timeliness"]["score"] == 0.80
    assert data["stage1_scores"]["importance"]["score"] == 0.90

    # Verify human feedback
    assert data["human_feedback"]["relevance_score"] == 4
    assert data["human_feedback"]["quality_score"] == 5
    assert data["human_feedback"]["notes"] == "Excellent article"


@pytest.mark.asyncio
async def test_get_article_scores_not_found(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/quality/scores/article/:article_id with non-existent article."""
    response = await client.get("/api/v1/quality/scores/article/99999")

    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_get_quality_stats(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/quality/stats/:domain_id."""
    domain = Domain(name="Business", description="Business news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Business Wire",
        url="https://businesswire.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    # Create articles with varying scores
    now = datetime.utcnow()
    articles = [
        # High quality (>= 0.8)
        Article(
            source_id=source.id,
            domain_id=domain.id,
            title="High Quality 1",
            url="https://businesswire.com/high1",
            fetched_at=now,
            processing_status="completed",

            p1_raw_score=0.85,
            p2_raw_score=0.88,
            final_rank_score=0.90,
            is_top20=True,
        ),
        Article(
            source_id=source.id,
            domain_id=domain.id,
            title="High Quality 2",
            url="https://businesswire.com/high2",
            fetched_at=now,
            processing_status="completed",

            p1_raw_score=0.82,
            p2_raw_score=0.86,
            final_rank_score=0.87,
            is_top20=True,
        ),
        # Medium quality (0.6 - 0.8)
        Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Medium Quality",
            url="https://businesswire.com/medium",
            fetched_at=now,
            processing_status="completed",

            p1_raw_score=0.70,
            p2_raw_score=0.72,
            final_rank_score=0.71,
        ),
        # Low quality (< 0.6)
        Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Low Quality",
            url="https://businesswire.com/low",
            fetched_at=now,
            processing_status="completed",

            p1_raw_score=0.50,
            final_rank_score=0.52,
        ),
        # Article without stage2
        Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Stage1 Only",
            url="https://businesswire.com/stage1",
            fetched_at=now,
            processing_status="completed",

            p1_raw_score=0.65,
            final_rank_score=0.63,
        ),
    ]
    for article in articles:
        db_session.add(article)
    await db_session.commit()

    response = await client.get(f"/api/v1/quality/stats/{domain.id}?date=2024-01-15")

    assert response.status_code == 200
    data = response.json()

    assert data["domain_id"] == domain.id
    assert data["total_scored"] == 5
    assert data["score_distribution"]["high_quality_80plus"] == 2
    assert data["score_distribution"]["medium_quality_60_79"] == 2
    assert data["score_distribution"]["low_quality_below60"] == 1
    assert data["average_scores"]["stage1"] > 0
    assert data["average_scores"]["final"] > 0
    assert data["stage2_coverage"]["count"] == 3
    assert 0 < data["stage2_coverage"]["percentage"] < 100
    assert data["top20_count"] == 2


@pytest.mark.asyncio
async def test_list_unscored_articles(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/quality/unscored/:domain_id."""
    domain = Domain(name="Politics", description="Politics news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Political News",
        url="https://politicalnews.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    now = datetime.utcnow()
    # Unscored articles
    unscored = [
        Article(
            source_id=source.id,
            domain_id=domain.id,
            title=f"Unscored {i}",
            url=f"https://politicalnews.com/unscored-{i}",
            fetched_at=now - timedelta(hours=i),
            processing_status="fetched",
        )
        for i in range(3)
    ]
    # Scored article
    scored = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Scored Article",
        url="https://politicalnews.com/scored",
        fetched_at=now,
        processing_status="completed",
        final_rank_score=0.85,
    )
    db_session.add_all(unscored + [scored])
    await db_session.commit()

    response = await client.get(f"/api/v1/quality/unscored/{domain.id}")

    assert response.status_code == 200
    data = response.json()

    assert data["domain_id"] == domain.id
    assert data["total_unscored"] == 3
    assert len(data["items"]) == 3

    # Verify all items are unscored
    for item in data["items"]:
        assert item["processing_status"] == "fetched"


@pytest.mark.asyncio
async def test_get_feedback_stats(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/quality/feedback/:domain_id."""
    domain = Domain(name="Environment", description="Environment news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Eco News",
        url="https://econews.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    # Create article
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Climate Report",
        url="https://econews.com/climate",
        fetched_at=datetime.utcnow() - timedelta(days=10),
        processing_status="completed",
    )
    db_session.add(article)
    await db_session.flush()

    # Create feedback records
    feedback1 = ScoringFeedback(
        article_id=article.id,
        auto_relevance_score=0.75,
        auto_final_score=0.70,
        corrected_relevance_score=0.85,
        corrected_final_score=0.90,
        feedback_type="correction",
        phase="final",
    )
    feedback2 = ScoringFeedback(
        article_id=article.id,
        auto_relevance_score=0.80,
        auto_final_score=0.75,
        corrected_relevance_score=0.80,
        corrected_final_score=0.85,
        feedback_type="validation",
        phase="final",
    )
    db_session.add_all([feedback1, feedback2])
    await db_session.commit()

    response = await client.get(f"/api/v1/quality/feedback/{domain.id}?days=30")

    assert response.status_code == 200
    data = response.json()

    assert data["domain_id"] == domain.id
    assert data["total_feedback"] == 2
    assert data["average_scores"]["relevance"] > 0
    assert data["average_scores"]["quality"] > 0
    assert "good_rating_percentage" in data
    assert "model_accuracy" in data


@pytest.mark.asyncio
async def test_get_feedback_stats_no_data(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/quality/feedback/:domain_id with no feedback records."""
    domain = Domain(name="Travel", description="Travel news")
    db_session.add(domain)
    await db_session.commit()

    response = await client.get(f"/api/v1/quality/feedback/{domain.id}?days=30")

    assert response.status_code == 200
    data = response.json()

    assert data["total_feedback"] == 0
    assert "message" in data


@pytest.mark.asyncio
async def test_submit_feedback(db_session: AsyncSession, client: AsyncClient):
    """Test POST /api/v1/feedback for submitting human feedback."""
    domain = Domain(name="Tech", description="Tech news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Tech Source",
        url="https://techsource.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="AI Breakthrough",
        url="https://techsource.com/ai-breakthrough",
        fetched_at=datetime.utcnow(),
        processing_status="completed",
        final_rank_score=0.75,
    )
    db_session.add(article)
    await db_session.commit()

    response = await client.post(
        "/api/v1/feedback/",
        json={
            "article_id": article.id,
            "relevance_score": 5,
            "quality_score": 4,
            "notes": "Great article, very informative",
        },
    )

    assert response.status_code == 201
    data = response.json()

    assert data["article_id"] == article.id
    assert data["relevance_score"] == 5
    assert data["quality_score"] == 4
    assert data["notes"] == "Great article, very informative"
    assert "id" in data
    assert "created_at" in data

    # Verify article was updated with feedback
    await db_session.refresh(article)
    assert article.human_relevance_score == 5
    assert article.human_quality_score == 4
    assert article.human_feedback_notes == "Great article, very informative"
    assert article.human_reviewed_at is not None


@pytest.mark.asyncio
async def test_submit_feedback_article_not_found(db_session: AsyncSession, client: AsyncClient):
    """Test POST /api/v1/feedback with non-existent article."""
    response = await client.post(
        "/api/v1/feedback/",
        json={
            "article_id": 99999,
            "relevance_score": 5,
            "quality_score": 4,
        },
    )

    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_submit_feedback_validation(db_session: AsyncSession, client: AsyncClient):
    """Test POST /api/v1/feedback with invalid scores."""
    # Test score > 5
    response = await client.post(
        "/api/v1/feedback/",
        json={
            "article_id": 1,
            "relevance_score": 6,
            "quality_score": 4,
        },
    )

    assert response.status_code == 422

    # Test score < 1
    response = await client.post(
        "/api/v1/feedback/",
        json={
            "article_id": 1,
            "relevance_score": 0,
            "quality_score": 4,
        },
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_get_article_feedback(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/feedback/article/:article_id."""
    domain = Domain(name="Science", description="Science news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Science Source",
        url="https://sciencesource.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Quantum Computing",
        url="https://sciencesource.com/quantum",
        fetched_at=datetime.utcnow(),
        processing_status="completed",
    )
    db_session.add(article)
    await db_session.flush()

    # Create multiple feedback entries
    feedback_entries = [
        ScoringFeedback(
            article_id=article.id,
            corrected_relevance_score=0.8,
            corrected_timeliness_score=0.7,
            corrected_final_score=0.75,
            feedback_type="correction",
            phase="p1",
        ),
        ScoringFeedback(
            article_id=article.id,
            corrected_relevance_score=0.7,
            corrected_timeliness_score=0.8,
            corrected_final_score=0.80,
            feedback_type="correction",
            phase="p1",
        ),
    ]
    db_session.add_all(feedback_entries)
    await db_session.commit()

    response = await client.get(f"/api/v1/feedback/article/{article.id}")

    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 2
    assert len(data["items"]) == 2

    # Verify ordering by created_at descending (most recent first)
    assert data["items"][0]["relevance_score"] == 4  # 0.7 * 5 = 3.5, rounded = 4
    assert data["items"][1]["relevance_score"] == 4  # 0.8 * 5 = 4.0, rounded = 4


@pytest.mark.asyncio
async def test_get_article_feedback_not_found(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/feedback/article/:article_id with non-existent article."""
    response = await client.get("/api/v1/feedback/article/99999")

    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_get_user_feedback(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/feedback/user/:user_id."""
    domain = Domain(name="Music", description="Music news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Music Source",
        url="https://musicsource.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    article1 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Album Review 1",
        url="https://musicsource.com/album1",
        fetched_at=datetime.utcnow(),
        processing_status="completed",
    )
    article2 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Album Review 2",
        url="https://musicsource.com/album2",
        fetched_at=datetime.utcnow(),
        processing_status="completed",
    )
    db_session.add_all([article1, article2])
    await db_session.flush()

    # Create feedback from user (use uuid.UUID object for PG_UUID compatibility)
    from sqlalchemy import select

    from app.models.user import User

    # Only the authenticated test user's own feedback is visible.
    test_user = await db_session.scalar(
        select(User).where(User.username == "testuser")
    )
    assert test_user is not None
    test_user_id = test_user.id
    feedback1 = ScoringFeedback(
        article_id=article1.id,
        user_id=test_user_id,
        corrected_relevance_score=0.9,
        corrected_timeliness_score=0.9,
        corrected_final_score=0.85,
        feedback_type="correction",
        phase="p1",
    )
    feedback2 = ScoringFeedback(
        article_id=article2.id,
        user_id=test_user_id,
        corrected_relevance_score=0.8,
        corrected_timeliness_score=0.8,
        corrected_final_score=0.80,
        feedback_type="correction",
        phase="p1",
    )
    db_session.add_all([feedback1, feedback2])
    await db_session.commit()

    response = await client.get(f"/api/v1/feedback/user/{test_user_id}")

    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 2
    assert len(data["items"]) == 2


@pytest.mark.asyncio
async def test_get_feedback_stats_by_date(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/feedback/stats/:domain_id/:date_str."""
    domain = Domain(name="Gaming", description="Gaming news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Gaming Source",
        url="https://gamingsource.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Game Review",
        url="https://gamingsource.com/game",
        fetched_at=datetime.utcnow(),
        processing_status="completed",
    )
    db_session.add(article)
    await db_session.flush()

    feedback = ScoringFeedback(
        article_id=article.id,
        corrected_relevance_score=0.85,
        corrected_timeliness_score=0.75,
        corrected_final_score=0.80,
        feedback_type="correction",
        phase="p1",
    )
    db_session.add(feedback)
    await db_session.commit()

    today = datetime.utcnow().date()
    response = await client.get(f"/api/v1/feedback/stats/{domain.id}/{today}")

    assert response.status_code == 200
    data = response.json()

    assert data["domain_id"] == domain.id
    assert data["total_feedback"] == 1
    assert data["avg_relevance_score"] == 4.25
    assert data["avg_quality_score"] == 4.0
    assert "distribution_relevance" in data
    assert "distribution_quality" in data


@pytest.mark.asyncio
async def test_get_feedback_stats_invalid_date(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/feedback/stats/:domain_id/:date_str with invalid date."""
    domain = Domain(name="Fashion", description="Fashion news")
    db_session.add(domain)
    await db_session.commit()

    response = await client.get("/api/v1/feedback/stats/123/invalid-date")

    assert response.status_code == 400
    assert "invalid date format" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_batch_scoring_trigger(db_session: AsyncSession, client: AsyncClient):
    """Test triggering batch scoring for multiple articles."""
    domain1 = Domain(name="Domain1", description="First domain")
    domain2 = Domain(name="Domain2", description="Second domain")
    db_session.add_all([domain1, domain2])
    await db_session.flush()

    source = Source(
        name="Multi Source",
        url="https://multisource.com",
        source_type="rss",
        domain_id=domain1.id,
    )
    db_session.add(source)
    await db_session.flush()

    # Create articles for both domains
    now = datetime.utcnow()
    for i in range(3):
        article1 = Article(
            source_id=source.id,
            domain_id=domain1.id,
            title=f"Domain1 Article {i}",
            url=f"https://multisource.com/d1-{i}",
            fetched_at=now - timedelta(hours=i),
            processing_status="fetched",
        )
        article2 = Article(
            source_id=source.id,
            domain_id=domain2.id,
            title=f"Domain2 Article {i}",
            url=f"https://multisource.com/d2-{i}",
            fetched_at=now - timedelta(hours=i),
            processing_status="fetched",
        )
        db_session.add_all([article1, article2])
    await db_session.commit()

    # Trigger scoring for both domains
    with patch("app.api.routers.quality.daily_scoring_workflow.delay") as mock_delay:
        mock_task = MagicMock()
        mock_task.id = "batch-task-1"
        mock_delay.return_value = mock_task

        response1 = await client.post(
            "/api/v1/quality/score/trigger",
            json={"domain_id": domain1.id},
        )

        response2 = await client.post(
            "/api/v1/quality/score/trigger",
            json={"domain_id": domain2.id},
        )

        assert response1.status_code == 200
        assert response2.status_code == 200

        data1 = response1.json()
        data2 = response2.json()

        assert data1["domain_id"] == domain1.id
        assert data2["domain_id"] == domain2.id
        assert data1["articles_to_score"] == 3
        assert data2["articles_to_score"] == 3
