"""
Tests for app.services.source_discovery.models.source_profile module.

Covers SourceProfile dataclass: construction, to_dict, to_discovery_result,
is_complete, is_active_source, and get_update_tier.
"""

from datetime import datetime, timedelta
from typing import Any

import pytest

from app.services.source_discovery.models.discovery_result import DiscoveryResult
from app.services.source_discovery.models.source_profile import SourceProfile


@pytest.mark.unit
class TestSourceProfileConstruction:
    """Tests for SourceProfile dataclass construction."""

    def test_minimal_construction(self) -> None:
        """Test construction with only required url field."""
        profile = SourceProfile(url="https://example.com")

        assert profile.url == "https://example.com"
        assert profile.feed_url is None
        assert profile.title is None
        assert profile.description is None
        assert profile.language is None
        assert profile.author is None
        assert profile.categories == []
        assert profile.update_frequency is None
        assert profile.last_updated is None
        assert profile.item_count == 0
        assert profile.image_url is None
        assert profile.generator is None
        assert profile.subscriber_count is None
        assert profile.authority_score is None
        assert profile.quality_score is None
        assert profile.metadata == {}

    def test_full_construction(self) -> None:
        """Test construction with all fields specified."""
        now = datetime.utcnow()
        profile = SourceProfile(
            url="https://example.com",
            feed_url="https://example.com/feed",
            title="Example",
            description="A source",
            language="en",
            author="John",
            categories=["tech", "ai"],
            update_frequency="daily",
            last_updated=now,
            item_count=42,
            image_url="https://example.com/logo.png",
            generator="WordPress",
            subscriber_count=1000,
            authority_score=85.0,
            quality_score=0.9,
            metadata={"key": "val"},
        )

        assert profile.url == "https://example.com"
        assert profile.feed_url == "https://example.com/feed"
        assert profile.title == "Example"
        assert profile.description == "A source"
        assert profile.language == "en"
        assert profile.author == "John"
        assert profile.categories == ["tech", "ai"]
        assert profile.update_frequency == "daily"
        assert profile.last_updated == now
        assert profile.item_count == 42
        assert profile.image_url == "https://example.com/logo.png"
        assert profile.generator == "WordPress"
        assert profile.subscriber_count == 1000
        assert profile.authority_score == 85.0
        assert profile.quality_score == 0.9
        assert profile.metadata == {"key": "val"}

    def test_frozen_dataclass(self) -> None:
        """Test that SourceProfile is immutable."""
        import dataclasses

        profile = SourceProfile(url="https://example.com")
        with pytest.raises(dataclasses.FrozenInstanceError):
            profile.url = "https://other.com"

    def test_categories_default_factory(self) -> None:
        """Test that categories gets a new list per instance."""
        p1 = SourceProfile(url="https://a.com")
        p2 = SourceProfile(url="https://b.com")

        p1.categories.append("test")
        assert "test" not in p2.categories

    def test_metadata_default_factory(self) -> None:
        """Test that metadata gets a new dict per instance."""
        p1 = SourceProfile(url="https://a.com")
        p2 = SourceProfile(url="https://b.com")

        p1.metadata["key"] = "value"
        assert "key" not in p2.metadata


@pytest.mark.unit
class TestSourceProfileToDict:
    """Tests for SourceProfile.to_dict method."""

    def test_to_dict_minimal(self) -> None:
        """Test to_dict with minimal fields."""
        profile = SourceProfile(url="https://example.com")
        d = profile.to_dict()

        assert d["url"] == "https://example.com"
        assert d["feed_url"] is None
        assert d["title"] is None
        assert d["description"] is None
        assert d["language"] is None
        assert d["author"] is None
        assert d["categories"] == []
        assert d["update_frequency"] is None
        assert d["last_updated"] is None
        assert d["item_count"] == 0
        assert d["image_url"] is None
        assert d["generator"] is None
        assert d["subscriber_count"] is None
        assert d["authority_score"] is None
        assert d["quality_score"] is None
        assert d["metadata"] == {}

    def test_to_dict_with_last_updated(self) -> None:
        """Test to_dict serializes last_updated as ISO format string."""
        now = datetime(2025, 6, 15, 12, 30, 45)
        profile = SourceProfile(url="https://example.com", last_updated=now)
        d = profile.to_dict()

        assert d["last_updated"] == "2025-06-15T12:30:45"

    def test_to_dict_none_last_updated(self) -> None:
        """Test to_dict serializes None last_updated as None."""
        profile = SourceProfile(url="https://example.com", last_updated=None)
        d = profile.to_dict()

        assert d["last_updated"] is None

    def test_to_dict_returns_dict_type(self) -> None:
        """Test to_dict returns a plain dict."""
        profile = SourceProfile(url="https://example.com")
        d = profile.to_dict()

        assert isinstance(d, dict)

    def test_to_dict_includes_all_fields(self) -> None:
        """Test to_dict includes all 16 fields."""
        profile = SourceProfile(url="https://example.com")
        d = profile.to_dict()

        expected_keys = {
            "url", "feed_url", "title", "description", "language",
            "author", "categories", "update_frequency", "last_updated",
            "item_count", "image_url", "generator", "subscriber_count",
            "authority_score", "quality_score", "metadata",
        }
        assert set(d.keys()) == expected_keys


@pytest.mark.unit
class TestSourceProfileToDiscoveryResult:
    """Tests for SourceProfile.to_discovery_result method."""

    def test_basic_conversion(self) -> None:
        """Test basic conversion to DiscoveryResult."""
        profile = SourceProfile(
            url="https://example.com",
            feed_url="https://example.com/feed",
            title="Example",
            description="Desc",
            language="en",
            categories=["tech"],
            quality_score=0.8,
            authority_score=70.0,
        )
        result = profile.to_discovery_result(
            discovery_method="seed",
            discovery_source="dir",
        )

        assert isinstance(result, DiscoveryResult)
        assert result.url == "https://example.com"
        assert result.rss_url == "https://example.com/feed"
        assert result.title == "Example"
        assert result.description == "Desc"
        assert result.discovery_method == "seed"
        assert result.discovery_source == "dir"
        assert result.language == "en"
        assert result.quality_estimate == 0.8
        assert result.authority_estimate == 70.0

    def test_rss_url_falls_back_to_url(self) -> None:
        """Test rss_url falls back to url when feed_url is None."""
        profile = SourceProfile(
            url="https://example.com",
            feed_url=None,
        )
        result = profile.to_discovery_result()

        assert result.rss_url == "https://example.com"

    def test_categories_mapped_to_keywords(self) -> None:
        """Test categories are mapped to keywords dict."""
        profile = SourceProfile(
            url="https://example.com",
            categories=["tech", "ai"],
        )
        result = profile.to_discovery_result()

        assert result.keywords == {"categories": ["tech", "ai"]}

    def test_no_categories_gives_none_keywords(self) -> None:
        """Test empty categories gives None keywords."""
        profile = SourceProfile(
            url="https://example.com",
            categories=[],
        )
        result = profile.to_discovery_result()

        assert result.keywords is None

    def test_default_discovery_method(self) -> None:
        """Test default discovery_method is 'unknown'."""
        profile = SourceProfile(url="https://example.com")
        result = profile.to_discovery_result()

        assert result.discovery_method == "unknown"

    def test_default_discovery_source(self) -> None:
        """Test default discovery_source is None."""
        profile = SourceProfile(url="https://example.com")
        result = profile.to_discovery_result()

        assert result.discovery_source is None

    def test_metadata_includes_author_and_generator(self) -> None:
        """Test metadata includes author, generator, item_count, subscriber_count."""
        profile = SourceProfile(
            url="https://example.com",
            author="Jane",
            generator="Hugo",
            item_count=10,
            subscriber_count=500,
        )
        result = profile.to_discovery_result()

        assert result.metadata["author"] == "Jane"
        assert result.metadata["generator"] == "Hugo"
        assert result.metadata["item_count"] == 10
        assert result.metadata["subscriber_count"] == 500

    def test_metadata_merges_extra_metadata(self) -> None:
        """Test extra metadata is merged into result metadata."""
        profile = SourceProfile(
            url="https://example.com",
            metadata={"custom_field": "custom_value"},
        )
        result = profile.to_discovery_result()

        assert result.metadata["custom_field"] == "custom_value"

    def test_none_scores(self) -> None:
        """Test None quality and authority scores pass through."""
        profile = SourceProfile(
            url="https://example.com",
            quality_score=None,
            authority_score=None,
        )
        result = profile.to_discovery_result()

        assert result.quality_estimate is None
        assert result.authority_estimate is None


@pytest.mark.unit
class TestSourceProfileIsComplete:
    """Tests for SourceProfile.is_complete method."""

    def test_complete_with_feed_url(self) -> None:
        """Test complete when url and feed_url present."""
        profile = SourceProfile(
            url="https://example.com",
            feed_url="https://example.com/feed",
        )

        assert profile.is_complete() is True

    def test_complete_with_title(self) -> None:
        """Test complete when url and title present (no feed_url)."""
        profile = SourceProfile(
            url="https://example.com",
            title="Example",
        )

        assert profile.is_complete() is True

    def test_incomplete_without_feed_url_or_title(self) -> None:
        """Test incomplete when neither feed_url nor title present."""
        profile = SourceProfile(
            url="https://example.com",
            feed_url=None,
            title=None,
        )

        assert profile.is_complete() is False

    def test_complete_with_both_feed_url_and_title(self) -> None:
        """Test complete when both feed_url and title present."""
        profile = SourceProfile(
            url="https://example.com",
            feed_url="https://example.com/feed",
            title="Example",
        )

        assert profile.is_complete() is True


@pytest.mark.unit
class TestSourceProfileIsActiveSource:
    """Tests for SourceProfile.is_active_source method."""

    def test_active_with_recent_update(self) -> None:
        """Test active when last_updated is within 30 days."""
        recent = datetime.utcnow() - timedelta(days=5)
        profile = SourceProfile(
            url="https://example.com",
            last_updated=recent,
        )

        assert profile.is_active_source() is True

    def test_inactive_with_old_update(self) -> None:
        """Test inactive when last_updated is older than 30 days."""
        old = datetime.utcnow() - timedelta(days=60)
        profile = SourceProfile(
            url="https://example.com",
            last_updated=old,
        )

        assert profile.is_active_source() is False

    def test_inactive_with_no_update(self) -> None:
        """Test inactive when last_updated is None."""
        profile = SourceProfile(
            url="https://example.com",
            last_updated=None,
        )

        assert profile.is_active_source() is False

    def test_active_at_exact_30_day_boundary(self) -> None:
        """Test behavior at exactly 30 days boundary."""
        # Just inside 30 days - should be active
        just_inside = datetime.utcnow() - timedelta(days=29, hours=23)
        profile = SourceProfile(
            url="https://example.com",
            last_updated=just_inside,
        )

        assert profile.is_active_source() is True

    def test_inactive_just_beyond_30_days(self) -> None:
        """Test inactive just beyond 30 days."""
        just_outside = datetime.utcnow() - timedelta(days=31)
        profile = SourceProfile(
            url="https://example.com",
            last_updated=just_outside,
        )

        assert profile.is_active_source() is False


@pytest.mark.unit
class TestSourceProfileGetUpdateTier:
    """Tests for SourceProfile.get_update_tier method."""

    def test_high_tier_hourly(self) -> None:
        """Test 'high' tier for hourly frequency."""
        profile = SourceProfile(url="https://example.com", update_frequency="hourly")
        assert profile.get_update_tier() == "high"

    def test_high_tier_hour(self) -> None:
        """Test 'high' tier for 'per hour' frequency."""
        profile = SourceProfile(url="https://example.com", update_frequency="per hour")
        assert profile.get_update_tier() == "high"

    def test_high_tier_realtime(self) -> None:
        """Test 'high' tier for real-time frequency."""
        profile = SourceProfile(url="https://example.com", update_frequency="real-time")
        assert profile.get_update_tier() == "high"

    def test_medium_tier_daily(self) -> None:
        """Test 'medium' tier for daily frequency."""
        profile = SourceProfile(url="https://example.com", update_frequency="daily")
        assert profile.get_update_tier() == "medium"

    def test_medium_tier_per_day(self) -> None:
        """Test 'medium' tier for 'per day' frequency."""
        profile = SourceProfile(url="https://example.com", update_frequency="per day")
        assert profile.get_update_tier() == "medium"

    def test_low_tier_weekly(self) -> None:
        """Test 'low' tier for weekly frequency."""
        profile = SourceProfile(url="https://example.com", update_frequency="weekly")
        assert profile.get_update_tier() == "low"

    def test_low_tier_monthly(self) -> None:
        """Test 'low' tier for monthly frequency."""
        profile = SourceProfile(url="https://example.com", update_frequency="monthly")
        assert profile.get_update_tier() == "low"

    def test_low_tier_per_week(self) -> None:
        """Test 'low' tier for 'per week' frequency."""
        profile = SourceProfile(url="https://example.com", update_frequency="per week")
        assert profile.get_update_tier() == "low"

    def test_unknown_tier_for_none(self) -> None:
        """Test 'unknown' tier when update_frequency is None."""
        profile = SourceProfile(url="https://example.com", update_frequency=None)
        assert profile.get_update_tier() == "unknown"

    def test_unknown_tier_for_unrecognized(self) -> None:
        """Test 'unknown' tier for unrecognized frequency string."""
        profile = SourceProfile(url="https://example.com", update_frequency="annually")
        assert profile.get_update_tier() == "unknown"

    def test_case_insensitive(self) -> None:
        """Test tier detection is case-insensitive."""
        profile = SourceProfile(url="https://example.com", update_frequency="Daily")
        assert profile.get_update_tier() == "medium"

    def test_mixed_case(self) -> None:
        """Test tier detection with mixed case."""
        profile = SourceProfile(url="https://example.com", update_frequency="WEEKLY")
        assert profile.get_update_tier() == "low"

    def test_empty_string_frequency(self) -> None:
        """Test 'unknown' tier for empty string."""
        profile = SourceProfile(url="https://example.com", update_frequency="")
        assert profile.get_update_tier() == "unknown"

    def test_frequency_with_extra_text(self) -> None:
        """Test tier detection with extra text containing keyword."""
        profile = SourceProfile(
            url="https://example.com", update_frequency="Updated daily at noon"
        )
        assert profile.get_update_tier() == "medium"
