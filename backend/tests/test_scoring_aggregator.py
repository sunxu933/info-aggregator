"""
Tests for Score Aggregator - Combines scores from all scoring dimensions.

Covers weighted aggregation of stage 1, stage 2, and final scores,
weight normalization, score breakdown, and batch aggregation.
"""

from typing import Any

import pytest

from app.services.scoring.aggregator import ScoreAggregator

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def aggregator() -> ScoreAggregator:
    """Aggregator with default weights."""
    return ScoreAggregator()


@pytest.fixture
def article_stage1_only() -> dict[str, Any]:
    """Article with only stage 1 scores."""
    return {
        "id": 1,
        "p1_relevance_score": 0.8,
        "p1_timeliness_score": 0.7,
        "p1_importance_score": 0.6,
    }


@pytest.fixture
def article_both_stages() -> dict[str, Any]:
    """Article with both stage 1 and stage 2 scores."""
    return {
        "id": 2,
        "p1_relevance_score": 0.8,
        "p1_timeliness_score": 0.7,
        "p1_importance_score": 0.6,
        "depth_score": 0.9,
        "uniqueness_score": 0.8,
        "p2_relevance_score": 0.85,
    }


# ---------------------------------------------------------------------------
# Initialization Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestAggregatorInit:
    """Test ScoreAggregator initialization."""

    def test_default_weights(self, aggregator: ScoreAggregator) -> None:
        """Test default weight normalization."""
        # Stage 1 weights should sum to 1.0
        s1_sum = aggregator.s1_relevance_w + aggregator.s1_timeliness_w + aggregator.s1_heuristic_w
        assert abs(s1_sum - 1.0) < 0.001

        # Stage 2 LLM weights (depth/uniqueness/relevance) sum to 0.75 by
        # design 6.3; the retained stage-1 dimensions (0.20 + 0.05) complete
        # the 5-dimension direct sum to 1.0.
        s2_sum = aggregator.s2_depth_w + aggregator.s2_uniqueness_w + aggregator.s2_relevance_w
        assert abs(s2_sum - 0.75) < 0.001
        assert abs(
            s2_sum
            + aggregator.STAGE2_TIMELINESS_RETENTION
            + aggregator.STAGE2_HEURISTIC_RETENTION
            - 1.0
        ) < 0.001

    def test_custom_weights(self) -> None:
        """Test custom weight normalization."""
        agg = ScoreAggregator(
            stage1_relevance_weight=0.5,
            stage1_timeliness_weight=0.3,
            stage1_heuristic_weight=0.2,
            stage2_depth_weight=0.6,
            stage2_uniqueness_weight=0.2,
            stage2_relevance_weight=0.2,
        )

        assert abs(agg.s1_relevance_w - 0.5) < 0.001
        assert abs(agg.s1_timeliness_w - 0.3) < 0.001
        assert abs(agg.s1_heuristic_w - 0.2) < 0.001

    def test_weight_constants(self) -> None:
        """Test weight constant values."""
        assert ScoreAggregator.STAGE1_RELEVANCE_WEIGHT == 0.40
        assert ScoreAggregator.STAGE1_TIMELINESS_WEIGHT == 0.30
        assert ScoreAggregator.STAGE1_HEURISTIC_WEIGHT == 0.30
        assert ScoreAggregator.STAGE2_DEPTH_WEIGHT == 0.25
        assert ScoreAggregator.STAGE2_UNIQUENESS_WEIGHT == 0.25
        assert ScoreAggregator.STAGE2_RELEVANCE_WEIGHT == 0.25
        assert ScoreAggregator.STAGE2_TIMELINESS_RETENTION == 0.20
        assert ScoreAggregator.STAGE2_HEURISTIC_RETENTION == 0.05
        assert ScoreAggregator.FINAL_STAGE1_WEIGHT == 0.30
        assert ScoreAggregator.FINAL_STAGE2_WEIGHT == 0.70


# ---------------------------------------------------------------------------
# aggregate_stage1 Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestAggregateStage1:
    """Test stage 1 score aggregation."""

    def test_aggregate_stage1_basic(
        self, aggregator: ScoreAggregator, article_stage1_only: dict
    ) -> None:
        """Test basic stage 1 aggregation."""
        score = aggregator.aggregate_stage1(article_stage1_only)

        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0
        # 0.8*0.4 + 0.7*0.3 + 0.6*0.3 = 0.32 + 0.21 + 0.18 = 0.71
        assert abs(score - 0.71) < 0.01

    def test_aggregate_stage1_with_alternative_keys(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test stage 1 aggregation with alternative field names."""
        article = {
            "relevance_score_stage1": 0.8,
            "timeliness_score": 0.7,
            "heuristic_score": 0.6,
        }

        score = aggregator.aggregate_stage1(article)

        assert abs(score - 0.71) < 0.01

    def test_aggregate_stage1_missing_scores(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test stage 1 aggregation with missing scores defaults to 0.5."""
        article = {"id": 1}

        score = aggregator.aggregate_stage1(article)

        # All defaults to 0.5: 0.5*0.4 + 0.5*0.3 + 0.5*0.3 = 0.5
        assert abs(score - 0.5) < 0.01

    def test_aggregate_stage1_keeps_zero_scores(
        self, aggregator: ScoreAggregator
    ) -> None:
        """A real 0.0 score must not be replaced by the 0.5 default.

        The fallback used ``a or b``: 0.0 is falsy, so a genuinely worthless
        article was silently promoted to the 0.5 neutral score.
        """
        article = {
            "p1_relevance_score": 0.0,
            "p1_timeliness_score": 0.0,
            "p1_importance_score": 0.0,
        }

        score = aggregator.aggregate_stage1(article)

        assert abs(score - 0.0) < 1e-9

    def test_aggregate_stage1_zero_relevance_is_not_upgraded(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Only the zeroed dimension drops; the others keep their value."""
        article = {
            "p1_relevance_score": 0.0,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
        }

        score = aggregator.aggregate_stage1(article)

        # 0.0*0.4 + 0.7*0.3 + 0.6*0.3 = 0.39
        assert abs(score - 0.39) < 0.01

    def test_aggregate_stage1_none_scores(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test stage 1 aggregation with None scores defaults to 0.5."""
        article = {
            "p1_relevance_score": None,
            "p1_timeliness_score": None,
            "p1_importance_score": None,
        }

        score = aggregator.aggregate_stage1(article)

        assert abs(score - 0.5) < 0.01

    def test_aggregate_stage1_clamps_to_range(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test stage 1 aggregation clamps score to [0, 1]."""
        # With custom weights that could produce out-of-range values
        article = {
            "p1_relevance_score": 2.0,
            "p1_timeliness_score": 2.0,
            "p1_importance_score": 2.0,
        }

        score = aggregator.aggregate_stage1(article)

        assert score == 1.0

    def test_aggregate_stage1_zero_scores(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test stage 1 aggregation with all zero scores.

        A genuine 0.0 must survive: the old fallback chain used ``or 0.5``,
        and 0.0 is falsy, so a worthless article was silently promoted to
        the neutral 0.5 score.
        """
        article = {
            "p1_relevance_score": 0.0,
            "p1_timeliness_score": 0.0,
            "p1_importance_score": 0.0,
        }

        score = aggregator.aggregate_stage1(article)

        assert abs(score - 0.0) < 1e-9


# ---------------------------------------------------------------------------
# aggregate_stage2 Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestAggregateStage2:
    """Test stage 2 score aggregation."""

    def test_aggregate_stage2_basic(
        self, aggregator: ScoreAggregator, article_both_stages: dict
    ) -> None:
        """Test basic stage 2 aggregation."""
        score = aggregator.aggregate_stage2(article_both_stages)

        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0

    def test_aggregate_stage2_formula(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test stage 2 aggregation formula correctness."""
        article = {
            "depth_score": 0.9,
            "uniqueness_score": 0.8,
            "p2_relevance_score": 0.85,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
        }

        score = aggregator.aggregate_stage2(article)

        # LLM score uses normalized weights: 40/105, 35/105, 25/105
        # Then: llm_score * 0.75 + timeliness * 0.20 + heuristic * 0.05
        # Since 0.0 is not used, these should compute directly
        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0
        # Verify the score is within expected range
        assert score > 0.5

    def test_aggregate_stage2_missing_scores(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test stage 2 aggregation with missing scores defaults to 0.5."""
        article = {"depth_score": None, "uniqueness_score": None, "p2_relevance_score": None}

        score = aggregator.aggregate_stage2(article)

        # All defaults to 0.5
        assert abs(score - 0.5) < 0.01

    def test_aggregate_stage2_with_alternative_keys(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test stage 2 aggregation with alternative field names."""
        article = {
            "depth_score": 0.9,
            "uniqueness_score": 0.8,
            "relevance_score_stage2": 0.85,
            "timeliness_score": 0.7,
            "heuristic_score": 0.6,
        }

        score = aggregator.aggregate_stage2(article)

        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0

    def test_aggregate_stage2_zero_scores(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test stage 2 aggregation when all scores are 0.0.

        Every dimension keeps its 0.0: the fallback picks the first value
        that is not None, so a falsy 0.0 is no longer mistaken for a
        missing score and promoted to the 0.5 neutral value.
        """
        article = {
            "depth_score": 0.0,
            "uniqueness_score": 0.0,
            "p2_relevance_score": 0.0,
            "p1_timeliness_score": 0.0,
            "p1_importance_score": 0.0,
        }

        score = aggregator.aggregate_stage2(article)

        # Design 6.3 five-dimension direct sum, all zeros:
        # depth 0.0*0.25 + uniqueness 0.0*0.25 + relevance_s2 0.0*0.25
        #   + timeliness 0.0*0.20 + heuristic 0.0*0.05 = 0.0
        assert abs(score - 0.0) < 1e-9

    def test_aggregate_stage2_zero_relevance_is_not_upgraded(
        self, aggregator: ScoreAggregator
    ) -> None:
        """A zero LLM relevance keeps its 25% weight as zero."""
        article = {
            "depth_score": 0.9,
            "uniqueness_score": 0.8,
            "p2_relevance_score": 0.0,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
        }

        score = aggregator.aggregate_stage2(article)

        # 0.9*0.25 + 0.8*0.25 + 0.0*0.25 + 0.7*0.20 + 0.6*0.05
        # = 0.225 + 0.2 + 0 + 0.14 + 0.03 = 0.595
        assert abs(score - 0.595) < 0.01

    def test_aggregate_stage2_clamps_to_range(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test stage 2 aggregation clamps score to [0, 1]."""
        article = {
            "depth_score": 5.0,
            "uniqueness_score": 5.0,
            "p2_relevance_score": 5.0,
            "p1_timeliness_score": 5.0,
            "p1_importance_score": 5.0,
        }

        score = aggregator.aggregate_stage2(article)

        assert score == 1.0


# ---------------------------------------------------------------------------
# calculate_final Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCalculateFinal:
    """Test final score calculation."""

    def test_calculate_final_with_stage2(
        self, aggregator: ScoreAggregator, article_both_stages: dict
    ) -> None:
        """Test final score with both stages."""
        final = aggregator.calculate_final(article_both_stages)

        assert isinstance(final, float)
        assert 0.0 <= final <= 1.0

        # stage1 * 0.30 + stage2 * 0.70
        stage1 = aggregator.aggregate_stage1(article_both_stages)
        stage2 = aggregator.aggregate_stage2(article_both_stages)
        expected = stage1 * 0.30 + stage2 * 0.70

        assert abs(final - expected) < 0.01

    def test_calculate_final_stage1_only(
        self, aggregator: ScoreAggregator, article_stage1_only: dict
    ) -> None:
        """Test final score with only stage 1."""
        final = aggregator.calculate_final(article_stage1_only)

        # Without stage 2, final = stage1
        stage1 = aggregator.aggregate_stage1(article_stage1_only)
        assert abs(final - stage1) < 0.01

    def test_calculate_final_with_p2_raw_score(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test final score detects stage 2 via p2_raw_score."""
        article = {
            "p1_relevance_score": 0.8,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
            "p2_raw_score": 0.85,
        }

        final = aggregator.calculate_final(article)

        # Should use stage 2 weighting since p2_raw_score is present
        stage1 = aggregator.aggregate_stage1(article)
        stage2 = aggregator.aggregate_stage2(article)
        expected = stage1 * 0.30 + stage2 * 0.70

        assert abs(final - expected) < 0.01

    def test_calculate_final_depth_score_present_no_p2_raw(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test final score detects stage 2 via depth_score alone (no p2_raw_score)."""
        article = {
            "p1_relevance_score": 0.8,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
            "depth_score": 0.9,
        }

        final = aggregator.calculate_final(article)

        # depth_score is not None, so has_stage2 is True
        stage1 = aggregator.aggregate_stage1(article)
        stage2 = aggregator.aggregate_stage2(article)
        expected = stage1 * 0.30 + stage2 * 0.70

        assert abs(final - expected) < 0.01

    def test_calculate_final_p2_raw_score_present_no_depth(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test final score detects stage 2 via p2_raw_score alone (no depth_score)."""
        article = {
            "p1_relevance_score": 0.8,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
            "p2_raw_score": 0.85,
        }

        final = aggregator.calculate_final(article)

        # p2_raw_score is not None, so has_stage2 is True
        stage1 = aggregator.aggregate_stage1(article)
        stage2 = aggregator.aggregate_stage2(article)
        expected = stage1 * 0.30 + stage2 * 0.70

        assert abs(final - expected) < 0.01

    def test_calculate_final_no_stage2_indicators(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test final score uses stage1 only when neither depth_score nor p2_raw_score present."""
        article = {
            "p1_relevance_score": 0.8,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
            "uniqueness_score": 0.8,
            "p2_relevance_score": 0.85,
        }

        final = aggregator.calculate_final(article)

        # Neither depth_score nor p2_raw_score, so has_stage2 is False
        stage1 = aggregator.aggregate_stage1(article)
        assert abs(final - stage1) < 0.01

    def test_calculate_final_clamps_to_range(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test final score clamps to [0, 1]."""
        article = {
            "p1_relevance_score": 0.0,
            "p1_timeliness_score": 0.0,
            "p1_importance_score": 0.0,
        }

        final = aggregator.calculate_final(article)

        # 0.0 is falsy so `or 0.5` applies, resulting in 0.5
        assert isinstance(final, float)
        assert 0.0 <= final <= 1.0


# ---------------------------------------------------------------------------
# aggregate_articles Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestAggregateArticles:
    """Test batch article aggregation."""

    async def test_aggregate_articles_basic(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test basic batch aggregation."""
        articles = [
            {
                "id": 1,
                "p1_relevance_score": 0.8,
                "p1_timeliness_score": 0.7,
                "p1_importance_score": 0.6,
            },
            {
                "id": 2,
                "p1_relevance_score": 0.5,
                "p1_timeliness_score": 0.5,
                "p1_importance_score": 0.5,
                "depth_score": 0.9,
                "uniqueness_score": 0.8,
                "p2_relevance_score": 0.85,
            },
        ]

        results = await aggregator.aggregate_articles(articles)

        assert len(results) == 2
        for article in results:
            assert "stage1_score" in article
            assert "final_score" in article

        # Article 2 should have stage2_score
        assert results[1]["stage2_score"] is not None
        # Article 1 should not have stage2_score
        assert results[0]["stage2_score"] is None

    async def test_aggregate_articles_stage2_via_p2_raw_score(
        self, aggregator: ScoreAggregator
    ) -> None:
        """A11 回归：只有 p2_raw_score 没有 depth_score 的文章也要算 stage2_score。

        final（calculate_final）的口径是 depth_score 或 p2_raw_score 任一
        存在即有阶段二；aggregate_articles 之前只看 depth_score，同一篇
        文章 final 按 stage2 加权、stage2_score 却是 None —— 两处口径
        不一致。修复后 depth 走 aggregate_stage2 的默认值（0.5）。
        """
        article = {
            "id": 1,
            "p1_relevance_score": 0.8,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
            "p2_raw_score": 0.85,
            "uniqueness_score": 0.6,
            "p2_relevance_score": 0.9,
        }

        results = await aggregator.aggregate_articles([article])

        assert results[0]["stage2_score"] is not None
        # 与 calculate_final 的 stage2 输入保持同一口径
        expected_stage2 = aggregator.aggregate_stage2(results[0])
        assert results[0]["stage2_score"] == pytest.approx(expected_stage2)

    async def test_aggregate_articles_no_stage2_stays_none(
        self, aggregator: ScoreAggregator
    ) -> None:
        """A11：depth 和 p2_raw_score 都不存在时 stage2_score 仍为 None。"""
        article = {
            "id": 1,
            "p1_relevance_score": 0.8,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
        }

        results = await aggregator.aggregate_articles([article])

        assert results[0]["stage2_score"] is None

    async def test_aggregate_articles_empty(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test batch aggregation with empty list."""
        results = await aggregator.aggregate_articles([])

        assert results == []

    async def test_aggregate_articles_error_handling(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test batch aggregation handles errors gracefully."""
        # Create an article that will cause an error in aggregation
        # by having a non-numeric value that breaks the calculation
        articles = [
            {"id": 1, "p1_relevance_score": "invalid"},
        ]

        results = await aggregator.aggregate_articles(articles)

        # Should still return results with default scores
        assert len(results) == 1
        assert results[0]["final_score"] == 0.5

    async def test_aggregate_articles_multiple_errors(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test batch aggregation handles multiple articles with errors."""
        articles = [
            {"id": 1, "p1_relevance_score": "invalid"},
            {"id": 2, "p1_relevance_score": {"bad": "type"}},
            {"id": 3, "p1_relevance_score": 0.8, "p1_timeliness_score": 0.7, "p1_importance_score": 0.6},
        ]

        results = await aggregator.aggregate_articles(articles)

        assert len(results) == 3
        # Error articles get default scores
        assert results[0]["final_score"] == 0.5
        assert results[0]["stage2_score"] is None
        assert results[1]["final_score"] == 0.5
        assert results[1]["stage2_score"] is None
        # Valid article gets computed scores
        assert results[2]["final_score"] != 0.5
        assert results[2]["stage1_score"] is not None


# ---------------------------------------------------------------------------
# calculate_score_breakdown Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCalculateScoreBreakdown:
    """Test score breakdown calculation."""

    def test_breakdown_with_both_stages(
        self, aggregator: ScoreAggregator, article_both_stages: dict
    ) -> None:
        """Test breakdown with both stages present."""
        breakdown = aggregator.calculate_score_breakdown(article_both_stages)

        assert "stage1" in breakdown
        assert "stage2" in breakdown
        assert "final" in breakdown

        assert "relevance" in breakdown["stage1"]
        assert "timeliness" in breakdown["stage1"]
        assert "heuristic" in breakdown["stage1"]
        assert "aggregated" in breakdown["stage1"]

        assert "depth" in breakdown["stage2"]
        assert "uniqueness" in breakdown["stage2"]
        assert "relevance" in breakdown["stage2"]
        assert breakdown["stage2"]["aggregated"] is not None

        assert "score" in breakdown["final"]
        assert "stage1_weight" in breakdown["final"]
        assert "stage2_weight" in breakdown["final"]

    def test_breakdown_stage1_only(
        self, aggregator: ScoreAggregator, article_stage1_only: dict
    ) -> None:
        """Test breakdown with only stage 1."""
        breakdown = aggregator.calculate_score_breakdown(article_stage1_only)

        assert breakdown["stage2"]["aggregated"] is None

    def test_breakdown_missing_scores(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test breakdown with missing scores uses defaults."""
        article = {"id": 1}
        breakdown = aggregator.calculate_score_breakdown(article)

        assert breakdown["stage1"]["relevance"] == 0.5
        assert breakdown["stage1"]["timeliness"] == 0.5
        assert breakdown["stage1"]["heuristic"] == 0.5

    def test_breakdown_stage2_none_without_depth_score(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test breakdown has stage2 aggregated as None when depth_score is absent."""
        article = {
            "id": 1,
            "p1_relevance_score": 0.8,
            "p1_timeliness_score": 0.7,
            "p1_importance_score": 0.6,
            "uniqueness_score": 0.8,
            "p2_relevance_score": 0.85,
        }
        breakdown = aggregator.calculate_score_breakdown(article)

        # depth_score is missing so stage2 aggregated should be None
        assert breakdown["stage2"]["aggregated"] is None
        # But individual stage2 fields should still have values
        assert breakdown["stage2"]["uniqueness"] == 0.8
        assert breakdown["stage2"]["relevance"] == 0.85


# ---------------------------------------------------------------------------
# set_stage1_weights Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSetStage1Weights:
    """Test stage 1 weight modification."""

    def test_set_stage1_weights(self, aggregator: ScoreAggregator) -> None:
        """Test setting custom stage 1 weights."""
        aggregator.set_stage1_weights(
            relevance=0.5, timeliness=0.3, heuristic=0.2
        )

        assert abs(aggregator.s1_relevance_w - 0.5) < 0.001
        assert abs(aggregator.s1_timeliness_w - 0.3) < 0.001
        assert abs(aggregator.s1_heuristic_w - 0.2) < 0.001

    def test_set_stage1_weights_normalization(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test that stage 1 weights are normalized to sum to 1.0."""
        aggregator.set_stage1_weights(
            relevance=5, timeliness=3, heuristic=2
        )

        total = aggregator.s1_relevance_w + aggregator.s1_timeliness_w + aggregator.s1_heuristic_w
        assert abs(total - 1.0) < 0.001

    def test_set_stage1_weights_affects_aggregation(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test that changing stage 1 weights affects aggregation."""
        article = {
            "p1_relevance_score": 1.0,
            "p1_timeliness_score": 0.0,
            "p1_importance_score": 0.0,
        }

        aggregator.set_stage1_weights(
            relevance=1.0, timeliness=0.0, heuristic=0.0
        )
        score_high_relevance = aggregator.aggregate_stage1(article)

        aggregator.set_stage1_weights(
            relevance=0.0, timeliness=1.0, heuristic=0.0
        )
        score_high_timeliness = aggregator.aggregate_stage1(article)

        assert score_high_relevance > score_high_timeliness

    def test_set_stage1_weights_large_values(self) -> None:
        """Test stage 1 weights with very large values are normalized correctly."""
        agg = ScoreAggregator()
        agg.set_stage1_weights(relevance=1000, timeliness=500, heuristic=500)

        total = agg.s1_relevance_w + agg.s1_timeliness_w + agg.s1_heuristic_w
        assert abs(total - 1.0) < 0.001
        assert abs(agg.s1_relevance_w - 0.5) < 0.001
        assert abs(agg.s1_timeliness_w - 0.25) < 0.001
        assert abs(agg.s1_heuristic_w - 0.25) < 0.001

    def test_set_stage1_weights_zero_value_excluded(self) -> None:
        """Test stage 1 weights with one zero value normalizes remaining two."""
        agg = ScoreAggregator()
        agg.set_stage1_weights(relevance=0.0, timeliness=0.3, heuristic=0.7)

        total = agg.s1_relevance_w + agg.s1_timeliness_w + agg.s1_heuristic_w
        assert abs(total - 1.0) < 0.001
        assert abs(agg.s1_relevance_w - 0.0) < 0.001
        assert abs(agg.s1_timeliness_w - 0.3) < 0.001
        assert abs(agg.s1_heuristic_w - 0.7) < 0.001


# ---------------------------------------------------------------------------
# set_stage2_weights Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSetStage2Weights:
    """Test stage 2 weight modification."""

    def test_set_stage2_weights(self, aggregator: ScoreAggregator) -> None:
        """Test setting custom stage 2 weights."""
        aggregator.set_stage2_weights(
            depth=0.6, uniqueness=0.2, relevance=0.2
        )

        assert abs(aggregator.s2_depth_w - 0.6) < 0.001
        assert abs(aggregator.s2_uniqueness_w - 0.2) < 0.001
        assert abs(aggregator.s2_relevance_w - 0.2) < 0.001

    def test_set_stage2_weights_normalization(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test that stage 2 weights are normalized to sum to 1.0."""
        aggregator.set_stage2_weights(
            depth=7, uniqueness=2, relevance=1
        )

        total = aggregator.s2_depth_w + aggregator.s2_uniqueness_w + aggregator.s2_relevance_w
        assert abs(total - 1.0) < 0.001

    def test_set_stage2_weights_affects_aggregation(
        self, aggregator: ScoreAggregator
    ) -> None:
        """Test that changing stage 2 weights affects aggregation."""
        article = {
            "depth_score": 1.0,
            "uniqueness_score": 0.0,
            "p2_relevance_score": 0.0,
            "p1_timeliness_score": 0.5,
            "p1_importance_score": 0.5,
        }

        aggregator.set_stage2_weights(
            depth=1.0, uniqueness=0.0, relevance=0.0
        )
        score_high_depth = aggregator.aggregate_stage2(article)

        aggregator.set_stage2_weights(
            depth=0.0, uniqueness=1.0, relevance=0.0
        )
        score_high_uniqueness = aggregator.aggregate_stage2(article)

        assert score_high_depth > score_high_uniqueness

    def test_set_stage2_weights_large_values(self) -> None:
        """Test stage 2 weights with very large values are normalized correctly."""
        agg = ScoreAggregator()
        agg.set_stage2_weights(depth=2000, uniqueness=1000, relevance=500)

        total = agg.s2_depth_w + agg.s2_uniqueness_w + agg.s2_relevance_w
        assert abs(total - 1.0) < 0.001
        # 2000/3500 ≈ 0.5714, 1000/3500 ≈ 0.2857, 500/3500 ≈ 0.1429
        assert abs(agg.s2_depth_w - (2000 / 3500)) < 0.001
        assert abs(agg.s2_uniqueness_w - (1000 / 3500)) < 0.001
        assert abs(agg.s2_relevance_w - (500 / 3500)) < 0.001

    def test_set_stage2_weights_zero_value_excluded(self) -> None:
        """Test stage 2 weights with one zero value normalizes remaining two."""
        agg = ScoreAggregator()
        agg.set_stage2_weights(depth=0.0, uniqueness=0.4, relevance=0.6)

        total = agg.s2_depth_w + agg.s2_uniqueness_w + agg.s2_relevance_w
        assert abs(total - 1.0) < 0.001
        assert abs(agg.s2_depth_w - 0.0) < 0.001
        assert abs(agg.s2_uniqueness_w - 0.4) < 0.001
        assert abs(agg.s2_relevance_w - 0.6) < 0.001
