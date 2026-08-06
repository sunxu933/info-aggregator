"""
Tests for Seed Strategy.

Covers seed management, whitelist/blacklist, URL validation,
discovery workflow, and serialization.
"""
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.source_discovery.strategies.seed_strategy import SeedSource, SeedStrategy


@pytest.fixture
def mock_session():
    """Mock database session."""
    return AsyncMock()


@pytest.fixture
def custom_seeds():
    """Create custom seed sources for testing."""
    return [
        SeedSource(
            url="https://test1.com/feed",
            title="Test Feed 1",
            category="technology",
            tags=["tech", "news"],
        ),
        SeedSource(
            url="https://test2.com/rss",
            title="Test Feed 2",
            category="science",
            tags=["science"],
        ),
    ]


@pytest.fixture
def strategy(mock_session, custom_seeds):
    """Create a SeedStrategy instance with custom seeds."""
    return SeedStrategy(
        session=mock_session,
        seeds=custom_seeds,
        enable_whitelist=False,
    )


class TestSeedSource:
    """Test SeedSource dataclass."""

    def test_to_dict(self):
        """Test conversion to dictionary."""
        seed = SeedSource(
            url="https://example.com/feed",
            title="Example Feed",
            description="A test feed",
            category="technology",
            tags=["tech", "ai"],
            language="en",
            metadata={"source": "test"},
        )

        data = seed.to_dict()
        assert data["url"] == "https://example.com/feed"
        assert data["title"] == "Example Feed"
        assert data["category"] == "technology"
        assert "tech" in data["tags"]
        assert data["language"] == "en"
        assert data["metadata"]["source"] == "test"

    def test_to_dict_defaults(self):
        """Test conversion with default values."""
        seed = SeedSource(url="https://example.com/feed")

        data = seed.to_dict()
        assert data["tags"] == []
        assert data["metadata"] == {}
        assert data["title"] is None
        assert data["category"] is None

    def test_frozen(self):
        """Test that SeedSource is immutable."""
        seed = SeedSource(url="https://example.com/feed")
        with pytest.raises(AttributeError):
            seed.url = "https://other.com"


class TestSeedStrategyInit:
    """Test strategy initialization."""

    def test_init_with_custom_seeds(self, mock_session, custom_seeds):
        """Test initialization with custom seeds."""
        strategy = SeedStrategy(session=mock_session, seeds=custom_seeds)

        assert strategy.name == "seed_strategy"
        assert strategy.get_seed_count() == 2

    def test_init_with_default_seeds(self, mock_session):
        """Test initialization with default seeds."""
        strategy = SeedStrategy(session=mock_session)

        assert strategy.get_seed_count() == len(SeedStrategy.DEFAULT_SEEDS)

    def test_init_with_whitelist_enabled(self, mock_session, custom_seeds):
        """Test initialization with whitelist enabled."""
        strategy = SeedStrategy(
            session=mock_session,
            seeds=custom_seeds,
            enable_whitelist=True,
        )

        assert strategy._enable_whitelist is True


class TestSeedStrategyWhitelistBlacklist:
    """Test whitelist and blacklist management."""

    def test_add_to_whitelist(self, strategy):
        """Test adding URL to whitelist."""
        strategy.add_to_whitelist("https://example.com/feed")

        assert "https://example.com/feed" in strategy.whitelist

    def test_add_to_whitelist_normalizes(self, strategy):
        """Test that whitelist normalizes URLs."""
        strategy.add_to_whitelist("HTTPS://EXAMPLE.COM/FEED/")

        assert "https://example.com/feed" in strategy.whitelist

    def test_remove_from_whitelist(self, strategy):
        """Test removing URL from whitelist."""
        strategy.add_to_whitelist("https://example.com/feed")
        strategy.remove_from_whitelist("https://example.com/feed")

        assert "https://example.com/feed" not in strategy.whitelist

    def test_remove_from_whitelist_nonexistent(self, strategy):
        """Test removing nonexistent URL from whitelist does not error."""
        strategy.remove_from_whitelist("https://nonexistent.com")

    def test_add_to_blacklist(self, strategy):
        """Test adding URL to blacklist."""
        strategy.add_to_blacklist("https://spam.com/feed")

        assert "https://spam.com/feed" in strategy.blacklist

    def test_remove_from_blacklist(self, strategy):
        """Test removing URL from blacklist."""
        strategy.add_to_blacklist("https://spam.com/feed")
        strategy.remove_from_blacklist("https://spam.com/feed")

        assert "https://spam.com/feed" not in strategy.blacklist

    def test_whitelist_returns_copy(self, strategy):
        """Test that whitelist property returns a copy."""
        strategy.add_to_whitelist("https://a.com")
        wl = strategy.whitelist
        wl.add("https://b.com")

        assert "https://b.com" not in strategy.whitelist

    def test_blacklist_returns_copy(self, strategy):
        """Test that blacklist property returns a copy."""
        strategy.add_to_blacklist("https://a.com")
        bl = strategy.blacklist
        bl.add("https://b.com")

        assert "https://b.com" not in strategy.blacklist


class TestSeedStrategyAddSeed:
    """Test adding seed sources."""

    def test_add_seed_success(self, strategy):
        """Test adding a new seed source."""
        seed = strategy.add_seed(
            url="https://newsite.com/feed",
            title="New Site",
            category="news",
        )

        assert seed.url == "https://newsite.com/feed"
        assert seed.title == "New Site"
        assert strategy.get_seed_count() == 3

    def test_add_seed_invalid_url(self, strategy):
        """Test adding a seed with invalid URL raises ValueError."""
        with pytest.raises(ValueError, match="Invalid URL"):
            strategy.add_seed(url="not-a-url")

    def test_add_seed_duplicate_url(self, strategy):
        """Test adding a seed with duplicate URL raises ValueError."""
        with pytest.raises(ValueError, match="already exists"):
            strategy.add_seed(url="https://test1.com/feed")

    def test_add_seed_normalizes_url(self, strategy):
        """Test that add_seed normalizes the URL."""
        seed = strategy.add_seed(url="HTTPS://NEW.COM/FEED/")

        assert seed.url == "https://new.com/feed"


class TestSeedStrategyRemoveSeed:
    """Test removing seed sources."""

    def test_remove_seed_success(self, strategy):
        """Test removing an existing seed source."""
        result = strategy.remove_seed("https://test1.com/feed")

        assert result is True
        assert strategy.get_seed_count() == 1

    def test_remove_seed_not_found(self, strategy):
        """Test removing a nonexistent seed source."""
        result = strategy.remove_seed("https://nonexistent.com/feed")

        assert result is False
        assert strategy.get_seed_count() == 2

    def test_remove_seed_normalizes_url(self, strategy):
        """Test that remove_seed normalizes the URL."""
        result = strategy.remove_seed("HTTPS://TEST1.COM/FEED/")

        assert result is True


class TestSeedStrategyValidate:
    """Test URL validation."""

    def test_validate_valid_url(self, strategy):
        """Test validation of a valid URL."""
        result = strategy.validate("https://newsite.com/feed")

        assert result["valid"] is True
        assert result["url"] == "https://newsite.com/feed"
        assert len(result["errors"]) == 0

    def test_validate_invalid_url(self, strategy):
        """Test validation of an invalid URL."""
        result = strategy.validate("not-a-url")

        assert result["valid"] is False
        assert any("Invalid URL" in e for e in result["errors"])

    def test_validate_blacklisted_url(self, strategy):
        """Test validation of a blacklisted URL."""
        strategy.add_to_blacklist("https://spam.com/feed")
        result = strategy.validate("https://spam.com/feed")

        assert result["valid"] is False
        assert any("blacklisted" in e for e in result["errors"])

    def test_validate_duplicate_url_warning(self, strategy):
        """Test validation warns about duplicate URL."""
        result = strategy.validate("https://test1.com/feed")

        assert result["valid"] is True
        assert any("already exists" in w for w in result["warnings"])

    def test_validate_whitelist_warning(self, mock_session, custom_seeds):
        """Test validation warns about non-whitelisted URL."""
        strategy = SeedStrategy(
            session=mock_session,
            seeds=custom_seeds,
            enable_whitelist=True,
        )
        strategy.add_to_whitelist("https://test1.com/feed")

        result = strategy.validate("https://newsite.com/feed")

        assert any("not whitelisted" in w for w in result["warnings"])


class TestSeedStrategyGetSeeds:
    """Test getting seed sources."""

    def test_get_seeds_without_metadata(self, strategy):
        """Test getting seeds without metadata."""
        seeds = strategy.get_seeds(include_metadata=False)

        assert len(seeds) == 2
        assert "url" in seeds[0]
        assert "title" in seeds[0]
        assert "category" not in seeds[0]

    def test_get_seeds_with_metadata(self, strategy):
        """Test getting seeds with metadata."""
        seeds = strategy.get_seeds(include_metadata=True)

        assert len(seeds) == 2
        assert "url" in seeds[0]
        assert "category" in seeds[0]
        assert "tags" in seeds[0]

    def test_get_seed_count(self, strategy):
        """Test getting seed count."""
        assert strategy.get_seed_count() == 2


class TestSeedStrategyDiscover:
    """Test discover method."""

    @pytest.mark.asyncio
    async def test_discover_with_no_blacklist(self, strategy, mock_session):
        """Test discover with no blacklisted URLs."""
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )

        result = await strategy.discover()

        assert len(result) == 2
        assert result[0]["url"] == "https://test1.com/feed"
        assert result[1]["url"] == "https://test2.com/rss"

    @pytest.mark.asyncio
    async def test_discover_skips_blacklisted(self, strategy, mock_session):
        """Test discover skips blacklisted URLs."""
        strategy.add_to_blacklist("https://test1.com/feed")
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )

        result = await strategy.discover()

        urls = [d["url"] for d in result]
        assert "https://test1.com/feed" not in urls
        assert "https://test2.com/rss" in urls

    @pytest.mark.asyncio
    async def test_discover_with_whitelist(self, mock_session, custom_seeds):
        """Test discover with whitelist filtering."""
        strategy = SeedStrategy(
            session=mock_session,
            seeds=custom_seeds,
            enable_whitelist=True,
        )
        strategy.add_to_whitelist("https://test1.com/feed")
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )

        result = await strategy.discover()

        urls = [d["url"] for d in result]
        assert "https://test1.com/feed" in urls
        assert "https://test2.com/rss" not in urls

    @pytest.mark.asyncio
    async def test_discover_skips_existing_in_db(self, strategy, mock_session):
        """Test discover skips URLs already in database."""
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=MagicMock())
        )

        result = await strategy.discover()

        assert result == []

    @pytest.mark.asyncio
    async def test_discover_respects_limit(self, strategy, mock_session):
        """Test discover respects the limit parameter."""
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )

        result = await strategy.discover(limit=1)

        assert len(result) <= 1

    @pytest.mark.asyncio
    async def test_discover_with_discovered_by_id(self, strategy, mock_session):
        """Test discover with discovered_by_id."""
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )

        result = await strategy.discover(discovered_by_id=42)

        # P0 #7: discovered_by_id is kept inside discovery_metadata for audit.
        assert result[0]["discovery_metadata"]["discovered_by_id"] == 42

    @pytest.mark.asyncio
    async def test_discover_includes_metadata(self, strategy, mock_session):
        """Test discover includes seed metadata in discovery data."""
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )

        result = await strategy.discover()

        # P0 #7: category goes into discovery_metadata, tags into keywords.
        assert result[0]["discovery_metadata"]["suggested_category"] == "technology"
        assert result[0]["keywords"] == {"tags": ["tech", "news"]}


class TestSeedStrategyNormalizeUrl:
    """Test URL normalization."""

    def test_adds_https_scheme(self, strategy):
        """Test adding https:// to URL without scheme."""
        assert strategy._normalize_url("example.com") == "https://example.com"

    def test_removes_trailing_slash(self, strategy):
        """Test removing trailing slash."""
        assert strategy._normalize_url("https://example.com/") == "https://example.com"

    def test_strips_whitespace(self, strategy):
        """Test stripping whitespace."""
        assert strategy._normalize_url("  https://example.com  ") == "https://example.com"

    def test_lowercases_url(self, strategy):
        """Test lowercasing URL."""
        assert strategy._normalize_url("HTTPS://EXAMPLE.COM") == "https://example.com"


class TestSeedStrategyIsValidUrl:
    """Test URL validation."""

    def test_valid_https_url(self, strategy):
        """Test valid HTTPS URL."""
        assert strategy._is_valid_url("https://example.com") is True

    def test_valid_http_url(self, strategy):
        """Test valid HTTP URL."""
        assert strategy._is_valid_url("http://example.com") is True

    def test_empty_url(self, strategy):
        """Test empty URL is invalid."""
        assert strategy._is_valid_url("") is False

    def test_no_scheme(self, strategy):
        """Test URL without scheme is invalid."""
        assert strategy._is_valid_url("example.com") is False

    def test_no_domain_dot(self, strategy):
        """Test URL without dot in domain is invalid."""
        assert strategy._is_valid_url("http://localhost") is False

    def test_none_url(self, strategy):
        """Test None URL is invalid."""
        assert strategy._is_valid_url(None) is False


class TestSeedStrategySerializeMetadata:
    """Test metadata serialization."""

    def test_serialize_valid_metadata(self, strategy):
        """Test serializing valid metadata dict."""
        import json
        result = strategy._serialize_metadata({"key": "value"})
        assert json.loads(result) == {"key": "value"}

    def test_serialize_non_serializable(self, strategy):
        """Test serializing non-serializable data returns empty JSON."""
        result = strategy._serialize_metadata({"func": lambda x: x})
        assert result == "{}"


class TestSeedSourceDescriptionNone:
    """Test SeedSource.to_dict() with description being None."""

    def test_to_dict_description_none(self):
        """Test that description defaults to None in to_dict output."""
        seed = SeedSource(url="https://example.com/feed", title="Test")
        data = seed.to_dict()
        assert data["description"] is None


class TestSeedStrategyBlacklistNormalize:
    """Test blacklist URL normalization."""

    def test_add_to_blacklist_normalizes(self, strategy):
        """Test that blacklist normalizes URLs."""
        strategy.add_to_blacklist("HTTPS://SPAM.COM/FEED/")
        assert "https://spam.com/feed" in strategy.blacklist


class TestSeedStrategyRemoveFromBlacklistNonexistent:
    """Test removing nonexistent URL from blacklist."""

    def test_remove_from_blacklist_nonexistent(self, strategy):
        """Test removing nonexistent URL from blacklist does not error."""
        strategy.remove_from_blacklist("https://nonexistent.com/feed")


class TestSeedStrategyAddSeedAllOptionalParams:
    """Test add_seed with all optional parameters."""

    def test_add_seed_all_optional_params(self, strategy):
        """Test adding a seed with title, description, category, tags, language, metadata."""
        seed = strategy.add_seed(
            url="https://fullsite.com/feed",
            title="Full Site",
            description="A fully specified site",
            category="science",
            tags=["physics", "research"],
            language="de",
            metadata={"source_type": "academic", "priority": 1},
        )

        assert seed.url == "https://fullsite.com/feed"
        assert seed.title == "Full Site"
        assert seed.description == "A fully specified site"
        assert seed.category == "science"
        assert seed.tags == ["physics", "research"]
        assert seed.language == "de"
        assert seed.metadata == {"source_type": "academic", "priority": 1}
        assert strategy.get_seed_count() == 3


class TestSeedStrategyDiscoverWhitelistEmpty:
    """Test discover with whitelist enabled but empty whitelist set."""

    @pytest.mark.asyncio
    async def test_discover_whitelist_enabled_empty_set(self, mock_session, custom_seeds):
        """Test discover allows all URLs when whitelist is enabled but empty."""
        strategy = SeedStrategy(
            session=mock_session,
            seeds=custom_seeds,
            enable_whitelist=True,
        )
        # Whitelist is enabled but empty - condition is:
        # self._enable_whitelist and self._whitelist and seed.url not in self._whitelist
        # Empty set is falsy, so all URLs should pass
        mock_session.execute.return_value = MagicMock(
            scalar_one_or_none=MagicMock(return_value=None)
        )

        result = await strategy.discover()

        urls = [d["url"] for d in result]
        assert "https://test1.com/feed" in urls
        assert "https://test2.com/rss" in urls


class TestSeedStrategyDiscoverSkipsSpecificExisting:
    """Test discover skips a specific existing URL while allowing others."""

    @pytest.mark.asyncio
    async def test_discover_skips_specific_existing_allows_others(self, mock_session, custom_seeds):
        """Test that only the URL existing in DB is skipped, others pass through."""
        strategy = SeedStrategy(
            session=mock_session,
            seeds=custom_seeds,
            enable_whitelist=False,
        )

        # First call returns existing record (for test1), second returns None (for test2)
        mock_session.execute.side_effect = [
            MagicMock(scalar_one_or_none=MagicMock(return_value=MagicMock())),  # test1 exists
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),  # test2 is new
        ]

        result = await strategy.discover()

        urls = [d["url"] for d in result]
        assert "https://test1.com/feed" not in urls
        assert "https://test2.com/rss" in urls


class TestSeedStrategyValidateWhitelistWarningStillValid:
    """Test validate for non-whitelisted URL when whitelist is enabled and non-empty."""

    def test_validate_non_whitelisted_still_valid(self, mock_session, custom_seeds):
        """Test that a non-whitelisted URL is still valid despite whitelist warning."""
        strategy = SeedStrategy(
            session=mock_session,
            seeds=custom_seeds,
            enable_whitelist=True,
        )
        strategy.add_to_whitelist("https://test1.com/feed")

        result = strategy.validate("https://newsite.com/feed")

        assert result["valid"] is True
        assert any("not whitelisted" in w for w in result["warnings"])


class TestSeedStrategyValidateBlacklistedAndInvalid:
    """Test validate for URL that is both blacklisted and invalid."""

    def test_validate_blacklisted_and_invalid(self, strategy):
        """Test that both blacklist and invalid URL errors appear.

        Note: _normalize_url('not-a-url') returns 'https://not-a-url'.
        Using add_to_blacklist() normalizes the URL before adding it to
        the blacklist set, so the normalized URL matches during validation.
        Directly adding to _blacklist skips normalization.
        """
        # Use add_to_blacklist which normalizes the URL, so the blacklist
        # comparison works with the normalized URL from validate()
        strategy.add_to_blacklist("not-a-url")

        result = strategy.validate("not-a-url")

        assert result["valid"] is False
        assert any("Invalid URL" in e for e in result["errors"])
        assert any("blacklisted" in e for e in result["errors"])


class TestSeedStrategyGetSeedsWithMetadata:
    """Test get_seeds with include_metadata=True verifying all fields."""

    def test_get_seeds_with_metadata_all_fields(self, mock_session):
        """Test that all fields including description, language, metadata are present."""
        seeds = [
            SeedSource(
                url="https://example.com/feed",
                title="Example",
                description="An example feed",
                category="tech",
                tags=["tag1"],
                language="en",
                metadata={"source": "manual"},
            ),
        ]
        strategy = SeedStrategy(session=mock_session, seeds=seeds)

        result = strategy.get_seeds(include_metadata=True)

        assert len(result) == 1
        data = result[0]
        assert data["url"] == "https://example.com/feed"
        assert data["title"] == "Example"
        assert data["description"] == "An example feed"
        assert data["category"] == "tech"
        assert data["tags"] == ["tag1"]
        assert data["language"] == "en"
        assert data["metadata"] == {"source": "manual"}


class TestSeedStrategyIsValidUrlNoDomain:
    """Test _is_valid_url with URLs that have no domain after ://."""

    def test_url_no_domain_after_scheme(self, strategy):
        """Test URL with no domain after :// is invalid."""
        assert strategy._is_valid_url("https://") is False

    def test_url_empty_host_with_path(self, strategy):
        """Test URL with only scheme and path but empty host is invalid."""
        assert strategy._is_valid_url("https:///path") is False


class TestSeedStrategyNormalizeUrlHttp:
    """Test _normalize_url preserves http scheme."""

    def test_preserves_http_scheme(self, strategy):
        """Test that http:// URL is preserved, not converted to https."""
        assert strategy._normalize_url("http://example.com") == "http://example.com"


class TestSeedStrategySerializeMetadataNested:
    """Test _serialize_metadata with nested dict."""

    def test_serialize_nested_dict(self, strategy):
        """Test serializing nested dictionary metadata."""
        import json

        metadata = {"outer": {"inner": "value", "count": 42}}
        result = strategy._serialize_metadata(metadata)
        parsed = json.loads(result)
        assert parsed == {"outer": {"inner": "value", "count": 42}}


class TestSeedStrategySerializeMetadataEmpty:
    """Test _serialize_metadata with empty dict."""

    def test_serialize_empty_dict(self, strategy):
        """Test serializing empty dictionary returns '{}'."""
        result = strategy._serialize_metadata({})
        assert result == "{}"
