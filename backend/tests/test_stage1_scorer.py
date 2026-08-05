"""
Tests for Stage 1 Scorers and Stage 2 Scorer.

Covers HeuristicScorer, TimelinessScorer, RelevanceScorer (Stage 1),
Stage2Scorer initialization and methods (Stage 2),
and module __init__ exports.
"""
import math
from datetime import datetime, timezone, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest


# ---------------------------------------------------------------------------
# HeuristicScorer Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestHeuristicScorerInit:
    """Test HeuristicScorer initialization."""

    def test_default_config(self) -> None:
        """Test initialization with default weights."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()

        # Weights are normalized so they sum to 1.0
        total = scorer.length_weight + scorer.structure_weight + scorer.title_weight
        assert abs(total - 1.0) < 1e-9
        assert scorer.length_weight > 0
        assert scorer.structure_weight > 0
        assert scorer.title_weight > 0

    def test_custom_config(self) -> None:
        """Test initialization with custom weights."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer(
            length_weight=0.6,
            structure_weight=0.2,
            title_weight=0.2,
        )

        total = scorer.length_weight + scorer.structure_weight + scorer.title_weight
        assert abs(total - 1.0) < 1e-9
        assert abs(scorer.length_weight - 0.6) < 1e-9


@pytest.mark.unit
class TestHeuristicScorerScoreLength:
    """Test HeuristicScorer.score_length method."""

    def test_short_content(self) -> None:
        """Test short content gets low score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_length({"word_count": 50})

        assert score < 0.5

    def test_medium_content(self) -> None:
        """Test medium content gets moderate score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_length({"word_count": 300})

        assert 0.3 <= score <= 0.9

    def test_long_content(self) -> None:
        """Test long content in optimal range gets high score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_length({"word_count": 1000})

        assert score >= 0.9

    def test_very_long_content(self) -> None:
        """Test very long content score is capped/declines."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_length({"word_count": 5000})

        # Very long content should not exceed 1.0 and should be lower than optimal
        assert score <= 1.0
        assert score >= 0.5

    def test_zero_length_content(self) -> None:
        """Test zero length content gets low score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_length({"word_count": 0})

        assert score == 0.3

    def test_content_from_text(self) -> None:
        """Test word count estimated from content when word_count is missing."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # Provide content but no word_count - scorer estimates from text
        article = {"content": "word " * 600}
        score = scorer.score_length(article)

        assert score > 0.0


@pytest.mark.unit
class TestHeuristicScorerScoreStructure:
    """Test HeuristicScorer.score_structure method."""

    def test_well_structured_content(self) -> None:
        """Test content with headings, lists, paragraphs gets high score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        content = "<h2>Section</h2><p>Para 1</p><p>Para 2</p><p>Para 3</p><p>Para 4</p><p>Para 5</p><ul><li>Item</li></ul>"
        score = scorer.score_structure({"content": content})

        assert score > 0.5

    def test_plain_content(self) -> None:
        """Test plain content with no structure gets low score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_structure({"content": "Just plain text without any structure."})

        assert score < 0.3

    def test_empty_content(self) -> None:
        """Test empty content gets zero score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_structure({"content": ""})

        assert score == 0.0

    def test_markdown_headings(self) -> None:
        """Test markdown headings are detected."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        content = "## Section Title\n\nSome text here."
        score = scorer.score_structure({"content": content})

        assert score > 0.0

    def test_data_references(self) -> None:
        """Test data references (percentages, numbers) are detected."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        content = "Revenue grew 50% to 5亿 yuan this year."
        score = scorer.score_structure({"content": content})

        assert score > 0.0


@pytest.mark.unit
class TestHeuristicScorerScoreTitle:
    """Test HeuristicScorer.score_title method."""

    def test_good_title(self) -> None:
        """Test well-formed title gets high score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_title({"title": "AI技术发展趋势报告2024"})

        assert score > 0.5

    def test_empty_title(self) -> None:
        """Test empty title gets zero score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_title({"title": ""})

        assert score == 0.0

    def test_clickbait_title(self) -> None:
        """Test clickbait title gets low score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_title({"title": "震惊！必看！不看后悔的10大秘密"})

        assert score < 0.5

    def test_title_with_numbers(self) -> None:
        """Test title with numbers gets bonus."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score_with_num = scorer.score_title({"title": "2024年AI发展报告"})
        score_without_num = scorer.score_title({"title": "年AI发展报告"})

        assert score_with_num >= score_without_num

    def test_excessive_punctuation(self) -> None:
        """Test title with excessive punctuation gets penalty."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_title({"title": "重大突破！！！真的吗？？？"})

        # Base 0.5 - 0.15 for excessive punctuation = 0.65
        assert score < 0.7


@pytest.mark.unit
class TestHeuristicScorerCalculateHeuristic:
    """Test HeuristicScorer.calculate_heuristic method."""

    def test_empty_content(self) -> None:
        """Test scoring empty content returns fallback score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        result = scorer.calculate_heuristic({})

        # Empty article should still return a valid score in [0, 1]
        assert 0.0 <= result <= 1.0

    def test_valid_content(self) -> None:
        """Test scoring valid content returns reasonable score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        article = {
            "title": "AI技术发展趋势报告",
            "content": "<h2>概述</h2><p>人工智能技术正在快速发展。</p>" * 10,
            "word_count": 800,
        }

        result = scorer.calculate_heuristic(article)

        assert 0.0 <= result <= 1.0
        assert result > 0.0

    def test_score_is_weighted_average(self) -> None:
        """Test that calculate_heuristic produces weighted combination."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer(
            length_weight=1.0,
            structure_weight=0.0,
            title_weight=0.0,
        )
        article = {"word_count": 800}

        result = scorer.calculate_heuristic(article)

        # With only length weight, score should equal length score
        length_score = scorer.score_length(article)
        assert abs(result - length_score) < 1e-9


@pytest.mark.unit
class TestHeuristicScorerBatchCalculate:
    """Test HeuristicScorer.batch_calculate method."""

    @pytest.mark.asyncio
    async def test_batch_calculate(self) -> None:
        """Test batch calculation returns correct number of scores."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        articles = [
            {"title": "Article 1", "word_count": 500},
            {"title": "Article 2", "word_count": 1000},
            {"title": "Article 3", "word_count": 100},
        ]

        scores = await scorer.batch_calculate(articles)

        assert len(scores) == 3
        for score in scores:
            assert 0.0 <= score <= 1.0

    @pytest.mark.asyncio
    async def test_batch_calculate_empty(self) -> None:
        """Test batch calculation with empty list."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        scores = await scorer.batch_calculate([])

        assert scores == []


@pytest.mark.unit
class TestHeuristicScorerDataDensity:
    """Test HeuristicScorer.score_data_density method."""

    def test_data_rich_content(self) -> None:
        """Test content with data gets high density score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        content = "Revenue was 5.3 billion. According to reports, data shows 12345 items."
        score = scorer.score_data_density({"content": content})

        assert score > 0.0

    def test_empty_content(self) -> None:
        """Test empty content gets zero density score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_data_density({"content": ""})

        assert score == 0.0

    def test_high_digit_density(self) -> None:
        """Test digit ratio over 5% adds to score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # Lots of digits
        content = "1234567890 " * 50  # ~50% digits
        score = scorer.score_data_density({"content": content})

        assert score > 0.0

    def test_high_term_density(self) -> None:
        """Test high term density adds to score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # Lots of Chinese terms and English proper nouns
        content = " ".join(["人工智能", "Machine", "Learning", "深度学习"] * 30)
        score = scorer.score_data_density({"content": content})

        assert score > 0.0

    def test_citation_patterns(self) -> None:
        """Test citation patterns boost density score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        content = "据报道，数据显示人工智能发展迅速"
        score = scorer.score_data_density({"content": content})

        assert score > 0.0

    def test_score_capped_at_one(self) -> None:
        """Test that data density score is capped at 1.0."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # Many digits + citations + terms
        content = "1234567890 " * 100 + "据报道 " * 20 + "人工智能 " * 20
        score = scorer.score_data_density({"content": content})

        assert score <= 1.0


@pytest.mark.unit
class TestHeuristicScorerEdgeCases:
    """Test HeuristicScorer edge cases for uncovered branches."""

    def test_calculate_heuristic_handles_exception(self) -> None:
        """Test calculate_heuristic returns 0.5 on internal exception."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()

        # Mock score_length to raise, forcing the exception handler
        with patch.object(scorer, "score_length", side_effect=Exception("boom")):
            result = scorer.calculate_heuristic({})

        assert result == 0.5

    def test_score_length_very_long_content(self) -> None:
        """Test score_length for content > MAX_USEFUL_LENGTH."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # Slightly above MAX_USEFUL_LENGTH (5000) - uses last branch
        score = scorer.score_length({"word_count": 5500})
        # max(0.5, 1.0 - 0.5 * 500/5000) = max(0.5, 0.95) = 0.95
        assert 0.5 <= score <= 1.0

    def test_score_length_extremely_long_content(self) -> None:
        """Test score_length for very long content stays >= 0.5."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_length({"word_count": 20000})
        # max(0.5, 1.0 - 0.5 * 15000/5000) = max(0.5, -0.5) = 0.5
        assert score >= 0.5

    def test_score_length_between_optimal_max_and_max_useful(self) -> None:
        """Test score_length for content between OPTIMAL_MAX_LENGTH and MAX_USEFUL_LENGTH."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # word_count in (1500, 5000) range - line 120 branch
        score = scorer.score_length({"word_count": 3000})
        # 0.9 - 0.2 * (3000 - 1500) / (5000 - 1500) = 0.9 - 0.2 * 1500/3500
        expected = 0.9 - 0.2 * (3000 - 1500) / (5000 - 1500)
        assert abs(score - expected) < 1e-9
        assert 0.7 < score < 0.9

    def test_score_structure_three_paragraphs(self) -> None:
        """Test score_structure with exactly 3 paragraphs (>= 3 branch)."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # 3 markdown paragraphs
        content = "Para 1\n\nPara 2\n\nPara 3"
        score = scorer.score_structure({"content": content})

        assert score > 0.0  # 0.10 from paragraphs

    def test_score_structure_four_paragraphs(self) -> None:
        """Test score_structure with 4 paragraphs (>= 3 branch, +0.20)."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # 4 markdown paragraphs -> total_paragraphs = 3 (3 \n\n separators)
        # Wait - 4 paragraphs split by \n\n has 3 occurrences of "\n\s*\n"
        content = "Para 1\n\nPara 2\n\nPara 3\n\nPara 4"
        score = scorer.score_structure({"content": content})

        # Should trigger the >= 3 branch (+0.20)
        assert score >= 0.20

    def test_score_structure_five_plus_paragraphs(self) -> None:
        """Test score_structure with 5+ paragraph breaks (+0.25)."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # 6 markdown paragraphs -> 5 occurrences of \n\s*\n
        content = "P1\n\nP2\n\nP3\n\nP4\n\nP5\n\nP6"
        score = scorer.score_structure({"content": content})

        # Should trigger the >= 5 branch (+0.25)
        assert score >= 0.25

    def test_score_structure_single_paragraph(self) -> None:
        """Test score_structure with 1 paragraph."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        content = "Single paragraph text"
        score = scorer.score_structure({"content": content})

        # 1 paragraph triggers the elif >= 1 branch (+0.10)
        assert score >= 0.0

    def test_score_structure_markdown_link(self) -> None:
        """Test markdown link detection."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        content = "See [example](https://example.com) for details."
        score = scorer.score_structure({"content": content})

        assert score > 0.0

    def test_score_structure_html_link(self) -> None:
        """Test HTML anchor link detection."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        content = '<a href="https://example.com">link</a>'
        score = scorer.score_structure({"content": content})

        assert score > 0.0

    def test_score_structure_markdown_list(self) -> None:
        """Test markdown list detection."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        content = "- item 1\n- item 2\n- item 3"
        score = scorer.score_structure({"content": content})

        assert score > 0.0

    def test_score_title_long_title_penalty(self) -> None:
        """Test very long title (> 100 chars) gets penalty."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        long_title = "A" * 150
        score = scorer.score_title({"title": long_title})

        # Base 0.5 - 0.2 for length > 100 = 0.3
        assert score <= 0.5

    def test_score_title_medium_length(self) -> None:
        """Test title with length between 5 and 10 chars."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # 7 chars -> +0.1 bonus
        score = scorer.score_title({"title": "1234567"})
        assert score > 0.0

    def test_score_title_repost_marker(self) -> None:
        """Test title with repost marker does not get originality bonus."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # Title that matches the repost regex
        title_with_marker = "转载文章"
        title_without_marker = "原创研究"
        score_with = scorer.score_title({"title": title_with_marker})
        score_without = scorer.score_title({"title": title_without_marker})

        assert score_with <= score_without

    @pytest.mark.asyncio
    async def test_batch_calculate_handles_exception(self) -> None:
        """Test batch_calculate returns 0.5 for articles that raise exceptions."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()

        # Patch calculate_heuristic to raise for one article
        original = scorer.calculate_heuristic

        call_count = [0]
        def patched(article):
            call_count[0] += 1
            if call_count[0] == 2:
                raise Exception("boom")
            return original(article)

        with patch.object(scorer, "calculate_heuristic", side_effect=patched):
            scores = await scorer.batch_calculate([
                {"id": 1, "title": "A"},
                {"id": 2, "title": "B"},
                {"id": 3, "title": "C"},
            ])

        # The failing one returns 0.5
        assert len(scores) == 3
        assert scores[1] == 0.5


@pytest.mark.unit
class TestHeuristicScorerReadabilityEdgeCases:
    """Test HeuristicScorer.score_readability edge cases."""

    def test_short_sentences(self) -> None:
        """Test readability with short sentences (< 30 chars)."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # Short sentences separated by punctuation
        content = "a. b. c. d. e."
        score = scorer.score_readability({"content": content})

        # Short sentences get +0.1
        assert 0.0 <= score <= 1.0
        assert score > 0.5  # base 0.5 + 0.1

    def test_long_sentences(self) -> None:
        """Test readability with very long sentences (> 100 chars)."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # Single very long sentence without punctuation
        content = "x" * 200
        score = scorer.score_readability({"content": content})

        # Long sentence triggers -0.2
        assert score <= 0.5

    def test_ideal_paragraph_length(self) -> None:
        """Test readability with ideal paragraph length (100-300 chars)."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # One paragraph of ~200 chars with sentence breaks
        content = ("Sentence one here. " * 10).strip()
        score = scorer.score_readability({"content": content})

        assert 0.0 <= score <= 1.0
        assert score > 0.5

    def test_ideal_sentence_length(self) -> None:
        """Test readability with ideal sentence length (30-60 chars)."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # Sentences of ~40 chars each
        content = "This is a test sentence of about forty chars. Another sentence of similar length here."
        score = scorer.score_readability({"content": content})

        # Should get base 0.5 + 0.2 for ideal sentence length
        assert 0.0 <= score <= 1.0
        assert score >= 0.5

    def test_long_paragraphs(self) -> None:
        """Test readability with overly long paragraphs (> 500 chars)."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        # Single paragraph > 500 chars
        content = "x" * 600
        score = scorer.score_readability({"content": content})

        # Long paragraph triggers -0.1
        assert score <= 0.5


@pytest.mark.unit
class TestHeuristicScorerReadability:
    """Test HeuristicScorer.score_readability method."""

    def test_readable_content(self) -> None:
        """Test well-structured content gets reasonable readability score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        content = "这是一个测试句子。这是另一个测试句子。这是第三个测试句子。"
        score = scorer.score_readability({"content": content})

        assert 0.0 <= score <= 1.0

    def test_empty_content(self) -> None:
        """Test empty content gets zero readability score."""
        from app.services.scoring.stage1 import HeuristicScorer

        scorer = HeuristicScorer()
        score = scorer.score_readability({"content": ""})

        assert score == 0.0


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
        published = datetime(2024, 1, 1, tzinfo=timezone.utc)
        reference = datetime(2024, 1, 4, tzinfo=timezone.utc)  # 3 days later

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


# ---------------------------------------------------------------------------
# RelevanceScorer Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRelevanceScorerInit:
    """Test RelevanceScorer initialization."""

    def test_default_init(self) -> None:
        """Test initialization with default embedding service."""
        from app.services.scoring.stage1 import RelevanceScorer

        # Patch get_embedding_service to avoid real service dependency.
        # (Symbol was renamed from get_embedding → get_embedding_service.)
        with patch("app.services.scoring.stage1.relevance_scorer.get_embedding_service") as mock_get:
            mock_get.return_value = MagicMock()
            scorer = RelevanceScorer()

            assert scorer.embedding is not None
            assert scorer._domain_centroids == {}

    def test_custom_embedding_service(self) -> None:
        """Test initialization with custom embedding service."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock()
        scorer = RelevanceScorer(embedding_service=mock_embedding)

        assert scorer.embedding is mock_embedding


@pytest.mark.unit
class TestRelevanceScorerCalculateRelevance:
    """Test RelevanceScorer.calculate_relevance method."""

    @pytest.mark.asyncio
    async def test_identical_vectors(self) -> None:
        """Test identical vectors get similarity of 1.0."""
        from app.services.scoring.stage1 import RelevanceScorer

        scorer = RelevanceScorer(embedding_service=MagicMock())
        vec = np.array([1.0, 0.0, 0.0])

        score = await scorer.calculate_relevance(vec, vec)

        assert abs(score - 1.0) < 1e-6

    @pytest.mark.asyncio
    async def test_orthogonal_vectors(self) -> None:
        """Test orthogonal vectors get similarity of 0.0."""
        from app.services.scoring.stage1 import RelevanceScorer

        scorer = RelevanceScorer(embedding_service=MagicMock())
        vec_a = np.array([1.0, 0.0])
        vec_b = np.array([0.0, 1.0])

        score = await scorer.calculate_relevance(vec_a, vec_b)

        assert abs(score - 0.0) < 1e-6

    @pytest.mark.asyncio
    async def test_zero_vector(self) -> None:
        """Test zero vector returns 0.0 similarity."""
        from app.services.scoring.stage1 import RelevanceScorer

        scorer = RelevanceScorer(embedding_service=MagicMock())
        vec_a = np.array([0.0, 0.0])
        vec_b = np.array([1.0, 0.0])

        score = await scorer.calculate_relevance(vec_a, vec_b)

        assert score == 0.0


@pytest.mark.unit
class TestRelevanceScorerDomainCentroid:
    """Test RelevanceScorer domain centroid caching."""

    def test_set_and_get_centroid(self) -> None:
        """Test setting and getting domain centroid."""
        from app.services.scoring.stage1 import RelevanceScorer

        scorer = RelevanceScorer(embedding_service=MagicMock())
        centroid = np.array([1.0, 2.0, 3.0])

        scorer.set_domain_centroid(1, centroid)

        result = scorer.get_domain_centroid(1)
        np.testing.assert_array_equal(result, centroid)

    def test_get_missing_centroid(self) -> None:
        """Test getting non-existent centroid returns None."""
        from app.services.scoring.stage1 import RelevanceScorer

        scorer = RelevanceScorer(embedding_service=MagicMock())

        assert scorer.get_domain_centroid(999) is None

    def test_clear_cache(self) -> None:
        """Test clearing centroid cache."""
        from app.services.scoring.stage1 import RelevanceScorer

        scorer = RelevanceScorer(embedding_service=MagicMock())
        scorer.set_domain_centroid(1, np.array([1.0]))

        scorer.clear_cache()

        assert scorer.get_domain_centroid(1) is None


@pytest.mark.unit
class TestRelevanceScorerCalculateForArticle:
    """Test RelevanceScorer.calculate_for_article method."""

    @pytest.mark.asyncio
    async def test_missing_embedding_generates_one(self) -> None:
        """Test that missing article embedding is generated via encode()."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock()
        mock_vec = np.array([1.0, 0.0, 0.0])
        mock_embedding.encode = AsyncMock(return_value=mock_vec)

        scorer = RelevanceScorer(embedding_service=mock_embedding)

        domain = {"id": 1, "embedding": np.array([1.0, 0.0, 0.0])}
        article = {"id": 10, "title": "Test", "content": "Some content"}

        score = await scorer.calculate_for_article(article, domain)

        mock_embedding.encode.assert_called_once()
        assert abs(score - 1.0) < 1e-6

    @pytest.mark.asyncio
    async def test_missing_domain_embedding_returns_default(self) -> None:
        """Test that missing domain embedding returns 0.5."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock()
        scorer = RelevanceScorer(embedding_service=mock_embedding)

        domain = {"id": 1}  # No 'embedding' key
        article = {"id": 10, "embedding": np.array([1.0, 0.0])}

        score = await scorer.calculate_for_article(article, domain)

        assert score == 0.5

    @pytest.mark.asyncio
    async def test_exception_returns_default(self) -> None:
        """Test that exceptions in calculate_for_article return 0.5."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock()
        # encode raises an exception
        mock_embedding.encode = AsyncMock(side_effect=RuntimeError("boom"))

        scorer = RelevanceScorer(embedding_service=mock_embedding)

        domain = {"id": 1, "embedding": np.array([1.0, 0.0])}
        article = {"id": 10, "title": "Test"}  # No embedding -> triggers encode

        score = await scorer.calculate_for_article(article, domain)

        assert score == 0.5

    @pytest.mark.asyncio
    async def test_with_precomputed_embedding(self) -> None:
        """Test calculate_for_article uses precomputed embedding."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock()
        scorer = RelevanceScorer(embedding_service=mock_embedding)

        domain = {"id": 1, "embedding": np.array([1.0, 0.0, 0.0])}
        article = {"id": 10, "embedding": np.array([1.0, 0.0, 0.0])}

        score = await scorer.calculate_for_article(article, domain)

        # encode should not be called
        mock_embedding.encode.assert_not_called()
        assert abs(score - 1.0) < 1e-6


@pytest.mark.unit
class TestRelevanceScorerBatchCalculate:
    """Test RelevanceScorer.batch_calculate method."""

    @pytest.mark.asyncio
    async def test_batch_missing_domain_centroid(self) -> None:
        """Test batch_calculate returns defaults when domain has no embedding."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock()
        scorer = RelevanceScorer(embedding_service=mock_embedding)

        domain = {"id": 1}  # No embedding
        articles = [{"id": 1}, {"id": 2}]

        scores = await scorer.batch_calculate(articles, domain)

        assert scores == [0.5, 0.5]

    @pytest.mark.asyncio
    async def test_batch_success(self) -> None:
        """Test successful batch processing."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock()
        mock_embedding.batch_encode = AsyncMock(
            return_value=np.array([[1.0, 0.0], [1.0, 0.0]])
        )

        scorer = RelevanceScorer(embedding_service=mock_embedding)

        domain = {"id": 1, "embedding": np.array([1.0, 0.0])}
        articles = [{"id": 1, "title": "A"}, {"id": 2, "title": "B"}]

        scores = await scorer.batch_calculate(articles, domain)

        assert len(scores) == 2
        for s in scores:
            assert 0.0 <= s <= 1.0

    @pytest.mark.asyncio
    async def test_batch_handles_exception(self) -> None:
        """Test batch_calculate handles batch_encode exceptions."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock()
        mock_embedding.batch_encode = AsyncMock(
            side_effect=RuntimeError("api error")
        )

        scorer = RelevanceScorer(embedding_service=mock_embedding)

        domain = {"id": 1, "embedding": np.array([1.0, 0.0])}
        articles = [{"id": 1, "title": "A"}, {"id": 2, "title": "B"}]

        scores = await scorer.batch_calculate(articles, domain)

        assert scores == [0.5, 0.5]

    @pytest.mark.asyncio
    async def test_batch_respects_batch_size(self) -> None:
        """Test batch_calculate splits into batches."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock()
        # Return embeddings matching batch size requested
        async def mock_batch_encode(texts):
            return np.array([[1.0, 0.0]] * len(texts))
        mock_embedding.batch_encode = mock_batch_encode

        scorer = RelevanceScorer(embedding_service=mock_embedding)

        domain = {"id": 1, "embedding": np.array([1.0, 0.0])}
        articles = [
            {"id": i, "title": f"Title {i}", "content": "x"}
            for i in range(5)
        ]

        scores = await scorer.batch_calculate(articles, domain, batch_size=2)

        assert len(scores) == 5


@pytest.mark.unit
class TestRelevanceScorerPrepareArticleText:
    """Test RelevanceScorer._prepare_article_text method."""

    def test_full_article(self) -> None:
        """Test text preparation with all fields."""
        from app.services.scoring.stage1 import RelevanceScorer

        scorer = RelevanceScorer(embedding_service=MagicMock())
        article = {
            "title": "My Title",
            "excerpt": "Short summary",
            "content": "Full body text",
        }

        text = scorer._prepare_article_text(article)

        assert "标题: My Title" in text
        assert "摘要: Short summary" in text
        assert "内容: Full body text" in text

    def test_truncates_long_content(self) -> None:
        """Test that very long content is truncated to 2000 chars."""
        from app.services.scoring.stage1 import RelevanceScorer

        scorer = RelevanceScorer(embedding_service=MagicMock())
        long_content = "x" * 5000
        article = {"title": "T", "content": long_content}

        text = scorer._prepare_article_text(article)

        # The content should be truncated to first 2000 chars
        assert "内容: " + ("x" * 2000) in text
        assert ("x" * 2001) not in text

    def test_empty_article(self) -> None:
        """Test empty article produces empty text."""
        from app.services.scoring.stage1 import RelevanceScorer

        scorer = RelevanceScorer(embedding_service=MagicMock())
        text = scorer._prepare_article_text({})

        assert text == ""

    def test_only_title(self) -> None:
        """Test article with only title."""
        from app.services.scoring.stage1 import RelevanceScorer

        scorer = RelevanceScorer(embedding_service=MagicMock())
        text = scorer._prepare_article_text({"title": "Only Title"})

        assert text == "标题: Only Title"


@pytest.mark.unit
class TestRelevanceScorerClose:
    """Test RelevanceScorer.close method."""

    @pytest.mark.asyncio
    async def test_close_with_closable_service(self) -> None:
        """Test close() calls embedding service close if available."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock()
        mock_embedding.close = AsyncMock()

        scorer = RelevanceScorer(embedding_service=mock_embedding)
        await scorer.close()

        mock_embedding.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_close_without_close_method(self) -> None:
        """Test close() is safe for embedding services without close."""
        from app.services.scoring.stage1 import RelevanceScorer

        mock_embedding = MagicMock(spec=[])  # No close attribute

        scorer = RelevanceScorer(embedding_service=mock_embedding)
        # Should not raise
        await scorer.close()


# ---------------------------------------------------------------------------
# Stage 2 Scorer Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestStage2ScorerInit:
    """Test Stage2Scorer initialization."""

    def test_default_init(self) -> None:
        """Test initialization with default provider."""
        from app.services.scoring.stage2 import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.return_value = MagicMock()
            scorer = Stage2Scorer()

            assert scorer.provider == "deepseek"
            assert scorer.llm_client is not None
            assert scorer.batch_scorer is not None

    def test_custom_provider(self) -> None:
        """Test initialization with custom provider."""
        from app.services.scoring.stage2 import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.return_value = MagicMock()
            scorer = Stage2Scorer(provider="kimi")

            assert scorer.provider == "kimi"

    def test_init_with_api_key(self) -> None:
        """Test initialization with API key."""
        from app.services.scoring.stage2 import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.return_value = MagicMock()
            scorer = Stage2Scorer(provider="deepseek", api_key="test-key")

            mock_create.assert_called_once_with(provider="deepseek", api_key="test-key")

    def test_init_llm_failure(self) -> None:
        """Test initialization when LLM client creation fails."""
        from app.services.scoring.stage2 import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("Connection failed")
            scorer = Stage2Scorer()

            assert scorer.llm_client is None
            assert scorer.batch_scorer is None


@pytest.mark.unit
class TestStage2ScorerDefaultScores:
    """Test Stage2Scorer default score methods."""

    def test_default_score(self) -> None:
        """Test _default_score returns expected structure."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            result = scorer._default_score({"id": 42})

            assert result["article_id"] == 42
            assert result["depth_score"] == 0.5
            assert result["uniqueness_score"] == 0.5
            assert result["relevance_score"] == 0.5
            assert result["confidence"] == 0.0
            assert result["error"] is True

    def test_default_scores(self) -> None:
        """Test _default_scores returns list of default scores."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            candidates = [{"id": 1}, {"id": 2}]
            results = scorer._default_scores(candidates)

            assert len(results) == 2
            assert results[0]["article_id"] == 1
            assert results[1]["article_id"] == 2


@pytest.mark.unit
class TestStage2ScorerExtractScores:
    """Test Stage2Scorer score extraction methods."""

    @pytest.mark.asyncio
    async def test_calculate_depth_scores(self) -> None:
        """Test extracting depth scores from LLM results."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            llm_results = [
                {"depth_score": 0.8},
                {"depth_score": 0.6},
            ]

            scores = await scorer.calculate_depth_scores(llm_results)

            assert scores == [0.8, 0.6]

    @pytest.mark.asyncio
    async def test_calculate_uniqueness_scores(self) -> None:
        """Test extracting uniqueness scores from LLM results."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            llm_results = [
                {"uniqueness_score": 0.7},
                {"uniqueness_score": 0.9},
            ]

            scores = await scorer.calculate_uniqueness_scores(llm_results)

            assert scores == [0.7, 0.9]

    @pytest.mark.asyncio
    async def test_refine_relevance_scores(self) -> None:
        """Test extracting refined relevance scores from LLM results."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            llm_results = [
                {"relevance_score": 0.85},
            ]

            scores = await scorer.refine_relevance_scores(llm_results)

            assert scores == [0.85]

    @pytest.mark.asyncio
    async def test_missing_scores_default_to_0_5(self) -> None:
        """Test missing score fields default to 0.5."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            llm_results = [{}]

            depth = await scorer.calculate_depth_scores(llm_results)
            assert depth == [0.5]


@pytest.mark.unit
class TestStage2ScorerExtractReasoning:
    """Test Stage2Scorer.extract_reasoning method."""

    def test_extract_reasoning(self) -> None:
        """Test extracting reasoning from LLM result."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            result = {"reasoning": "High quality content with deep analysis."}
            reasoning = scorer.extract_reasoning(result)

            assert reasoning == "High quality content with deep analysis."

    def test_extract_reasoning_missing(self) -> None:
        """Test extracting reasoning when field is missing."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            reasoning = scorer.extract_reasoning({})

            assert reasoning is None


@pytest.mark.unit
class TestStage2ScorerCalculateConfidence:
    """Test Stage2Scorer.calculate_confidence method."""

    def test_high_confidence(self) -> None:
        """Test consistent scores produce high confidence."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            result = {
                "depth_score": 0.8,
                "uniqueness_score": 0.8,
                "relevance_score": 0.8,
            }

            confidence = scorer.calculate_confidence(result)

            # All same scores -> std_dev=0 -> confidence=1.0
            assert confidence == 1.0

    def test_low_confidence(self) -> None:
        """Test inconsistent scores produce low confidence."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            # Use very divergent scores: stdev > 0.5 to get confidence < 0.5
            result = {
                "depth_score": 0.0,
                "uniqueness_score": 1.0,
                "relevance_score": 0.5,
            }

            confidence = scorer.calculate_confidence(result)

            # High variance -> low confidence
            assert confidence < 0.7


@pytest.mark.unit
class TestStage2ScorerScoreCandidates:
    """Test Stage2Scorer.score_candidates method."""

    @pytest.mark.asyncio
    async def test_no_llm_returns_defaults(self) -> None:
        """Test scoring without LLM returns default scores."""
        from app.services.scoring.stage2.stage2_scorer import Stage2Scorer

        with patch("app.services.scoring.stage2.stage2_scorer.create_llm_client") as mock_create:
            mock_create.side_effect = Exception("No LLM")
            scorer = Stage2Scorer()

            candidates = [{"id": 1}, {"id": 2}]
            results = await scorer.score_candidates(candidates, {"id": 1})

            assert len(results) == 2
            for r in results:
                assert r["error"] is True
                assert r["depth_score"] == 0.5


# ---------------------------------------------------------------------------
# Scoring Stage1 __init__ Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestStage1Init:
    """Test Stage1 __init__ module exports."""

    def test_heuristic_scorer_importable(self) -> None:
        """Test HeuristicScorer is importable from __init__."""
        from app.services.scoring.stage1 import HeuristicScorer

        assert HeuristicScorer is not None

    def test_timeliness_scorer_importable(self) -> None:
        """Test TimelinessScorer is importable from __init__."""
        from app.services.scoring.stage1 import TimelinessScorer

        assert TimelinessScorer is not None

    def test_relevance_scorer_importable(self) -> None:
        """Test RelevanceScorer is importable from __init__."""
        from app.services.scoring.stage1 import RelevanceScorer

        assert RelevanceScorer is not None

    def test_stage1_all_exports(self) -> None:
        """Test __all__ exports contain the three scorers."""
        import app.services.scoring.stage1 as stage1_module

        assert hasattr(stage1_module, "HeuristicScorer")
        assert hasattr(stage1_module, "TimelinessScorer")
        assert hasattr(stage1_module, "RelevanceScorer")


# ---------------------------------------------------------------------------
# Scoring Stage2 __init__ Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestStage2Init:
    """Test Stage2 __init__ module exports."""

    def test_stage2_scorer_importable(self) -> None:
        """Test Stage2Scorer is importable from __init__."""
        from app.services.scoring.stage2 import Stage2Scorer

        assert Stage2Scorer is not None

    def test_stage2_all_exports(self) -> None:
        """Test __all__ exports contain Stage2Scorer."""
        import app.services.scoring.stage2 as stage2_module

        assert hasattr(stage2_module, "Stage2Scorer")
