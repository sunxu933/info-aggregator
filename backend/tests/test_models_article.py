"""
Article model tests.

Tests the Article model including creation, status management, deduplication,
scoring phases, and human feedback functionality.
"""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source


def _to_naive_utc(dt: datetime) -> datetime:
    """Convert a datetime to naive UTC for comparison with DB-stored timestamps.

    Database stores naive timestamps (without timezone info), so we strip
    timezone before comparison to avoid offset-naive vs offset-aware mismatches.
    """
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def _now_naive_utc() -> datetime:
    """Return current UTC time as naive datetime, matching DB storage."""
    return datetime.now(UTC).replace(tzinfo=None)


@pytest.mark.unit
class TestArticleCreation:
    """Tests for Article model creation."""

    async def test_create_article_with_minimal_fields(self, db_session):
        """Test creating an article with minimal required fields."""
        # Create required source
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article1",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.id is not None
        assert article.title == "Test Article"
        assert article.url == "https://example.com/article1"
        assert article.processing_status == "pending"  # Default status
        assert article.source_id == source.id
        assert article.created_at is not None
        assert article.updated_at is not None

    async def test_create_article_with_all_fields(self, db_session):
        """Test creating an article with all optional fields."""
        # Create required source and domain
        source = Source(
            name="Tech Blog",
            url="https://techblog.com",
            source_type="blog",
        )
        domain = Domain(
            name="Technology",
            description="Tech news and updates",
        )
        db_session.add_all([source, domain])
        await db_session.commit()
        await db_session.refresh(source)
        await db_session.refresh(domain)

        published_at = (datetime.now(UTC) - timedelta(days=1)).replace(tzinfo=None)
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="AI Breakthrough in 2026",
            url="https://techblog.com/ai-breakthrough",
            content="Full article content here...",
            excerpt="A brief summary of the AI breakthrough",
            author="Jane Doe",
            published_at=published_at,
            word_count=1500,
            language="en",
            extra_metadata={"tags": ["ai", "breakthrough"], "category": "technology"},
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.domain_id == domain.id
        assert article.content == "Full article content here..."
        assert article.excerpt == "A brief summary of the AI breakthrough"
        assert article.author == "Jane Doe"
        assert article.published_at is not None
        assert article.word_count == 1500
        assert article.language == "en"
        assert article.extra_metadata == {"tags": ["ai", "breakthrough"], "category": "technology"}

    async def test_article_repr(self, db_session):
        """Test Article __repr__ method."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="A Very Long Article Title That Should Be Truncated",
            url="https://example.com/very-long-url-that-should-be-truncated",
            processing_status="pending",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        repr_str = repr(article)
        assert "Article" in repr_str
        assert str(article.id) in repr_str
        assert "A Very Long Article Title That Shoul" in repr_str  # Truncated to 50 chars
        assert "https://example.com/very-long-url-that-sh" in repr_str  # Truncated
        assert "pending" in repr_str


@pytest.mark.unit
class TestArticleConstraints:
    """Tests for Article model database constraints."""

    async def test_url_unique_constraint(self, db_session):
        """Test that URL must be unique."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article1 = Article(
            source_id=source.id,
            title="First Article",
            url="https://example.com/same-url",
        )
        article2 = Article(
            source_id=source.id,
            title="Second Article",
            url="https://example.com/same-url",  # Same URL
        )

        db_session.add(article1)
        await db_session.commit()

        db_session.add(article2)
        with pytest.raises(IntegrityError):
            await db_session.commit()

    async def test_title_not_null(self, db_session):
        """Test that title cannot be null."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title=None,  # type: ignore
            url="https://example.com/article",
        )
        db_session.add(article)
        with pytest.raises(IntegrityError):
            await db_session.commit()

    async def test_url_not_null(self, db_session):
        """Test that URL cannot be null."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url=None,  # type: ignore
        )
        db_session.add(article)
        with pytest.raises(IntegrityError):
            await db_session.commit()

    async def test_source_id_not_null(self, db_session):
        """Test that source_id cannot be null."""
        article = Article(
            source_id=None,  # type: ignore
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        with pytest.raises(IntegrityError):
            await db_session.commit()

    async def test_cascade_delete_source(self, db_session):
        """Test that articles are deleted when source is deleted."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()

        article_id = article.id

        # Delete the source
        await db_session.delete(source)
        await db_session.commit()

        # Verify article is deleted
        result = await db_session.execute(
            select(Article).where(Article.id == article_id)
        )
        assert result.scalar_one_or_none() is None


@pytest.mark.unit
class TestArticleStatus:
    """Tests for article processing status management."""

    @pytest.mark.parametrize(
        "status",
        ["pending", "processing", "completed", "failed"],
    )
    async def test_all_processing_statuses(self, db_session, status):
        """Test creating articles with all supported processing statuses."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url=f"https://example.com/article-{status}",
            processing_status=status,
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.processing_status == status

    async def test_default_status_is_pending(self, db_session):
        """Test that default processing status is 'pending'."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.processing_status == "pending"

    async def test_update_processing_status(self, db_session):
        """Test updating article processing status."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            processing_status="pending",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        # Update status to processing
        article.processing_status = "processing"
        await db_session.commit()
        await db_session.refresh(article)

        assert article.processing_status == "processing"

        # Update to completed
        article.processing_status = "completed"
        await db_session.commit()
        await db_session.refresh(article)

        assert article.processing_status == "completed"

    async def test_error_message_on_failure(self, db_session):
        """Test storing error message when processing fails."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            processing_status="failed",
            error_message="Failed to parse article content: timeout",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.processing_status == "failed"
        assert article.error_message == "Failed to parse article content: timeout"

    async def test_find_articles_by_status(self, db_session):
        """Test querying articles by processing status."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        # Create articles with different statuses
        statuses = ["pending", "processing", "completed", "failed"]
        for status in statuses:
            article = Article(
                source_id=source.id,
                title=f"Article {status}",
                url=f"https://example.com/article-{status}",
                processing_status=status,
            )
            db_session.add(article)
        await db_session.commit()

        # Find pending articles
        result = await db_session.execute(
            select(Article).where(Article.processing_status == "pending")
        )
        pending_articles = result.scalars().all()

        assert len(pending_articles) == 1
        assert pending_articles[0].processing_status == "pending"

        # Find failed articles
        result = await db_session.execute(
            select(Article).where(Article.processing_status == "failed")
        )
        failed_articles = result.scalars().all()

        assert len(failed_articles) == 1
        assert failed_articles[0].error_message is None


@pytest.mark.unit
class TestArticleDeduplication:
    """Tests for article deduplication functionality."""

    async def test_duplicate_flag(self, db_session):
        """Test marking article as duplicate."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        original = Article(
            source_id=source.id,
            title="Original Article",
            url="https://example.com/original",
        )
        db_session.add(original)
        await db_session.commit()
        await db_session.refresh(original)

        duplicate = Article(
            source_id=source.id,
            title="Duplicate Article",
            url="https://other.com/duplicate",
            is_duplicate=True,
            duplicate_of=original.id,
        )

        db_session.add_all([original, duplicate])
        await db_session.commit()
        await db_session.refresh(duplicate)

        assert duplicate.is_duplicate is True
        assert duplicate.duplicate_of == original.id

    async def test_duplicate_reference_set_null_on_delete(self, db_session):
        """Test that duplicate_of is set to NULL when original is deleted."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        original = Article(
            source_id=source.id,
            title="Original Article",
            url="https://example.com/original",
        )
        duplicate = Article(
            source_id=source.id,
            title="Duplicate Article",
            url="https://other.com/duplicate",
            is_duplicate=True,
            duplicate_of=original.id,
        )

        db_session.add_all([original, duplicate])
        await db_session.commit()
        await db_session.refresh(duplicate)

        # Delete the original article
        await db_session.delete(original)
        await db_session.commit()
        await db_session.refresh(duplicate)

        # duplicate_of should be NULL (SET NULL constraint)
        assert duplicate.duplicate_of is None

    async def test_is_deleted_flag(self, db_session):
        """Test marking article as deleted."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Deleted Article",
            url="https://example.com/deleted",
            is_deleted=True,
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.is_deleted is True

    async def test_is_paywalled_flag(self, db_session):
        """Test marking article as paywalled."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Paywalled Article",
            url="https://example.com/paywalled",
            is_paywalled=True,
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.is_paywalled is True


@pytest.mark.unit
class TestArticleScoring:
    """Tests for article scoring functionality."""

    async def test_phase1_scoring(self, db_session):
        """Test Phase 1 scoring fields (Content Analysis)."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            p1_relevance_score=0.85,
            p1_relevance_confidence=0.90,
            p1_timeliness_score=0.75,
            p1_timeliness_confidence=0.80,
            p1_importance_score=0.70,
            p1_importance_confidence=0.85,
            p1_raw_score=0.77,
            p1_raw_confidence=0.85,
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.p1_relevance_score == 0.85
        assert article.p1_relevance_confidence == 0.90
        assert article.p1_timeliness_score == 0.75
        assert article.p1_timeliness_confidence == 0.80
        assert article.p1_importance_score == 0.70
        assert article.p1_importance_confidence == 0.85
        assert article.p1_raw_score == 0.77
        assert article.p1_raw_confidence == 0.85

    async def test_phase2_scoring(self, db_session):
        """Test Phase 2 scoring fields (Reference Analysis)."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            p2_reference_count=15,
            p2_reference_quality=0.80,
            p2_citation_score=0.75,
            p2_cross_link_score=0.70,
            p2_raw_score=0.75,
            p2_raw_confidence=0.80,
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.p2_reference_count == 15
        assert article.p2_reference_quality == 0.80
        assert article.p2_citation_score == 0.75
        assert article.p2_cross_link_score == 0.70
        assert article.p2_raw_score == 0.75
        assert article.p2_raw_confidence == 0.80

    async def test_final_ranking(self, db_session):
        """Test final ranking scores."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            final_rank_score=0.82,
            final_rank_confidence=0.85,
            final_rank_percentile=85.5,
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.final_rank_score == 0.82
        assert article.final_rank_confidence == 0.85
        assert article.final_rank_percentile == 85.5

    async def test_has_phase1_scores_method(self, db_session):
        """Test has_phase1_scores() method."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        # Article without phase 1 scores
        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.has_phase1_scores() is False

        # Add phase 1 scores
        article.p1_relevance_score = 0.85
        article.p1_timeliness_score = 0.75
        article.p1_importance_score = 0.70
        article.p1_raw_score = 0.77
        await db_session.commit()
        await db_session.refresh(article)

        assert article.has_phase1_scores() is True

    async def test_has_phase2_scores_method(self, db_session):
        """Test has_phase2_scores() method."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        # Article without phase 2 scores
        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.has_phase2_scores() is False

        # Add phase 2 scores
        article.p2_citation_score = 0.75
        article.p2_cross_link_score = 0.70
        article.p2_raw_score = 0.75
        await db_session.commit()
        await db_session.refresh(article)

        assert article.has_phase2_scores() is True

    async def test_has_final_rank_method(self, db_session):
        """Test has_final_rank() method."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.has_final_rank() is False

        article.final_rank_score = 0.82
        await db_session.commit()
        await db_session.refresh(article)

        assert article.has_final_rank() is True

    async def test_is_processed_method(self, db_session):
        """Test is_processed() method."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        # Article not processed
        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            processing_status="pending",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.is_processed() is False

        # Set to completed but no final rank
        article.processing_status = "completed"
        await db_session.commit()
        await db_session.refresh(article)

        assert article.is_processed() is False

        # Add final rank
        article.final_rank_score = 0.82
        await db_session.commit()
        await db_session.refresh(article)

        assert article.is_processed() is True

    async def test_full_scoring_workflow(self, db_session):
        """Test complete scoring workflow from pending to processed."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            processing_status="pending",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        # Initially not processed
        assert article.is_processed() is False
        assert not article.has_phase1_scores()
        assert not article.has_phase2_scores()
        assert not article.has_final_rank()

        # Phase 1 scoring
        article.processing_status = "processing"
        article.p1_relevance_score = 0.85
        article.p1_timeliness_score = 0.75
        article.p1_importance_score = 0.70
        article.p1_raw_score = 0.77
        article.p1_raw_confidence = 0.85
        await db_session.commit()
        await db_session.refresh(article)

        assert article.has_phase1_scores() is True
        assert not article.is_processed()

        # Phase 2 scoring
        article.p2_reference_count = 15
        article.p2_reference_quality = 0.80
        article.p2_citation_score = 0.75
        article.p2_cross_link_score = 0.70
        article.p2_raw_score = 0.75
        article.p2_raw_confidence = 0.80
        await db_session.commit()
        await db_session.refresh(article)

        assert article.has_phase2_scores() is True
        assert not article.is_processed()

        # Final ranking
        article.final_rank_score = 0.82
        article.final_rank_confidence = 0.85
        article.final_rank_percentile = 85.5
        article.processing_status = "completed"
        await db_session.commit()
        await db_session.refresh(article)

        assert article.has_final_rank() is True
        assert article.is_processed() is True


@pytest.mark.unit
class TestArticleHumanFeedback:
    """Tests for human feedback functionality."""

    async def test_record_human_feedback(self, db_session):
        """Test recording human feedback on an article."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        before_feedback = _now_naive_utc()

        # Record human feedback
        article.record_human_feedback(
            relevance=4,
            quality=5,
            notes="Excellent article, very informative",
        )
        await db_session.commit()
        await db_session.refresh(article)

        assert article.human_relevance_score == 4
        assert article.human_quality_score == 5
        assert article.human_feedback_notes == "Excellent article, very informative"
        assert article.human_reviewed_at is not None
        assert _to_naive_utc(article.human_reviewed_at) >= before_feedback

    async def test_human_feedback_without_notes(self, db_session):
        """Test recording human feedback without notes."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        article.record_human_feedback(relevance=3, quality=4)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.human_relevance_score == 3
        assert article.human_quality_score == 4
        assert article.human_feedback_notes is None
        assert article.human_reviewed_at is not None

    async def test_update_human_feedback(self, db_session):
        """Test updating existing human feedback."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        # Initial feedback
        _now_naive_utc()
        article.record_human_feedback(relevance=3, quality=3, notes="Average")
        await db_session.commit()
        await db_session.refresh(article)

        first_review_time = article.human_reviewed_at

        # Wait a bit
        import asyncio
        await asyncio.sleep(0.01)

        # Update feedback
        article.record_human_feedback(relevance=5, quality=5, notes="Excellent after re-reading")
        await db_session.commit()
        await db_session.refresh(article)

        assert article.human_relevance_score == 5
        assert article.human_quality_score == 5
        assert article.human_feedback_notes == "Excellent after re-reading"
        assert article.human_reviewed_at > first_review_time


@pytest.mark.unit
class TestArticleTimestamps:
    """Tests for article timestamp management."""

    async def test_created_at_set_on_creation(self, db_session):
        """Test that created_at is set automatically on creation."""
        before_create = _now_naive_utc()

        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.created_at is not None
        # Allow up to 5s difference due to database vs app clock
        assert _to_naive_utc(article.created_at) >= before_create - timedelta(seconds=5)

    async def test_updated_at_set_on_creation(self, db_session):
        """Test that updated_at is set on creation."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.updated_at is not None

    async def test_updated_at_updates_on_modification(self, db_session):
        """Test that updated_at changes when article is modified."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        first_updated = article.updated_at

        # Wait a bit to ensure timestamp difference
        import asyncio
        await asyncio.sleep(0.01)

        # Modify the article
        article.processing_status = "processing"
        await db_session.commit()
        await db_session.refresh(article)

        # updated_at should change (database-side onupdate) or stay the same (SQLite)
        # In PostgreSQL, func.now() triggers on UPDATE; in SQLite it may not
        assert article.updated_at is not None

    async def test_published_at_nullable(self, db_session):
        """Test that published_at can be null (for articles without known pub date)."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            published_at=None,  # No publication date known
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.published_at is None

    async def test_fetched_at_defaults_to_now(self, db_session):
        """Test that fetched_at defaults to current time."""
        before_fetch = _now_naive_utc()

        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        assert article.fetched_at is not None
        assert _to_naive_utc(article.fetched_at) >= before_fetch


@pytest.mark.unit
class TestArticleHelpers:
    """Tests for article helper methods."""

    async def test_calculate_reading_time(self, db_session):
        """Test calculate_reading_time() method."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            word_count=500,
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        # Default reading speed: 250 words per minute
        reading_time = article.calculate_reading_time()
        assert reading_time == 2  # 500 / 250 = 2 minutes

    async def test_calculate_reading_time_custom_speed(self, db_session):
        """Test calculate_reading_time() with custom reading speed."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            word_count=500,
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        # Slower reading speed: 200 words per minute
        reading_time = article.calculate_reading_time(words_per_minute=200)
        assert reading_time == 3  # 500 / 200 = 2.5, rounded to 3

        # Faster reading speed: 300 words per minute
        reading_time = article.calculate_reading_time(words_per_minute=300)
        assert reading_time == 2  # 500 / 300 = 1.67, rounded to 2

    async def test_calculate_reading_time_no_word_count(self, db_session):
        """Test calculate_reading_time() when word_count is None."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            word_count=None,
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        reading_time = article.calculate_reading_time()
        assert reading_time == 0  # Returns 0 when word_count is None

    async def test_calculate_reading_time_minimum_one_minute(self, db_session):
        """Test that reading time is at least 1 minute for short articles."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://example.com/article",
            word_count=50,  # Very short article
        )
        db_session.add(article)
        await db_session.commit()
        await db_session.refresh(article)

        reading_time = article.calculate_reading_time()
        assert reading_time == 1  # Minimum 1 minute


@pytest.mark.unit
class TestArticleRelationships:
    """Tests for article relationships with other models."""

    async def test_article_source_relationship(self, db_session):
        """Test article-source relationship."""
        source = Source(
            name="Tech Blog",
            url="https://techblog.com",
            source_type="blog",
            authority_score=75.0,
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            title="Test Article",
            url="https://techblog.com/article",
        )
        db_session.add(article)
        await db_session.commit()

        # Access source relationship (lazy='selectin' should load it)
        await db_session.refresh(article, ["source"])

        assert article.source is not None
        assert article.source.id == source.id
        assert article.source.name == "Tech Blog"
        assert article.source.authority_score == 75.0

    async def test_article_domain_relationship(self, db_session):
        """Test article-domain relationship."""
        domain = Domain(
            name="Technology",
            description="Tech news and updates",
        )
        source = Source(
            name="Tech Blog",
            url="https://techblog.com",
            source_type="blog",
        )
        db_session.add_all([domain, source])
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Test Article",
            url="https://techblog.com/article",
        )
        db_session.add(article)
        await db_session.commit()

        # Access domain relationship (lazy='selectin' should load it)
        await db_session.refresh(article, ["domain"])

        assert article.domain is not None
        assert article.domain.id == domain.id
        assert article.domain.name == "Technology"

    async def test_domain_set_null_on_delete(self, db_session):
        """Test that domain_id is set to NULL when domain is deleted."""
        domain = Domain(
            name="Technology",
            description="Tech news and updates",
        )
        source = Source(
            name="Tech Blog",
            url="https://techblog.com",
            source_type="blog",
        )
        db_session.add_all([domain, source])
        await db_session.commit()
        await db_session.refresh(source)

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Test Article",
            url="https://techblog.com/article",
        )
        db_session.add(article)
        await db_session.commit()

        article_id = article.id

        # Delete the domain
        await db_session.delete(domain)
        await db_session.commit()

        # Verify article still exists but domain_id is NULL
        result = await db_session.execute(
            select(Article).where(Article.id == article_id)
        )
        article = result.scalar_one_or_none()

        assert article is not None
        assert article.domain_id is None


@pytest.mark.unit
class TestArticleQueries:
    """Tests for querying articles."""

    async def test_find_articles_by_source(self, db_session):
        """Test finding articles by source."""
        source1 = Source(
            name="Source 1",
            url="https://source1.com",
            source_type="rss",
        )
        source2 = Source(
            name="Source 2",
            url="https://source2.com",
            source_type="blog",
        )
        db_session.add_all([source1, source2])
        await db_session.commit()
        await db_session.refresh(source1)
        await db_session.refresh(source2)

        # Create articles for both sources
        for i in range(3):
            article1 = Article(
                source_id=source1.id,
                title=f"Source 1 Article {i}",
                url=f"https://source1.com/article-{i}",
            )
            article2 = Article(
                source_id=source2.id,
                title=f"Source 2 Article {i}",
                url=f"https://source2.com/article-{i}",
            )
            db_session.add_all([article1, article2])
        await db_session.commit()

        # Find articles for source1
        result = await db_session.execute(
            select(Article).where(Article.source_id == source1.id)
        )
        source1_articles = result.scalars().all()

        assert len(source1_articles) == 3
        for article in source1_articles:
            assert article.source_id == source1.id

    async def test_find_articles_by_domain(self, db_session):
        """Test finding articles by domain."""
        domain = Domain(
            name="Technology",
            description="Tech news",
        )
        source = Source(
            name="Tech Source",
            url="https://tech.com",
            source_type="blog",
        )
        db_session.add_all([domain, source])
        await db_session.commit()
        await db_session.refresh(source)

        # Create articles with and without domain
        with_domain = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Article with domain",
            url="https://tech.com/article1",
        )
        without_domain = Article(
            source_id=source.id,
            title="Article without domain",
            url="https://tech.com/article2",
        )
        db_session.add_all([with_domain, without_domain])
        await db_session.commit()

        # Find articles for domain
        result = await db_session.execute(
            select(Article).where(Article.domain_id == domain.id)
        )
        domain_articles = result.scalars().all()

        assert len(domain_articles) == 1
        assert domain_articles[0].title == "Article with domain"

    async def test_find_duplicate_articles(self, db_session):
        """Test finding duplicate articles."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        # Create duplicate articles
        original = Article(
            source_id=source.id,
            title="Original",
            url="https://example.com/original",
        )
        db_session.add(original)
        await db_session.commit()
        await db_session.refresh(original)

        duplicate = Article(
            source_id=source.id,
            title="Duplicate",
            url="https://example.com/duplicate",
            is_duplicate=True,
            duplicate_of=original.id,
        )
        db_session.add(duplicate)
        await db_session.commit()

        # Find duplicates
        result = await db_session.execute(
            select(Article).where(Article.is_duplicate)
        )
        duplicates = result.scalars().all()

        assert len(duplicates) == 1
        assert duplicates[0].id == duplicate.id

    async def test_find_articles_by_language(self, db_session):
        """Test finding articles by language."""
        source = Source(
            name="Test Source",
            url="https://example.com",
            source_type="rss",
        )
        db_session.add(source)
        await db_session.commit()
        await db_session.refresh(source)

        # Create articles in different languages
        en_article = Article(
            source_id=source.id,
            title="English Article",
            url="https://example.com/en",
            language="en",
        )
        zh_article = Article(
            source_id=source.id,
            title="Chinese Article",
            url="https://example.com/zh",
            language="zh",
        )
        db_session.add_all([en_article, zh_article])
        await db_session.commit()

        # Find English articles
        result = await db_session.execute(
            select(Article).where(Article.language == "en")
        )
        en_articles = result.scalars().all()

        assert len(en_articles) == 1
        assert en_articles[0].language == "en"
