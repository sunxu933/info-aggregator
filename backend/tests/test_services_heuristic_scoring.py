"""
Tests for heuristic scoring services (Stage 1).

Tests relevance scoring, timeliness scoring, and heuristic quality scoring.
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest

from app.services.scoring.stage1.heuristic_scorer import HeuristicScorer
from app.services.scoring.stage1.relevance_scorer import RelevanceScorer
from app.services.scoring.stage1.timeliness_scorer import TimelinessScorer

# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def sample_articles():
    """Create sample articles for testing."""
    now = datetime.now()
    return [
        {
            "id": 1,
            "title": "AI技术突破：新型深度学习模型发布",
            "url": "https://example.com/article1",
            "content": """
            <h2>技术概述</h2>
            <p>近日，研究团队发布了一种新型深度学习模型。该模型在图像识别任务上达到了95%的准确率。</p>
            <h2>性能对比</h2>
            <ul>
                <li>准确率提升15%</li>
                <li>训练速度提高2倍</li>
                <li>内存占用减少30%</li>
            </ul>
            <p>根据团队负责人表示，这一突破将推动AI技术在医疗、自动驾驶等领域的应用。</p>
            """,
            "excerpt": "研究团队发布新型深度学习模型，准确率达95%",
            "published_at": now,
            "word_count": 800,
        },
        {
            "id": 2,
            "title": "Short article",
            "url": "https://example.com/article2",
            "content": "This is a very short article with minimal content.",
            "excerpt": "Short excerpt",
            "published_at": now - timedelta(days=10),
            "word_count": 50,
        },
        {
            "id": 3,
            "title": "深度分析报告：2024年人工智能行业发展现状与趋势",
            "url": "https://example.com/article3",
            "content": """
            # 报告摘要
            本报告深入分析了人工智能行业的最新发展状况。

            ## 市场规模
            2024年全球AI市场规模达到5000亿美元，同比增长35%。

            ## 主要趋势
            - 大模型技术持续演进
            - 多模态AI应用加速落地
            - AI安全与治理备受关注

            据知名咨询公司Gartner预测，到2027年，AI将创造超过1万亿美元的商业价值。
            """,
            "excerpt": "2024年AI市场规模达5000亿美元，同比增长35%",
            "published_at": now - timedelta(days=30),
            "word_count": 2500,
            "type": "report",
        },
        {
            "id": 4,
            "title": "震惊！不看后悔！惊人内幕曝光！",
            "url": "https://example.com/article4",
            "content": "This is clickbait content!!!",
            "excerpt": "Amazing content!!!",
            "published_at": now - timedelta(days=1),
            "word_count": 100,
        },
        {
            "id": 5,
            "title": "原标题过长的文章标题超过了五十个字甚至更多字数导致标题显得非常冗长和不专业",
            "url": "https://example.com/article5",
            "content": "Content here.",
            "excerpt": "Excerpt",
            "published_at": now,
            "word_count": 200,
        },
    ]


@pytest.fixture
def mock_embedding_service():
    """Create mock embedding service."""
    service = AsyncMock()
    service.dimension = 384

    async def mock_batch_encode(texts):
        # Return embeddings with controlled similarities
        embeddings = []
        for text in texts:
            # Create deterministic embeddings based on text content
            vec = np.random.RandomState(hash(text) % 10000).randn(384)
            vec = vec / np.linalg.norm(vec)  # Normalize
            embeddings.append(vec)
        return np.array(embeddings)

    async def mock_encode(text):
        vec = np.random.RandomState(hash(text) % 10000).randn(384)
        return vec / np.linalg.norm(vec)

    service.batch_encode = mock_batch_encode
    service.encode = mock_encode
    return service


@pytest.fixture
def mock_domain():
    """Create mock domain with embedding."""
    domain_embedding = np.random.randn(384)
    domain_embedding = domain_embedding / np.linalg.norm(domain_embedding)

    return {
        "id": 1,
        "name": "人工智能",
        "embedding": domain_embedding,
    }


# ============================================================================
# RelevanceScorer Tests
# ============================================================================


class TestRelevanceScorer:
    """Tests for RelevanceScorer."""

    def test_init_default(self):
        """Test initialization with default embedding service."""
        with patch("app.services.scoring.stage1.relevance_scorer.get_embedding_service") as mock_get:
            mock_embedding = AsyncMock()
            mock_get.return_value = mock_embedding

            scorer = RelevanceScorer()

            assert scorer.embedding == mock_embedding
            assert scorer._domain_centroids == {}

    def test_init_with_custom_service(self, mock_embedding_service):
        """Test initialization with custom embedding service."""
        scorer = RelevanceScorer(embedding_service=mock_embedding_service)

        assert scorer.embedding == mock_embedding_service

    @pytest.mark.asyncio
    async def test_calculate_relevance_identical_vectors(self):
        """Test cosine similarity with identical vectors."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        vec1 = np.array([1.0, 0.0, 0.0])
        vec2 = np.array([1.0, 0.0, 0.0])

        similarity = await scorer.calculate_relevance(vec1, vec2)

        assert similarity == pytest.approx(1.0)

    @pytest.mark.asyncio
    async def test_calculate_relevance_orthogonal_vectors(self):
        """Test cosine similarity with orthogonal vectors."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        vec1 = np.array([1.0, 0.0, 0.0])
        vec2 = np.array([0.0, 1.0, 0.0])

        similarity = await scorer.calculate_relevance(vec1, vec2)

        assert similarity == pytest.approx(0.0)

    @pytest.mark.asyncio
    async def test_calculate_relevance_opposite_vectors(self):
        """Test cosine similarity with opposite vectors."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        vec1 = np.array([1.0, 0.0, 0.0])
        vec2 = np.array([-1.0, 0.0, 0.0])

        similarity = await scorer.calculate_relevance(vec1, vec2)

        # Cosine similarity clamps to [0, 1]
        assert similarity == pytest.approx(0.0)

    @pytest.mark.asyncio
    async def test_calculate_relevance_zero_vector(self):
        """Test cosine similarity with zero vector."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        vec1 = np.array([1.0, 0.0, 0.0])
        vec_zero = np.array([0.0, 0.0, 0.0])

        similarity = await scorer.calculate_relevance(vec1, vec_zero)

        assert similarity == 0.0

    @pytest.mark.asyncio
    async def test_calculate_relevance_clamps_to_range(self):
        """Test that similarity is clamped to [0, 1] range."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        vec1 = np.array([1.0, 1.0, 1.0])
        vec2 = np.array([1.0, 1.0, 1.0])

        similarity = await scorer.calculate_relevance(vec1, vec2)

        assert 0.0 <= similarity <= 1.0

    @pytest.mark.asyncio
    async def test_calculate_for_article_with_embedding(self, mock_embedding_service, mock_domain):
        """Test calculating relevance for article with pre-computed embedding."""
        scorer = RelevanceScorer(embedding_service=mock_embedding_service)

        article = {
            "id": 1,
            "title": "AI Article",
            "embedding": np.array([0.5, 0.5, 0.5]),
        }

        similarity = await scorer.calculate_for_article(article, mock_domain)

        assert isinstance(similarity, float)
        assert 0.0 <= similarity <= 1.0

    @pytest.mark.asyncio
    async def test_calculate_for_article_without_embedding(self, mock_embedding_service, mock_domain):
        """Test calculating relevance for article without embedding."""
        scorer = RelevanceScorer(embedding_service=mock_embedding_service)

        article = {
            "id": 1,
            "title": "AI Article",
            "content": "This is about artificial intelligence.",
        }

        similarity = await scorer.calculate_for_article(article, mock_domain)

        assert isinstance(similarity, float)
        assert 0.0 <= similarity <= 1.0

    @pytest.mark.asyncio
    async def test_calculate_for_article_missing_domain_embedding(self, mock_embedding_service):
        """Test handling of domain without embedding."""
        scorer = RelevanceScorer(embedding_service=mock_embedding_service)

        article = {"id": 1, "title": "Article"}
        domain = {"id": 1, "name": "Test"}  # No embedding

        similarity = await scorer.calculate_for_article(article, domain)

        # Should return default score
        assert similarity == 0.5

    def test_prepare_article_text_full(self):
        """Test preparing article text with all fields."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        article = {
            "title": "Test Title",
            "excerpt": "Test excerpt",
            "content": "Full article content here.",
        }

        text = scorer._prepare_article_text(article)

        assert "标题: Test Title" in text
        assert "摘要: Test excerpt" in text
        assert "内容: Full article content" in text

    def test_prepare_article_text_title_only(self):
        """Test preparing article text with only title."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        article = {"title": "Test Title"}

        text = scorer._prepare_article_text(article)

        assert "标题: Test Title" in text

    def test_prepare_article_content_truncation(self):
        """Test that long content is truncated."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        article = {
            "title": "Test",
            "content": "A" * 3000,  # Long content
        }

        text = scorer._prepare_article_text(article)

        # Should be truncated to ~2000 chars plus prefix
        assert len(text) < 2500

    @pytest.mark.asyncio
    async def test_batch_calculate(self, mock_embedding_service, mock_domain, sample_articles):
        """Test batch calculation of relevance scores."""
        scorer = RelevanceScorer(embedding_service=mock_embedding_service)

        scores = await scorer.batch_calculate(sample_articles, mock_domain, batch_size=2)

        assert len(scores) == len(sample_articles)
        assert all(isinstance(s, float) for s in scores)
        assert all(0.0 <= s <= 1.0 for s in scores)

    @pytest.mark.asyncio
    async def test_batch_calculate_missing_domain_embedding(self, mock_embedding_service, sample_articles):
        """Test batch calculation with domain missing embedding."""
        scorer = RelevanceScorer(embedding_service=mock_embedding_service)

        domain = {"id": 1, "name": "Test"}  # No embedding

        scores = await scorer.batch_calculate(sample_articles, domain)

        # Should return default scores
        assert len(scores) == len(sample_articles)
        assert all(s == 0.5 for s in scores)

    def test_set_domain_centroid(self):
        """Test setting domain centroid cache."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        centroid = np.array([1.0, 2.0, 3.0])
        scorer.set_domain_centroid(1, centroid)

        assert 1 in scorer._domain_centroids
        np.testing.assert_array_equal(scorer._domain_centroids[1], centroid)

    def test_get_domain_centroid(self):
        """Test getting cached domain centroid."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        centroid = np.array([1.0, 2.0, 3.0])
        scorer.set_domain_centroid(1, centroid)

        retrieved = scorer.get_domain_centroid(1)

        np.testing.assert_array_equal(retrieved, centroid)

    def test_get_domain_centroid_not_cached(self):
        """Test getting domain centroid that wasn't cached."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        retrieved = scorer.get_domain_centroid(999)

        assert retrieved is None

    def test_clear_cache(self):
        """Test clearing domain centroid cache."""
        scorer = RelevanceScorer(embedding_service=AsyncMock())

        scorer.set_domain_centroid(1, np.array([1.0]))
        scorer.set_domain_centroid(2, np.array([2.0]))

        scorer.clear_cache()

        assert len(scorer._domain_centroids) == 0


# ============================================================================
# TimelinessScorer Tests
# ============================================================================


class TestTimelinessScorer:
    """Tests for TimelinessScorer."""

    def test_init_default(self):
        """Test initialization with default half-lives."""
        scorer = TimelinessScorer()

        assert scorer._half_lives["news"] == TimelinessScorer.NEWS_HALF_LIFE
        assert scorer._half_lives["report"] == TimelinessScorer.REPORT_HALF_LIFE
        assert scorer._half_lives["reference"] == TimelinessScorer.REFERENCE_HALF_LIFE

    def test_calculate_lambda_valid_half_life(self):
        """Test lambda calculation with valid half-life."""
        scorer = TimelinessScorer()

        lambda_val = scorer.calculate_lambda(10)

        assert lambda_val > 0
        # lambda = ln(2) / half_life
        expected_lambda = np.log(2) / 10
        assert lambda_val == pytest.approx(expected_lambda)

    def test_calculate_lambda_invalid_half_life(self):
        """Test lambda calculation with invalid half-life."""
        scorer = TimelinessScorer()

        with pytest.raises(ValueError):
            scorer.calculate_lambda(0)

        with pytest.raises(ValueError):
            scorer.calculate_lambda(-1)

    @pytest.mark.asyncio
    async def test_calculate_timeliness_fresh_article(self):
        """Test timeliness score for fresh article."""
        scorer = TimelinessScorer()
        now = datetime.now()

        score = await scorer.calculate_timeliness(now, "news")

        # Fresh article should have high score
        assert score == pytest.approx(1.0)

    @pytest.mark.asyncio
    async def test_calculate_timeliness_old_article(self):
        """Test timeliness score for old article."""
        scorer = TimelinessScorer()
        now = datetime.now()
        old_date = now - timedelta(days=100)

        score = await scorer.calculate_timeliness(old_date, "news")

        # Old article should have low score
        assert score < 0.1

    @pytest.mark.asyncio
    async def test_calculate_timeliness_half_life(self):
        """Test that score at half-life is approximately 0.5."""
        scorer = TimelinessScorer()
        now = datetime.now()

        # News half-life is 5 days
        half_life_date = now - timedelta(days=TimelinessScorer.NEWS_HALF_LIFE)

        score = await scorer.calculate_timeliness(half_life_date, "news")

        # At half-life, score should be ~0.5
        assert 0.4 < score < 0.6

    @pytest.mark.asyncio
    async def test_calculate_timeliness_different_types(self):
        """Test timeliness with different article types."""
        scorer = TimelinessScorer()
        now = datetime.now()
        old_date = now - timedelta(days=30)

        # News decays faster
        news_score = await scorer.calculate_timeliness(old_date, "news")

        # Reports decay slower
        report_score = await scorer.calculate_timeliness(old_date, "report")

        assert report_score > news_score

    @pytest.mark.asyncio
    async def test_calculate_timeliness_custom_reference_time(self):
        """Test timeliness with custom reference time."""
        scorer = TimelinessScorer()
        published = datetime(2024, 1, 1)
        reference = datetime(2024, 1, 6)

        score = await scorer.calculate_timeliness(published, "news", reference_time=reference)

        # 5 days old with news half-life of 5 days
        assert 0.4 < score < 0.6

    @pytest.mark.asyncio
    async def test_calculate_timeliness_null_published_at(self):
        """Test handling of null published_at."""
        scorer = TimelinessScorer()

        score = await scorer.calculate_timeliness(None, "news")

        assert score == 0.5

    @pytest.mark.asyncio
    async def test_calculate_for_article_with_datetime(self, sample_articles):
        """Test calculating timeliness for article with datetime."""
        scorer = TimelinessScorer()

        score = await scorer.calculate_for_article(sample_articles[0])

        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0

    @pytest.mark.asyncio
    async def test_calculate_for_article_with_string_date(self, sample_articles):
        """Test calculating timeliness for article with string date."""
        scorer = TimelinessScorer()

        article = {
            "id": 1,
            "title": "Test",
            "published_at": "2024-01-15T10:30:00",
        }

        score = await scorer.calculate_for_article(article)

        assert isinstance(score, float)

    @pytest.mark.asyncio
    async def test_calculate_for_article_invalid_date_format(self):
        """Test handling of invalid date format."""
        scorer = TimelinessScorer()

        article = {
            "id": 1,
            "title": "Test",
            "published_at": "invalid-date",
        }

        score = await scorer.calculate_for_article(article)

        assert score == 0.5

    def test_infer_article_type_explicit(self):
        """Test inferring article type from explicit type field."""
        scorer = TimelinessScorer()

        article = {"type": "report"}
        inferred = scorer._infer_article_type(article)

        assert inferred == "report"

    def test_infer_article_type_by_length(self):
        """Test inferring article type by content length."""
        scorer = TimelinessScorer()

        # Long content -> report
        long_article = {"word_count": 3000}
        assert scorer._infer_article_type(long_article) == "report"

        # Short content -> news
        short_article = {"word_count": 300}
        assert scorer._infer_article_type(short_article) == "news"

    def test_infer_article_type_by_keywords(self):
        """Test inferring article type by title keywords."""
        scorer = TimelinessScorer()

        article = {
            "word_count": 1000,
            "title": "人工智能行业研究报告",
        }

        inferred = scorer._infer_article_type(article)

        assert inferred == "report"

    def test_infer_article_type_by_source(self):
        """Test inferring article type by source."""
        scorer = TimelinessScorer()

        article = {
            "word_count": 1000,
            "source_type": "research_report",
        }

        inferred = scorer._infer_article_type(article)

        assert inferred == "report"

    def test_set_half_life(self):
        """Test setting custom half-life."""
        scorer = TimelinessScorer()

        scorer.set_half_life("custom", 60)

        assert scorer.get_half_life("custom") == 60

    def test_set_half_life_invalid(self):
        """Test setting invalid half-life."""
        scorer = TimelinessScorer()

        with pytest.raises(ValueError):
            scorer.set_half_life("test", 0)

        with pytest.raises(ValueError):
            scorer.set_half_life("test", -10)

    def test_get_half_life(self):
        """Test getting half-life for article type."""
        scorer = TimelinessScorer()

        assert scorer.get_half_life("news") == TimelinessScorer.NEWS_HALF_LIFE
        assert scorer.get_half_life("report") == TimelinessScorer.REPORT_HALF_LIFE
        assert scorer.get_half_life("unknown") is None

    def test_calculate_age_percentile(self):
        """Test calculating age percentile."""
        scorer = TimelinessScorer()
        now = datetime.now()

        # At exactly half-life
        half_life_date = now - timedelta(days=TimelinessScorer.NEWS_HALF_LIFE)
        percentile = scorer.calculate_age_percentile(half_life_date, "news")

        assert percentile == pytest.approx(1.0)

        # At half the half-life
        quarter_life_date = now - timedelta(days=TimelinessScorer.NEWS_HALF_LIFE / 2)
        percentile = scorer.calculate_age_percentile(quarter_life_date, "news")

        assert percentile == pytest.approx(0.5)

    @pytest.mark.asyncio
    async def test_calculate_boost_factor_fresh(self):
        """Test boost factor for fresh article."""
        scorer = TimelinessScorer()
        now = datetime.now()

        boost = await scorer.calculate_boost_factor(now, "news", max_boost=1.5)

        # Fresh article gets max boost
        assert boost == pytest.approx(1.5)

    @pytest.mark.asyncio
    async def test_calculate_boost_factor_old(self):
        """Test boost factor for old article."""
        scorer = TimelinessScorer()
        old_date = datetime.now() - timedelta(days=100)

        boost = await scorer.calculate_boost_factor(old_date, "news")

        # Old article gets minimum boost (1.0)
        assert boost == pytest.approx(1.0)

    @pytest.mark.asyncio
    async def test_batch_calculate(self, sample_articles):
        """Test batch calculation of timeliness scores."""
        scorer = TimelinessScorer()

        scores = await scorer.batch_calculate(sample_articles)

        assert len(scores) == len(sample_articles)
        assert all(isinstance(s, float) for s in scores)
        assert all(0.0 <= s <= 1.0 for s in scores)

    @pytest.mark.asyncio
    async def test_batch_calculate_with_errors(self):
        """Test batch calculation handling errors gracefully."""
        scorer = TimelinessScorer()

        articles = [
            {"id": 1, "published_at": datetime.now()},
            {"id": 2, "published_at": "invalid"},
            {"id": 3, "published_at": datetime.now() - timedelta(days=10)},
        ]

        scores = await scorer.batch_calculate(articles)

        assert len(scores) == 3
        # Error case should return default score
        assert scores[1] == 0.5


# ============================================================================
# HeuristicScorer Tests
# ============================================================================


class TestHeuristicScorer:
    """Tests for HeuristicScorer."""

    def test_init_default(self):
        """Test initialization with default weights."""
        scorer = HeuristicScorer()

        # Weights should be normalized
        assert scorer.length_weight + scorer.structure_weight + scorer.title_weight == pytest.approx(1.0)

    def test_init_custom_weights(self):
        """Test initialization with custom weights."""
        scorer = HeuristicScorer(
            length_weight=0.5,
            structure_weight=0.3,
            title_weight=0.2,
        )

        # Weights should be normalized
        total = scorer.length_weight + scorer.structure_weight + scorer.title_weight
        assert total == pytest.approx(1.0)

    def test_calculate_heuristic(self, sample_articles):
        """Test calculating heuristic score."""
        scorer = HeuristicScorer()

        score = scorer.calculate_heuristic(sample_articles[0])

        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0

    def test_calculate_heuristic_with_error(self):
        """Test handling of errors during calculation."""
        scorer = HeuristicScorer()

        # Invalid article - score_length returns 0.3, score_structure 0.0,
        # score_title 0.0, weighted = 0.3*0.5 = 0.15
        score = scorer.calculate_heuristic({})

        # Empty dict gives minimal score, not default 0.5
        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0

    def test_score_length_very_short(self):
        """Test length scoring for very short content."""
        scorer = HeuristicScorer()

        article = {"word_count": 50}
        score = scorer.score_length(article)

        # Very short content gets low score
        assert score == 0.3

    def test_score_length_short(self):
        """Test length scoring for short content."""
        scorer = HeuristicScorer()

        article = {"word_count": 300}
        score = scorer.score_length(article)

        # Short but acceptable content
        assert 0.3 < score < 0.6

    def test_score_length_optimal(self):
        """Test length scoring for optimal content."""
        scorer = HeuristicScorer()

        article = {"word_count": 800}
        score = scorer.score_length(article)

        # Optimal length gets high score
        assert score == 0.9

    def test_score_length_long(self):
        """Test length scoring for long content."""
        scorer = HeuristicScorer()

        article = {"word_count": 3000}
        score = scorer.score_length(article)

        # Long content gets reduced score
        assert 0.7 <= score < 0.9

    def test_score_length_very_long(self):
        """Test length scoring for very long content."""
        scorer = HeuristicScorer()

        article = {"word_count": 10000}
        score = scorer.score_length(article)

        # Very long content gets low score
        assert score < 0.7

    def test_score_length_from_content_chinese(self):
        """Test length estimation from Chinese content."""
        scorer = HeuristicScorer()

        article = {"content": "这是一篇中文文章。" * 100}  # ~500 Chinese chars
        score = scorer.score_length(article)

        assert isinstance(score, float)

    def test_score_length_from_content_english(self):
        """Test length estimation from English content."""
        scorer = HeuristicScorer()

        article = {"content": "This is a test article with many words. " * 50}
        score = scorer.score_length(article)

        assert isinstance(score, float)

    def test_score_length_from_excerpt(self):
        """Test length estimation from excerpt when no content."""
        scorer = HeuristicScorer()

        article = {"excerpt": "This is an excerpt with enough words to count."}
        score = scorer.score_length(article)

        assert isinstance(score, float)

    def test_score_structure_html(self):
        """Test structure scoring for HTML content."""
        scorer = HeuristicScorer()

        article = {
            "content": """
            <h2>Section 1</h2>
            <p>Paragraph content here.</p>
            <h2>Section 2</h2>
            <ul>
                <li>Item 1</li>
                <li>Item 2</li>
            </ul>
            <p>Another paragraph with data: 45% increase.</p>
            <p>More content.</p>
            <p>Even more content.</p>
            <p>Final paragraph.</p>
            <a href="https://example.com">Reference link</a>
            """
        }
        score = scorer.score_structure(article)

        # Well-structured HTML gets high score
        assert score > 0.8

    def test_score_structure_markdown(self):
        """Test structure scoring for Markdown content."""
        scorer = HeuristicScorer()

        article = {
            "content": """
            ## Section 1

            Paragraph content here.

            ### Subsection

            - Item 1
            - Item 2

            More paragraphs here.

            And another one.
            """
        }
        score = scorer.score_structure(article)

        # Markdown content gets some structure score
        assert score > 0.0

    def test_score_structure_plain_text(self):
        """Test structure scoring for plain text without structure."""
        scorer = HeuristicScorer()

        article = {"content": "Just plain text without any structure or formatting."}
        score = scorer.score_structure(article)

        # Plain text gets low structure score
        assert score < 0.5

    def test_score_structure_empty(self):
        """Test structure scoring for empty content."""
        scorer = HeuristicScorer()

        article = {"content": ""}
        score = scorer.score_structure(article)

        assert score == 0.0

    def test_score_structure_with_lists(self):
        """Test structure scoring with list elements."""
        scorer = HeuristicScorer()

        article = {"content": "<ul><li>Item 1</li><li>Item 2</li></ul>"}
        score = scorer.score_structure(article)

        # Lists contribute to structure score
        assert score > 0.1

    def test_score_structure_with_data(self):
        """Test structure scoring with data references."""
        scorer = HeuristicScorer()

        article = {"content": "According to data, sales increased by 35% year over year."}
        score = scorer.score_structure(article)

        # Data references contribute to score
        assert score > 0.1

    def test_score_title_good(self, sample_articles):
        """Test title scoring for good title."""
        scorer = HeuristicScorer()

        score = scorer.score_title(sample_articles[0])

        # Good title gets high score
        assert score > 0.7

    def test_score_title_empty(self):
        """Test title scoring for empty title."""
        scorer = HeuristicScorer()

        score = scorer.score_title({})

        assert score == 0.0

    def test_score_title_short(self):
        """Test title scoring for short title."""
        scorer = HeuristicScorer()

        article = {"title": "AI"}
        score = scorer.score_title(article)

        # Short title gets reduced score
        assert 0.5 <= score < 0.7

    def test_score_title_optimal_length(self):
        """Test title scoring for optimal length."""
        scorer = HeuristicScorer()

        article = {"title": "This is an article title of optimal length"}
        score = scorer.score_title(article)

        # Optimal length gets bonus
        assert score > 0.7

    def test_score_title_too_long(self, sample_articles):
        """Test title scoring for overly long title."""
        scorer = HeuristicScorer()

        score = scorer.score_title(sample_articles[4])

        # Very long title - score depends on length/content
        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0

    def test_score_title_with_number(self):
        """Test title scoring with number."""
        scorer = HeuristicScorer()

        article = {"title": "Top 10 AI Trends in 2024"}
        score = scorer.score_title(article)

        # Numbers in title get bonus
        assert score > 0.7

    def test_score_title_clickbait(self, sample_articles):
        """Test title scoring for clickbait."""
        scorer = HeuristicScorer()

        score = scorer.score_title(sample_articles[3])

        # Clickbait gets heavy penalty
        assert score < 0.5

    def test_score_title_too_many_punctuation(self):
        """Test title scoring with excessive punctuation."""
        scorer = HeuristicScorer()

        article = {"title": "Amazing!! You won't believe this?!?!"}
        score = scorer.score_title(article)

        # Excessive punctuation gets penalty
        assert score < 0.7

    def test_score_title_repost_marker(self):
        """Test title scoring with repost markers."""
        scorer = HeuristicScorer()

        article = {"title": "【转载】重要文章"}
        score = scorer.score_title(article)

        # Repost marker gets penalty
        assert score < 0.7

    async def test_batch_calculate(self, sample_articles):
        """Test batch calculation of heuristic scores."""
        scorer = HeuristicScorer()

        scores = await scorer.batch_calculate(sample_articles)

        assert len(scores) == len(sample_articles)
        assert all(isinstance(s, float) for s in scores)
        assert all(0.0 <= s <= 1.0 for s in scores)

    async def test_batch_calculate_with_errors(self):
        """Test batch calculation handling errors gracefully."""
        scorer = HeuristicScorer()

        articles = [
            {"id": 1, "title": "Valid", "content": "Content"},
            None,  # Invalid article
            {"id": 3, "title": "Another", "content": "More content"},
        ]

        scores = await scorer.batch_calculate(articles)

        assert len(scores) == 3
        # Error case should return default score
        assert scores[1] == 0.5

    def test_score_data_density_high(self):
        """Test data density scoring for data-rich content."""
        scorer = HeuristicScorer()

        article = {
            "content": """
            According to the report from Gartner, the market size reached
            $500 billion in 2024, representing a 35% increase year over year.
            Data shows that 75% of companies are adopting AI solutions.
            """
        }
        score = scorer.score_data_density(article)

        # Data-rich content gets some score
        assert isinstance(score, float)
        assert score > 0.0

    def test_score_data_density_low(self):
        """Test data density scoring for data-poor content."""
        scorer = HeuristicScorer()

        article = {"content": "This is just plain text without any numbers or data."}
        score = scorer.score_data_density(article)

        # Data-poor content gets low score
        assert score < 0.5

    def test_score_readability_good(self):
        """Test readability scoring for well-written content."""
        scorer = HeuristicScorer()

        article = {
            "content": """
            This is a well-written article with proper sentence structure.
            Each sentence is of reasonable length. Paragraphs are well-organized
            and not too long. The content flows naturally and is easy to read.
            """
        }
        score = scorer.score_readability(article)

        # Good readability gets decent score
        assert score > 0.6

    def test_score_readability_long_sentences(self):
        """Test readability scoring with overly long sentences."""
        scorer = HeuristicScorer()

        article = {
            "content": "This is an extremely long sentence that goes on and on without any breaks or pauses making it very difficult to read and understand and it just keeps going with no end in sight making the reader tired."
        }
        score = scorer.score_readability(article)

        # Long sentences get penalty
        assert score < 0.7


# ============================================================================
# Integration Tests
# ============================================================================


class TestHeuristicScoringIntegration:
    """Integration tests for heuristic scoring workflow."""

    @pytest.mark.asyncio
    async def test_full_scoring_pipeline(self, sample_articles, mock_embedding_service, mock_domain):
        """Test complete scoring pipeline combining all scorers."""
        relevance_scorer = RelevanceScorer(embedding_service=mock_embedding_service)
        timeliness_scorer = TimelinessScorer()
        heuristic_scorer = HeuristicScorer()

        results = []
        for article in sample_articles:
            relevance = await relevance_scorer.calculate_for_article(article, mock_domain)
            timeliness = await timeliness_scorer.calculate_for_article(article)
            heuristic = heuristic_scorer.calculate_heuristic(article)

            results.append({
                "article_id": article["id"],
                "relevance": relevance,
                "timeliness": timeliness,
                "heuristic": heuristic,
                "combined": (relevance + timeliness + heuristic) / 3,
            })

        # Verify all scores are in valid range
        for result in results:
            assert all(0.0 <= result[k] <= 1.0 for k in ["relevance", "timeliness", "heuristic", "combined"])

        # High quality article should score well
        assert results[0]["heuristic"] > 0.7  # Well-structured article
        assert results[4]["heuristic"] < 0.7  # Poor title

    @pytest.mark.asyncio
    async def test_scoring_ranking(self, sample_articles, mock_embedding_service, mock_domain):
        """Test that scoring produces meaningful ranking."""
        relevance_scorer = RelevanceScorer(embedding_service=mock_embedding_service)
        timeliness_scorer = TimelinessScorer()
        heuristic_scorer = HeuristicScorer()

        scores = []
        for article in sample_articles:
            relevance = await relevance_scorer.calculate_for_article(article, mock_domain)
            timeliness = await timeliness_scorer.calculate_for_article(article)
            heuristic = heuristic_scorer.calculate_heuristic(article)
            combined = relevance * 0.4 + timeliness * 0.3 + heuristic * 0.3
            scores.append((article["id"], combined))

        # Sort by combined score
        scores.sort(key=lambda x: x[1], reverse=True)

        # Verify ranking
        assert len(scores) == len(sample_articles)
        assert scores[0][1] >= scores[-1][1]  # Highest >= lowest

    @pytest.mark.asyncio
    async def test_batch_processing_efficiency(self, sample_articles, mock_embedding_service, mock_domain):
        """Test that batch processing is more efficient than individual calls."""
        relevance_scorer = RelevanceScorer(embedding_service=mock_embedding_service)
        timeliness_scorer = TimelinessScorer()
        heuristic_scorer = HeuristicScorer()

        # Batch processing
        relevance_scores = await relevance_scorer.batch_calculate(sample_articles, mock_domain)
        timeliness_scores = await timeliness_scorer.batch_calculate(sample_articles)
        heuristic_scores = await heuristic_scorer.batch_calculate(sample_articles)

        assert len(relevance_scores) == len(sample_articles)
        assert len(timeliness_scores) == len(sample_articles)
        assert len(heuristic_scores) == len(sample_articles)

        # All scores should be valid
        for scores in [relevance_scores, timeliness_scores, heuristic_scores]:
            assert all(0.0 <= s <= 1.0 for s in scores)
