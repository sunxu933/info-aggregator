"""
Tests for QualityValidator.

Covers quality assessment from metadata and content,
authority scoring, originality, impact, confidence calculation,
and subscriber tier classification.
"""

import pytest

from app.services.source_discovery.validators.quality_validator import (
    QualityScore,
    QualityValidator,
)

# ---------------------------------------------------------------------------
# QualityScore dataclass
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestQualityScore:
    """Tests for QualityScore dataclass."""

    def test_to_dict(self) -> None:
        """Test converting QualityScore to dictionary."""
        score = QualityScore(
            overall_score=0.7,
            authority_score=0.8,
            originality_score=0.6,
            impact_score=0.7,
            confidence=0.5,
            factors={"test": True},
            warnings=["low_quality_domain"],
        )
        data = score.to_dict()
        assert data["overall_score"] == 0.7
        assert data["authority_score"] == 0.8
        assert data["originality_score"] == 0.6
        assert data["impact_score"] == 0.7
        assert data["confidence"] == 0.5
        assert data["factors"] == {"test": True}
        assert data["warnings"] == ["low_quality_domain"]

    def test_to_dict_default_values(self) -> None:
        """Test to_dict with default values."""
        score = QualityScore(
            overall_score=0.5,
            authority_score=0.5,
            originality_score=0.5,
            impact_score=0.5,
            confidence=0.5,
        )
        data = score.to_dict()
        assert data["factors"] == {}
        assert data["warnings"] == []

    def test_frozen(self) -> None:
        """Test QualityScore is immutable."""
        import dataclasses

        score = QualityScore(
            overall_score=0.5,
            authority_score=0.5,
            originality_score=0.5,
            impact_score=0.5,
            confidence=0.5,
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            score.overall_score = 0.9


# ---------------------------------------------------------------------------
# QualityValidator initialization
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestQualityValidatorInit:
    """Tests for QualityValidator initialization."""

    def test_init_default(self) -> None:
        """Test initialization with default settings."""
        validator = QualityValidator()
        assert validator._strict_mode is False

    def test_init_strict_mode(self) -> None:
        """Test initialization with strict mode enabled."""
        validator = QualityValidator(strict_mode=True)
        assert validator._strict_mode is True


# ---------------------------------------------------------------------------
# assess_from_metadata
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestAssessFromMetadata:
    """Tests for QualityValidator.assess_from_metadata."""

    def test_minimal_metadata(self) -> None:
        """Test assessment with minimal metadata."""
        validator = QualityValidator()
        score = validator.assess_from_metadata({})

        assert isinstance(score, QualityScore)
        assert 0.0 <= score.overall_score <= 1.0
        assert 0.0 <= score.authority_score <= 1.0
        assert 0.0 <= score.originality_score <= 1.0
        assert 0.0 <= score.impact_score <= 1.0
        assert 0.0 <= score.confidence <= 1.0

    def test_none_metadata_values_do_not_crash(self) -> None:
        """A7 回归：键存在但值为 None 时不能拿 None 调字符串方法。

        旧实现 ``metadata.get(k, "")`` 在键**存在**但值为 None 时返回
        None —— len(None) / .lower() 直接 AttributeError。字符串类元数据
        统一按 ``(get(k) or "")`` 兜底。
        """
        validator = QualityValidator()
        metadata = {
            "description": None,
            "generator": None,
            "update_frequency": None,
            "language": None,
            "directory": None,
            "categories": None,
        }

        # 修复前这里会抛 AttributeError；修复后应返回有效评分
        score = validator.assess_from_metadata(metadata)

        assert isinstance(score, QualityScore)
        assert 0.0 <= score.overall_score <= 1.0
        assert 0.0 <= score.originality_score <= 1.0
        assert 0.0 <= score.impact_score <= 1.0

    def test_with_trusted_tld_url(self) -> None:
        """Test assessment with trusted TLD (.edu)."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://scholar.example.edu"
        )

        assert score.authority_score > 0.5
        assert "trusted_tld" in score.factors.get("authority_reasons", [])

    def test_with_gov_tld_url(self) -> None:
        """Test assessment with .gov TLD."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://data.gov"
        )
        assert score.authority_score > 0.5

    def test_with_org_tld_url(self) -> None:
        """Test assessment with .org TLD."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://foundation.org"
        )
        assert score.authority_score > 0.5

    def test_with_non_trusted_tld(self) -> None:
        """Test assessment with non-trusted TLD (.com)."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://example.com"
        )
        # .com is not trusted, should have lower authority than .edu
        assert score.authority_score < 0.7

    def test_with_quality_pattern_in_domain(self) -> None:
        """Test assessment with quality pattern (scholar) in domain."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://scholar.example.com"
        )
        assert "quality_domain" in score.factors.get("authority_reasons", [])

    def test_with_research_pattern_in_domain(self) -> None:
        """Test assessment with research pattern in domain."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://research.example.com"
        )
        assert "quality_domain" in score.factors.get("authority_reasons", [])

    def test_with_university_pattern_in_domain(self) -> None:
        """Test assessment with university pattern in domain."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://university.example.com"
        )
        assert "quality_domain" in score.factors.get("authority_reasons", [])

    def test_with_institute_pattern_in_domain(self) -> None:
        """Test assessment with institute pattern in domain."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://institute.example.com"
        )
        assert "quality_domain" in score.factors.get("authority_reasons", [])

    def test_with_journal_pattern_in_domain(self) -> None:
        """Test assessment with journal pattern in domain."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://journal.example.com"
        )
        assert "quality_domain" in score.factors.get("authority_reasons", [])

    def test_with_low_quality_pattern_in_domain(self) -> None:
        """Test assessment with low-quality pattern (spam) in domain."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://spam-site.com"
        )
        assert "low_quality_domain" in score.warnings

    def test_with_clickbait_pattern_in_domain(self) -> None:
        """Test assessment with clickbait pattern in domain."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://clickbait-news.com"
        )
        assert "low_quality_domain" in score.warnings

    def test_with_subscriber_count(self) -> None:
        """Test assessment with subscriber count metadata."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"subscriber_count": 50000}, url="https://example.com"
        )
        assert "subscriber_count" in score.factors.get("authority_reasons", [])
        assert score.factors.get("subscriber_tier") is not None

    def test_with_large_subscriber_count(self) -> None:
        """Test assessment with large subscriber count."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"subscriber_count": 2_000_000}, url="https://example.com"
        )
        assert score.factors.get("subscriber_tier") == "million_plus"

    def test_with_reputable_directory_feedly(self) -> None:
        """Test assessment with Feedly directory."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"directory": "Feedly"}, url="https://example.com"
        )
        assert "reputable_directory" in score.factors.get("authority_reasons", [])

    def test_with_reputable_directory_podcastindex(self) -> None:
        """Test assessment with PodcastIndex directory."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"directory": "PodcastIndex"}, url="https://example.com"
        )
        assert "reputable_directory" in score.factors.get("authority_reasons", [])

    def test_with_item_count(self) -> None:
        """Test assessment with item count > 10."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"item_count": 50}, url="https://example.com"
        )
        assert "active_source" in score.factors.get("authority_reasons", [])

    def test_with_low_item_count(self) -> None:
        """Test assessment with item count <= 10."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"item_count": 5}, url="https://example.com"
        )
        assert "active_source" not in score.factors.get("authority_reasons", [])

    def test_with_author_metadata(self) -> None:
        """Test assessment with author information."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"author": "John Doe"}, url="https://example.com"
        )
        assert "has_author" in score.factors.get("originality_reasons", [])

    def test_with_itunes_author_metadata(self) -> None:
        """Test assessment with itunes_author information."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"itunes_author": "Jane Doe"}, url="https://example.com"
        )
        assert "has_author" in score.factors.get("originality_reasons", [])

    def test_with_categories(self) -> None:
        """Test assessment with categories."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"categories": ["tech", "science"]}, url="https://example.com"
        )
        assert "has_categories" in score.factors.get("originality_reasons", [])
        assert score.factors.get("category_count") == 2

    def test_with_detailed_description(self) -> None:
        """Test assessment with detailed description (> 100 chars)."""
        validator = QualityValidator()
        long_desc = "x" * 150
        score = validator.assess_from_metadata(
            metadata={"description": long_desc}, url="https://example.com"
        )
        assert "detailed_description" in score.factors.get("originality_reasons", [])

    def test_with_short_description(self) -> None:
        """Test assessment with short description (<= 100 chars)."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"description": "Short"}, url="https://example.com"
        )
        assert "detailed_description" not in score.factors.get("originality_reasons", [])

    def test_with_custom_generator(self) -> None:
        """Test assessment with custom generator (not WordPress)."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"generator": "Hugo"}, url="https://example.com"
        )
        assert "custom_generator" in score.factors.get("originality_reasons", [])

    def test_with_wordpress_generator(self) -> None:
        """Test assessment with WordPress generator."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"generator": "WordPress 6.0"}, url="https://example.com"
        )
        assert "custom_generator" not in score.factors.get("originality_reasons", [])

    def test_with_daily_update_frequency(self) -> None:
        """Test assessment with daily update frequency."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"update_frequency": "daily"}, url="https://example.com"
        )
        assert "high_frequency" in score.factors.get("impact_reasons", [])

    def test_with_hourly_update_frequency(self) -> None:
        """Test assessment with hourly update frequency."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"update_frequency": "hourly"}, url="https://example.com"
        )
        assert "high_frequency" in score.factors.get("impact_reasons", [])

    def test_with_weekly_update_frequency(self) -> None:
        """Test assessment with weekly update frequency."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"update_frequency": "weekly"}, url="https://example.com"
        )
        assert "medium_frequency" in score.factors.get("impact_reasons", [])

    def test_with_high_velocity(self) -> None:
        """Test assessment with high velocity (> 10)."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"velocity": 20}, url="https://example.com"
        )
        assert "high_velocity" in score.factors.get("impact_reasons", [])

    def test_with_english_language(self) -> None:
        """Test assessment with English language."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={"language": "en-US"}, url="https://example.com"
        )
        assert "english_content" in score.factors.get("impact_reasons", [])

    def test_without_url(self) -> None:
        """Test assessment without URL."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(metadata={"subscriber_count": 1000})
        assert isinstance(score, QualityScore)
        # Should still have base authority score
        assert score.authority_score >= 0.5

    def test_comprehensive_metadata(self) -> None:
        """Test assessment with comprehensive metadata."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={
                "subscriber_count": 100000,
                "item_count": 200,
                "author": "Expert Author",
                "categories": ["tech", "science", "AI"],
                "description": "A" * 200,
                "generator": "Custom CMS",
                "update_frequency": "daily",
                "velocity": 15,
                "language": "en",
            },
            url="https://scholar.university.edu",
        )
        assert score.overall_score > 0.5
        assert score.authority_score > 0.5
        assert score.originality_score > 0.5
        assert score.impact_score > 0.5
        assert score.confidence > 0.3

    def test_scores_are_rounded(self) -> None:
        """Test that scores are rounded to 3 decimal places."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://example.com"
        )
        for field in ["overall_score", "authority_score", "originality_score", "impact_score", "confidence"]:
            value = getattr(score, field)
            assert round(value, 3) == value


# ---------------------------------------------------------------------------
# assess_from_content
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestAssessFromContent:
    """Tests for QualityValidator.assess_from_content."""

    def test_minimal_content(self) -> None:
        """Test assessment with minimal content."""
        validator = QualityValidator()
        score = validator.assess_from_content("Hello world", "html")

        assert isinstance(score, QualityScore)
        assert score.confidence == 0.5  # Content-based has lower confidence

    def test_with_citations(self) -> None:
        """Test assessment with many citations."""
        validator = QualityValidator()
        content = '<a href="http://a.com">1</a> ' * 10
        content += '<a href="http://b.com">2</a> ' * 5
        score = validator.assess_from_content(content, "html")

        assert score.authority_score > 0.5
        assert "citation_count" in score.factors

    def test_with_structured_content(self) -> None:
        """Test assessment with structured HTML headings."""
        validator = QualityValidator()
        content = "<h1>Title</h1><h2>Subtitle</h2><p>Content</p>"
        score = validator.assess_from_content(content, "html")

        assert score.authority_score > 0.5

    def test_with_author_byline(self) -> None:
        """Test assessment with author byline in content."""
        validator = QualityValidator()
        content = "author: John Doe wrote this article"
        score = validator.assess_from_content(content, "html")

        assert score.originality_score > 0.5

    def test_with_timestamps(self) -> None:
        """Test assessment with timestamps in content."""
        validator = QualityValidator()
        content = '<time>published: 2024-01-15</time>'
        score = validator.assess_from_content(content, "html")

        assert score.originality_score > 0.5

    def test_with_long_content(self) -> None:
        """Test assessment with long content (> 500 words)."""
        validator = QualityValidator()
        content = " ".join(["word"] * 600)
        score = validator.assess_from_content(content, "html")

        assert score.impact_score > 0.5
        assert score.factors.get("estimated_word_count", 0) > 500

    def test_with_short_content(self) -> None:
        """Test assessment with short content."""
        validator = QualityValidator()
        content = "Short text"
        score = validator.assess_from_content(content, "html")

        assert score.impact_score == 0.5
        assert score.factors.get("estimated_word_count", 0) <= 500

    def test_feed_content_type(self) -> None:
        """Test assessment with feed content type."""
        validator = QualityValidator()
        score = validator.assess_from_content("<rss>content</rss>", "feed")

        assert isinstance(score, QualityScore)


# ---------------------------------------------------------------------------
# _calculate_confidence
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCalculateConfidence:
    """Tests for QualityValidator._calculate_confidence."""

    def test_empty_metadata(self) -> None:
        """Test confidence with empty metadata."""
        validator = QualityValidator()
        confidence = validator._calculate_confidence({})
        assert confidence >= 0.3

    def test_metadata_with_subscriber_count(self) -> None:
        """Test confidence increases with subscriber_count."""
        validator = QualityValidator()
        without = validator._calculate_confidence({})
        with_sub = validator._calculate_confidence({"subscriber_count": 100})
        assert with_sub > without

    def test_metadata_with_item_count(self) -> None:
        """Test confidence increases with item_count."""
        validator = QualityValidator()
        without = validator._calculate_confidence({})
        with_items = validator._calculate_confidence({"item_count": 50})
        assert with_items > without

    def test_many_metadata_fields(self) -> None:
        """Test confidence increases with more metadata fields."""
        validator = QualityValidator()
        few = validator._calculate_confidence({"field1": "a"})
        many = validator._calculate_confidence(
            {"field1": "a", "field2": "b", "field3": "c", "field4": "d", "field5": "e"}
        )
        assert many > few

    def test_confidence_capped_at_one(self) -> None:
        """Test confidence is capped at 1.0."""
        validator = QualityValidator()
        metadata = {
            f"field{i}": f"value{i}" for i in range(20)
        }
        metadata["subscriber_count"] = 1000000
        metadata["item_count"] = 10000
        confidence = validator._calculate_confidence(metadata)
        assert confidence <= 1.0


# ---------------------------------------------------------------------------
# _get_subscriber_tier
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGetSubscriberTier:
    """Tests for QualityValidator._get_subscriber_tier."""

    def test_million_plus(self) -> None:
        """Test tier for 1M+ subscribers."""
        validator = QualityValidator()
        assert validator._get_subscriber_tier(1_500_000) == "million_plus"
        assert validator._get_subscriber_tier(1_000_000) == "million_plus"

    def test_hundred_thousand_plus(self) -> None:
        """Test tier for 100K+ subscribers."""
        validator = QualityValidator()
        assert validator._get_subscriber_tier(500_000) == "hundred_thousand_plus"
        assert validator._get_subscriber_tier(100_000) == "hundred_thousand_plus"

    def test_ten_thousand_plus(self) -> None:
        """Test tier for 10K+ subscribers."""
        validator = QualityValidator()
        assert validator._get_subscriber_tier(50_000) == "ten_thousand_plus"
        assert validator._get_subscriber_tier(10_000) == "ten_thousand_plus"

    def test_thousand_plus(self) -> None:
        """Test tier for 1K+ subscribers."""
        validator = QualityValidator()
        assert validator._get_subscriber_tier(5_000) == "thousand_plus"
        assert validator._get_subscriber_tier(1_000) == "thousand_plus"

    def test_emerging(self) -> None:
        """Test tier for < 1K subscribers."""
        validator = QualityValidator()
        assert validator._get_subscriber_tier(500) == "emerging"
        assert validator._get_subscriber_tier(0) == "emerging"


# ---------------------------------------------------------------------------
# Additional edge-case coverage
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestAssessFromMetadataEdgeCases:
    """Edge-case tests for QualityValidator.assess_from_metadata."""

    def test_empty_string_url(self) -> None:
        """Test assessment with empty string URL (not None).

        An empty string is truthy but has no parseable domain,
        so it should not crash and should not grant trusted_tld.
        """
        validator = QualityValidator()
        score = validator.assess_from_metadata(metadata={}, url="")
        assert isinstance(score, QualityScore)
        assert "trusted_tld" not in score.factors.get("authority_reasons", [])

    def test_url_with_no_path_segments(self) -> None:
        """Test assessment with URL that has no path segments (bare domain).

        A URL like 'https://example.com' has no path beyond '/'.
        The validator should still parse the domain and TLD correctly.
        """
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            metadata={}, url="https://example.com"
        )
        assert isinstance(score, QualityScore)
        assert score.factors.get("domain") == "example.com"


@pytest.mark.unit
class TestAssessAuthorityEdgeCases:
    """Edge-case tests for QualityValidator._assess_authority."""

    def test_subscriber_count_of_zero(self) -> None:
        """Test that subscriber_count of 0 (falsy) does not trigger subscriber logic.

        The code checks `if subscriber_count:` which is False for 0,
        so no subscriber-related scoring or tier should appear.
        """
        validator = QualityValidator()
        factors: dict = {}
        warnings: list = []
        validator._assess_authority(
            metadata={"subscriber_count": 0},
            url=None,
            factors=factors,
            warnings=warnings,
        )
        assert "subscriber_count" not in factors.get("authority_reasons", [])
        assert "subscriber_tier" not in factors


@pytest.mark.unit
class TestAssessContentAuthorityEdgeCases:
    """Edge-case tests for QualityValidator._assess_content_authority."""

    def test_zero_citations(self) -> None:
        """Test content authority with zero citations.

        With no citation links, citation_count should not appear in factors
        and the score should remain at the base 0.5.
        """
        validator = QualityValidator()
        factors: dict = {}
        warnings: list = []
        content = "<p>Plain text with no links at all.</p>"
        score = validator._assess_content_authority(content, factors, warnings)
        assert "citation_count" not in factors
        assert score == 0.5


@pytest.mark.unit
class TestAssessContentOriginalityEdgeCases:
    """Edge-case tests for QualityValidator._assess_content_originality."""

    def test_no_author_byline_and_no_timestamps(self) -> None:
        """Test content originality with no author byline and no timestamps.

        Without author or timestamp patterns, the score should remain at
        the base 0.5.
        """
        validator = QualityValidator()
        factors: dict = {}
        warnings: list = []
        content = "<p>Some generic paragraph here.</p>"
        score = validator._assess_content_originality(content, factors, warnings)
        assert score == 0.5


@pytest.mark.unit
class TestAssessContentImpactEdgeCases:
    """Edge-case tests for QualityValidator._assess_content_impact."""

    def test_exactly_500_words(self) -> None:
        """Test content impact with exactly 500 words (boundary).

        The condition is `word_count > 500`, so exactly 500 should NOT
        trigger the score increase.
        """
        validator = QualityValidator()
        factors: dict = {}
        warnings: list = []
        content = " ".join(["word"] * 500)
        score = validator._assess_content_impact(content, factors, warnings)
        assert factors["estimated_word_count"] == 500
        assert score == 0.5


@pytest.mark.unit
class TestAssessOriginalityEdgeCases:
    """Edge-case tests for QualityValidator._assess_originality."""

    def test_empty_categories_list(self) -> None:
        """Test originality with empty categories list.

        An empty list is falsy for `if categories and len(categories) > 0`,
        so has_categories should not appear in reasons.
        """
        validator = QualityValidator()
        factors: dict = {}
        warnings: list = []
        validator._assess_originality(
            metadata={"categories": []},
            factors=factors,
            warnings=warnings,
        )
        assert "has_categories" not in factors.get("originality_reasons", [])
        assert "category_count" not in factors

    def test_empty_generator_string(self) -> None:
        """Test originality with empty generator string.

        An empty string is falsy for `if generator and ...`,
        so custom_generator should not appear in reasons.
        """
        validator = QualityValidator()
        factors: dict = {}
        warnings: list = []
        validator._assess_originality(
            metadata={"generator": ""},
            factors=factors,
            warnings=warnings,
        )
        assert "custom_generator" not in factors.get("originality_reasons", [])


@pytest.mark.unit
class TestAssessImpactEdgeCases:
    """Edge-case tests for QualityValidator._assess_impact."""

    def test_non_english_language(self) -> None:
        """Test impact with non-English language.

        A language that does not start with 'en' should not trigger
        the english_content bonus.
        """
        validator = QualityValidator()
        factors: dict = {}
        warnings: list = []
        validator._assess_impact(
            metadata={"language": "zh-CN"},
            factors=factors,
            warnings=warnings,
        )
        assert "english_content" not in factors.get("impact_reasons", [])

    def test_velocity_of_zero(self) -> None:
        """Test impact with velocity of 0 (falsy, should not trigger high_velocity)."""
        validator = QualityValidator()
        factors: dict = {}
        warnings: list = []
        validator._assess_impact(
            metadata={"velocity": 0},
            factors=factors,
            warnings=warnings,
        )
        assert "high_velocity" not in factors.get("impact_reasons", [])

    def test_velocity_of_none(self) -> None:
        """Test impact with velocity of None (should not trigger high_velocity)."""
        validator = QualityValidator()
        factors: dict = {}
        warnings: list = []
        validator._assess_impact(
            metadata={"velocity": None},
            factors=factors,
            warnings=warnings,
        )
        assert "high_velocity" not in factors.get("impact_reasons", [])


@pytest.mark.unit
class TestCalculateConfidenceEdgeCases:
    """Edge-case tests for QualityValidator._calculate_confidence."""

    def test_all_none_values(self) -> None:
        """Test confidence with metadata where all values are None.

        The code counts `v is not None`, so all-None metadata should
        yield the base confidence of 0.3 with no additions.
        """
        validator = QualityValidator()
        metadata = {
            "subscriber_count": None,
            "item_count": None,
            "author": None,
            "categories": None,
        }
        confidence = validator._calculate_confidence(metadata)
        assert confidence == 0.3


@pytest.mark.unit
class TestAssessFromContentEdgeCases:
    """Edge-case tests for QualityValidator.assess_from_content."""

    def test_empty_string_content(self) -> None:
        """Test assessment with empty string content.

        Empty content should produce a valid QualityScore with base scores
        and zero word count.
        """
        validator = QualityValidator()
        score = validator.assess_from_content("", "html")
        assert isinstance(score, QualityScore)
        assert score.factors.get("estimated_word_count") == 0
        assert score.impact_score == 0.5
        assert score.authority_score == 0.5
        assert score.originality_score == 0.5
