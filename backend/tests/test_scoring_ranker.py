"""
Tests for Scoring Ranker - Article ranking and selection utilities.

Covers top-N selection, candidate filtering, deduplication,
domain ranking, score/date filtering, percentile calculation,
diverse selection, and tie-breaking.
"""

from datetime import datetime
from typing import Any

import pytest

from app.services.scoring.ranker import Ranker


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def ranker() -> Ranker:
    """Ranker with default configuration."""
    return Ranker(top_n=3, candidate_n=5, min_score=0.5)


@pytest.fixture
def sample_articles() -> list[dict[str, Any]]:
    """Sample articles with various scores."""
    return [
        {"id": 1, "final_score": 0.9, "published_at": datetime(2024, 6, 15), "domain_id": 1, "source_id": "src_a"},
        {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 14), "domain_id": 1, "source_id": "src_b"},
        {"id": 3, "final_score": 0.7, "published_at": datetime(2024, 6, 13), "domain_id": 2, "source_id": "src_a"},
        {"id": 4, "final_score": 0.6, "published_at": datetime(2024, 6, 12), "domain_id": 1, "source_id": "src_c"},
        {"id": 5, "final_score": 0.4, "published_at": datetime(2024, 6, 11), "domain_id": 2, "source_id": "src_b"},
        {"id": 6, "final_score": 0.3, "published_at": datetime(2024, 6, 10), "domain_id": 3, "source_id": "src_a"},
    ]


@pytest.fixture
def articles_with_duplicates() -> list[dict[str, Any]]:
    """Articles with duplicate group IDs."""
    return [
        {"id": 1, "final_score": 0.9, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 15)},
        {"id": 2, "final_score": 0.8, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 14)},
        {"id": 3, "final_score": 0.7, "duplicate_group_id": "grp_b", "published_at": datetime(2024, 6, 13)},
        {"id": 4, "final_score": 0.6, "duplicate_group_id": "grp_b", "published_at": datetime(2024, 6, 16)},
        {"id": 5, "final_score": 0.5, "published_at": datetime(2024, 6, 12)},
    ]


# ---------------------------------------------------------------------------
# Initialization Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRankerInit:
    """Test Ranker initialization."""

    def test_default_config(self) -> None:
        """Test ranker with default configuration."""
        r = Ranker()
        assert r.top_n == Ranker.DEFAULT_TOP_N
        assert r.candidate_n == Ranker.DEFAULT_CANDIDATE_N
        assert r.min_score == Ranker.DEFAULT_MIN_SCORE

    def test_custom_config(self) -> None:
        """Test ranker with custom configuration."""
        r = Ranker(top_n=10, candidate_n=50, min_score=0.6)
        assert r.top_n == 10
        assert r.candidate_n == 50
        assert r.min_score == 0.6


# ---------------------------------------------------------------------------
# select_top_n Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSelectTopN:
    """Test top-N article selection."""

    def test_select_top_n_basic(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test basic top-N selection."""
        results = ranker.select_top_n(sample_articles)

        assert len(results) == 3
        assert results[0]["final_score"] == 0.9
        assert results[1]["final_score"] == 0.8
        assert results[2]["final_score"] == 0.7

    def test_select_top_n_custom_n(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test top-N selection with custom N."""
        results = ranker.select_top_n(sample_articles, n=2)

        assert len(results) == 2
        assert results[0]["final_score"] == 0.9

    def test_select_top_n_empty_list(self, ranker: Ranker) -> None:
        """Test top-N selection with empty list."""
        results = ranker.select_top_n([])

        assert results == []

    def test_select_top_n_fewer_than_n(
        self, ranker: Ranker
    ) -> None:
        """Test top-N when fewer articles than N."""
        articles = [{"id": 1, "final_score": 0.9}]
        results = ranker.select_top_n(articles, n=5)

        assert len(results) == 1

    def test_select_top_n_tie_handling(self, ranker: Ranker) -> None:
        """Test top-N includes tied scores at boundary."""
        articles = [
            {"id": 1, "final_score": 0.9, "published_at": datetime(2024, 6, 15)},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 14)},
            {"id": 3, "final_score": 0.8, "published_at": datetime(2024, 6, 13)},
            {"id": 4, "final_score": 0.7, "published_at": datetime(2024, 6, 12)},
        ]

        results = ranker.select_top_n(articles, n=2)

        # Articles 2 and 3 tie at 0.8, both should be included
        assert len(results) >= 2
        assert results[0]["final_score"] == 0.9

    def test_select_top_n_missing_final_score(
        self, ranker: Ranker
    ) -> None:
        """Test top-N handles articles without final_score."""
        articles = [
            {"id": 1},
            {"id": 2, "final_score": 0.8},
        ]
        results = ranker.select_top_n(articles, n=2)

        assert len(results) == 2
        assert results[0]["final_score"] == 0.8

    def test_select_top_n_newer_article_preferred_on_tie(
        self, ranker: Ranker
    ) -> None:
        """Test that newer articles are preferred when scores tie."""
        articles = [
            {"id": 1, "final_score": 0.8, "published_at": datetime(2024, 6, 10)},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 15)},
        ]
        results = ranker.select_top_n(articles, n=2)

        assert results[0]["id"] == 2


# ---------------------------------------------------------------------------
# select_candidates Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSelectCandidates:
    """Test candidate selection for stage 2."""

    def test_select_candidates_basic(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test basic candidate selection."""
        # Add stage1_score to articles
        for i, a in enumerate(sample_articles):
            a["stage1_score"] = a["final_score"]

        results = ranker.select_candidates(sample_articles)

        assert len(results) <= 5
        for a in results:
            assert a.get("stage1_score", 0) >= 0.5

    def test_select_candidates_custom_params(
        self, ranker: Ranker
    ) -> None:
        """Test candidate selection with custom parameters."""
        articles = [
            {"id": 1, "stage1_score": 0.9},
            {"id": 2, "stage1_score": 0.7},
            {"id": 3, "stage1_score": 0.3},
        ]

        results = ranker.select_candidates(
            articles, n=2, min_score=0.5, use_stage1=True
        )

        assert len(results) == 2
        assert all(a["stage1_score"] >= 0.5 for a in results)

    def test_select_candidates_empty_list(self, ranker: Ranker) -> None:
        """Test candidate selection with empty list."""
        results = ranker.select_candidates([])

        assert results == []

    def test_select_candidates_all_below_threshold(
        self, ranker: Ranker
    ) -> None:
        """Test candidate selection when all articles are below threshold."""
        articles = [
            {"id": 1, "stage1_score": 0.3},
            {"id": 2, "stage1_score": 0.2},
        ]

        results = ranker.select_candidates(articles, min_score=0.5)

        assert results == []

    def test_select_candidates_use_final_score(
        self, ranker: Ranker
    ) -> None:
        """Test candidate selection using final_score instead of stage1_score."""
        articles = [
            {"id": 1, "final_score": 0.9, "stage1_score": 0.3},
            {"id": 2, "final_score": 0.7, "stage1_score": 0.2},
        ]

        results = ranker.select_candidates(
            articles, use_stage1=False, min_score=0.5
        )

        assert len(results) == 2


# ---------------------------------------------------------------------------
# deduplicate_ranked Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestDeduplicateRanked:
    """Test deduplication and re-ranking."""

    def test_deduplicate_best_strategy(
        self, ranker: Ranker, articles_with_duplicates: list[dict]
    ) -> None:
        """Test deduplication keeping best score per group."""
        results = ranker.deduplicate_ranked(
            articles_with_duplicates, keep_strategy="best"
        )

        # grp_a: id=1 (0.9) wins over id=2 (0.8)
        # grp_b: id=3 (0.7) wins over id=4 (0.6)
        # id=5 is ungrouped
        assert len(results) == 3
        group_reps = [a for a in results if a.get("is_group_representative")]
        assert len(group_reps) == 2

    def test_deduplicate_newest_strategy(
        self, ranker: Ranker, articles_with_duplicates: list[dict]
    ) -> None:
        """Test deduplication keeping newest per group."""
        results = ranker.deduplicate_ranked(
            articles_with_duplicates, keep_strategy="newest"
        )

        # grp_b: id=4 (June 16) is newer than id=3 (June 13)
        group_b_rep = next(
            a for a in results if a.get("is_group_representative") and a["id"] == 4
        )
        assert group_b_rep is not None

    def test_deduplicate_first_strategy(
        self, ranker: Ranker, articles_with_duplicates: list[dict]
    ) -> None:
        """Test deduplication keeping first per group."""
        results = ranker.deduplicate_ranked(
            articles_with_duplicates, keep_strategy="first"
        )

        # First article in each group is kept
        assert len(results) == 3

    def test_deduplicate_empty_list(self, ranker: Ranker) -> None:
        """Test deduplication with empty list."""
        results = ranker.deduplicate_ranked([])

        assert results == []

    def test_deduplicate_no_groups(self, ranker: Ranker) -> None:
        """Test deduplication with no duplicate groups."""
        articles = [
            {"id": 1, "final_score": 0.9, "published_at": datetime(2024, 6, 15)},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 14)},
        ]

        results = ranker.deduplicate_ranked(articles)

        assert len(results) == 2

    def test_deduplicate_custom_group_key(self, ranker: Ranker) -> None:
        """Test deduplication with custom group key."""
        articles = [
            {"id": 1, "final_score": 0.9, "custom_group": "g1"},
            {"id": 2, "final_score": 0.8, "custom_group": "g1"},
        ]

        results = ranker.deduplicate_ranked(
            articles, group_key="custom_group", keep_strategy="best"
        )

        assert len(results) == 1
        assert results[0]["id"] == 1

    def test_deduplicate_marks_group_size(
        self, ranker: Ranker, articles_with_duplicates: list[dict]
    ) -> None:
        """Test that group representatives have group_size set."""
        results = ranker.deduplicate_ranked(articles_with_duplicates)

        for a in results:
            if a.get("is_group_representative"):
                assert a.get("group_size") is not None
                assert a["group_size"] >= 2


# ---------------------------------------------------------------------------
# rank_by_domain Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRankByDomain:
    """Test domain-specific ranking."""

    def test_rank_by_domain_basic(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test ranking articles by domain."""
        results = ranker.rank_by_domain(sample_articles, domain_id=1)

        assert all(a["domain_id"] == 1 for a in results)
        assert results[0]["final_score"] == 0.9

    def test_rank_by_domain_no_articles(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test ranking by domain with no matching articles."""
        results = ranker.rank_by_domain(sample_articles, domain_id=999)

        assert results == []

    def test_rank_by_domain_with_top_n(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test ranking by domain with custom top_n."""
        results = ranker.rank_by_domain(sample_articles, domain_id=1, top_n=1)

        assert len(results) == 1
        assert results[0]["final_score"] == 0.9


# ---------------------------------------------------------------------------
# filter_by_score_range Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestFilterByScoreRange:
    """Test score range filtering."""

    def test_filter_by_score_range_basic(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test basic score range filtering."""
        results = ranker.filter_by_score_range(
            sample_articles, min_score=0.6, max_score=0.8
        )

        for a in results:
            assert 0.6 <= a["final_score"] <= 0.8

    def test_filter_by_score_range_custom_key(
        self, ranker: Ranker
    ) -> None:
        """Test filtering with custom score key."""
        articles = [
            {"id": 1, "stage1_score": 0.9},
            {"id": 2, "stage1_score": 0.3},
        ]

        results = ranker.filter_by_score_range(
            articles, min_score=0.5, max_score=1.0, score_key="stage1_score"
        )

        assert len(results) == 1
        assert results[0]["id"] == 1

    def test_filter_by_score_range_no_match(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test filtering with range that matches nothing."""
        results = ranker.filter_by_score_range(
            sample_articles, min_score=0.95, max_score=1.0
        )

        assert results == []

    def test_filter_by_score_range_default_range(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test filtering with default range (0.0 to 1.0)."""
        results = ranker.filter_by_score_range(sample_articles)

        assert len(results) == len(sample_articles)


# ---------------------------------------------------------------------------
# filter_by_date Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestFilterByDate:
    """Test date range filtering."""

    def test_filter_by_start_date(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test filtering with start date only."""
        results = ranker.filter_by_date(
            sample_articles, start_date=datetime(2024, 6, 13)
        )

        assert all(
            a["published_at"] >= datetime(2024, 6, 13) for a in results
        )

    def test_filter_by_end_date(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test filtering with end date only."""
        results = ranker.filter_by_date(
            sample_articles, end_date=datetime(2024, 6, 13)
        )

        assert all(
            a["published_at"] <= datetime(2024, 6, 13) for a in results
        )

    def test_filter_by_date_range(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test filtering with both start and end dates."""
        results = ranker.filter_by_date(
            sample_articles,
            start_date=datetime(2024, 6, 12),
            end_date=datetime(2024, 6, 14),
        )

        for a in results:
            assert datetime(2024, 6, 12) <= a["published_at"] <= datetime(2024, 6, 14)

    def test_filter_by_date_string_input(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test filtering with ISO string dates."""
        results = ranker.filter_by_date(
            sample_articles,
            start_date="2024-06-13T00:00:00",
            end_date="2024-06-15T00:00:00",
        )

        assert len(results) >= 1

    def test_filter_by_date_no_dates(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test filtering with no date constraints."""
        results = ranker.filter_by_date(sample_articles)

        assert len(results) == len(sample_articles)

    def test_filter_by_date_missing_published_at(
        self, ranker: Ranker
    ) -> None:
        """Test filtering when articles lack published_at."""
        articles = [
            {"id": 1},
            {"id": 2, "published_at": datetime(2024, 6, 15)},
        ]

        results = ranker.filter_by_date(
            articles, start_date=datetime(2024, 6, 14)
        )

        assert len(results) == 1
        assert results[0]["id"] == 2


# ---------------------------------------------------------------------------
# calculate_percentiles Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCalculatePercentiles:
    """Test percentile calculation."""

    def test_calculate_percentiles_basic(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test basic percentile calculation."""
        percentiles = ranker.calculate_percentiles(sample_articles)

        assert isinstance(percentiles, dict)
        assert len(percentiles) == len(sample_articles)
        # Highest score should have highest percentile
        assert percentiles[1] > percentiles[6]

    def test_calculate_percentiles_empty(self, ranker: Ranker) -> None:
        """Test percentile calculation with empty list."""
        percentiles = ranker.calculate_percentiles([])

        assert percentiles == {}

    def test_calculate_percentiles_single_article(self, ranker: Ranker) -> None:
        """Test percentile calculation with single article."""
        articles = [{"id": 1, "final_score": 0.5}]
        percentiles = ranker.calculate_percentiles(articles)

        assert percentiles[1] == 100.0

    def test_calculate_percentiles_range(
        self, ranker: Ranker
    ) -> None:
        """Test that percentiles are in valid range."""
        articles = [
            {"id": i, "final_score": i * 0.1} for i in range(1, 11)
        ]
        percentiles = ranker.calculate_percentiles(articles)

        for pct in percentiles.values():
            assert 0.0 <= pct <= 100.0


# ---------------------------------------------------------------------------
# select_diverse Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSelectDiverse:
    """Test diverse article selection."""

    def test_select_diverse_basic(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test basic diverse selection."""
        results = ranker.select_diverse(sample_articles, n=3)

        assert len(results) <= 3
        # First selections should be from different sources
        sources = [a.get("source_id") for a in results]
        assert len(set(sources)) >= 1

    def test_select_diverse_ensures_variety(
        self, ranker: Ranker
    ) -> None:
        """Test that diverse selection picks from different sources first."""
        articles = [
            {"id": 1, "final_score": 0.9, "source_id": "src_a"},
            {"id": 2, "final_score": 0.8, "source_id": "src_a"},
            {"id": 3, "final_score": 0.7, "source_id": "src_b"},
            {"id": 4, "final_score": 0.6, "source_id": "src_c"},
        ]

        results = ranker.select_diverse(articles, n=3, diversity_field="source_id")

        # First round should pick one from each source
        sources = [a["source_id"] for a in results[:3]]
        assert len(set(sources)) == 3

    def test_select_diverse_fills_remaining(
        self, ranker: Ranker
    ) -> None:
        """Test that diverse selection fills remaining slots from top scores."""
        articles = [
            {"id": 1, "final_score": 0.9, "source_id": "src_a"},
            {"id": 2, "final_score": 0.8, "source_id": "src_a"},
            {"id": 3, "final_score": 0.7, "source_id": "src_a"},
        ]

        results = ranker.select_diverse(articles, n=3, diversity_field="source_id")

        assert len(results) == 3

    def test_select_diverse_empty(self, ranker: Ranker) -> None:
        """Test diverse selection with empty list."""
        results = ranker.select_diverse([], n=5)

        assert results == []

    def test_select_diverse_n_larger_than_articles(
        self, ranker: Ranker
    ) -> None:
        """Test diverse selection when N is larger than article count."""
        articles = [
            {"id": 1, "final_score": 0.9, "source_id": "src_a"},
        ]

        results = ranker.select_diverse(articles, n=10)

        assert len(results) == 1


# ---------------------------------------------------------------------------
# rank_with_tie_breaker Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRankWithTieBreaker:
    """Test ranking with tie-breaker fields."""

    def test_rank_with_default_tie_breaker(self, ranker: Ranker) -> None:
        """Test ranking with default tie-breaker fields."""
        articles = [
            {"id": 1, "final_score": 0.8, "published_at": datetime(2024, 6, 10)},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 15)},
        ]

        results = ranker.rank_with_tie_breaker(articles)

        # Newer article should come first (reverse=True)
        assert results[0]["id"] == 2

    def test_rank_with_custom_tie_breaker(self, ranker: Ranker) -> None:
        """Test ranking with custom tie-breaker fields."""
        articles = [
            {"id": 1, "final_score": 0.8, "custom_field": 10},
            {"id": 2, "final_score": 0.8, "custom_field": 20},
        ]

        results = ranker.rank_with_tie_breaker(
            articles, tie_breaker_fields=["custom_field"]
        )

        # Higher custom_field should come first (reverse=True)
        assert results[0]["id"] == 2

    def test_rank_with_no_ties(self, ranker: Ranker) -> None:
        """Test ranking when there are no ties."""
        articles = [
            {"id": 1, "final_score": 0.9},
            {"id": 2, "final_score": 0.7},
        ]

        results = ranker.rank_with_tie_breaker(articles)

        assert results[0]["id"] == 1

    def test_rank_with_empty_list(self, ranker: Ranker) -> None:
        """Test ranking with empty list."""
        results = ranker.rank_with_tie_breaker([])

        assert results == []

    def test_rank_with_published_at_timestamp(
        self, ranker: Ranker
    ) -> None:
        """Test that published_at with timestamp method is handled."""
        dt = datetime(2024, 6, 15)
        articles = [
            {"id": 1, "final_score": 0.8, "published_at": dt},
        ]

        results = ranker.rank_with_tie_breaker(articles)

        assert len(results) == 1


# ---------------------------------------------------------------------------
# Additional select_top_n Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSelectTopNAdditional:
    """Additional tests for top-N article selection edge cases."""

    def test_exactly_n_articles_no_tie(
        self, ranker: Ranker
    ) -> None:
        """Test top-N when exactly N articles exist with distinct scores."""
        articles = [
            {"id": 1, "final_score": 0.9, "published_at": datetime(2024, 6, 15)},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 14)},
            {"id": 3, "final_score": 0.7, "published_at": datetime(2024, 6, 13)},
        ]

        results = ranker.select_top_n(articles, n=3)

        assert len(results) == 3
        assert results[0]["final_score"] == 0.9
        assert results[1]["final_score"] == 0.8
        assert results[2]["final_score"] == 0.7

    def test_all_same_score_all_included_due_to_tie(
        self, ranker: Ranker
    ) -> None:
        """Test that all articles with same score are included via tie handling."""
        articles = [
            {"id": 1, "final_score": 0.8, "published_at": datetime(2024, 6, 15)},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 14)},
            {"id": 3, "final_score": 0.8, "published_at": datetime(2024, 6, 13)},
            {"id": 4, "final_score": 0.8, "published_at": datetime(2024, 6, 12)},
        ]

        # Request top 2, but all 4 share the same score
        results = ranker.select_top_n(articles, n=2)

        # Tie handling should include all articles with same score
        assert len(results) == 4
        for article in results:
            assert article["final_score"] == 0.8


# ---------------------------------------------------------------------------
# Additional select_candidates Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSelectCandidatesAdditional:
    """Additional tests for candidate selection edge cases."""

    def test_n_not_provided_uses_default_candidate_n(
        self, ranker: Ranker
    ) -> None:
        """Test that omitting n falls back to ranker's candidate_n."""
        # ranker fixture has candidate_n=5
        articles = [
            {"id": i, "stage1_score": 0.5 + i * 0.01} for i in range(10)
        ]

        results = ranker.select_candidates(articles)

        # Should return at most 5 (candidate_n) after filtering by min_score
        assert len(results) <= 5

    def test_min_score_not_provided_uses_default(
        self, ranker: Ranker
    ) -> None:
        """Test that omitting min_score falls back to ranker's default."""
        # ranker fixture has min_score=0.5
        articles = [
            {"id": 1, "stage1_score": 0.9},
            {"id": 2, "stage1_score": 0.4},
            {"id": 3, "stage1_score": 0.3},
        ]

        results = ranker.select_candidates(articles, n=10)

        # Only article with stage1_score >= 0.5 should remain
        assert len(results) == 1
        assert results[0]["stage1_score"] == 0.9

    def test_mix_stage1_and_final_score_sorting(
        self, ranker: Ranker
    ) -> None:
        """Test that use_stage1=False sorts by final_score, not stage1_score."""
        articles = [
            {"id": 1, "final_score": 0.9, "stage1_score": 0.2},
            {"id": 2, "final_score": 0.7, "stage1_score": 0.9},
            {"id": 3, "final_score": 0.5, "stage1_score": 0.8},
        ]

        # Use a small positive min_score to avoid falsy-zero fallback to default
        results_stage1 = ranker.select_candidates(
            articles, n=3, min_score=0.01, use_stage1=True
        )
        results_final = ranker.select_candidates(
            articles, n=3, min_score=0.01, use_stage1=False
        )

        # stage1 ordering: id=2 (0.9), id=3 (0.8), id=1 (0.2)
        assert results_stage1[0]["id"] == 2
        assert results_stage1[1]["id"] == 3
        assert results_stage1[2]["id"] == 1

        # final ordering: id=1 (0.9), id=2 (0.7), id=3 (0.5)
        assert results_final[0]["id"] == 1
        assert results_final[1]["id"] == 2
        assert results_final[2]["id"] == 3


# ---------------------------------------------------------------------------
# Additional deduplicate_ranked Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestDeduplicateRankedAdditional:
    """Additional tests for deduplication edge cases."""

    def test_none_published_at_with_newest_strategy_raises_type_error(
        self, ranker: Ranker
    ) -> None:
        """Test deduplication with newest strategy when published_at is None.

        The "newest" strategy uses max(key=published_at or ""), which cannot
        compare datetime with empty string, causing TypeError.
        """
        articles = [
            {"id": 1, "final_score": 0.9, "duplicate_group_id": "grp_a", "published_at": None},
            {"id": 2, "final_score": 0.8, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 15)},
        ]

        with pytest.raises(TypeError):
            ranker.deduplicate_ranked(articles, keep_strategy="newest")

    def test_none_published_at_with_best_strategy(
        self, ranker: Ranker
    ) -> None:
        """Test deduplication with best strategy works even with None published_at."""
        articles = [
            {"id": 1, "final_score": 0.9, "duplicate_group_id": "grp_a", "published_at": None},
            {"id": 2, "final_score": 0.8, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 15)},
        ]

        results = ranker.deduplicate_ranked(
            articles, keep_strategy="best"
        )

        # "best" strategy uses final_score, so id=1 (0.9) wins
        assert len(results) == 1
        assert results[0]["id"] == 1

    def test_all_articles_in_same_group(
        self, ranker: Ranker
    ) -> None:
        """Test deduplication when all articles belong to the same group."""
        articles = [
            {"id": 1, "final_score": 0.9, "duplicate_group_id": "grp_x", "published_at": datetime(2024, 6, 15)},
            {"id": 2, "final_score": 0.7, "duplicate_group_id": "grp_x", "published_at": datetime(2024, 6, 14)},
            {"id": 3, "final_score": 0.5, "duplicate_group_id": "grp_x", "published_at": datetime(2024, 6, 13)},
        ]

        results = ranker.deduplicate_ranked(
            articles, keep_strategy="best"
        )

        # Only one representative from the single group
        assert len(results) == 1
        assert results[0]["id"] == 1
        assert results[0]["is_group_representative"] is True
        assert results[0]["group_size"] == 3


# ---------------------------------------------------------------------------
# Additional filter_by_date Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestFilterByDateAdditional:
    """Additional tests for date filtering edge cases."""

    def test_only_end_date_no_start_date(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test filtering with only end_date provided (no start_date)."""
        results = ranker.filter_by_date(
            sample_articles, end_date=datetime(2024, 6, 12)
        )

        # All articles with published_at <= June 12 should be included
        for a in results:
            assert a["published_at"] <= datetime(2024, 6, 12)

    def test_article_with_none_published_at_filtered_out(
        self, ranker: Ranker
    ) -> None:
        """Test that articles with None published_at are filtered out when dates are set."""
        articles = [
            {"id": 1, "published_at": None},
            {"id": 2, "published_at": datetime(2024, 6, 15)},
            {"id": 3, "published_at": datetime(2024, 6, 10)},
        ]

        results = ranker.filter_by_date(
            articles, end_date=datetime(2024, 6, 14)
        )

        # Article with None published_at should be excluded
        assert all(a["published_at"] is not None for a in results)
        assert len(results) == 1
        assert results[0]["id"] == 3

    def test_only_end_date_string_format(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Test filtering with only end_date as ISO string."""
        results = ranker.filter_by_date(
            sample_articles, end_date="2024-06-12T00:00:00"
        )

        for a in results:
            assert a["published_at"] <= datetime(2024, 6, 12)


# ---------------------------------------------------------------------------
# Additional rank_with_tie_breaker Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRankWithTieBreakerAdditional:
    """Additional tests for tie-breaker ranking edge cases."""

    def test_none_published_at_with_default_tie_breaker_raises_type_error(
        self, ranker: Ranker
    ) -> None:
        """Test that None published_at causes TypeError with default tie-breaker.

        The rank_with_tie_breaker only handles None published_at when the field
        is "published_at" and value is truthy. When None, it falls through to
        the else branch and appends None to tie_breakers, which cannot be
        compared with float timestamps from other articles.
        """
        articles = [
            {"id": 1, "final_score": 0.8, "published_at": None},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 15)},
        ]

        with pytest.raises(TypeError):
            ranker.rank_with_tie_breaker(articles)

    def test_none_published_at_alone_in_rank(
        self, ranker: Ranker
    ) -> None:
        """Test ranking a single article with None published_at works fine."""
        articles = [
            {"id": 1, "final_score": 0.8, "published_at": None},
        ]

        results = ranker.rank_with_tie_breaker(articles)

        assert len(results) == 1
        assert results[0]["id"] == 1

    def test_none_tie_breaker_value_raises_type_error(
        self, ranker: Ranker
    ) -> None:
        """Test that None values for custom tie-breaker fields cause TypeError.

        The ranker only handles None for published_at (with timestamp fallback).
        Other fields with None values cannot be compared and raise TypeError.
        """
        articles = [
            {"id": 1, "final_score": 0.8, "custom_field": None},
            {"id": 2, "final_score": 0.8, "custom_field": 42},
        ]

        with pytest.raises(TypeError):
            ranker.rank_with_tie_breaker(
                articles, tie_breaker_fields=["custom_field"]
            )

    def test_non_published_at_tie_breaker_with_no_nones(
        self, ranker: Ranker
    ) -> None:
        """Test custom tie-breaker fields when all values are present."""
        articles = [
            {"id": 1, "final_score": 0.8, "custom_field": 10},
            {"id": 2, "final_score": 0.8, "custom_field": 42},
        ]

        results = ranker.rank_with_tie_breaker(
            articles, tie_breaker_fields=["custom_field"]
        )

        assert results[0]["id"] == 2
        assert results[1]["id"] == 1

    def test_multiple_tie_breaker_fields_all_present(
        self, ranker: Ranker
    ) -> None:
        """Test multiple tie-breaker fields when all values are present."""
        articles = [
            {"id": 1, "final_score": 0.8, "published_at": datetime(2024, 6, 15), "priority": 5},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 15), "priority": 10},
            {"id": 3, "final_score": 0.8, "published_at": datetime(2024, 6, 10), "priority": 20},
        ]

        results = ranker.rank_with_tie_breaker(
            articles, tie_breaker_fields=["published_at", "priority"]
        )

        # Same final_score; compare published_at timestamps desc, then priority desc
        # id=1 and id=2 have same published_at (June 15), id=2 has higher priority (10)
        assert results[0]["id"] == 2
        assert results[1]["id"] == 1
        assert results[2]["id"] == 3


# ---------------------------------------------------------------------------
# Additional calculate_percentiles Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCalculatePercentilesAdditional:
    """Additional tests for percentile calculation edge cases."""

    def test_two_articles_same_score(
        self, ranker: Ranker
    ) -> None:
        """Test percentile calculation with two articles having the same score."""
        articles = [
            {"id": 1, "final_score": 0.8},
            {"id": 2, "final_score": 0.8},
        ]

        percentiles = ranker.calculate_percentiles(articles)

        # Both should have the same percentile (100.0 since both are at the top)
        assert percentiles[1] == percentiles[2]
        assert percentiles[1] == 100.0

    def test_articles_with_none_id(
        self, ranker: Ranker
    ) -> None:
        """Test percentile calculation when article id is None."""
        articles = [
            {"id": None, "final_score": 0.9},
            {"id": None, "final_score": 0.5},
        ]

        percentiles = ranker.calculate_percentiles(articles)

        # Should still work, using None as key
        assert None in percentiles
        assert len(percentiles) >= 1

    def test_mixed_none_and_real_ids(
        self, ranker: Ranker
    ) -> None:
        """Test percentile calculation with mix of None and real IDs."""
        articles = [
            {"id": 1, "final_score": 0.9},
            {"id": None, "final_score": 0.5},
        ]

        percentiles = ranker.calculate_percentiles(articles)

        assert 1 in percentiles
        assert None in percentiles
        assert percentiles[1] > percentiles[None]


# ---------------------------------------------------------------------------
# Additional select_diverse Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSelectDiverseAdditional:
    """Additional tests for diverse selection edge cases."""

    def test_n_equals_1_returns_highest_scoring(
        self, ranker: Ranker
    ) -> None:
        """Test that n=1 returns just the highest scoring article."""
        articles = [
            {"id": 1, "final_score": 0.9, "source_id": "src_a"},
            {"id": 2, "final_score": 0.7, "source_id": "src_b"},
            {"id": 3, "final_score": 0.5, "source_id": "src_c"},
        ]

        results = ranker.select_diverse(articles, n=1)

        assert len(results) == 1
        assert results[0]["id"] == 1
        assert results[0]["final_score"] == 0.9

    def test_none_diversity_field_value(
        self, ranker: Ranker
    ) -> None:
        """Test diverse selection when some articles have None diversity_field."""
        articles = [
            {"id": 1, "final_score": 0.9, "source_id": "src_a"},
            {"id": 2, "final_score": 0.8, "source_id": None},
            {"id": 3, "final_score": 0.7, "source_id": "src_a"},
            {"id": 4, "final_score": 0.6, "source_id": None},
        ]

        results = ranker.select_diverse(articles, n=3, diversity_field="source_id")

        # First round: one from src_a, one from None group
        # Second round: fill from remaining
        assert len(results) == 3
        # First selected should be highest from src_a
        assert results[0]["source_id"] == "src_a"
        # Second selected should be from None group
        assert results[1]["source_id"] is None

    def test_all_none_diversity_field(
        self, ranker: Ranker
    ) -> None:
        """Test diverse selection when all articles have None diversity_field."""
        articles = [
            {"id": 1, "final_score": 0.9, "source_id": None},
            {"id": 2, "final_score": 0.7, "source_id": None},
            {"id": 3, "final_score": 0.5, "source_id": None},
        ]

        results = ranker.select_diverse(articles, n=3, diversity_field="source_id")

        # All have same None value, so first round picks one, second round fills
        assert len(results) == 3
        # Results should be in score-descending order from second round fill
        assert results[0]["final_score"] == 0.9


# ---------------------------------------------------------------------------
# select_top_n tie-breaking: nth and n+1th have same score
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSelectTopNTieBreaking:
    """Test select_top_n tie-breaking when nth and n+1th share the same score."""

    def test_tie_at_boundary_includes_all_tied(
        self, ranker: Ranker
    ) -> None:
        """Articles at position n and n+1 with same score are both included."""
        articles = [
            {"id": 1, "final_score": 0.9, "published_at": datetime(2024, 6, 15)},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 14)},
            {"id": 3, "final_score": 0.8, "published_at": datetime(2024, 6, 13)},
            {"id": 4, "final_score": 0.8, "published_at": datetime(2024, 6, 12)},
            {"id": 5, "final_score": 0.5, "published_at": datetime(2024, 6, 11)},
        ]

        # Request top 2: id=1 at rank 1, then id=2/3/4 all tie at 0.8
        results = ranker.select_top_n(articles, n=2)

        # id=1 plus all three tied at 0.8 should be included
        assert len(results) == 4
        assert results[0]["id"] == 1
        tied_ids = {a["id"] for a in results[1:]}
        assert tied_ids == {2, 3, 4}

    def test_tie_within_float_tolerance(
        self, ranker: Ranker
    ) -> None:
        """Scores within 0.001 tolerance at boundary are treated as ties."""
        articles = [
            {"id": 1, "final_score": 0.900, "published_at": datetime(2024, 6, 15)},
            {"id": 2, "final_score": 0.800, "published_at": datetime(2024, 6, 14)},
            {"id": 3, "final_score": 0.7995, "published_at": datetime(2024, 6, 13)},
            {"id": 4, "final_score": 0.700, "published_at": datetime(2024, 6, 12)},
        ]

        # Request top 2: id=1 at rank 1, id=2 at rank 2 (0.800)
        # id=3 (0.7995) is within 0.001 of 0.800, so treated as tie
        results = ranker.select_top_n(articles, n=2)

        assert len(results) == 3
        assert results[0]["id"] == 1

    def test_no_tie_score_below_tolerance_excluded(
        self, ranker: Ranker
    ) -> None:
        """Scores below the 0.001 tolerance at boundary are excluded."""
        articles = [
            {"id": 1, "final_score": 0.9, "published_at": datetime(2024, 6, 15)},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 14)},
            {"id": 3, "final_score": 0.798, "published_at": datetime(2024, 6, 13)},
        ]

        # Request top 2: id=3 at 0.798 is more than 0.001 below 0.800
        results = ranker.select_top_n(articles, n=2)

        assert len(results) == 2
        assert results[0]["id"] == 1
        assert results[1]["id"] == 2

    def test_tie_with_missing_published_at_included_by_score(
        self, ranker: Ranker
    ) -> None:
        """Tied articles are included regardless of missing published_at.

        The sort uses (final_score, published_at) as key with reverse=True.
        When published_at is None, it cannot be compared to datetime, so
        we test with all articles having None published_at to focus on the
        tie-breaking by score logic.
        """
        articles = [
            {"id": 1, "final_score": 0.9, "published_at": None},
            {"id": 2, "final_score": 0.8, "published_at": None},
            {"id": 3, "final_score": 0.8, "published_at": None},
        ]

        results = ranker.select_top_n(articles, n=2)

        # id=2 and id=3 are tied at 0.8, both should be included
        assert len(results) == 3


# ---------------------------------------------------------------------------
# select_candidates with use_stage1=False
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSelectCandidatesFinalScore:
    """Test select_candidates when use_stage1=False uses final_score."""

    def test_sorts_by_final_score_when_use_stage1_false(
        self, ranker: Ranker
    ) -> None:
        """Articles are sorted by final_score when use_stage1 is False."""
        articles = [
            {"id": 1, "final_score": 0.3, "stage1_score": 0.9},
            {"id": 2, "final_score": 0.8, "stage1_score": 0.2},
            {"id": 3, "final_score": 0.6, "stage1_score": 0.7},
        ]

        results = ranker.select_candidates(
            articles, n=3, min_score=0.01, use_stage1=False
        )

        # Ordered by final_score desc: id=2 (0.8), id=3 (0.6), id=1 (0.3)
        assert [a["id"] for a in results] == [2, 3, 1]

    def test_filters_by_final_score_threshold_when_use_stage1_false(
        self, ranker: Ranker
    ) -> None:
        """min_score filters against final_score when use_stage1 is False."""
        articles = [
            {"id": 1, "final_score": 0.9, "stage1_score": 0.1},
            {"id": 2, "final_score": 0.4, "stage1_score": 0.9},
            {"id": 3, "final_score": 0.2, "stage1_score": 0.8},
        ]

        results = ranker.select_candidates(
            articles, n=3, min_score=0.5, use_stage1=False
        )

        # Only id=1 has final_score >= 0.5
        assert len(results) == 1
        assert results[0]["id"] == 1

    def test_use_stage1_false_missing_final_score_defaults_to_zero(
        self, ranker: Ranker
    ) -> None:
        """Articles without final_score default to 0.0 when use_stage1 is False."""
        articles = [
            {"id": 1, "stage1_score": 0.9},
            {"id": 2, "final_score": 0.7, "stage1_score": 0.2},
        ]

        results = ranker.select_candidates(
            articles, n=2, min_score=0.5, use_stage1=False
        )

        # id=1 has final_score defaulting to 0.0, below min_score 0.5
        assert len(results) == 1
        assert results[0]["id"] == 2

    def test_selects_top_n_by_final_score(
        self, ranker: Ranker
    ) -> None:
        """Only top n articles by final_score are selected before filtering."""
        articles = [
            {"id": i, "final_score": 0.1 * i, "stage1_score": 0.0}
            for i in range(1, 11)
        ]

        results = ranker.select_candidates(
            articles, n=3, min_score=0.01, use_stage1=False
        )

        assert len(results) == 3
        # Top 3 by final_score: id=10 (1.0), id=9 (0.9), id=8 (0.8)
        assert results[0]["id"] == 10
        assert results[1]["id"] == 9
        assert results[2]["id"] == 8


# ---------------------------------------------------------------------------
# deduplicate_ranked "newest" and "first" keep_strategy
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestDeduplicateRankedStrategies:
    """Test deduplicate_ranked with newest and first strategies in detail."""

    def test_newest_selects_article_with_latest_published_at(
        self, ranker: Ranker
    ) -> None:
        """'newest' strategy keeps the article with the most recent published_at."""
        articles = [
            {"id": 1, "final_score": 0.9, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 10)},
            {"id": 2, "final_score": 0.8, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 20)},
            {"id": 3, "final_score": 0.7, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 15)},
        ]

        results = ranker.deduplicate_ranked(articles, keep_strategy="newest")

        assert len(results) == 1
        assert results[0]["id"] == 2
        assert results[0]["is_group_representative"] is True
        assert results[0]["group_size"] == 3

    def test_first_selects_first_article_in_input_order(
        self, ranker: Ranker
    ) -> None:
        """'first' strategy keeps the first article encountered in each group."""
        articles = [
            {"id": 10, "final_score": 0.3, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 10)},
            {"id": 20, "final_score": 0.9, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 20)},
            {"id": 30, "final_score": 0.5, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 15)},
        ]

        results = ranker.deduplicate_ranked(articles, keep_strategy="first")

        # First article in input is id=10
        assert len(results) == 1
        assert results[0]["id"] == 10
        assert results[0]["is_group_representative"] is True
        assert results[0]["group_size"] == 3

    def test_first_with_multiple_groups(
        self, ranker: Ranker
    ) -> None:
        """'first' strategy picks the first article from each of multiple groups."""
        articles = [
            {"id": 1, "final_score": 0.5, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 10)},
            {"id": 2, "final_score": 0.9, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 20)},
            {"id": 3, "final_score": 0.4, "duplicate_group_id": "grp_b", "published_at": datetime(2024, 6, 18)},
            {"id": 4, "final_score": 0.8, "duplicate_group_id": "grp_b", "published_at": datetime(2024, 6, 19)},
        ]

        results = ranker.deduplicate_ranked(articles, keep_strategy="first")

        # grp_a first: id=1, grp_b first: id=3
        result_ids = {a["id"] for a in results}
        assert result_ids == {1, 3}

    def test_newest_with_multiple_groups(
        self, ranker: Ranker
    ) -> None:
        """'newest' strategy picks the newest from each of multiple groups."""
        articles = [
            {"id": 1, "final_score": 0.9, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 10)},
            {"id": 2, "final_score": 0.5, "duplicate_group_id": "grp_a", "published_at": datetime(2024, 6, 20)},
            {"id": 3, "final_score": 0.8, "duplicate_group_id": "grp_b", "published_at": datetime(2024, 6, 18)},
            {"id": 4, "final_score": 0.4, "duplicate_group_id": "grp_b", "published_at": datetime(2024, 6, 19)},
        ]

        results = ranker.deduplicate_ranked(articles, keep_strategy="newest")

        # grp_a newest: id=2, grp_b newest: id=4
        result_ids = {a["id"] for a in results}
        assert result_ids == {2, 4}


# ---------------------------------------------------------------------------
# rank_by_domain when no articles match
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRankByDomainNoMatch:
    """Test rank_by_domain when no articles match the domain_id."""

    def test_no_match_returns_empty_list(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Returns empty list when domain_id matches no articles."""
        results = ranker.rank_by_domain(sample_articles, domain_id=999)

        assert results == []

    def test_no_match_with_top_n_returns_empty(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Returns empty list even with top_n when domain_id matches nothing."""
        results = ranker.rank_by_domain(sample_articles, domain_id=999, top_n=10)

        assert results == []

    def test_empty_articles_list_returns_empty(
        self, ranker: Ranker
    ) -> None:
        """Returns empty list when articles list is empty."""
        results = ranker.rank_by_domain([], domain_id=1)

        assert results == []

    def test_articles_without_domain_id_excluded(
        self, ranker: Ranker
    ) -> None:
        """Articles without domain_id field are not matched."""
        articles = [
            {"id": 1, "final_score": 0.9, "published_at": datetime(2024, 6, 15)},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 14)},
        ]

        results = ranker.rank_by_domain(articles, domain_id=1)

        assert results == []


# ---------------------------------------------------------------------------
# filter_by_score_range with custom score_key
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestFilterByScoreRangeCustomKey:
    """Test filter_by_score_range with custom score_key."""

    def test_custom_key_filters_correctly(
        self, ranker: Ranker
    ) -> None:
        """Filters by the custom score_key field."""
        articles = [
            {"id": 1, "relevance_score": 0.9, "final_score": 0.1},
            {"id": 2, "relevance_score": 0.3, "final_score": 0.9},
            {"id": 3, "relevance_score": 0.6, "final_score": 0.5},
        ]

        results = ranker.filter_by_score_range(
            articles, min_score=0.5, max_score=1.0, score_key="relevance_score"
        )

        assert len(results) == 2
        assert results[0]["id"] == 1
        assert results[1]["id"] == 3

    def test_custom_key_missing_field_defaults_to_zero(
        self, ranker: Ranker
    ) -> None:
        """Articles missing the custom key field default to 0.0."""
        articles = [
            {"id": 1, "custom_score": 0.9},
            {"id": 2, "final_score": 0.9},
        ]

        results = ranker.filter_by_score_range(
            articles, min_score=0.5, max_score=1.0, score_key="custom_score"
        )

        # id=2 defaults to 0.0 for custom_score, which is below 0.5
        assert len(results) == 1
        assert results[0]["id"] == 1

    def test_custom_key_with_tight_range(
        self, ranker: Ranker
    ) -> None:
        """Narrow range on custom key filters precisely."""
        articles = [
            {"id": 1, "quality_score": 0.75},
            {"id": 2, "quality_score": 0.74},
            {"id": 3, "quality_score": 0.76},
        ]

        results = ranker.filter_by_score_range(
            articles, min_score=0.75, max_score=0.75, score_key="quality_score"
        )

        assert len(results) == 1
        assert results[0]["id"] == 1


# ---------------------------------------------------------------------------
# filter_by_date with string dates and end_date
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestFilterByDateStringAndEndDate:
    """Test filter_by_date with string date inputs and end_date."""

    def test_start_date_as_string(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """String start_date is parsed as ISO format."""
        results = ranker.filter_by_date(
            sample_articles, start_date="2024-06-13T00:00:00"
        )

        for a in results:
            assert a["published_at"] >= datetime(2024, 6, 13)

    def test_end_date_as_string(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """String end_date is parsed as ISO format."""
        results = ranker.filter_by_date(
            sample_articles, end_date="2024-06-13T00:00:00"
        )

        for a in results:
            assert a["published_at"] <= datetime(2024, 6, 13)

    def test_both_dates_as_strings(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Both start_date and end_date can be ISO strings."""
        results = ranker.filter_by_date(
            sample_articles,
            start_date="2024-06-12T00:00:00",
            end_date="2024-06-14T00:00:00",
        )

        for a in results:
            assert datetime(2024, 6, 12) <= a["published_at"] <= datetime(2024, 6, 14)

    def test_end_date_excludes_future_articles(
        self, ranker: Ranker
    ) -> None:
        """Articles after end_date are excluded."""
        articles = [
            {"id": 1, "published_at": datetime(2024, 6, 10)},
            {"id": 2, "published_at": datetime(2024, 6, 15)},
            {"id": 3, "published_at": datetime(2024, 6, 20)},
        ]

        results = ranker.filter_by_date(
            articles, end_date=datetime(2024, 6, 14)
        )

        assert len(results) == 1
        assert results[0]["id"] == 1

    def test_end_date_as_string_with_no_start(
        self, ranker: Ranker, sample_articles: list[dict]
    ) -> None:
        """Only end_date as string, no start_date."""
        results = ranker.filter_by_date(
            sample_articles, end_date="2024-06-11T00:00:00"
        )

        for a in results:
            assert a["published_at"] <= datetime(2024, 6, 11)


# ---------------------------------------------------------------------------
# calculate_percentiles with empty list
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCalculatePercentilesEmpty:
    """Test calculate_percentiles edge cases around empty input."""

    def test_empty_list_returns_empty_dict(
        self, ranker: Ranker
    ) -> None:
        """Empty article list returns an empty dict."""
        result = ranker.calculate_percentiles([])

        assert result == {}

    def test_empty_dict_is_not_none(
        self, ranker: Ranker
    ) -> None:
        """Result for empty list is an empty dict, not None."""
        result = ranker.calculate_percentiles([])

        assert result is not None
        assert isinstance(result, dict)
        assert len(result) == 0

    def test_transition_from_empty_to_single(
        self, ranker: Ranker
    ) -> None:
        """Verify empty returns {}, single returns {id: 100.0}."""
        assert ranker.calculate_percentiles([]) == {}

        articles = [{"id": 42, "final_score": 0.77}]
        result = ranker.calculate_percentiles(articles)

        assert result == {42: 100.0}


# ---------------------------------------------------------------------------
# select_diverse with multiple diversity values
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestSelectDiverseMultipleValues:
    """Test select_diverse with multiple distinct diversity field values."""

    def test_one_from_each_diversity_value_first_round(
        self, ranker: Ranker
    ) -> None:
        """First round selects one article from each distinct diversity value."""
        articles = [
            {"id": 1, "final_score": 0.9, "category": "tech"},
            {"id": 2, "final_score": 0.8, "category": "tech"},
            {"id": 3, "final_score": 0.7, "category": "science"},
            {"id": 4, "final_score": 0.6, "category": "science"},
            {"id": 5, "final_score": 0.5, "category": "health"},
            {"id": 6, "final_score": 0.4, "category": "health"},
        ]

        results = ranker.select_diverse(articles, n=3, diversity_field="category")

        assert len(results) == 3
        categories = [a["category"] for a in results]
        assert categories == ["tech", "science", "health"]

    def test_second_round_fills_from_highest_score(
        self, ranker: Ranker
    ) -> None:
        """After first round, remaining slots are filled by score."""
        articles = [
            {"id": 1, "final_score": 0.9, "category": "tech"},
            {"id": 2, "final_score": 0.8, "category": "science"},
            {"id": 3, "final_score": 0.7, "category": "tech"},
            {"id": 4, "final_score": 0.6, "category": "science"},
        ]

        results = ranker.select_diverse(articles, n=4, diversity_field="category")

        assert len(results) == 4
        # First round: id=1 (tech), id=2 (science)
        # Second round: id=3 (0.7), id=4 (0.6)
        assert results[0]["id"] == 1
        assert results[1]["id"] == 2
        assert results[2]["id"] == 3
        assert results[3]["id"] == 4

    def test_more_diversity_values_than_n(
        self, ranker: Ranker
    ) -> None:
        """When there are more distinct values than n, picks top n by score."""
        articles = [
            {"id": 1, "final_score": 0.9, "category": "tech"},
            {"id": 2, "final_score": 0.8, "category": "science"},
            {"id": 3, "final_score": 0.7, "category": "health"},
            {"id": 4, "final_score": 0.6, "category": "sports"},
            {"id": 5, "final_score": 0.5, "category": "finance"},
        ]

        results = ranker.select_diverse(articles, n=2, diversity_field="category")

        assert len(results) == 2
        # Picks top 2 scores from different categories
        categories = [a["category"] for a in results]
        assert "tech" in categories
        assert "science" in categories

    def test_custom_diversity_field_domain_id(
        self, ranker: Ranker
    ) -> None:
        """Diversity field can be something other than source_id."""
        articles = [
            {"id": 1, "final_score": 0.9, "domain_id": 100},
            {"id": 2, "final_score": 0.8, "domain_id": 200},
            {"id": 3, "final_score": 0.7, "domain_id": 100},
            {"id": 4, "final_score": 0.6, "domain_id": 300},
        ]

        results = ranker.select_diverse(
            articles, n=3, diversity_field="domain_id"
        )

        assert len(results) == 3
        domain_ids = [a["domain_id"] for a in results]
        assert domain_ids == [100, 200, 300]


# ---------------------------------------------------------------------------
# rank_with_tie_breaker with custom fields and published_at timestamp
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRankWithTieBreakerCustom:
    """Test rank_with_tie_breaker with custom tie_breaker_fields and timestamp."""

    def test_published_at_uses_timestamp_method(
        self, ranker: Ranker
    ) -> None:
        """published_at with datetime objects uses .timestamp() for comparison."""
        articles = [
            {"id": 1, "final_score": 0.8, "published_at": datetime(2024, 6, 10)},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 20)},
            {"id": 3, "final_score": 0.8, "published_at": datetime(2024, 6, 15)},
        ]

        results = ranker.rank_with_tie_breaker(articles)

        # Newer published_at (higher timestamp) comes first due to reverse=True
        assert [a["id"] for a in results] == [2, 3, 1]

    def test_custom_fields_with_string_values(
        self, ranker: Ranker
    ) -> None:
        """Custom tie-breaker fields with string values sort correctly."""
        articles = [
            {"id": 1, "final_score": 0.8, "title": "Alpha"},
            {"id": 2, "final_score": 0.8, "title": "Gamma"},
            {"id": 3, "final_score": 0.8, "title": "Beta"},
        ]

        results = ranker.rank_with_tie_breaker(
            articles, tie_breaker_fields=["title"]
        )

        # reverse=True means higher string values first
        assert results[0]["title"] == "Gamma"
        assert results[1]["title"] == "Beta"
        assert results[2]["title"] == "Alpha"

    def test_multiple_custom_tie_breaker_fields(
        self, ranker: Ranker
    ) -> None:
        """Multiple tie-breaker fields are applied in order."""
        articles = [
            {"id": 1, "final_score": 0.8, "priority": 1, "sub_priority": 10},
            {"id": 2, "final_score": 0.8, "priority": 2, "sub_priority": 5},
            {"id": 3, "final_score": 0.8, "priority": 2, "sub_priority": 20},
        ]

        results = ranker.rank_with_tie_breaker(
            articles, tie_breaker_fields=["priority", "sub_priority"]
        )

        # Primary sort by final_score (all 0.8)
        # Then by priority desc: id=2/3 (2) > id=1 (1)
        # Then by sub_priority desc: id=3 (20) > id=2 (5)
        assert [a["id"] for a in results] == [3, 2, 1]

    def test_published_at_with_mixed_types_timestamp_fallback(
        self, ranker: Ranker
    ) -> None:
        """published_at without .timestamp() method falls back to 0."""
        articles = [
            {"id": 1, "final_score": 0.8, "published_at": "2024-06-15"},
            {"id": 2, "final_score": 0.8, "published_at": datetime(2024, 6, 20)},
        ]

        # String published_at has no .timestamp(), so fallback to 0
        # Datetime published_at uses .timestamp() > 0
        # reverse=True: higher timestamp first
        results = ranker.rank_with_tie_breaker(articles)

        assert results[0]["id"] == 2

    def test_default_tie_breaker_fields_are_published_at_and_id(
        self, ranker: Ranker
    ) -> None:
        """Default tie_breaker_fields are ['published_at', 'id']."""
        articles = [
            {"id": 5, "final_score": 0.8, "published_at": datetime(2024, 6, 15)},
            {"id": 3, "final_score": 0.8, "published_at": datetime(2024, 6, 15)},
            {"id": 7, "final_score": 0.8, "published_at": datetime(2024, 6, 10)},
        ]

        results = ranker.rank_with_tie_breaker(articles)

        # Same final_score; published_at desc: id=5/3 (June 15) > id=7 (June 10)
        # Then id desc: id=5 > id=3
        assert results[0]["id"] == 5
        assert results[1]["id"] == 3
        assert results[2]["id"] == 7
