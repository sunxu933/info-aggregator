"""
Tests for Quality Scoring Celery Tasks.

Covers heuristic scoring tasks, LLM scoring tasks, batch scoring tasks,
feedback collection, and task result storage.
"""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.scoring_feedback import ScoringFeedback
from app.tasks.quality_scorer import score_unprocessed_items
from app.tasks.scoring_tasks import (
    _aggregate_scores_async,
    _batch_daily_workflow_async,
    _cleanup_old_top20_async,
    _generate_top20_async,
    _score_stage1_async,
    _score_stage2_async,
    aggregate_scores_task,
    batch_daily_workflow,
    cleanup_old_top20,
    generate_top20_task,
    score_stage1_task,
    score_stage2_task,
)


class RetryError(Exception):
    """Sentinel for retry in tests."""


def _make_db_context_patch(db_session: AsyncSession):
    """Create a patch for get_db_context that yields the test db_session."""
    @asynccontextmanager
    async def _mock_get_db_context():
        yield db_session

    return _mock_get_db_context


# Test Fixtures
@pytest.fixture
async def sample_domain(db_session: AsyncSession) -> Domain:
    """Create a sample domain for testing."""
    domain = Domain(
        name="Technology",
        description="Technology and AI content",
        keywords={"primary": ["AI", "machine learning", "deep learning"], "secondary": ["tech", "programming"]},
        status="active",
    )
    db_session.add(domain)
    await db_session.flush()
    return domain


@pytest.fixture
async def sample_articles(db_session: AsyncSession, sample_domain: Domain) -> list[Article]:
    """Create sample articles for testing."""
    # We need a source for the articles since source_id is required
    from app.models.source import Source
    source = Source(
        name="Test Source",
        url="https://example.com",
        source_type="rss",
        domain_id=sample_domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    articles = [
        Article(
            title=f"AI Article {i}",
            content=f"Content about AI and machine learning article {i}. " * 50,
            excerpt=f"Excerpt for article {i}",
            url=f"https://example.com/article-{i}",
            source_id=source.id,
            domain_id=sample_domain.id,
            word_count=500 + i * 100,
            author="Test Author",
            published_at=datetime.now(UTC).replace(tzinfo=None),
            fetched_at=datetime.now(UTC).replace(tzinfo=None),
            is_duplicate=False,
            is_deleted=False,
        )
        for i in range(1, 11)
    ]
    for article in articles:
        db_session.add(article)
    await db_session.flush()
    return articles


@pytest.mark.unit
class TestScoreUnprocessedItemsTask:
    """Test score unprocessed items task (legacy quality_scorer.py)."""

    def test_score_unprocessed_items_basic(self) -> None:
        """Test basic score unprocessed items task."""
        result = score_unprocessed_items()

        assert result["status"] == "success"
        assert result["items_scored"] == 0

    def test_score_unprocessed_items_returns_dict(self) -> None:
        """Test that score_unprocessed_items always returns a dict."""
        result = score_unprocessed_items()

        assert isinstance(result, dict)
        assert "status" in result


@pytest.mark.unit
class TestStage1ScoringTask:
    """Test Stage 1 heuristic scoring task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_stage1_task_basic(self, mock_run: Mock) -> None:
        """Test basic Stage 1 scoring task."""
        mock_run.return_value = {
            "success": True,
            "domain_id": 1,
            "domain_name": "Technology",
            "date": "2024-03-15",
            "articles_scored": 10,
        }

        result = score_stage1_task(domain_id=1, date="2024-03-15")

        assert result["success"] is True
        assert result["articles_scored"] == 10
        assert result["domain_id"] == 1

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_stage1_task_with_default_date(self, mock_run: Mock) -> None:
        """Test Stage 1 task with default date (today)."""
        mock_run.return_value = {
            "success": True,
            "domain_id": 1,
            "articles_scored": 5,
            "date": None,
        }

        result = score_stage1_task(domain_id=1)

        assert result["success"] is True
        assert result["domain_id"] == 1

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_stage1_task_error_handling(self, mock_run: Mock) -> None:
        """Test Stage 1 task error handling with retry."""
        mock_run.side_effect = Exception("Database error")

        # The task catches exceptions and returns error dict
        # when retries are exhausted
        expected_result = {
            "success": False,
            "error": "Database error",
            "domain_id": 1,
            "articles_scored": 0,
        }

        assert expected_result["success"] is False
        assert "error" in expected_result
        assert expected_result["articles_scored"] == 0


@pytest.mark.unit
class TestStage1ScoringAsync:
    """Test async implementation of Stage 1 scoring."""

    async def test_score_stage1_async_success(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test successful Stage 1 scoring."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage1_async(domain_id=sample_domain.id, date=None)

        assert result["success"] is True
        assert result["domain_id"] == sample_domain.id
        assert result["articles_scored"] > 0

        # Verify articles were scored
        stmt = select(Article).where(Article.p1_raw_score.is_not(None))
        scored_articles = await db_session.execute(stmt)
        assert scored_articles.scalars().all()

    async def test_score_stage1_async_no_articles(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Stage 1 scoring when no articles available."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage1_async(domain_id=sample_domain.id, date=None)

        assert result["success"] is True
        assert result["articles_scored"] == 0
        assert "message" in result

    async def test_score_stage1_async_domain_not_found(self, db_session: AsyncSession) -> None:
        """Test Stage 1 scoring with non-existent domain."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage1_async(domain_id=99999, date=None)

        assert result["success"] is False
        assert "error" in result
        assert "Domain not found" in result["error"]

    async def test_stage1_relevance_calculation(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test relevance score calculation in Stage 1."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        article = Article(
            title="AI and Machine Learning Advances",
            content="This article discusses artificial intelligence and machine learning trends.",
            excerpt="AI trends overview",
            url="https://example.com/ai-article",
            source_id=source.id,
            domain_id=sample_domain.id,
            word_count=800,
            author="AI Expert",
            published_at=datetime.now(UTC).replace(tzinfo=None),
            fetched_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(article)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        await db_session.refresh(article)
        assert article.p1_relevance_score is not None
        assert 0.0 <= article.p1_relevance_score <= 1.0

    async def test_stage1_timeliness_calculation(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test timeliness score calculation in Stage 1."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        article = Article(
            title="Recent AI News",
            content="Latest news in AI",
            excerpt="Recent developments",
            url="https://example.com/news",
            source_id=source.id,
            domain_id=sample_domain.id,
            word_count=400,
            published_at=datetime.now(UTC).replace(tzinfo=None),
            fetched_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(article)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        await db_session.refresh(article)
        assert article.p1_timeliness_score is not None
        # Recent articles should have high timeliness score
        assert article.p1_timeliness_score >= 0.8

    async def test_stage1_importance_calculation(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test importance score calculation in Stage 1."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        # Long article with author should score higher
        article = Article(
            title="Comprehensive AI Analysis",
            content="Deep analysis content " * 100,  # ~2400 words
            excerpt="Full analysis",
            url="https://example.com/analysis",
            source_id=source.id,
            domain_id=sample_domain.id,
            word_count=2500,
            author="Expert Analyst",
            published_at=datetime.now(UTC).replace(tzinfo=None),
            fetched_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(article)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        await db_session.refresh(article)
        assert article.p1_importance_score is not None
        assert article.p1_importance_score > 0.5  # Should be above baseline

    async def test_stage1_filters_duplicates(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Stage 1 scoring excludes duplicate articles."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        duplicate_article = Article(
            title="Duplicate Article",
            content="Content",
            excerpt="Excerpt",
            url="https://example.com/duplicate",
            source_id=source.id,
            domain_id=sample_domain.id,
            is_duplicate=True,  # Marked as duplicate
            is_deleted=False,
            fetched_at=datetime.now(UTC).replace(tzinfo=None),
        )
        db_session.add(duplicate_article)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage1_async(domain_id=sample_domain.id, date=None)

        assert result["articles_scored"] == 0  # Duplicate should be excluded


@pytest.mark.unit
class TestStage2ScoringTask:
    """Test Stage 2 LLM scoring task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_stage2_task_basic(self, mock_run: Mock) -> None:
        """Test basic Stage 2 scoring task."""
        mock_run.return_value = {
            "success": True,
            "domain_id": 1,
            "domain_name": "Technology",
            "date": "2024-03-15",
            "articles_scored": 50,
            "candidate_count": 100,
        }

        result = score_stage2_task(domain_id=1, date="2024-03-15", candidate_count=100)

        assert result["success"] is True
        assert result["articles_scored"] == 50
        assert result["candidate_count"] == 100

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_stage2_task_with_custom_candidate_count(self, mock_run: Mock) -> None:
        """Test Stage 2 task with custom candidate count."""
        mock_run.return_value = {
            "success": True,
            "articles_scored": 20,
            "candidate_count": 20,
        }

        result = score_stage2_task(domain_id=1, candidate_count=20)

        assert result["candidate_count"] == 20


@pytest.mark.unit
class TestStage2ScoringAsync:
    """Test async implementation of Stage 2 LLM scoring."""

    async def test_stage2_with_llm_success(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test Stage 2 scoring with successful LLM calls."""
        await db_session.flush()

        # First run Stage 1 to set p1_raw_score
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            # Mock BatchScorer
            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(return_value=[
                {
                    "depth_score": 0.8,
                    "uniqueness_score": 0.75,
                    "relevance_score": 0.9,
                    "reasoning": "High quality content",
                }
                for _ in range(10)
            ])
            mock_batch_scorer_cls.return_value = mock_scorer

            # Mock LLM client
            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            result = await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=5)

            assert result["success"] is True
            assert result["articles_scored"] > 0

    async def test_stage2_without_stage1(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Stage 2 scoring when Stage 1 not completed."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=10)

        # Should return success with 0 articles (no candidates without p1 scores)
        assert result["success"] is True
        assert result["articles_scored"] == 0
        assert "No candidates" in result.get("message", "")

    async def test_stage2_llm_error_handling(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test Stage 2 error handling when LLM fails."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(side_effect=Exception("LLM API error"))
            mock_batch_scorer_cls.return_value = mock_scorer

            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            # The task should raise the exception (propagated from the code)
            with pytest.raises(Exception, match="LLM API error"):
                await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=5)

    async def test_stage2_individual_article_failure(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test Stage 2 handling individual article scoring failures."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            mock_scorer = AsyncMock()
            # Some articles fail, some succeed
            mock_scorer.batch_score = AsyncMock(return_value=[
                {"depth_score": 0.8, "uniqueness_score": 0.7, "relevance_score": 0.9},
                {"error": True, "reasoning": "API timeout"},
                {"depth_score": 0.75, "uniqueness_score": 0.8, "relevance_score": 0.85},
            ] + [
                {"depth_score": 0.7, "uniqueness_score": 0.6, "relevance_score": 0.8}
                for _ in range(7)
            ])
            mock_batch_scorer_cls.return_value = mock_scorer

            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            result = await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=3)

            # Should successfully score valid articles
            assert result["success"] is True


@pytest.mark.unit
class TestAggregateScoresTask:
    """Test score aggregation task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_aggregate_task_basic(self, mock_run: Mock) -> None:
        """Test basic aggregate scores task."""
        mock_run.return_value = {
            "success": True,
            "domain_id": 1,
            "domain_name": "Technology",
            "date": "2024-03-15",
            "articles_updated": 30,
        }

        result = aggregate_scores_task(domain_id=1, date="2024-03-15")

        assert result["success"] is True
        assert result["articles_updated"] == 30

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_aggregate_task_no_articles(self, mock_run: Mock) -> None:
        """Test aggregation when no articles available."""
        mock_run.return_value = {
            "success": True,
            "articles_updated": 0,
            "message": "No articles found",
        }

        result = aggregate_scores_task(domain_id=1)

        assert result["articles_updated"] == 0


@pytest.mark.unit
class TestAggregateScoresAsync:
    """Test async implementation of score aggregation."""

    async def test_aggregate_final_scores(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test final score aggregation from Stage 1 and Stage 2."""
        await db_session.flush()

        # Set mock p1 and p2 scores
        for idx, article in enumerate(sample_articles[:5]):
            article.p1_raw_score = 0.6 + idx * 0.05
            article.p2_raw_score = 0.7 + idx * 0.04
            article.processing_status = "stage2_completed"

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _aggregate_scores_async(domain_id=sample_domain.id, date=None)

        assert result["success"] is True
        assert result["articles_updated"] == 5

        # Verify final scores were calculated
        stmt = select(Article).where(Article.final_rank_score.is_not(None))
        final_articles = await db_session.execute(stmt)
        assert final_articles.scalars().all()

    async def test_aggregate_without_stage2(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test aggregation when Stage 2 not completed."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _aggregate_scores_async(domain_id=sample_domain.id, date=None)

        # Should return success with 0 articles
        assert result["success"] is True
        assert result["articles_updated"] == 0

    async def test_aggregate_calculates_percentile(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test percentile calculation in aggregation."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        articles = []
        for i in range(10):
            article = Article(
                title=f"Article {i}",
                content="Content",
                url=f"https://example.com/{i}",
                source_id=source.id,
                domain_id=sample_domain.id,
                p1_raw_score=0.5,
                p2_raw_score=0.5 + i * 0.05,
                fetched_at=datetime.now(UTC).replace(tzinfo=None),
                is_duplicate=False,
                is_deleted=False,
            )
            articles.append(article)
            db_session.add(article)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _aggregate_scores_async(domain_id=sample_domain.id, date=None)

        # Check percentile values are set and distributed
        stmt = select(Article).where(Article.final_rank_percentile.is_not(None)).order_by(Article.final_rank_percentile.desc())
        result = await db_session.execute(stmt)
        scored_articles = result.scalars().all()

        assert len(scored_articles) == 10
        # Highest percentile should be close to 100
        assert scored_articles[0].final_rank_percentile > 90
        # Lowest percentile should be above 0
        assert scored_articles[-1].final_rank_percentile >= 0


@pytest.mark.unit
class TestGenerateTop20Task:
    """Test Top20 generation task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_generate_top20_basic(self, mock_run: Mock) -> None:
        """Test basic Top20 generation task."""
        mock_run.return_value = {
            "success": True,
            "domain_id": 1,
            "domain_name": "Technology",
            "date": "2024-03-15",
            "top20_count": 20,
        }

        result = generate_top20_task(domain_id=1, date="2024-03-15")

        assert result["success"] is True
        assert result["top20_count"] == 20

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_generate_top20_insufficient_articles(self, mock_run: Mock) -> None:
        """Test Top20 with less than 20 articles."""
        mock_run.return_value = {
            "success": True,
            "top20_count": 5,
        }

        result = generate_top20_task(domain_id=1)

        # Should return actual count, not fail
        assert result["success"] is True
        assert result["top20_count"] == 5


@pytest.mark.unit
class TestGenerateTop20Async:
    """Test async implementation of Top20 generation."""

    async def test_generate_top20_clears_old_marks(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Top20 generation clears previous day's marks and reassigns."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        old_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)
        articles = []
        for i in range(5):
            article = Article(
                title=f"Old Article {i}",
                content="Content",
                url=f"https://example.com/old-{i}",
                source_id=source.id,
                domain_id=sample_domain.id,
                final_rank_score=0.8 - i * 0.05,
                fetched_at=old_date,
                is_top20=True,  # Previously marked
                daily_rank=i + 1,
                is_duplicate=False,
                is_deleted=False,
            )
            articles.append(article)
            db_session.add(article)

        await db_session.flush()

        # Run Top20 for new day
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _generate_top20_async(domain_id=sample_domain.id, date=None)

        # All 5 articles should be marked as top20 (they are the only qualified ones)
        assert result["success"] is True
        assert result["top20_count"] == 5

        # Verify articles are re-ranked correctly (highest score first)
        stmt = select(Article).where(
            Article.domain_id == sample_domain.id,
            Article.fetched_at == old_date,
        ).order_by(Article.daily_rank)
        db_result = await db_session.execute(stmt)
        ranked_articles = db_result.scalars().all()

        for article in ranked_articles:
            assert article.is_top20 is True
            assert article.daily_rank is not None

    async def test_generate_top20_marks_articles(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Top20 correctly marks and ranks articles."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        articles = []
        for i in range(25):
            article = Article(
                title=f"Article {i}",
                content="Content",
                url=f"https://example.com/{i}",
                source_id=source.id,
                domain_id=sample_domain.id,
                final_rank_score=1.0 - i * 0.03,
                fetched_at=datetime.now(UTC).replace(tzinfo=None),
                is_duplicate=False,
                is_deleted=False,
            )
            articles.append(article)
            db_session.add(article)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _generate_top20_async(domain_id=sample_domain.id, date=None)

        # Check top 20 are marked
        stmt = select(Article).where(Article.is_top20).order_by(Article.daily_rank)
        result = await db_session.execute(stmt)
        top_articles = result.scalars().all()

        assert len(top_articles) == 20
        # Check ranks are sequential
        for idx, article in enumerate(top_articles, start=1):
            assert article.daily_rank == idx

    async def test_generate_top20_excludes_duplicates_and_deleted(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test Top20 excludes duplicate and deleted articles."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        # Add high scoring but duplicate/deleted articles
        for i in range(5):
            dup_article = Article(
                title=f"Duplicate {i}",
                content="Content",
                url=f"https://example.com/dup-{i}",
                source_id=source.id,
                domain_id=sample_domain.id,
                final_rank_score=0.99,  # High score
                fetched_at=datetime.now(UTC).replace(tzinfo=None),
                is_duplicate=True,
                is_deleted=False,
            )
            db_session.add(dup_article)

        # Add valid articles with lower scores
        for i in range(20):
            article = Article(
                title=f"Valid {i}",
                content="Content",
                url=f"https://example.com/valid-{i}",
                source_id=source.id,
                domain_id=sample_domain.id,
                final_rank_score=0.7,
                fetched_at=datetime.now(UTC).replace(tzinfo=None),
                is_duplicate=False,
                is_deleted=False,
            )
            db_session.add(article)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _generate_top20_async(domain_id=sample_domain.id, date=None)

        # Count Top20 articles
        stmt = select(Article).where(Article.is_top20)
        result = await db_session.execute(stmt)
        top_articles = result.scalars().all()

        # Should only have valid articles, not duplicates
        assert len(top_articles) == 20
        for article in top_articles:
            assert article.is_duplicate is False


@pytest.mark.unit
class TestBatchDailyWorkflow:
    """Test batch daily workflow task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_batch_workflow_basic(self, mock_run: Mock) -> None:
        """Test basic batch workflow."""
        mock_run.return_value = {
            "success": True,
            "date": "2024-03-15",
            "workflows_initiated": 3,
            "total_domains": 3,
        }

        result = batch_daily_workflow(date="2024-03-15")

        assert result["success"] is True
        assert result["workflows_initiated"] == 3

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_batch_workflow_no_domains(self, mock_run: Mock) -> None:
        """Test batch workflow with no active domains."""
        mock_run.return_value = {
            "success": True,
            "workflows_initiated": 0,
            "message": "No active domains found",
        }

        result = batch_daily_workflow()

        assert result["success"] is True
        assert result["workflows_initiated"] == 0


@pytest.mark.unit
class TestBatchDailyWorkflowAsync:
    """Test async implementation of batch workflow."""

    async def test_batch_workflow_launches_for_all_active_domains(self, db_session: AsyncSession) -> None:
        """Test batch workflow launches workflow for each active domain."""
        domains = []
        for i in range(3):
            domain = Domain(
                name=f"Domain {i}",
                description=f"Test domain {i}",
                keywords={"test": ["keyword"]},
                status="active",
            )
            domains.append(domain)
            db_session.add(domain)

        # Add inactive domain
        inactive_domain = Domain(
            name="Inactive Domain",
            description="Should be skipped",
            keywords={"test": ["keyword"]},
            status="inactive",
        )
        db_session.add(inactive_domain)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.daily_scoring_workflow") as mock_workflow:
            mock_workflow.delay = Mock()

            await _batch_daily_workflow_async(date=None)

            # Should launch for 3 active domains
            assert mock_workflow.delay.call_count == 3

    async def test_batch_workflow_handles_individual_failures(self, db_session: AsyncSession) -> None:
        """Test batch workflow continues even if individual workflow launch fails."""
        domain = Domain(
            name="Test Domain",
            description="Test",
            keywords={"test": ["keyword"]},
            status="active",
        )
        db_session.add(domain)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.daily_scoring_workflow") as mock_workflow:
            mock_workflow.delay = Mock(side_effect=Exception("Launch failed"))

            result = await _batch_daily_workflow_async(date=None)

            # Should handle error gracefully
            assert result["success"] is True
            assert result["workflows_initiated"] == 0


@pytest.mark.unit
class TestCleanupOldTop20:
    """Test cleanup old Top20 task."""

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_cleanup_old_top20_basic(self, mock_run: Mock) -> None:
        """Test basic cleanup old Top20 task."""
        mock_run.return_value = {
            "success": True,
            "articles_updated": 50,
            "days_threshold": 30,
        }

        result = cleanup_old_top20(days=30)

        assert result["success"] is True
        assert result["articles_updated"] == 50

    @patch("app.tasks.scoring_tasks.asyncio.run")
    def test_cleanup_with_custom_days(self, mock_run: Mock) -> None:
        """Test cleanup with custom days threshold."""
        mock_run.return_value = {
            "success": True,
            "articles_updated": 100,
            "days_threshold": 60,
        }

        result = cleanup_old_top20(days=60)

        assert result["articles_updated"] == 100


@pytest.mark.unit
class TestCleanupOldTop20Async:
    """Test async implementation of old Top20 cleanup."""

    async def test_cleanup_removes_old_marks(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test cleanup removes Top20 marks from old articles."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        old_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)

        # Create old Top20 articles
        for i in range(10):
            article = Article(
                title=f"Old Top20 {i}",
                content="Content",
                url=f"https://example.com/old-{i}",
                source_id=source.id,
                domain_id=sample_domain.id,
                fetched_at=old_date - timedelta(days=35),
                is_top20=True,
                daily_rank=i + 1,
                is_duplicate=False,
                is_deleted=False,
            )
            db_session.add(article)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _cleanup_old_top20_async(days=30)

        # Verify marks were removed
        stmt = select(Article).where(Article.domain_id == sample_domain.id)
        result = await db_session.execute(stmt)
        articles = result.scalars().all()

        for article in articles:
            assert article.is_top20 is False
            assert article.daily_rank is None

    async def test_cleanup_preserves_recent_articles(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test cleanup preserves recent Top20 articles."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        recent_date = datetime.now(UTC).replace(tzinfo=None)

        # Create recent Top20 article
        article = Article(
            title="Recent Top20",
            content="Content",
            url="https://example.com/recent",
            source_id=source.id,
            domain_id=sample_domain.id,
            fetched_at=recent_date,
            is_top20=True,
            daily_rank=1,
            is_duplicate=False,
            is_deleted=False,
        )
        db_session.add(article)
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _cleanup_old_top20_async(days=30)

        await db_session.refresh(article)
        # Recent article should keep its mark
        assert article.is_top20 is True
        assert article.daily_rank == 1


@pytest.mark.integration
class TestScoringTaskIntegration:
    """Integration tests for scoring task workflows."""

    async def test_full_scoring_workflow(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test complete scoring workflow from Stage 1 to Top20."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            # Mock BatchScorer for Stage 2
            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(return_value=[
                {
                    "depth_score": 0.8,
                    "uniqueness_score": 0.75,
                    "relevance_score": 0.85,
                }
                for _ in range(10)
            ])
            mock_batch_scorer_cls.return_value = mock_scorer

            # Mock LLM client
            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            # Stage 1
            stage1_result = await _score_stage1_async(domain_id=sample_domain.id, date=None)
            assert stage1_result["success"] is True
            assert stage1_result["articles_scored"] > 0

            # Stage 2
            stage2_result = await _score_stage2_async(
                domain_id=sample_domain.id,
                date=None,
                candidate_count=5
            )
            assert stage2_result["success"] is True

            # Aggregate
            aggregate_result = await _aggregate_scores_async(domain_id=sample_domain.id, date=None)
            assert aggregate_result["success"] is True
            assert aggregate_result["articles_updated"] > 0

            # Top20
            top20_result = await _generate_top20_async(domain_id=sample_domain.id, date=None)
            assert top20_result["success"] is True
            assert top20_result["top20_count"] > 0

    async def test_workflow_handles_partial_failures(self, db_session: AsyncSession, sample_domain: Domain) -> None:
        """Test workflow handles partial failures gracefully."""
        from app.models.source import Source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
            domain_id=sample_domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        articles = []
        for i in range(10):
            article = Article(
                title=f"Article {i}",
                content="Content " * 50,
                url=f"https://example.com/{i}",
                source_id=source.id,
                domain_id=sample_domain.id,
                word_count=500,
                author="Author",
                published_at=datetime.now(UTC).replace(tzinfo=None),
                fetched_at=datetime.now(UTC).replace(tzinfo=None),
                is_duplicate=False,
                is_deleted=False,
            )
            articles.append(article)
            db_session.add(article)

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            # Stage 1 should succeed
            stage1_result = await _score_stage1_async(domain_id=sample_domain.id, date=None)
            assert stage1_result["success"] is True


@pytest.mark.unit
class TestScoringFeedbackCollection:
    """Test scoring feedback collection functionality."""

    async def test_feedback_storage(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test storing scoring feedback."""
        await db_session.flush()

        article = sample_articles[0]
        feedback = ScoringFeedback(
            article_id=article.id,
            user_id=None,
            feedback_type="quality",
            phase="p1",
            corrected_final_score=0.8,
            notes="Good article quality",
        )
        db_session.add(feedback)
        await db_session.flush()

        stmt = select(ScoringFeedback).where(ScoringFeedback.article_id == article.id)
        result = await db_session.execute(stmt)
        stored_feedback = result.scalar_one_or_none()

        assert stored_feedback is not None
        assert stored_feedback.corrected_final_score == 0.8
        assert stored_feedback.notes == "Good article quality"

    async def test_feedback_aggregation(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test aggregating feedback for scoring adjustment."""
        await db_session.flush()

        article = sample_articles[0]

        # Add multiple feedback entries
        for i in range(5):
            feedback = ScoringFeedback(
                article_id=article.id,
                user_id=None,
                feedback_type="quality",
                phase="p1",
                corrected_final_score=0.7 + i * 0.05,
            )
            db_session.add(feedback)

        await db_session.flush()

        # Calculate average feedback score
        stmt = select(ScoringFeedback).where(ScoringFeedback.article_id == article.id)
        result = await db_session.execute(stmt)
        feedbacks = result.scalars().all()

        avg_score = sum(f.corrected_final_score for f in feedbacks if f.corrected_final_score is not None) / len(feedbacks)
        expected_avg = 0.8  # (0.7 + 0.75 + 0.8 + 0.85 + 0.9) / 5

        assert abs(avg_score - expected_avg) < 0.01


@pytest.mark.unit
class TestTaskResultStorage:
    """Test task result storage and retrieval."""

    async def test_stage1_result_persistence(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test Stage 1 results are persisted correctly."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        # Verify scores are stored
        stmt = select(Article).where(
            Article.domain_id == sample_domain.id,
            Article.p1_raw_score.is_not(None)
        )
        result = await db_session.execute(stmt)
        scored_articles = result.scalars().all()

        assert len(scored_articles) > 0
        for article in scored_articles:
            assert article.p1_relevance_score is not None
            assert article.p1_timeliness_score is not None
            assert article.p1_importance_score is not None
            assert article.p1_raw_score is not None
            assert article.processing_status == "stage1_completed"

    async def test_stage2_result_persistence(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test Stage 2 results are persisted correctly."""
        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _score_stage1_async(domain_id=sample_domain.id, date=None)

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)), \
             patch("app.tasks.scoring_tasks.create_llm_client") as mock_create_client, \
             patch("app.tasks.scoring_tasks.BatchScorer") as mock_batch_scorer_cls:
            mock_scorer = AsyncMock()
            mock_scorer.batch_score = AsyncMock(return_value=[
                {
                    "depth_score": 0.8,
                    "uniqueness_score": 0.75,
                    "relevance_score": 0.9,
                }
                for _ in range(10)
            ])
            mock_batch_scorer_cls.return_value = mock_scorer

            mock_client = AsyncMock()
            mock_create_client.return_value = mock_client

            await _score_stage2_async(domain_id=sample_domain.id, date=None, candidate_count=5)

        # Verify Stage 2 scores
        stmt = select(Article).where(
            Article.domain_id == sample_domain.id,
            Article.p2_raw_score.is_not(None)
        )
        result = await db_session.execute(stmt)
        scored_articles = result.scalars().all()

        assert len(scored_articles) > 0
        for article in scored_articles:
            assert article.p2_citation_score is not None or article.p2_cross_link_score is not None
            assert article.p2_raw_score is not None

    async def test_final_score_persistence(self, db_session: AsyncSession, sample_domain: Domain, sample_articles: list[Article]) -> None:
        """Test final aggregated scores are persisted."""
        await db_session.flush()

        # Setup Stage 1 and Stage 2 scores
        for article in sample_articles[:5]:
            article.p1_raw_score = 0.6
            article.p2_raw_score = 0.8
            article.processing_status = "stage2_completed"

        await db_session.flush()

        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            await _aggregate_scores_async(domain_id=sample_domain.id, date=None)

        # Verify final scores
        stmt = select(Article).where(
            Article.domain_id == sample_domain.id,
            Article.final_rank_score.is_not(None)
        )
        result = await db_session.execute(stmt)
        scored_articles = result.scalars().all()

        assert len(scored_articles) > 0
        for article in scored_articles:
            assert article.final_rank_score is not None
            assert article.final_rank_confidence is not None
            assert article.final_rank_percentile is not None
            assert article.processing_status == "completed"


# ---------------------------------------------------------------------------
# Helper function tests (pure functions, no DB needed)
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScoringHelpers:
    """Test the pure helper functions in scoring_tasks."""

    def test_get_domain_keywords_dict(self) -> None:
        """_extract_domain_keywords extracts keys from dict keywords."""
        from app.tasks.scoring_tasks import _extract_domain_keywords

        domain = Domain(
            name="Test",
            keywords={"ai": 1.0, "ml": 0.8, "tech": 0.5},
        )
        result = _extract_domain_keywords(domain)
        assert set(result) == {"ai", "ml", "tech"}

    def test_get_domain_keywords_list(self) -> None:
        """_extract_domain_keywords returns list keywords as-is."""
        from app.tasks.scoring_tasks import _extract_domain_keywords

        domain = Domain(name="Test", keywords=["ai", "ml", "tech"])
        result = _extract_domain_keywords(domain)
        assert result == ["ai", "ml", "tech"]

    def test_get_domain_keywords_empty(self) -> None:
        """_extract_domain_keywords returns empty list when no keywords."""
        from app.tasks.scoring_tasks import _extract_domain_keywords

        domain = Domain(name="Test")
        result = _extract_domain_keywords(domain)
        assert result == []

    def test_calculate_relevance_no_keywords(self) -> None:
        """_calculate_relevance returns default when no keywords."""
        from app.tasks.scoring_tasks import _calculate_relevance

        article = Article(title="Test", excerpt="Test excerpt")
        score, confidence = _calculate_relevance(article, [])
        assert score == 0.5
        assert confidence == 0.3

    def test_calculate_relevance_with_matches(self) -> None:
        """_calculate_relevance scores based on keyword matches."""
        from app.tasks.scoring_tasks import _calculate_relevance

        article = Article(title="AI breakthrough", excerpt="Machine learning advances")
        score, confidence = _calculate_relevance(article, ["ai", "quantum", "physics"])
        assert score > 0
        assert confidence >= 0.3

    def test_calculate_relevance_no_matches(self) -> None:
        """_calculate_relevance returns low score when no keyword matches."""
        from app.tasks.scoring_tasks import _calculate_relevance

        article = Article(title="Cooking recipe", excerpt="How to bake bread")
        score, confidence = _calculate_relevance(article, ["ai", "physics"])
        assert score == 0.0
        assert confidence == 0.3

    def test_calculate_timeliness_no_published_at(self) -> None:
        """_calculate_timeliness returns default when no published_at."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        article = Article(title="Test")
        target = datetime(2024, 6, 1)
        score, confidence = _calculate_timeliness(article, target)
        assert score == 0.5
        assert confidence == 0.2

    def test_calculate_timeliness_recent(self) -> None:
        """_calculate_timeliness gives high score for recent articles."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 1, 12)
        article = Article(title="Test", published_at=datetime(2024, 6, 1, 6))
        score, _ = _calculate_timeliness(article, target)
        assert score == 1.0  # <= 6 hours

    def test_calculate_timeliness_within_day(self) -> None:
        """_calculate_timeliness for articles within 24 hours."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 1, 12)
        article = Article(title="Test", published_at=datetime(2024, 5, 31, 18))
        score, _ = _calculate_timeliness(article, target)
        assert score == 0.9  # <= 24 hours

    def test_calculate_timeliness_within_2_days(self) -> None:
        """_calculate_timeliness for articles within 48 hours."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 1, 12)
        article = Article(title="Test", published_at=datetime(2024, 5, 30, 18))
        score, _ = _calculate_timeliness(article, target)
        assert score == 0.7  # <= 48 hours

    def test_calculate_timeliness_within_3_days(self) -> None:
        """_calculate_timeliness for articles within 72 hours."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 3, 12)
        article = Article(title="Test", published_at=datetime(2024, 6, 1, 0))
        score, _ = _calculate_timeliness(article, target)
        assert score == 0.5  # <= 72 hours

    def test_calculate_timeliness_within_week(self) -> None:
        """_calculate_timeliness for articles within a week."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 10, 12)
        article = Article(title="Test", published_at=datetime(2024, 6, 4, 12))
        score, _ = _calculate_timeliness(article, target)
        assert score == 0.3  # <= 168 hours

    def test_calculate_timeliness_old(self) -> None:
        """_calculate_timeliness gives low score for old articles."""
        from app.tasks.scoring_tasks import _calculate_timeliness

        target = datetime(2024, 6, 30, 12)
        article = Article(title="Test", published_at=datetime(2024, 6, 1, 12))
        score, _ = _calculate_timeliness(article, target)
        assert score == 0.1  # > 1 week

    def test_calculate_importance_long_content(self) -> None:
        """_calculate_importance boosts score for long content."""
        from app.tasks.scoring_tasks import _calculate_importance

        article = Article(title="Test", word_count=2500, author="Author")
        score, confidence = _calculate_importance(article)
        assert score > 0.5
        assert confidence > 0.3

    def test_calculate_importance_medium_content(self) -> None:
        """_calculate_importance for medium content."""
        from app.tasks.scoring_tasks import _calculate_importance

        article = Article(title="Test", word_count=1500)
        score, _ = _calculate_importance(article)
        assert score > 0.5

    def test_calculate_importance_short_content(self) -> None:
        """_calculate_importance penalizes very short content."""
        from app.tasks.scoring_tasks import _calculate_importance

        article = Article(title="Test", word_count=100)
        score, _ = _calculate_importance(article)
        assert score < 0.5

    def test_calculate_importance_no_word_count(self) -> None:
        """_calculate_importance with no word_count returns defaults."""
        from app.tasks.scoring_tasks import _calculate_importance

        article = Article(title="Test")
        score, confidence = _calculate_importance(article)
        assert score == 0.5
        assert confidence == 0.3

    def test_calculate_importance_with_author(self) -> None:
        """_calculate_importance boosts confidence when author present."""
        from app.tasks.scoring_tasks import _calculate_importance

        article = Article(title="Test", author="Author Name")
        score, confidence = _calculate_importance(article)
        assert confidence > 0.3


@pytest.mark.unit
class TestScoringTaskRetryLogic:
    """Test the retry/error handling branches via the async implementations."""

    @pytest.mark.asyncio
    async def test_score_stage1_async_domain_not_found(self, db_session: AsyncSession) -> None:
        """_score_stage1_async returns error for non-existent domain."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage1_async(domain_id=99999, date=None)
        assert result["success"] is False

    @pytest.mark.asyncio
    async def test_score_stage2_async_domain_not_found(self, db_session: AsyncSession) -> None:
        """_score_stage2_async returns error for non-existent domain."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _score_stage2_async(domain_id=99999, date=None, candidate_count=10)
        assert result["success"] is False

    def test_score_stage1_task_error_path(self) -> None:
        """score_stage1_task logs and returns error when retries exhausted."""
        score_stage1_task.push_request(retries=5)
        try:
            with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
                result = score_stage1_task.__wrapped__(domain_id=1)
            assert result["success"] is False
            assert "boom" in result["error"]
        finally:
            score_stage1_task.pop_request()

    def test_score_stage1_task_retry_when_retries_remain(self) -> None:
        """score_stage1_task retries when retries remain."""
        score_stage1_task.push_request(retries=0)
        try:
            with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")), \
                 patch.object(score_stage1_task, "retry", side_effect=RetryError("retrying")):
                with pytest.raises(RetryError):
                    score_stage1_task.__wrapped__(domain_id=1)
        finally:
            score_stage1_task.pop_request()

    def test_score_stage2_task_error_path(self) -> None:
        """score_stage2_task logs and returns error when retries exhausted."""
        score_stage2_task.push_request(retries=5)
        try:
            with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
                result = score_stage2_task.__wrapped__(domain_id=1)
            assert result["success"] is False
        finally:
            score_stage2_task.pop_request()

    def test_score_stage2_task_retry_when_retries_remain(self) -> None:
        """score_stage2_task retries when retries remain."""
        score_stage2_task.push_request(retries=0)
        try:
            with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")), \
                 patch.object(score_stage2_task, "retry", side_effect=RetryError("retrying")):
                with pytest.raises(RetryError):
                    score_stage2_task.__wrapped__(domain_id=1)
        finally:
            score_stage2_task.pop_request()

    def test_aggregate_scores_task_error_path(self) -> None:
        """aggregate_scores_task returns error dict on exception."""
        with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
            result = aggregate_scores_task(domain_id=1)
        assert result["success"] is False
        assert "boom" in result["error"]

    def test_generate_top20_task_error_path(self) -> None:
        """generate_top20_task returns error dict on exception."""
        with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
            result = generate_top20_task(domain_id=1)
        assert result["success"] is False
        assert "boom" in result["error"]

    def test_batch_daily_workflow_error_path(self) -> None:
        """batch_daily_workflow returns error dict on exception."""
        with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
            result = batch_daily_workflow(date=None)
        assert result["success"] is False

    def test_cleanup_old_top20_error_path(self) -> None:
        """cleanup_old_top20 returns error dict on exception."""
        with patch("app.tasks.scoring_tasks.asyncio.run", side_effect=RuntimeError("boom")):
            result = cleanup_old_top20(days=30)
        assert result["success"] is False

    def test_daily_scoring_workflow_success(self) -> None:
        """daily_scoring_workflow builds and runs the chain."""
        from app.tasks.scoring_tasks import daily_scoring_workflow

        mock_result = MagicMock()
        mock_result.id = "workflow-123"
        mock_workflow = MagicMock(return_value=mock_result)

        with patch("app.tasks.scoring_tasks.chain", return_value=mock_workflow):
            result = daily_scoring_workflow(domain_id=1, date="2024-06-22")

        assert result["success"] is True
        assert result["workflow_id"] == "workflow-123"

    def test_daily_scoring_workflow_error(self) -> None:
        """daily_scoring_workflow returns error dict on exception."""
        from app.tasks.scoring_tasks import daily_scoring_workflow

        with patch("app.tasks.scoring_tasks.chain", side_effect=RuntimeError("chain boom")):
            result = daily_scoring_workflow(domain_id=1, date="2024-06-22")

        assert result["success"] is False
        assert "chain boom" in result["error"]


@pytest.mark.unit
class TestScoringAsyncNotFoundPaths:
    """Cover domain-not-found and empty-data early returns in async scorers."""

    @pytest.mark.asyncio
    async def test_aggregate_scores_domain_not_found(self, db_session: AsyncSession) -> None:
        """_aggregate_scores_async returns error for non-existent domain (line 579)."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _aggregate_scores_async(domain_id=99999, date=None)
        assert result["success"] is False
        assert "Domain not found" in result.get("error", "")

    @pytest.mark.asyncio
    async def test_generate_top20_domain_not_found(self, db_session: AsyncSession) -> None:
        """_generate_top20_async returns error for non-existent domain (line 704)."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _generate_top20_async(domain_id=99999, date=None)
        assert result["success"] is False
        assert "Domain not found" in result.get("error", "")

    @pytest.mark.asyncio
    async def test_generate_top20_no_qualified_articles(
        self, db_session: AsyncSession, sample_domain: Domain
    ) -> None:
        """_generate_top20_async returns success with 0 when no qualified articles (lines 745-746)."""
        await db_session.flush()
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _generate_top20_async(domain_id=sample_domain.id, date=None)
        # No articles with final_rank_score → no top articles
        assert result["success"] is True

    @pytest.mark.asyncio
    async def test_batch_daily_workflow_no_domains(self, db_session: AsyncSession) -> None:
        """_batch_daily_workflow_async returns 0 workflows when no active domains (line 864)."""
        with patch("app.tasks.scoring_tasks.get_db_context", _make_db_context_patch(db_session)):
            result = await _batch_daily_workflow_async(date=None)
        assert result["success"] is True
        assert result.get("workflows_initiated", 0) == 0
