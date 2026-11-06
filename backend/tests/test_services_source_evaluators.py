"""
Tests for source quality evaluators.

Covers authority, frequency, originality, and influence evaluation
for information sources with mocked database sessions.
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest

from app.models.source import Source
from app.services.source_management.evaluators.authority_evaluator import AuthorityEvaluator
from app.services.source_management.evaluators.frequency_evaluator import FrequencyEvaluator
from app.services.source_management.evaluators.influence_evaluator import InfluenceEvaluator
from app.services.source_management.evaluators.originality_evaluator import OriginalityEvaluator


@pytest.mark.unit
class TestAuthorityEvaluator:
    """Test authority/reliability evaluation for sources."""

    async def test_extract_domain(self, db_session) -> None:
        """Test domain extraction from URLs."""
        evaluator = AuthorityEvaluator(db_session)

        assert evaluator.extract_domain("https://www.example.com/path") == "example.com"
        assert evaluator.extract_domain("http://subdomain.example.com") == "subdomain.example.com"
        assert evaluator.extract_domain("https://bbc.com/news") == "bbc.com"
        assert evaluator.extract_domain("invalid") == ""

    async def test_check_https(self, db_session) -> None:
        """Test HTTPS detection."""
        evaluator = AuthorityEvaluator(db_session)

        assert evaluator.check_https("https://example.com") is True
        assert evaluator.check_https("http://example.com") is False
        assert evaluator.check_https("https://secure-site.org") is True

    async def test_check_seed_whitelist_match(self, db_session) -> None:
        """Test seed whitelist exact match."""
        evaluator = AuthorityEvaluator(db_session)

        # Exact match
        score = await evaluator.check_seed_whitelist("https://techcrunch.com/article")
        assert score == 0.2

        # Subdomain match
        score = await evaluator.check_seed_whitelist("https://blog.nytimes.com/section")
        assert score == 0.2

        # No match
        score = await evaluator.check_seed_whitelist("https://unknown-site.com")
        assert score == 0.0

    async def test_check_seed_whitelist_no_match(self, db_session) -> None:
        """Test seed whitelist with non-whitelisted domain."""
        evaluator = AuthorityEvaluator(db_session)

        score = await evaluator.check_seed_whitelist("https://random-blog.com")
        assert score == 0.0

    async def test_get_domain_age_established(self, db_session) -> None:
        """Test domain age for established TLDs.

        get_domain_age() queries RDAP over HTTP; mock the client so the test
        doesn't depend on the live rdap.org service, returning a 2000
        registration date (age well over 10 years).
        """

        def _fake_response(url, **kwargs):
            resp = Mock()
            resp.status_code = 200
            # RDAP eventDate — registration in year 2000 -> age > 20 yrs
            resp.json = Mock(return_value={
                "events": [{"eventAction": "registration",
                             "eventDate": "2000-01-01T00:00:00Z"}]
            })
            return resp

        fake_client = Mock()
        fake_client.get = AsyncMock(side_effect=_fake_response)

        evaluator = AuthorityEvaluator(db_session)
        with patch.object(evaluator, "_get_http_client", AsyncMock(return_value=fake_client)):
            # Educational domain
            age = await evaluator.get_domain_age("https://mit.edu/research")
            assert age >= 10.0

            # News domain (different domain -> different cache key)
            age = await evaluator.get_domain_age("https://nytimes.com")
            assert age >= 10.0

    async def test_get_domain_age_cache(self, db_session) -> None:
        """Test domain age caching.

        Two calls for the same URL must return the same age — the second call
        hits the instance-level _domain_age_cache. Mock RDAP so the test
        doesn't depend on live network availability (which made it flaky
        depending on test execution order / DNS state).
        """

        def _fake_response(url, **kwargs):
            resp = Mock()
            resp.status_code = 200
            resp.json = Mock(return_value={
                "events": [{"eventAction": "registration",
                             "eventDate": "2000-01-01T00:00:00Z"}]
            })
            return resp

        fake_client = Mock()
        fake_client.get = AsyncMock(side_effect=_fake_response)

        evaluator = AuthorityEvaluator(db_session)
        with patch.object(evaluator, "_get_http_client", AsyncMock(return_value=fake_client)):
            url = "https://example.com"
            age1 = await evaluator.get_domain_age(url)
            age2 = await evaluator.get_domain_age(url)

            assert age1 == age2

    async def test_check_author_page_social_media(self, db_session) -> None:
        """Test author page check for social media.

        Social-media domains short-circuit via the blacklist (no HTTP). For
        regular domains _probe_pages does a live GET on /author — mock the
        client so /author returns 200.
        """

        def _ok_response(url, **kwargs):
            resp = Mock()
            resp.status_code = 200  # 2xx -> page "exists"
            return resp

        fake_client = Mock()
        fake_client.get = AsyncMock(side_effect=_ok_response)

        evaluator = AuthorityEvaluator(db_session)
        with patch.object(evaluator, "_get_http_client", AsyncMock(return_value=fake_client)):
            # Social media should return False (blacklist, no network)
            result = await evaluator.check_author_page("https://twitter.com/user")
            assert result is False

            # Regular domain should return True (/author returns 2xx)
            result = await evaluator.check_author_page("https://blog.example.com")
            assert result is True

    async def test_check_about_page_social_media(self, db_session) -> None:
        """Test about page check for social media.

        Same pattern as author-page test: social blacklisted; regular domain
        mocked so /about returns 200.
        """

        def _ok_response(url, **kwargs):
            resp = Mock()
            resp.status_code = 200
            return resp

        fake_client = Mock()
        fake_client.get = AsyncMock(side_effect=_ok_response)

        evaluator = AuthorityEvaluator(db_session)
        with patch.object(evaluator, "_get_http_client", AsyncMock(return_value=fake_client)):
            # Social media should return False (blacklist)
            result = await evaluator.check_about_page("https://youtube.com/channel")
            assert result is False

            # Regular domain should return True (/about returns 2xx)
            result = await evaluator.check_about_page("https://news.example.com")
            assert result is True

    async def test_check_schema_org_news_domains(self, db_session) -> None:
        """Test Schema.org detection for news domains.

        check_schema_org() fetches the homepage and parses JSON-LD; mock the
        client to return HTML containing a NewsArticle script so we test the
        parsing logic without hitting the network.
        """
        html_with_news_jsonld = (
            '<html><head>'
            '<script type="application/ld+json">'
            '{"@type": "NewsArticle", "headline": "x"}'
            '</script></head><body></body></html>'
        )

        def _fake_response(url, **kwargs):
            resp = Mock()
            resp.status_code = 200
            resp.text = html_with_news_jsonld
            return resp

        fake_client = Mock()
        fake_client.get = AsyncMock(side_effect=_fake_response)

        evaluator = AuthorityEvaluator(db_session)
        with patch.object(evaluator, "_get_http_client", AsyncMock(return_value=fake_client)):
            # Major news domains
            score = await evaluator.check_schema_org("https://reuters.com/world")
            assert score == 0.1

            score = await evaluator.check_schema_org("https://bbc.com/news")
            assert score == 0.1

    async def test_check_schema_org_educational(self, db_session) -> None:
        """Test Schema.org detection for educational domains.

        check_schema_org() scores 0.1 when a target JSON-LD @type is present
        and 0.0 otherwise (there is no 0.08 tier — it was a never-implemented
        design idea). Mock the homepage HTML with a ScholarlyArticle payload.
        """
        html_with_scholarly_jsonld = (
            '<html><head>'
            '<script type="application/ld+json">'
            '{"@type": "ScholarlyArticle", "headline": "Research"}'
            '</script></head><body></body></html>'
        )

        def _fake_response(url, **kwargs):
            resp = Mock()
            resp.status_code = 200
            resp.text = html_with_scholarly_jsonld
            return resp

        fake_client = Mock()
        fake_client.get = AsyncMock(side_effect=_fake_response)

        evaluator = AuthorityEvaluator(db_session)
        with patch.object(evaluator, "_get_http_client", AsyncMock(return_value=fake_client)):
            score = await evaluator.check_schema_org("https://harvard.edu/research")
            # ScholarlyArticle is a target type -> 0.1 (no 0.08 tier exists)
            assert score == 0.1

    async def test_check_aggregate_patterns_known(self, db_session) -> None:
        """Test aggregate pattern detection for known aggregators."""
        evaluator = AuthorityEvaluator(db_session)

        # Known aggregators
        result = await evaluator.check_aggregate_patterns("https://news.google.com/top-stories")
        assert result is True

        result = await evaluator.check_aggregate_patterns("https://feedspot.com/feed/123")
        assert result is True

    async def test_check_aggregate_patterns_content(self, db_session) -> None:
        """Test aggregate pattern detection in content."""
        evaluator = AuthorityEvaluator(db_session)

        content = "This content is aggregated from our partners and syndicated across multiple platforms."
        result = await evaluator.check_aggregate_patterns("https://example.com", content)
        assert result is True

    async def test_calculate_authority_score_comprehensive(self, db_session) -> None:
        """Test comprehensive authority score calculation."""
        evaluator = AuthorityEvaluator(db_session)

        source = Source(
            name="Tech Blog",
            url="https://techcrunch.com/articles",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator, "get_domain_age", return_value=15.0), \
             patch.object(evaluator, "check_author_page", return_value=True), \
             patch.object(evaluator, "check_about_page", return_value=True), \
             patch.object(evaluator, "check_seed_whitelist", return_value=0.2), \
             patch.object(evaluator, "check_schema_org", return_value=0.1):

            score = await evaluator.calculate_authority_score(source)

            # Score should be sum of components
            assert 0.0 <= score <= 1.0
            assert score > 0.5  # Should be high with all components

    async def test_update_source_authority_first_time(self, db_session) -> None:
        """Test updating authority score for first time."""
        evaluator = AuthorityEvaluator(db_session)

        source = Source(
            name="New Source",
            url="https://newsource.com",
            source_type="blog",
            status="active",
            authority_score=None,
            authority_samples=0,
            authority_confidence=None,
        )

        with patch.object(evaluator, "calculate_authority_score", return_value=0.75):
            updated = await evaluator.update_source_authority(source)

            assert updated.authority_score == 75.0  # Converted to 0-100
            assert updated.authority_samples == 1
            assert updated.authority_confidence == 0.55  # 0.5 + 1 * 0.05

    async def test_update_source_authority_confidence_cap(self, db_session) -> None:
        """Test that authority confidence caps at 0.95."""
        evaluator = AuthorityEvaluator(db_session)

        source = Source(
            name="Established Source",
            url="https://established.com",
            source_type="blog",
            status="active",
            authority_score=80.0,
            authority_samples=100,
            authority_confidence=0.95,
        )

        with patch.object(evaluator, "calculate_authority_score", return_value=0.85):
            updated = await evaluator.update_source_authority(source)

            assert updated.authority_confidence <= 0.95

    async def test_close_http_client(self, db_session) -> None:
        """Test HTTP client cleanup."""
        evaluator = AuthorityEvaluator(db_session)

        # Create client
        await evaluator._get_http_client()
        assert evaluator._http_client is not None

        # Close client
        await evaluator.close()
        assert evaluator._http_client is None

    async def test_close_http_client_when_none(self, db_session) -> None:
        """Test closing HTTP client when it is already None (no-op)."""
        evaluator = AuthorityEvaluator(db_session)

        # Should not raise when client was never created
        await evaluator.close()
        assert evaluator._http_client is None

    async def test_extract_domain_exception_path(self, db_session) -> None:
        """Test extract_domain returns empty string on parse error."""
        evaluator = AuthorityEvaluator(db_session)

        # Passing a non-string raises AttributeError inside urlparse, caught by
        # the except branch and returns ""
        result = evaluator.extract_domain(None)  # type: ignore[arg-type]
        assert result == ""

    async def test_get_domain_age_newer_tld(self, db_session) -> None:
        """Test domain age for a newer registration via RDAP.

        get_domain_age() now does a real RDAP lookup (the old per-TLD heuristic
        that guessed 2 years for ".io" etc. is gone). Mock RDAP to return a
        registration date ~2 years ago and assert the computed age is ~2.
        """
        from datetime import datetime, timedelta

        reg_date = (datetime.utcnow() - timedelta(days=2 * 365 + 30)).strftime(
            "%Y-%m-%dT00:00:00Z"
        )

        def _fake_response(url, **kwargs):
            resp = Mock()
            resp.status_code = 200
            resp.json = Mock(return_value={
                "events": [{"eventAction": "registration", "eventDate": reg_date}]
            })
            return resp

        fake_client = Mock()
        fake_client.get = AsyncMock(side_effect=_fake_response)

        evaluator = AuthorityEvaluator(db_session)
        with patch.object(evaluator, "_get_http_client", AsyncMock(return_value=fake_client)):
            age = await evaluator.get_domain_age("https://example.io/path")
            # ~2 years (allow slack for the 30-day buffer above)
            assert 1.8 <= age <= 2.2

    async def test_get_domain_age_exception_default(self, db_session) -> None:
        """Test get_domain_age returns 1.0 when an exception occurs in the try block."""
        evaluator = AuthorityEvaluator(db_session)

        # Force the try-block to fail by making _domain_age_cache.__setitem__ raise.
        # extract_domain runs outside the try block and must succeed.

        class BoomDict(dict):
            def __setitem__(self, key, value):
                raise RuntimeError("cache write failed")

        evaluator._domain_age_cache = BoomDict()

        age = await evaluator.get_domain_age("https://example.com")
        assert age == 1.0  # Default fallback

    async def test_check_schema_org_no_match(self, db_session) -> None:
        """Test Schema.org score is 0 for non-news non-edu domains."""
        evaluator = AuthorityEvaluator(db_session)

        score = await evaluator.check_schema_org("https://random-blog.io")
        assert score == 0.0

    async def test_check_aggregate_patterns_no_match(self, db_session) -> None:
        """Test aggregate pattern detection returns False when no patterns match."""
        evaluator = AuthorityEvaluator(db_session)

        # Domain not in known aggregators, no content provided
        result = await evaluator.check_aggregate_patterns("https://example.com")
        assert result is False

        # Also with content that doesn't match aggregate patterns
        result = await evaluator.check_aggregate_patterns(
            "https://example.com", content="Original article with no patterns."
        )
        assert result is False

    async def test_check_author_about_non_social(self, db_session) -> None:
        """Test author and about page checks for non-social domains.

        Mock the HTTP client so /author and /about both return 200.
        """

        def _ok_response(url, **kwargs):
            resp = Mock()
            resp.status_code = 200
            return resp

        fake_client = Mock()
        fake_client.get = AsyncMock(side_effect=_ok_response)

        evaluator = AuthorityEvaluator(db_session)
        with patch.object(evaluator, "_get_http_client", AsyncMock(return_value=fake_client)):
            # Regular news domain
            author_result = await evaluator.check_author_page("https://reuters.com")
            assert author_result is True

            about_result = await evaluator.check_about_page("https://reuters.com")
            assert about_result is True

    async def test_check_about_page_all_social_domains(self, db_session) -> None:
        """Test about page detection for all social media domains."""
        evaluator = AuthorityEvaluator(db_session)

        for domain in [
            "https://twitter.com",
            "https://facebook.com",
            "https://instagram.com",
            "https://youtube.com",
            "https://tiktok.com",
        ]:
            result = await evaluator.check_about_page(domain)
            assert result is False, f"{domain} should return False"

    async def test_update_source_authority_recent_cache(self, db_session) -> None:
        """Test update_source_authority returns source unchanged when recently updated."""
        evaluator = AuthorityEvaluator(db_session)

        # Source recently updated with existing confidence
        recent = datetime.utcnow() - timedelta(days=1)
        source = Source(
            id=1,
            name="Cached Source",
            url="https://cached.com",
            source_type="blog",
            status="active",
            authority_score=80.0,
            authority_samples=5,
            authority_confidence=0.7,
            updated_at=recent,
        )

        # Should NOT call calculate_authority_score because of cache
        with patch.object(
            evaluator, "calculate_authority_score", return_value=0.99
        ) as mock_calc:
            updated = await evaluator.update_source_authority(source)
            mock_calc.assert_not_called()
            # Source returned unchanged
            assert updated.authority_score == 80.0

    async def test_update_source_authority_force_overrides_cache(self, db_session) -> None:
        """Test force=True overrides the recent-update cache."""
        evaluator = AuthorityEvaluator(db_session)

        recent = datetime.utcnow() - timedelta(days=1)
        source = Source(
            id=1,
            name="Forced Source",
            url="https://forced.com",
            source_type="blog",
            status="active",
            authority_score=80.0,
            authority_samples=5,
            authority_confidence=0.7,
            updated_at=recent,
        )

        with patch.object(evaluator, "calculate_authority_score", return_value=0.9):
            updated = await evaluator.update_source_authority(source, force=True)
            # Forced recalculation happens
            assert updated.authority_score == 90.0

    async def test_batch_update_authority_mixed(self, db_session) -> None:
        """Test batch update with mix of updates, skips, and errors."""
        evaluator = AuthorityEvaluator(db_session)

        # Source 1: will be updated (no prior score)
        s1 = Source(
            id=1,
            name="New Source",
            url="https://new1.com",
            source_type="blog",
            status="active",
            authority_score=None,
            authority_samples=0,
        )
        # Source 2: same score as before -> skipped
        s2 = Source(
            id=2,
            name="Same Source",
            url="https://same.com",
            source_type="blog",
            status="active",
            authority_score=50.0,
            authority_samples=1,
            authority_confidence=None,  # No cache check
        )

        async def fake_update(source, force=False):
            if source.id == 1:
                source.authority_score = 75.0
            else:
                # Already 50.0 -> no change -> skipped
                source.authority_score = 50.0
            return source

        with patch.object(evaluator, "update_source_authority", side_effect=fake_update):
            stats = await evaluator.batch_update_authority([s1, s2])

        assert stats["total"] == 2
        assert stats["updated"] == 1
        assert stats["skipped"] == 1
        assert stats["errors"] == 0

    async def test_batch_update_authority_with_error(self, db_session) -> None:
        """Test batch update captures errors raised per source."""
        evaluator = AuthorityEvaluator(db_session)

        bad_source = Source(
            id=99,
            name="Bad",
            url="https://bad.com",
            source_type="blog",
            status="active",
        )

        with patch.object(
            evaluator,
            "update_source_authority",
            side_effect=RuntimeError("db error"),
        ):
            stats = await evaluator.batch_update_authority([bad_source])

        assert stats["total"] == 1
        assert stats["errors"] == 1
        assert stats["updated"] == 0


@pytest.mark.unit
class TestFrequencyEvaluator:
    """Test update frequency evaluation for sources."""

    async def test_get_article_count_empty(self, db_session) -> None:
        """Test article count when no articles exist."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Empty Source",
            url="https://empty.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator.session, "execute", return_value=Mock(scalar=Mock(return_value=0))):
            count = await evaluator.get_article_count(source, days=30)
            assert count == 0

    async def test_get_article_count_with_articles(self, db_session) -> None:
        """Test article count with existing articles."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Active Source",
            url="https://active.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator.session, "execute", return_value=Mock(scalar=Mock(return_value=45))):
            count = await evaluator.get_article_count(source, days=30)
            assert count == 45

    async def test_calculate_frequency_score_quantity(self, db_session) -> None:
        """Test frequency score based on article quantity."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Frequent Source",
            url="https://frequent.com",
            source_type="blog",
            status="active",
        )

        # 100 articles should give max quantity score (0.7)
        with patch.object(evaluator, "get_article_count", return_value=100), \
             patch.object(evaluator, "calculate_regularity", return_value=0.0):

            score = await evaluator.calculate_frequency_score(source)
            assert score == 0.7

    async def test_calculate_frequency_score_below_threshold(self, db_session) -> None:
        """Test frequency score when below regularity threshold."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Sparse Source",
            url="https://sparse.com",
            source_type="blog",
            status="active",
        )

        # Below MIN_ARTICLES_FOR_REGULARITY
        with patch.object(evaluator, "get_article_count", return_value=5):
            score = await evaluator.calculate_frequency_score(source)
            # Only quantity score, no regularity
            assert 0.0 < score < 0.1

    async def test_calculate_regularity_insufficient_data(self, db_session) -> None:
        """Test regularity calculation with insufficient data."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="New Source",
            url="https://new.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator.session, "execute", return_value=Mock(all=Mock(return_value=[]))):
            score = await evaluator.calculate_regularity(source)
            assert score == 0.0

    async def test_calculate_regularity_with_intervals(self, db_session) -> None:
        """Test regularity calculation with article intervals."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Regular Source",
            url="https://regular.com",
            source_type="blog",
            status="active",
        )

        # Mock publish dates with regular 24-hour intervals (naive UTC)
        now = datetime.utcnow()
        publish_dates = [
            (now - timedelta(hours=96),),
            (now - timedelta(hours=72),),
            (now - timedelta(hours=48),),
            (now - timedelta(hours=24),),
        ]

        # Mock the query result with a proper .all() method
        mock_result = Mock()
        mock_result.all.return_value = publish_dates

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            score = await evaluator.calculate_regularity(source)
            # Should have good regularity score due to consistent intervals
            assert 0.0 < score <= 0.3

    async def test_estimate_update_frequency_hourly(self, db_session) -> None:
        """Test frequency estimation for hourly updates."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Hourly News",
            url="https://hourly.news",
            source_type="news",
            status="active",
        )

        with patch.object(evaluator, "get_article_count", return_value=2000):  # ~22/day
            estimate = await evaluator.estimate_update_frequency(source)

            assert estimate["category"] == "hourly"
            assert estimate["articles_per_day"] >= 20
            assert estimate["hours_between_updates"] is not None
            assert estimate["hours_between_updates"] < 2

    async def test_estimate_update_frequency_inactive(self, db_session) -> None:
        """Test frequency estimation for inactive source."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Dead Feed",
            url="https://dead.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator, "get_article_count", return_value=0):
            estimate = await evaluator.estimate_update_frequency(source)

            assert estimate["category"] == "inactive"
            assert estimate["articles_per_day"] == 0.0
            assert estimate["confidence"] == 0.0
            assert estimate["hours_between_updates"] is None

    async def test_get_staleness_no_articles(self, db_session) -> None:
        """Test staleness check for source with no articles."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Empty Source",
            url="https://empty.com",
            source_type="blog",
            status="active",
            update_frequency=24.0,
        )

        with patch.object(evaluator.session, "execute", return_value=Mock(scalar_one_or_none=Mock(return_value=None))):
            staleness = await evaluator.get_staleness(source)

            assert staleness["is_stale"] is True
            assert staleness["days_since_last_article"] is None

    async def test_get_staleness_active_source(self, db_session) -> None:
        """Test staleness check for active source."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Active Source",
            url="https://active.com",
            source_type="blog",
            status="active",
            update_frequency=24.0,  # Expected daily updates
        )

        yesterday = datetime.utcnow() - timedelta(days=1)

        with patch.object(evaluator.session, "execute", return_value=Mock(scalar_one_or_none=Mock(return_value=yesterday))):
            staleness = await evaluator.get_staleness(source)

            # Ratio should be ~1 (1 day / 1 day expected)
            assert staleness["staleness_ratio"] < 2.0
            assert staleness["is_stale"] is False

    async def test_get_staleness_stale_source(self, db_session) -> None:
        """Test staleness detection for stale source."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Stale Source",
            url="https://stale.com",
            source_type="blog",
            status="active",
            update_frequency=24.0,
        )

        # 10 days since last article (10x expected interval)
        long_ago = datetime.utcnow() - timedelta(days=10)

        with patch.object(evaluator.session, "execute", return_value=Mock(scalar_one_or_none=Mock(return_value=long_ago))):
            staleness = await evaluator.get_staleness(source)

            assert staleness["is_stale"] is True
            assert staleness["staleness_ratio"] >= 3.0

    async def test_update_source_frequency(self, db_session) -> None:
        """Test updating source frequency metrics."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Update Source",
            url="https://update.com",
            source_type="blog",
            status="active",
            update_frequency=None,
            update_frequency_confidence=None,
        )

        with patch.object(evaluator, "estimate_update_frequency", return_value={
            "hours_between_updates": 12.0,
            "confidence": 0.8,
            "articles_per_day": 2.0,
            "category": "daily",
        }):
            updated = await evaluator.update_source_frequency(source)

            assert updated.update_frequency == 12.0
            assert updated.update_frequency_confidence == 0.8

    async def test_update_source_frequency_no_history_uses_fallback(
        self, db_session
    ) -> None:
        """No measurable cadence -> prior from settings, confidence stays 0.0.

        Without the fallback the 4th quality dimension stays NULL forever
        for history-less sources and the fetch scheduler's quality gate
        becomes a no-op (2026-11-05 incident).
        """
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="New Source",
            url="https://new.com",
            source_type="blog",
            status="active",
            update_frequency=None,
            update_frequency_confidence=None,
        )

        with patch.object(evaluator, "estimate_update_frequency", return_value={
            "hours_between_updates": None,
            "confidence": 0.0,
            "articles_per_day": 0.0,
            "category": "inactive",
        }):
            updated = await evaluator.update_source_frequency(source)

            assert updated.update_frequency == 72.0  # settings prior
            assert updated.update_frequency_confidence == 0.0  # assumed, not measured

    async def test_update_source_frequency_fallback_disabled(
        self, db_session
    ) -> None:
        """fallback=0 disables the prior: frequency stays NULL (old behavior)."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="No Fallback",
            url="https://no-fallback.com",
            source_type="blog",
            status="active",
            update_frequency=None,
            update_frequency_confidence=None,
        )

        with patch.object(evaluator, "estimate_update_frequency", return_value={
            "hours_between_updates": None,
            "confidence": 0.0,
            "articles_per_day": 0.0,
            "category": "inactive",
        }), patch(
            "app.core.config.settings.source_frequency_fallback_hours", 0.0
        ):
            updated = await evaluator.update_source_frequency(source)

            assert updated.update_frequency is None
            assert updated.update_frequency_confidence == 0.0

    async def test_calculate_regularity_with_none_dates(self, db_session) -> None:
        """Test regularity returns 0 when all intervals are None (no valid intervals)."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="None Dates",
            url="https://none.com",
            source_type="blog",
            status="active",
        )

        # Mix of None and present dates: only one interval, and one side is None
        publish_dates = [
            (None,),
            (datetime.utcnow(),),
        ]

        mock_result = Mock()
        mock_result.all.return_value = publish_dates

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            score = await evaluator.calculate_regularity(source)
            assert score == 0.0

    async def test_calculate_regularity_single_article(self, db_session) -> None:
        """Test regularity returns 0 with only one article."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Single",
            url="https://single.com",
            source_type="blog",
            status="active",
        )

        mock_result = Mock()
        mock_result.all.return_value = [(datetime.utcnow(),)]

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            score = await evaluator.calculate_regularity(source)
            assert score == 0.0

    async def test_calculate_regularity_irregular_intervals(self, db_session) -> None:
        """Test regularity is lower with highly irregular intervals."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Irregular",
            url="https://irregular.com",
            source_type="blog",
            status="active",
        )

        # Very irregular intervals: 1h, then 500h, then 1h
        now = datetime.utcnow()
        publish_dates = [
            (now - timedelta(hours=501),),
            (now - timedelta(hours=500),),
            (now - timedelta(hours=1),),
            (now - timedelta(hours=0),),
        ]

        mock_result = Mock()
        mock_result.all.return_value = publish_dates

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            score = await evaluator.calculate_regularity(source)
            # Should still be within 0-0.3 but low due to high variance
            assert 0.0 < score <= 0.3

    async def test_get_publishing_pattern_empty(self, db_session) -> None:
        """Test publishing pattern with no articles."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Empty",
            url="https://empty.com",
            source_type="blog",
            status="active",
        )

        # First query returns aggregate row, second returns no peak hour
        mock_main_row = Mock()
        mock_main_row.count = 0
        mock_main_row.avg_interval = None
        mock_main_result = Mock()
        mock_main_result.one.return_value = mock_main_row

        mock_hourly_result = Mock()
        mock_hourly_result.first.return_value = None

        with patch.object(
            evaluator.session, "execute", side_effect=[mock_main_result, mock_hourly_result]
        ):
            pattern = await evaluator.get_publishing_pattern(source)

            assert pattern["total_articles"] == 0
            assert pattern["avg_articles_per_day"] == 0.0
            assert pattern["avg_interval_hours"] == 0.0
            assert pattern["peak_hour"] is None
            assert pattern["is_daily"] is False

    async def test_get_publishing_pattern_with_articles(self, db_session) -> None:
        """Test publishing pattern with articles and a peak hour."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Active",
            url="https://active.com",
            source_type="blog",
            status="active",
        )

        # 30 articles over 30 days => is_daily True
        mock_main_row = Mock()
        mock_main_row.count = 30
        mock_main_row.avg_interval = 86400.0  # 24h in seconds
        mock_main_result = Mock()
        mock_main_result.one.return_value = mock_main_row

        # Peak hour row (tuple)
        mock_hourly_result = Mock()
        mock_hourly_result.first.return_value = (9, 10)

        with patch.object(
            evaluator.session, "execute", side_effect=[mock_main_result, mock_hourly_result]
        ):
            pattern = await evaluator.get_publishing_pattern(source, days=30)

            assert pattern["total_articles"] == 30
            assert pattern["peak_hour"] == 9
            assert pattern["avg_interval_hours"] == 24.0
            assert pattern["is_daily"] is True

    async def test_estimate_update_frequency_daily(self, db_session) -> None:
        """Test frequency estimation for daily category."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Daily News",
            url="https://daily.news",
            source_type="news",
            status="active",
        )

        # 90 articles over 90 days => 1/day => daily
        with patch.object(evaluator, "get_article_count", return_value=90):
            estimate = await evaluator.estimate_update_frequency(source)

            assert estimate["category"] == "daily"
            assert estimate["articles_per_day"] == 1.0
            assert estimate["hours_between_updates"] == 24.0

    async def test_estimate_update_frequency_weekly(self, db_session) -> None:
        """Test frequency estimation for weekly category."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Weekly",
            url="https://weekly.com",
            source_type="blog",
            status="active",
        )

        # 15 articles over 90 days => ~0.17/day => weekly (>0.14)
        with patch.object(evaluator, "get_article_count", return_value=15):
            estimate = await evaluator.estimate_update_frequency(source)

            assert estimate["category"] == "weekly"
            assert estimate["articles_per_day"] == pytest.approx(0.17, abs=0.01)

    async def test_estimate_update_frequency_monthly(self, db_session) -> None:
        """Test frequency estimation for monthly category."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="Monthly",
            url="https://monthly.com",
            source_type="blog",
            status="active",
        )

        # 5 articles over 90 days => ~0.056/day => monthly (<0.14)
        with patch.object(evaluator, "get_article_count", return_value=5):
            estimate = await evaluator.estimate_update_frequency(source)

            assert estimate["category"] == "monthly"
            assert estimate["articles_per_day"] == pytest.approx(0.06, abs=0.01)

    async def test_get_staleness_no_frequency(self, db_session) -> None:
        """Test staleness check uses default 7-day interval when frequency is None."""
        evaluator = FrequencyEvaluator(db_session)

        source = Source(
            id=1,
            name="No Freq",
            url="https://nofreq.com",
            source_type="blog",
            status="active",
            update_frequency=None,
        )

        # 25 days since last article; default expected 7 days -> ratio 25/7 >= 3
        long_ago = datetime.utcnow() - timedelta(days=25)

        with patch.object(
            evaluator.session,
            "execute",
            return_value=Mock(scalar_one_or_none=Mock(return_value=long_ago)),
        ):
            staleness = await evaluator.get_staleness(source)

            assert staleness["is_stale"] is True
            assert staleness["expected_interval"] == 7.0
            assert staleness["staleness_ratio"] >= 3.0


@pytest.mark.unit
class TestOriginalityEvaluator:
    """Test originality evaluation for sources."""

    async def test_check_canonical_ratio_no_articles(self, db_session) -> None:
        """Test canonical ratio with no articles."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Empty Source",
            url="https://empty.com",
            source_type="blog",
            status="active",
        )

        # A13: 查询改为只取 (extra_metadata, url) 两列，返回 Row 元组
        mock_result = Mock()
        mock_result.all.return_value = []

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            ratio = await evaluator.check_canonical_ratio(source)
            assert ratio == 0.5  # Neutral score

    async def test_check_canonical_ratio_with_canonical(self, db_session) -> None:
        """Test canonical ratio with self-referencing canonical URLs."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Original Source",
            url="https://original.com",
            source_type="blog",
            status="active",
        )

        # A13: 行为 (extra_metadata, url) 元组
        mock_rows = [
            ({"canonical_url": "https://original.com/article1"}, "https://original.com/article1"),
            ({"canonical_url": "https://original.com/article2"}, "https://original.com/article2"),
        ]

        mock_result = Mock()
        mock_result.all.return_value = mock_rows

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            ratio = await evaluator.check_canonical_ratio(source)
            assert ratio == 1.0  # All articles have proper canonical

    async def test_check_canonical_ratio_external_canonical(self, db_session) -> None:
        """Test canonical ratio with external canonical URLs (republished)."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Republisher",
            url="https://republisher.com",
            source_type="blog",
            status="active",
        )

        # Mock rows with external canonical URLs (A13: (extra_metadata, url) 元组)
        mock_rows = [
            ({"canonical_url": "https://original.com/article1"}, "https://republisher.com/article1"),
            ({"canonical_url": "https://original.com/article2"}, "https://republisher.com/article2"),
        ]

        mock_result = Mock()
        mock_result.all.return_value = mock_rows

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            ratio = await evaluator.check_canonical_ratio(source)
            assert ratio == 0.0  # No self-referencing canonicals

    async def test_calculate_text_overlap_no_overlap(self, db_session) -> None:
        """Test text overlap calculation with no duplicates.

        A13: 样本 excerpt 均短于 50 字符 → 无候选查询直接返回 0。
        """
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Unique Source",
            url="https://unique.com",
            source_type="blog",
            status="active",
        )

        # A13: 行为 (id, excerpt) 元组；excerpt < 50 字符 → 不可比对
        mock_rows = [
            (1, "This is a completely unique article about tech."),
            (2, "Another unique piece with different topics."),
        ]

        mock_result = Mock()
        mock_result.all.return_value = mock_rows

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            overlap = await evaluator.calculate_text_overlap(source)
            assert overlap == 0.0

    async def test_detect_aggregate_keywords_no_keywords(self, db_session) -> None:
        """Test aggregate keyword detection with clean content."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Clean Source",
            url="https://clean.com",
            source_type="blog",
            status="active",
        )

        # Mock articles without aggregate keywords
        mock_articles = [
            ("Original Article Title", "This is original content."),
            ("Another Original", "More original writing here."),
        ]

        with patch.object(evaluator.session, "execute", return_value=Mock(all=Mock(return_value=mock_articles))):
            score = await evaluator.detect_aggregate_keywords(source)
            assert score == 0.0

    async def test_detect_aggregate_keywords_with_keywords(self, db_session) -> None:
        """Test aggregate keyword detection with syndication content."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Aggregator",
            url="https://aggregator.com",
            source_type="blog",
            status="active",
        )

        # Mock articles with aggregate keywords
        mock_articles = [
            ("Syndicated Content from Partners", "This article is reposted from our partners."),
            ("Aggregated News", "Content curated and syndicated from multiple sources."),
        ]

        with patch.object(evaluator.session, "execute", return_value=Mock(all=Mock(return_value=mock_articles))):
            score = await evaluator.detect_aggregate_keywords(source)
            assert score > 0.0

    async def test_calculate_originality_score_comprehensive(self, db_session) -> None:
        """Test comprehensive originality score calculation."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Original Publisher",
            url="https://original.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator, "check_canonical_ratio", return_value=1.0), \
             patch.object(evaluator, "calculate_text_overlap", return_value=0.0), \
             patch.object(evaluator, "detect_aggregate_keywords", return_value=0.0):

            score = await evaluator.calculate_originality_score(source)
            # Should be high with all indicators showing originality
            assert score > 0.8

    async def test_calculate_originality_score_low(self, db_session) -> None:
        """Test originality score for aggregator/republisher."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Content Aggregator",
            url="https://aggregator.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator, "check_canonical_ratio", return_value=0.0), \
             patch.object(evaluator, "calculate_text_overlap", return_value=0.8), \
             patch.object(evaluator, "detect_aggregate_keywords", return_value=0.9):

            score = await evaluator.calculate_originality_score(source)
            # Should be low with all indicators showing aggregation
            assert score < 0.3

    async def test_update_source_originality(self, db_session) -> None:
        """Test updating originality score."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Score Update Source",
            url="https://update.com",
            source_type="blog",
            status="active",
            originality_score=None,
            originality_confidence=None,
        )

        with patch.object(evaluator, "calculate_originality_score", return_value=0.85), \
             patch.object(evaluator.session, "execute", return_value=Mock(scalar=Mock(return_value=50))):
            updated = await evaluator.update_source_originality(source)

            assert updated.originality_score == 0.85
            # Confidence based on sample size relative to SAMPLE_SIZE (50)
            assert updated.originality_confidence == 1.0

    async def test_check_syndication_signals(self, db_session) -> None:
        """Test syndication signal detection."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Syndication Source",
            url="https://syndication.com",
            source_type="blog",
            status="active",
        )

        # Mock articles with syndication patterns - 3-tuple (title, excerpt, content)
        mock_articles = [
            ("Partner Content", "This content is via our content partners and credit: original author.", "Full content here."),
        ]

        mock_result = Mock()
        mock_result.all.return_value = mock_articles

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            signals = await evaluator.check_syndication_signals(source)

            assert signals["has_syndication_keywords"] is True
            assert signals["has_repost_credits"] is True
            assert signals["syndication_score"] > 0

    async def test_get_content_uniqueness_stats(self, db_session) -> None:
        """Test content uniqueness statistics."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Unique Source",
            url="https://unique.com",
            source_type="blog",
            status="active",
            originality_score=0.9,
        )

        with patch.object(evaluator.session, "execute") as mock_execute:
            # Mock total articles query
            total_result = Mock(scalar=Mock(return_value=100))
            # Mock duplicates query
            dup_result = Mock(scalar=Mock(return_value=5))

            mock_execute.side_effect = [total_result, dup_result]

            stats = await evaluator.get_content_uniqueness_stats(source)

            assert stats["total_articles"] == 100
            assert stats["duplicate_count"] == 5
            assert stats["unique_ratio"] == 0.95
            assert stats["originality_score"] == 0.9

    async def test_get_content_uniqueness_stats_no_articles(self, db_session) -> None:
        """Test content uniqueness statistics with zero total articles."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Empty Source",
            url="https://empty.com",
            source_type="blog",
            status="active",
            originality_score=None,
        )

        with patch.object(evaluator.session, "execute") as mock_execute:
            total_result = Mock(scalar=Mock(return_value=0))
            dup_result = Mock(scalar=Mock(return_value=0))

            mock_execute.side_effect = [total_result, dup_result]

            stats = await evaluator.get_content_uniqueness_stats(source)

            assert stats["total_articles"] == 0
            assert stats["duplicate_count"] == 0
            assert stats["unique_ratio"] == 0.0
            assert stats["originality_score"] is None

    async def test_check_canonical_ratio_no_canonical_url(self, db_session) -> None:
        """Test canonical ratio with articles lacking canonical_url metadata."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="No Canonical",
            url="https://nocanon.com",
            source_type="blog",
            status="active",
        )

        # Articles with no canonical_url in metadata -> treated as original
        # (A13: (extra_metadata, url) 元组行)
        mock_rows = [
            ({}, "https://nocanon.com/a1"),
            (None, "https://nocanon.com/a2"),
        ]

        mock_result = Mock()
        mock_result.all.return_value = mock_rows

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            ratio = await evaluator.check_canonical_ratio(source)
            # Both articles have no canonical_url -> treated as original
            assert ratio == 1.0

    async def test_calculate_text_overlap_no_articles(self, db_session) -> None:
        """Test text overlap with no articles returns 0."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Empty",
            url="https://empty.com",
            source_type="blog",
            status="active",
        )

        mock_result = Mock()
        mock_result.all.return_value = []

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            overlap = await evaluator.calculate_text_overlap(source)
            assert overlap == 0.0

    async def test_calculate_text_overlap_short_excerpts(self, db_session) -> None:
        """Test text overlap with articles having excerpts shorter than 50 chars are skipped."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Short Excerpts",
            url="https://short.com",
            source_type="blog",
            status="active",
        )

        # Excerpts below 50-char threshold -> checked_count stays 0
        # (A13: (id, excerpt) 元组行)
        mock_rows = [
            (1, "short"),
            (2, "tiny"),
        ]

        mock_result = Mock()
        mock_result.all.return_value = mock_rows

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            overlap = await evaluator.calculate_text_overlap(source)
            assert overlap == 0.0

    async def test_calculate_text_overlap_with_duplicates(self, db_session) -> None:
        """Test text overlap detects duplicate content in other sources.

        A13: 重叠检测改为单条 OR-LIKE 候选查询 + Python 侧计数。
        """
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Overlapping",
            url="https://overlap.com",
            source_type="blog",
            status="active",
        )

        long_excerpt = (
            "This is a sufficiently long excerpt that exceeds the fifty character "
            "threshold required for the similarity check to proceed."
        )
        # 本源样本行 (id, excerpt)
        mock_articles_result = Mock()
        mock_articles_result.all.return_value = [(1, long_excerpt)]

        # 候选查询一次返回命中的外部文章行
        mock_candidates_result = Mock()
        mock_candidates_result.all.return_value = [(999, long_excerpt)]

        with patch.object(
            evaluator.session,
            "execute",
            side_effect=[mock_articles_result, mock_candidates_result],
        ):
            overlap = await evaluator.calculate_text_overlap(source)
            assert overlap == 1.0  # 1 overlapping article / 1 checked

    async def test_calculate_text_overlap_single_candidate_query(self, db_session) -> None:
        """A13 回归：多条样本只发**一条**候选查询（替代 50 次独立 LIKE）。

        旧实现每条样本一次 count-LIKE 全表扫描 —— 50 条样本 = 50 次
        全表扫描。新实现 OR(50 contains) 一次取回候选，Python 侧计数。
        """
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Multi Sample",
            url="https://multi.com",
            source_type="blog",
            status="active",
        )

        sample_a = "A" * 80
        sample_b = "B" * 80

        # 本源两条样本
        mock_articles_result = Mock()
        mock_articles_result.all.return_value = [(1, sample_a), (2, sample_b)]

        # 候选查询：外部文章命中样本 A
        mock_candidates_result = Mock()
        mock_candidates_result.all.return_value = [(999, sample_a)]

        with patch.object(
            evaluator.session,
            "execute",
            side_effect=[mock_articles_result, mock_candidates_result],
        ) as mock_execute:
            overlap = await evaluator.calculate_text_overlap(source)

        # 两条样本也只有一次候选查询
        assert mock_execute.await_count == 2  # 样本查询 + 候选查询
        # 只有样本 A 命中 → 1/2
        assert overlap == pytest.approx(0.5)

    async def test_detect_aggregate_keywords_no_articles(self, db_session) -> None:
        """Test aggregate keyword detection with no articles."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Empty",
            url="https://empty.com",
            source_type="blog",
            status="active",
        )

        mock_result = Mock()
        mock_result.all.return_value = []

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            score = await evaluator.detect_aggregate_keywords(source)
            assert score == 0.0

    async def test_detect_aggregate_keywords_below_threshold(self, db_session) -> None:
        """Test aggregate keyword detection with only one keyword (below threshold of 2)."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Single Keyword",
            url="https://single.com",
            source_type="blog",
            status="active",
        )

        # Only one keyword matches ("via") -> below threshold of 2
        mock_articles = [
            ("Article Title", "via some source we got this story"),
        ]

        with patch.object(
            evaluator.session, "execute", return_value=Mock(all=Mock(return_value=mock_articles))
        ):
            score = await evaluator.detect_aggregate_keywords(source)
            assert score == 0.0

    async def test_check_syndication_signals_empty(self, db_session) -> None:
        """Test syndication signal detection with no articles."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Empty",
            url="https://empty.com",
            source_type="blog",
            status="active",
        )

        mock_result = Mock()
        mock_result.all.return_value = []

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            signals = await evaluator.check_syndication_signals(source)

            assert signals["has_syndication_keywords"] is False
            assert signals["has_repost_credits"] is False
            assert signals["has_partner_attribution"] is False
            assert signals["syndication_score"] == 0.0

    async def test_check_syndication_signals_partner_attribution(self, db_session) -> None:
        """Test syndication signals detect partner attribution."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Partner",
            url="https://partner.com",
            source_type="blog",
            status="active",
        )

        mock_articles = [
            ("Sponsored Content", "Reprinted with permission from our partner.", "body"),
        ]

        with patch.object(
            evaluator.session, "execute", return_value=Mock(all=Mock(return_value=mock_articles))
        ):
            signals = await evaluator.check_syndication_signals(source)

            assert signals["has_partner_attribution"] is True

    async def test_update_source_originality_low_confidence(self, db_session) -> None:
        """Test update_source_originality with small sample yields partial confidence."""
        evaluator = OriginalityEvaluator(db_session)

        source = Source(
            id=1,
            name="Small Sample",
            url="https://small.com",
            source_type="blog",
            status="active",
        )

        with patch.object(
            evaluator, "calculate_originality_score", return_value=0.5
        ), patch.object(
            evaluator.session, "execute", return_value=Mock(scalar=Mock(return_value=10))
        ):
            updated = await evaluator.update_source_originality(source)

            assert updated.originality_score == 0.5
            # 10 articles / SAMPLE_SIZE(50) = 0.2 confidence
            assert updated.originality_confidence == 0.2


@pytest.mark.unit
class TestInfluenceEvaluator:
    """Test influence/impact evaluation for sources."""

    async def test_get_cited_by_count_no_citations(self, db_session) -> None:
        """Test citation count with no citations."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Uncited Source",
            url="https://uncited.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator.session, "execute", return_value=Mock(scalar=Mock(return_value=0))):
            count = await evaluator.get_cited_by_count(source)
            assert count == 0

    async def test_get_cited_by_count_with_citations(self, db_session) -> None:
        """Test citation count with existing citations."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Cited Source",
            url="https://cited.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator.session, "execute", return_value=Mock(scalar=Mock(return_value=15))):
            count = await evaluator.get_cited_by_count(source)
            assert count == 15

    async def test_calculate_influence_score_no_citations(self, db_session) -> None:
        """Test influence score with no citations."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Unknown Source",
            url="https://unknown.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator, "get_cited_by_count", return_value=0), \
             patch.object(evaluator, "calculate_quality_weighted_cites", return_value=0.0):
            score = await evaluator.calculate_influence_score(source)
            assert score == 0.0

    async def test_calculate_influence_score_high_citations(self, db_session) -> None:
        """Test influence score with high citation count."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Influential Source",
            url="https://influential.com",
            source_type="news",
            status="active",
        )

        with patch.object(evaluator, "get_cited_by_count", return_value=75), \
             patch.object(evaluator, "calculate_quality_weighted_cites", return_value=0.3):
            score = await evaluator.calculate_influence_score(source)
            # Should be high with many citations
            assert score >= 0.7

    async def test_get_citation_details(self, db_session) -> None:
        """Test detailed citation information retrieval."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Detailed Source",
            url="https://detailed.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator.session, "execute") as mock_execute:
            # Mock main query
            mock_row = Mock()
            mock_row.total = 20
            mock_row.unique = 10
            mock_row.avg_conf = 0.8

            # Mock citers query
            mock_citers = [(2,), (5,), (8,)]

            mock_execute.side_effect = [
                Mock(one=Mock(return_value=mock_row)),
                Mock(all=Mock(return_value=mock_citers)),
            ]

            details = await evaluator.get_citation_details(source)

            assert details["total_citations"] == 20
            assert details["unique_citers"] == 10
            assert details["avg_confidence"] == 0.8
            assert len(details["citation_sources"]) == 3

    async def test_calculate_quality_weighted_cites_empty(self, db_session) -> None:
        """Test quality-weighted citation calculation with no citations."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="No Citations",
            url="https://nocitations.com",
            source_type="blog",
            status="active",
        )

        mock_result = Mock()
        mock_result.all.return_value = []

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            score = await evaluator.calculate_quality_weighted_cites(source)
            assert score == 0.0

    async def test_calculate_quality_weighted_cites_with_quality(self, db_session) -> None:
        """Test quality-weighted citation calculation."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Quality Cited",
            url="https://quality.com",
            source_type="blog",
            status="active",
        )

        # Mock citations from high-quality sources
        # The actual code unpacks: for citation, citer_quality in citations
        mock_citation_1 = Mock(confidence=0.9)
        mock_citation_2 = Mock(confidence=0.8)
        mock_citation_3 = Mock(confidence=0.7)
        mock_citations = [
            (mock_citation_1, 0.9),
            (mock_citation_2, 0.8),
            (mock_citation_3, 0.7),
        ]

        mock_result = Mock()
        mock_result.all.return_value = mock_citations

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            score = await evaluator.calculate_quality_weighted_cites(source)
            # Should account for quality weights
            assert score > 0.0

    async def test_get_citation_outbound_no_links(self, db_session) -> None:
        """Test outbound citation statistics with no links."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Isolated Source",
            url="https://isolated.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator.session, "execute", return_value=Mock(one=Mock(return_value=Mock(
            unique_targets=0,
            total_links=0,
        )))):
            stats = await evaluator.get_citation_outbound(source)

            assert stats["unique_sources_cited"] == 0
            assert stats["total_outbound_links"] == 0

    async def test_get_citation_outbound_with_links(self, db_session) -> None:
        """Test outbound citation statistics with links."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Linking Source",
            url="https://linking.com",
            source_type="blog",
            status="active",
        )

        with patch.object(evaluator.session, "execute", return_value=Mock(one=Mock(return_value=Mock(
            unique_targets=15,
            total_links=45,
        )))):
            stats = await evaluator.get_citation_outbound(source)

            assert stats["unique_sources_cited"] == 15
            assert stats["total_outbound_links"] == 45

    async def test_update_source_influence(self, db_session) -> None:
        """Test updating influence score."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Impact Update",
            url="https://impact.com",
            source_type="blog",
            status="active",
            impact_score=None,
            impact_confidence=None,
        )

        with patch.object(evaluator, "calculate_influence_score", return_value=0.75), \
             patch.object(evaluator, "get_citation_details", return_value={
                 "total_citations": 50,
                 "unique_citers": 25,
                 "citation_sources": [1, 2, 3],
                 "avg_confidence": 0.8,
             }):
            updated = await evaluator.update_source_influence(source)

            assert updated.impact_score == 0.75
            # Confidence based on unique citers relative to 10
            assert updated.impact_confidence == 1.0

    async def test_calculate_pagerank_score_empty_graph(self, db_session) -> None:
        """Test PageRank calculation with empty graph."""
        evaluator = InfluenceEvaluator(db_session)

        mock_result = Mock()
        mock_result.all.return_value = []

        with patch("networkx.DiGraph") as mock_graph_class:
            mock_graph = Mock()
            mock_graph.number_of_nodes = Mock(return_value=0)
            mock_graph_class.return_value = mock_graph

            with patch.object(evaluator.session, "execute", return_value=mock_result):
                scores = await evaluator.calculate_pagerank_score()
                assert scores == {}

    async def test_calculate_pagerank_score_with_graph(self, db_session) -> None:
        """Test PageRank calculation with citation graph."""
        evaluator = InfluenceEvaluator(db_session)

        with patch("networkx.pagerank") as mock_pagerank:
            mock_pagerank.return_value = {1: 0.5, 2: 0.3, 3: 0.2}

            with patch.object(evaluator.session, "execute") as mock_execute:
                # Mock sources (first call) - 2-tuples
                mock_source_result = Mock()
                mock_source_result.all.return_value = [
                    (1, 0.8),
                    (2, 0.6),
                    (3, 0.7),
                ]
                # Mock links (second call) - 3-tuples
                mock_link_result = Mock()
                mock_link_result.all.return_value = []

                mock_execute.side_effect = [mock_source_result, mock_link_result]

                scores = await evaluator.calculate_pagerank_score()

                # Should normalize to max=1
                assert max(scores.values()) == 1.0
                assert 1 in scores

    async def test_get_citation_sources(self, db_session) -> None:
        """Test retrieval of citing sources list."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Cited",
            url="https://cited.com",
            source_type="news",
            status="active",
        )

        # Mock.name has special semantics; use spec via simple namespace-like Mocks
        # built with explicit attribute assignment.
        row1 = Mock()
        row1.id = 2
        row1.name = "Source B"
        row1.url = "https://b.com"
        row1.quality_score = 0.8
        row1.citation_count = 5

        row2 = Mock()
        row2.id = 3
        row2.name = "Source C"
        row2.url = "https://c.com"
        row2.quality_score = 0.6
        row2.citation_count = 2

        mock_result = Mock()
        mock_result.all.return_value = [row1, row2]

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            sources = await evaluator.get_citation_sources(source, limit=10)

            assert len(sources) == 2
            assert sources[0]["source_id"] == 2
            assert sources[0]["name"] == "Source B"
            assert sources[0]["url"] == "https://b.com"
            assert sources[0]["quality_score"] == 0.8
            assert sources[0]["citation_count"] == 5
            assert sources[1]["source_id"] == 3

    async def test_get_citation_sources_empty(self, db_session) -> None:
        """Test get_citation_sources returns empty list when no citations."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Uncited",
            url="https://uncited.com",
            source_type="blog",
            status="active",
        )

        mock_result = Mock()
        mock_result.all.return_value = []

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            sources = await evaluator.get_citation_sources(source)
            assert sources == []

    async def test_get_citation_details_no_confidence(self, db_session) -> None:
        """Test citation details handles None avg_conf gracefully."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="No Conf",
            url="https://noconf.com",
            source_type="blog",
            status="active",
        )

        mock_row = Mock()
        mock_row.total = 5
        mock_row.unique = 2
        mock_row.avg_conf = None

        mock_citers = [(7,), (9,)]

        with patch.object(evaluator.session, "execute") as mock_execute:
            mock_execute.side_effect = [
                Mock(one=Mock(return_value=mock_row)),
                Mock(all=Mock(return_value=mock_citers)),
            ]

            details = await evaluator.get_citation_details(source)

            assert details["total_citations"] == 5
            assert details["unique_citers"] == 2
            assert details["avg_confidence"] == 0.0
            assert details["citation_sources"] == [7, 9]

    async def test_calculate_quality_weighted_cites_missing_quality(self, db_session) -> None:
        """Test quality-weighted citation uses 0.5 default when citer_quality is None."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Missing Quality",
            url="https://missing.com",
            source_type="blog",
            status="active",
        )

        # citer_quality is None -> defaults to 0.5
        mock_citation = Mock(confidence=0.8)
        mock_citations = [(mock_citation, None)]

        mock_result = Mock()
        mock_result.all.return_value = mock_citations

        with patch.object(evaluator.session, "execute", return_value=mock_result):
            score = await evaluator.calculate_quality_weighted_cites(source)
            # weight = 0.8 * 0.5 = 0.4; weighted_sum / 10 = 0.04
            assert score == pytest.approx(0.04, abs=0.001)

    async def test_calculate_pagerank_score_with_domain_filter(self, db_session) -> None:
        """Test PageRank calculation applies domain_id filter path."""
        evaluator = InfluenceEvaluator(db_session)

        with patch("networkx.pagerank") as mock_pagerank:
            mock_pagerank.return_value = {1: 0.4, 2: 0.6}

            with patch.object(evaluator.session, "execute") as mock_execute:
                # First call: sources with domain filter applied
                mock_source_result = Mock()
                mock_source_result.all.return_value = [(1, 0.8), (2, 0.9)]

                # Second call: links with join to Source for domain filter
                mock_link_result = Mock()
                mock_link_result.all.return_value = [
                    (1, 2, 0.9),
                    (2, 1, 0.7),
                ]

                mock_execute.side_effect = [mock_source_result, mock_link_result]

                scores = await evaluator.calculate_pagerank_score(domain_id=5)

                # Two execute calls: source filter + link join
                assert mock_execute.call_count == 2
                # Normalized: max=0.6 -> source 2 becomes 1.0
                assert scores[2] == pytest.approx(1.0, abs=0.01)

    async def test_calculate_pagerank_score_with_edges(self, db_session) -> None:
        """Test PageRank adds edges when both endpoints exist as nodes."""
        evaluator = InfluenceEvaluator(db_session)

        # Use a REAL DiGraph so has_node works and edges are actually added

        captured_graph: list = []

        def fake_pagerank(G, weight="weight", alpha=0.85):
            captured_graph.append(G)
            return {1: 0.5, 2: 0.5}

        with patch("networkx.pagerank", side_effect=fake_pagerank), patch.object(evaluator.session, "execute") as mock_execute:
            mock_source_result = Mock()

            mock_source_result.all.return_value = [(1, 0.8), (2, 0.9)]


            # Edges where both source and target are nodes in graph

            mock_link_result = Mock()

            mock_link_result.all.return_value = [

                (1, 2, 0.9),

                (2, 1, 0.7),

                # Edge to nonexistent node should be skipped

                (1, 999, 0.5),

            ]


            mock_execute.side_effect = [mock_source_result, mock_link_result]


            scores = await evaluator.calculate_pagerank_score()


            assert scores == {1: 1.0, 2: 1.0}

            # Verify the valid edges were added

            graph = captured_graph[0]

            assert graph.has_edge(1, 2)

            assert graph.has_edge(2, 1)

            assert not graph.has_edge(1, 999)


    async def test_calculate_influence_score_capped_citation_count(self, db_session) -> None:
        """Test influence score caps citation count component at 0.7."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="High Citations",
            url="https://high.com",
            source_type="news",
            status="active",
        )

        # 100 citations would give 100/50 = 2.0, but min caps at 0.7
        with patch.object(evaluator, "get_cited_by_count", return_value=100), patch.object(
            evaluator, "calculate_quality_weighted_cites", return_value=0.5
        ):
            score = await evaluator.calculate_influence_score(source)
            # 0.7 (capped) + min(0.5, 0.3) = 1.0
            assert score == 1.0

    async def test_update_source_influence_partial_confidence(self, db_session) -> None:
        """Test update_source_influence with few unique citers gives partial confidence."""
        evaluator = InfluenceEvaluator(db_session)

        source = Source(
            id=1,
            name="Few Citers",
            url="https://few.com",
            source_type="blog",
            status="active",
        )

        with patch.object(
            evaluator, "calculate_influence_score", return_value=0.4
        ), patch.object(
            evaluator,
            "get_citation_details",
            return_value={
                "total_citations": 5,
                "unique_citers": 3,
                "citation_sources": [1, 2, 3],
                "avg_confidence": 0.7,
            },
        ):
            updated = await evaluator.update_source_influence(source)

            assert updated.impact_score == 0.4
            # 3 / 10 = 0.3 confidence
            assert updated.impact_confidence == 0.3


@pytest.mark.unit
class TestSourceQualityScoringIntegration:
    """Test integration of source quality scoring components."""

    async def test_source_calculate_quality_score(self, db_session) -> None:
        """Test Source.calculate_quality_score method.

        Uses the current 4-dimension weighting (authority 0.30 / originality
        0.25 / impact 0.25 / frequency 0.20). update_frequency is required —
        omitting it makes calculate_quality_score() return None (incomplete
        evaluation, see test_source_calculate_quality_score_missing_scores).
        """
        import math

        source = Source(
            id=1,
            name="Quality Source",
            url="https://quality.com",
            source_type="blog",
            status="active",
            authority_score=85.0,  # High authority (0-100, normalized to 0.85)
            originality_score=0.9,  # High originality
            impact_score=0.8,  # High impact
            update_frequency=24.0,  # Hours between updates (24h cadence)
        )

        quality = source.calculate_quality_score()

        # 4-dimension weighted average (weights sum to 1.00):
        # authority 0.30 + originality 0.25 + impact 0.25 + frequency 0.20
        # frequency_score = exp(-hours/72); 24h -> exp(-1/3) ≈ 0.7165
        frequency_score = math.exp(-24.0 / 72.0)
        expected = (
            (85.0 / 100.0) * 0.30
            + 0.9 * 0.25
            + 0.8 * 0.25
            + frequency_score * 0.20
        )
        assert abs(quality - expected) < 0.01

    async def test_source_calculate_quality_score_missing_scores(self, db_session) -> None:
        """Test quality score with missing sub-scores."""
        source = Source(
            id=1,
            name="Incomplete Source",
            url="https://incomplete.com",
            source_type="blog",
            status="active",
            authority_score=70.0,
            originality_score=None,  # Missing
            impact_score=0.6,
        )

        quality = source.calculate_quality_score()
        # Missing dimension -> None (not 0.0): NULL means "not fully
        # evaluated yet"; the fetch scheduler's quality gate lets NULL
        # sources through but blocks scored ones.
        assert quality is None

    async def test_source_calculate_quality_score_zero_values(self, db_session) -> None:
        """Test quality score with zero sub-scores.

        All four dimensions present but terrible. update_frequency must be
        huge so frequency_score = exp(-h/72) underflows to ~0; without it the
        score would be None (missing dimension), not 0.
        """
        source = Source(
            id=1,
            name="Low Quality Source",
            url="https://lowquality.com",
            source_type="blog",
            status="active",
            authority_score=0.0,
            originality_score=0.0,
            impact_score=0.0,
            update_frequency=100000.0,  # exp(-100000/72) -> ~0 frequency score
        )

        quality = source.calculate_quality_score()
        assert quality == 0.0

    async def test_source_calculate_quality_score_perfect(self, db_session) -> None:
        """Test quality score with perfect sub-scores.

        For quality == 1.0 every dimension must be maximal: authority=100,
        originality=1, impact=1, and frequency_score=1 (update_frequency=0,
        since exp(0)=1). update_frequency is the 4th required dimension.
        """
        source = Source(
            id=1,
            name="Perfect Source",
            url="https://perfect.com",
            source_type="blog",
            status="active",
            authority_score=100.0,
            originality_score=1.0,
            impact_score=1.0,
            update_frequency=0.0,  # exp(-0/72) = 1.0 -> maximal frequency score
        )

        quality = source.calculate_quality_score()
        assert quality == 1.0  # Perfect score
