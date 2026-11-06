"""
Tests for TimelinessScorer (Stage 1).

HeuristicScorer / RelevanceScorer / Stage2Scorer were removed: they were
never reachable from the production entry points (``app/main.py`` and
``app/tasks/celery_app.py``), so they never influenced a stored score.
"""
import math
from datetime import UTC, datetime, timedelta, timezone

import numpy as np
import pytest

from app.services.scoring.stage1.timeliness_scorer import TimelinessScorer

# ---------------------------------------------------------------------------
# TimelinessScorer Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestTimelinessScorerInit:
    """Test TimelinessScorer initialization."""

    def test_default_config(self) -> None:
        """Test initialization with default half-lives."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()

        assert scorer.get_half_life("news") == 5
        assert scorer.get_half_life("report") == 30
        assert scorer.get_half_life("reference") == 180

    def test_set_half_life(self) -> None:
        """Test setting custom half-life."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        scorer.set_half_life("custom", 60)

        assert scorer.get_half_life("custom") == 60

    def test_set_half_life_invalid(self) -> None:
        """Test setting invalid half-life raises ValueError."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()

        with pytest.raises(ValueError, match="positive"):
            scorer.set_half_life("bad", -1)

    def test_get_half_life_unknown(self) -> None:
        """Test getting half-life for unknown type returns None."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()

        assert scorer.get_half_life("nonexistent") is None


@pytest.mark.unit
class TestTimelinessScorerCalculateLambda:
    """Test TimelinessScorer.calculate_lambda method."""

    def test_lambda_calculation(self) -> None:
        """Test lambda calculation matches ln(2)/half_life."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        lam = scorer.calculate_lambda(5)

        expected = math.log(2) / 5
        assert abs(lam - expected) < 1e-9

    def test_lambda_invalid_half_life(self) -> None:
        """Test lambda with invalid half-life raises ValueError."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()

        with pytest.raises(ValueError, match="positive"):
            scorer.calculate_lambda(0)


@pytest.mark.unit
class TestTimelinessScorerCalculateTimeliness:
    """Test TimelinessScorer.calculate_timeliness method."""

    @pytest.mark.asyncio
    async def test_recent_content(self) -> None:
        """Test very recent content gets high timeliness score."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        # Use naive datetimes since calculate_timeliness defaults to datetime.now() (naive)
        now = datetime.now()
        score = await scorer.calculate_timeliness(now, "news")

        assert score >= 0.9

    @pytest.mark.asyncio
    async def test_old_content(self) -> None:
        """Test old content gets low timeliness score."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        old = datetime.now() - timedelta(days=60)
        score = await scorer.calculate_timeliness(old, "news")

        assert score < 0.1

    @pytest.mark.asyncio
    async def test_none_published_at(self) -> None:
        """Test None published_at returns default score."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        score = await scorer.calculate_timeliness(None, "news")

        assert score == 0.5

    @pytest.mark.asyncio
    async def test_reference_type_slower_decay(self) -> None:
        """Test reference type has slower decay than news."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        old = datetime.now() - timedelta(days=30)

        news_score = await scorer.calculate_timeliness(old, "news")
        ref_score = await scorer.calculate_timeliness(old, "reference")

        # Reference content should retain higher score after same time
        assert ref_score > news_score

    @pytest.mark.asyncio
    async def test_custom_reference_time(self) -> None:
        """Test using custom reference time."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        published = datetime(2024, 1, 1, tzinfo=UTC)
        reference = datetime(2024, 1, 4, tzinfo=UTC)  # 3 days later

        score = await scorer.calculate_timeliness(
            published, "news", reference_time=reference
        )

        # After 3 days with 5-day half-life: exp(-ln(2)*3/5)
        expected = math.exp(-math.log(2) * 3 / 5)
        assert abs(score - expected) < 1e-6


@pytest.mark.unit
class TestTimelinessScorerCalculateForArticle:
    """Test TimelinessScorer.calculate_for_article method."""

    @pytest.mark.asyncio
    async def test_article_with_published_at(self) -> None:
        """Test article with published_at field."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        article = {
            "published_at": datetime.now(),
            "type": "news",
        }

        score = await scorer.calculate_for_article(article)

        assert 0.0 <= score <= 1.0
        assert score >= 0.9

    @pytest.mark.asyncio
    async def test_article_with_string_date(self) -> None:
        """Test article with ISO string published_at."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        article = {
            "published_at": datetime.now().isoformat(),
        }

        score = await scorer.calculate_for_article(article)

        assert 0.0 <= score <= 1.0

    @pytest.mark.asyncio
    async def test_article_type_inference(self) -> None:
        """Test article type inference from content."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        # Long article should be inferred as "report"
        article = {
            "published_at": datetime.now(),
            "word_count": 3000,
        }

        score = await scorer.calculate_for_article(article)

        assert 0.0 <= score <= 1.0


@pytest.mark.unit
class TestTimelinessScorerBatchCalculate:
    """Test TimelinessScorer.batch_calculate method."""

    @pytest.mark.asyncio
    async def test_batch_calculate(self) -> None:
        """Test batch calculation returns correct number of scores."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        articles = [
            {"published_at": datetime.now(), "type": "news"},
            {"published_at": datetime.now() - timedelta(days=10), "type": "news"},
            {"published_at": datetime.now() - timedelta(days=100), "type": "report"},
        ]

        scores = await scorer.batch_calculate(articles)

        assert len(scores) == 3
        for s in scores:
            assert 0.0 <= s <= 1.0


@pytest.mark.unit
class TestTimelinessScorerBoostFactor:
    """Test TimelinessScorer.calculate_boost_factor method."""

    @pytest.mark.asyncio
    async def test_recent_boost(self) -> None:
        """Test recent content gets boost factor near max_boost."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        now = datetime.now()
        boost = await scorer.calculate_boost_factor(now, "news", max_boost=1.5)

        assert 1.0 <= boost <= 1.5
        assert boost > 1.4  # Very recent should be near max

    @pytest.mark.asyncio
    async def test_old_no_boost(self) -> None:
        """Test old content gets boost factor near 1.0."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        old = datetime.now() - timedelta(days=100)
        boost = await scorer.calculate_boost_factor(old, "news", max_boost=1.5)

        assert boost < 1.1  # Very old should be near 1.0


@pytest.mark.unit
class TestTimelinessScorerEdgeCases:
    """Test TimelinessScorer edge cases and uncovered branches."""

    @pytest.mark.asyncio
    async def test_invalid_string_date_returns_default(self) -> None:
        """Test that invalid ISO date string returns 0.5 (ValueError path)."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        article = {"published_at": "not-a-valid-date"}

        score = await scorer.calculate_for_article(article)

        assert score == 0.5

    @pytest.mark.asyncio
    async def test_batch_calculate_handles_exceptions(self) -> None:
        """Test batch_calculate returns 0.5 for articles that raise exceptions."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        # Force calculate_for_article to raise by passing an article whose
        # published_at is an int (causes TypeError inside the method)
        articles = [
            {"published_at": datetime.now(), "type": "news"},
            {"published_at": 12345},  # invalid type triggers exception
        ]

        scores = await scorer.batch_calculate(articles)

        assert len(scores) == 2
        # The failing one returns the default 0.5
        assert 0.0 <= scores[0] <= 1.0
        assert scores[1] == 0.5

    def test_infer_article_type_explicit_article_type(self) -> None:
        """Test _infer_article_type uses article_type field."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        # 'article_type' key is checked as a fallback
        result = scorer._infer_article_type({"article_type": "report"})
        assert result == "report"

    def test_infer_article_type_explicit_type(self) -> None:
        """Test _infer_article_type uses type field."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        result = scorer._infer_article_type({"type": "reference"})
        assert result == "reference"

    def test_infer_article_type_short_content(self) -> None:
        """Test _infer_article_type infers news for short content."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        result = scorer._infer_article_type({"word_count": 200})
        assert result == "news"

    def test_infer_article_type_report_keyword_in_title(self) -> None:
        """Test _infer_article_type infers report from title keyword."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        result = scorer._infer_article_type({"title": "AI深度研究报告", "word_count": 800})
        assert result == "report"

    def test_infer_article_type_report_keyword_research_in_title(self) -> None:
        """Test _infer_article_type infers report from '研究' keyword."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        result = scorer._infer_article_type({"title": "machine learning 研究", "word_count": 800})
        assert result == "report"

    def test_infer_article_type_from_source_type_research(self) -> None:
        """Test _infer_article_type infers report from source_type 'research'."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        # Need word_count >= 500 to reach source_type branch, and no title keyword
        result = scorer._infer_article_type({
            "source_type": "research_paper",
            "word_count": 600,
            "title": "Random Title",
        })
        assert result == "report"

    def test_infer_article_type_from_source_type_report(self) -> None:
        """Test _infer_article_type infers report from source_type 'report'."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        result = scorer._infer_article_type({
            "source_type": "industry_report",
            "word_count": 600,
            "title": "Random Title",
        })
        assert result == "report"

    def test_infer_article_type_defaults_to_news(self) -> None:
        """Test _infer_article_type defaults to news."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        result = scorer._infer_article_type({"title": "some random title", "word_count": 800})
        assert result == "news"

    def test_calculate_age_percentile_returns_zero_for_none(self) -> None:
        """Test calculate_age_percentile returns 0.0 for None published_at."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        assert scorer.calculate_age_percentile(None) == 0.0

    def test_calculate_age_percentile_with_date(self) -> None:
        """Test calculate_age_percentile returns ratio of age to half_life."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        old = datetime.now() - timedelta(days=10)
        result = scorer.calculate_age_percentile(old, "news")
        # news half_life = 5 days, age = ~10 days, so result ~ 2.0
        assert result > 1.5

    def test_calculate_age_percentile_unknown_type(self) -> None:
        """Test calculate_age_percentile uses default news half-life for unknown."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        old = datetime.now() - timedelta(days=5)
        result = scorer.calculate_age_percentile(old, "unknown_type")
        # Falls back to NEWS_HALF_LIFE (5)
        assert result >= 0.9

    @pytest.mark.asyncio
    async def test_calculate_timeliness_unknown_type_uses_news(self) -> None:
        """Test calculate_timeliness uses news half-life for unknown type."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        old = datetime.now() - timedelta(days=10)
        # unknown_type falls back to news half-life (5 days)
        score = await scorer.calculate_timeliness(old, "unknown_type")
        assert score < 0.3  # ~exp(-ln2 * 10/5) ~ 0.25

    @pytest.mark.asyncio
    async def test_calculate_timeliness_negative_age_clamped(self) -> None:
        """Test calculate_timeliness clamps negative age (future date) to 0."""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        future = datetime.now() + timedelta(days=5)
        score = await scorer.calculate_timeliness(future, "news")
        # Clamped to 0 age -> exp(0) = 1.0
        assert score == 1.0

    @pytest.mark.asyncio
    async def test_aware_published_normalized_to_utc(self) -> None:
        """A12 回归：aware published_at 先转 UTC 再抹 tz，不产生时区偏移。

        东八区 2024-01-04 08:00(+08:00) == UTC 2024-01-04 00:00，
        相对 naive UTC 参考 2024-01-05 00:00 的真实年龄是 1 天。
        若实现错误地直接 ``replace(tzinfo=None)``（不先 astimezone），
        published 会被当成 08:00 → 年龄 -8h → clamp 成 1.0。
        """
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        cst = timezone(timedelta(hours=8))
        published = datetime(2024, 1, 4, 8, 0, 0, tzinfo=cst)
        reference = datetime(2024, 1, 5, 0, 0, 0)  # naive UTC

        score = await scorer.calculate_timeliness(
            published, "news", reference_time=reference
        )

        expected = math.exp(-math.log(2) * 1 / 5)  # 1 天，news 半衰期 5 天
        assert abs(score - expected) < 1e-6

    @pytest.mark.asyncio
    async def test_aware_reference_and_naive_published_mix(self) -> None:
        """A12: aware 参考时间与 naive 发布时间混算不再 TypeError。"""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        published = datetime(2024, 1, 1)                      # naive UTC
        reference = datetime(2024, 1, 4, tzinfo=UTC)          # aware UTC（3 天后）

        score = await scorer.calculate_timeliness(
            published, "news", reference_time=reference
        )

        expected = math.exp(-math.log(2) * 3 / 5)
        assert abs(score - expected) < 1e-6

    @pytest.mark.asyncio
    async def test_calculate_age_percentile_with_aware_datetime(self) -> None:
        """A12: calculate_age_percentile 对 aware 输入同样归一，不再 TypeError。"""
        from app.services.scoring.stage1 import TimelinessScorer

        scorer = TimelinessScorer()
        published = datetime.now(UTC) - timedelta(days=5)

        percentile = scorer.calculate_age_percentile(published, "news")

        # news 半衰期 5 天 → ~1.0
        assert 0.5 < percentile < 1.5





# ---------------------------------------------------------------------------
# TimelinessScorer (moved from test_services_heuristic_scoring.py)
# ---------------------------------------------------------------------------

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
        """Test calculating age percentile.

        A12: calculate_age_percentile 内部用 naive UTC 作参考时间，
        测试锚点也从本地 naive datetime.now() 换成 utcnow_naive()，
        非 UTC 机器上不再有 8 小时偏移。
        """
        from app.utils.timeutils import utcnow_naive

        scorer = TimelinessScorer()
        now = utcnow_naive()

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


# ---------------------------------------------------------------------------
# Scoring Stage1 __init__ Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestStage1Init:
    """Test Stage1 __init__ module exports."""

    def test_timeliness_scorer_importable(self) -> None:
        """Test TimelinessScorer is importable from __init__."""
        from app.services.scoring.stage1 import TimelinessScorer

        assert TimelinessScorer is not None

    def test_stage1_all_exports(self) -> None:
        """Test __all__ exports contain the live scorer."""
        import app.services.scoring.stage1 as stage1_module

        assert hasattr(stage1_module, "TimelinessScorer")
