"""
Tests for the QualityValidator wiring (2026-11-01).

Covers the four pieces that were missing before:

1. ``QualityValidator`` could not read the metadata ``URLValidator``
   actually produces (it is nested under ``html_metadata`` /
   ``feed_metadata``), so every real quality signal was invisible.
2. ``validate_sources_task`` only picked up candidates that were never
   validated, so the 6,832 legacy candidates that strategies had already
   marked "validated" (because they were reachable) were never assessed.
3. The promotion gate only looked at ``confidence`` -- reachability, not
   quality -- and had no idea whether the candidate was on-topic for its
   domain.
4. ``Domain.keywords`` was never used to decide whether a discovered source
   belonged to the domain it was discovered for.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source_discovery import (
    PROMOTE_MIN_CONFIDENCE,
    PROMOTE_MIN_QUALITY,
    PROMOTE_MIN_RELEVANCE,
    SourceDiscovery,
)
from app.services.source_discovery.domain_relevance import (
    DOMAIN_RELEVANCE_PROMOTE_THRESHOLD,
    QUALITY_PROMOTE_THRESHOLD,
    score_domain_relevance,
)
from app.services.source_discovery.validators.quality_validator import (
    QualityValidator,
)
from app.services.source_discovery.validators.url_validator import URLValidator

# ===========================================================================
# score_domain_relevance
# ===========================================================================


@pytest.mark.unit
class TestScoreDomainRelevance:
    """Topical relevance: weighted coverage of the domain keyword list."""

    def test_no_keywords_returns_none(self) -> None:
        """No vocabulary means "unknown", not "zero"."""
        assert score_domain_relevance("anything", None) is None
        assert score_domain_relevance("anything", {}) is None
        assert score_domain_relevance("anything", []) is None

    def test_empty_text_scores_zero(self) -> None:
        """Text with no content cannot match anything."""
        assert score_domain_relevance("", {"AI": 1.0}) == 0.0
        assert score_domain_relevance(None, {"AI": 1.0}) == 0.0

    def test_full_match_scores_one(self) -> None:
        """All keywords present -> score 1.0."""
        score = score_domain_relevance(
            "PropTech 与智慧建筑行业观察",
            {"PropTech": 1.0, "智慧建筑": 1.0},
        )
        assert score == pytest.approx(1.0)

    def test_partial_match_is_blended_coverage_and_peak(self) -> None:
        """One of two keywords: coverage 0.5, peak 1.0 -> 0.75."""
        score = score_domain_relevance(
            "智慧建筑行业报告",
            {"PropTech": 1.0, "智慧建筑": 1.0},
        )
        assert score == pytest.approx(0.75)

    def test_weights_bias_the_score(self) -> None:
        """A heavier keyword counts for more."""
        score = score_domain_relevance(
            "智慧建筑",
            {"PropTech": 3.0, "智慧建筑": 1.0},
        )
        # coverage 1/4, peak 1/3 -> 0.5*0.25 + 0.5*0.333
        assert score == pytest.approx(0.2917, abs=0.001)

    def test_single_top_keyword_is_enough(self) -> None:
        """A site squarely on the domain usually uses 1-3 of its keywords.

        Plain coverage would score this 0.15 and a 0.3 gate would reject it;
        the peak term is what makes it pass.
        """
        score = score_domain_relevance(
            "AI research at the university lab",
            {"AI": 1.0, "LLM": 0.85, "大模型": 0.9, "人工智能": 0.95},
        )
        assert score >= 0.3

    def test_off_topic_scores_zero(self) -> None:
        """No keyword hit -> 0.0, regardless of how good the site is."""
        score = score_domain_relevance(
            "泰式按摩精油推拿需要多长时间",
            {"AI": 1.0, "LLM": 0.85, "大模型": 0.9},
        )
        assert score == 0.0

    def test_ascii_keyword_uses_word_boundaries(self) -> None:
        """"AI" must not match "RAIL" or "AIDS"."""
        assert score_domain_relevance("railway news", {"AI": 1.0}) == 0.0
        assert score_domain_relevance("AIDS research", {"AI": 1.0}) == 0.0
        assert score_domain_relevance("AI trends", {"AI": 1.0}) == pytest.approx(1.0)

    def test_multi_word_keyword_tolerates_separators(self) -> None:
        """"Machine Learning" must match the hyphenated URL form."""
        for text in (
            "machine learning",
            "machine-learning",
            "machine_learning",
        ):
            assert score_domain_relevance(text, {"Machine Learning": 1.0}) == (
                pytest.approx(1.0)
            ), text

    def test_ascii_keyword_matches_inside_url(self) -> None:
        """The host name is part of the text."""
        assert score_domain_relevance(
            "https://www.ai-tech.com/news",
            {"AI": 1.0},
        ) == pytest.approx(1.0)

    def test_cjk_keyword_is_substring_match(self) -> None:
        """Chinese has no word boundaries; substring is the right rule."""
        assert score_domain_relevance(
            "新一代智慧建筑实践",
            {"智慧建筑": 1.0},
        ) == pytest.approx(1.0)

    def test_mixed_case_ascii_keyword(self) -> None:
        """Matching is case-insensitive."""
        assert score_domain_relevance(
            "proptech weekly",
            {"PropTech": 1.0},
        ) == pytest.approx(1.0)

    def test_zero_weight_keyword_is_ignored(self) -> None:
        """A 0-weight keyword can never contribute."""
        assert score_domain_relevance(
            "anything",
            {"AI": 0.0, "LLM": 1.0},
        ) == pytest.approx(0.0)

    def test_list_of_keywords_is_accepted(self) -> None:
        """Domain.keywords may also be a plain list."""
        assert score_domain_relevance("AI news", ["AI"]) == pytest.approx(1.0)

    def test_thresholds_match_the_model(self) -> None:
        """The service constants must not drift from the model constants."""
        assert DOMAIN_RELEVANCE_PROMOTE_THRESHOLD == PROMOTE_MIN_RELEVANCE
        assert QUALITY_PROMOTE_THRESHOLD == PROMOTE_MIN_QUALITY


# ===========================================================================
# QualityValidator metadata normalisation
# ===========================================================================


@pytest.mark.unit
class TestQualityValidatorNormalisation:
    """The validator has to understand the metadata it is actually given."""

    def test_normalize_flattens_html_metadata(self) -> None:
        """Nested html_metadata keys become top-level keys."""
        flat = QualityValidator().normalize_metadata(
            {
                "status_code": 200,
                "html_metadata": {"title": "T", "description": "D"},
            }
        )
        assert flat["title"] == "T"
        assert flat["description"] == "D"
        assert flat["status_code"] == 200

    def test_normalize_flattens_feed_metadata(self) -> None:
        """Nested feed_metadata keys become top-level keys."""
        flat = QualityValidator().normalize_metadata(
            {"feed_metadata": {"item_count": 42, "format": "rss"}}
        )
        assert flat["item_count"] == 42
        assert flat["format"] == "rss"

    def test_normalize_keeps_explicit_top_level_values(self) -> None:
        """An explicit top-level key wins over the nested one."""
        flat = QualityValidator().normalize_metadata(
            {"description": "outer", "html_metadata": {"description": "inner"}}
        )
        assert flat["description"] == "outer"

    def test_normalize_handles_invalid_input(self) -> None:
        """Non-dict input degrades to an empty dict."""
        assert QualityValidator().normalize_metadata(None) == {}
        assert QualityValidator().normalize_metadata("nope") == {}

    def test_nested_metadata_raises_confidence(self) -> None:
        """Before flattening, a real page looked like 5 useless fields."""
        validator = QualityValidator()
        rich = validator.assess_from_metadata(
            {
                "status_code": 200,
                "content_type": "text/html",
                "content_length": 5000,
                "final_url": "https://example.com/",
                "parsed_content_type": "text/html",
                "html_metadata": {
                    "title": "Example",
                    "description": "A long enough description to count.",
                    "author": "Someone",
                    "categories": ["a", "b"],
                    "language": "zh-CN",
                    "generator": "WordPress 6.5",
                },
            },
            url="https://example.com/",
        )
        poor = validator.assess_from_metadata({})
        assert rich.confidence > poor.confidence
        assert rich.confidence >= PROMOTE_MIN_CONFIDENCE

    def test_originality_signals_survive_flattening(self) -> None:
        """Author / categories / description drive the originality score."""
        validator = QualityValidator()
        score = validator.assess_from_metadata(
            {
                "html_metadata": {
                    "author": "Reporter",
                    "categories": ["news", "tech"],
                    "description": "x" * 150,
                }
            },
            url="https://example.com/",
        )
        reasons = score.factors.get("originality_reasons", [])
        assert "has_author" in reasons
        assert "has_categories" in reasons
        assert "detailed_description" in reasons

    def test_chinese_government_domain_is_trusted(self) -> None:
        """`.gov.cn` used to score as untrusted (bare last-label TLD check)."""
        score = QualityValidator().assess_from_metadata(
            {}, url="https://www.moj.gov.cn/index.html"
        )
        assert "trusted_tld" in score.factors.get("authority_reasons", [])
        assert score.authority_score > 0.5

    def test_chinese_education_domain_is_trusted(self) -> None:
        """`.edu.cn` same fix."""
        score = QualityValidator().assess_from_metadata(
            {}, url="https://www.tsinghua.edu.cn/"
        )
        assert "trusted_tld" in score.factors.get("authority_reasons", [])

    def test_plain_com_domain_is_not_trusted(self) -> None:
        """`.com` stays untrusted."""
        score = QualityValidator().assess_from_metadata({}, url="https://example.com")
        assert "trusted_tld" not in score.factors.get("authority_reasons", [])


# ===========================================================================
# URLValidator new signals
# ===========================================================================


@pytest.mark.unit
class TestUrlValidatorSignals:
    """The HTML extractor has to surface the signals the scorer reads."""

    @staticmethod
    def _extract(html: str) -> dict:
        return URLValidator()._extract_html_metadata(html)

    def test_extracts_author(self) -> None:
        """Author is the strongest original-content signal."""
        meta = self._extract('<meta name="author" content="Jane Doe">')
        assert meta["author"] == "Jane Doe"

    def test_extracts_og_author(self) -> None:
        """OpenGraph author fallback."""
        meta = self._extract(
            '<meta property="og:article:author" content="John">'
        )
        assert meta["author"] == "John"

    def test_extracts_categories(self) -> None:
        """Meta keywords become a category list."""
        meta = self._extract(
            '<meta name="keywords" content="AI, 人工智能, LLM">'
        )
        assert meta["categories"] == ["AI", "人工智能", "LLM"]

    def test_extracts_language(self) -> None:
        """<html lang> is the language signal."""
        meta = self._extract('<html lang="zh-CN"><body>x</body></html>')
        assert meta["language"] == "zh-CN"

    def test_extracts_generator(self) -> None:
        """Meta generator identifies CMS platforms."""
        meta = self._extract('<meta name="generator" content="WordPress 6.5">')
        assert meta["generator"] == "WordPress 6.5"

    def test_missing_signals_are_absent(self) -> None:
        """A bare page yields no invented values."""
        meta = self._extract("<html><body>hello</body></html>")
        assert "author" not in meta
        assert "categories" not in meta
        assert "generator" not in meta

    def test_feed_metadata_has_author_and_categories(self) -> None:
        """Feeds carry their own provenance signals."""
        validator = URLValidator()
        feed = (
            "<rss version='2.0'><channel>"
            "<title>Feed</title>"
            "<author>editor@example.com</author>"
            "<category>tech</category>"
            "<category>ai</category>"
            "<item><title>a</title></item>"
            "<item><title>b</title></item>"
            "</channel></rss>"
        )
        meta = validator._extract_feed_metadata(feed)
        assert meta["author"] == "editor@example.com"
        assert meta["categories"] == ["tech", "ai"]
        assert meta["item_count"] == 2


# ===========================================================================
# Promotion gate
# ===========================================================================


@pytest.mark.unit
class TestPromotionGate:
    """Three independent gates, all of them required."""

    @staticmethod
    def _discovery(**kwargs) -> SourceDiscovery:
        defaults = {
            "url": "https://example.com",
            "name": "Example",
            "discovery_method": "seed",
            "confidence": 0.8,
            "quality_estimate": 0.7,
            "domain_relevance": 0.5,
            "is_validated": True,
        }
        defaults.update(kwargs)
        return SourceDiscovery(**defaults)

    def test_all_gates_pass(self) -> None:
        assert self._discovery().is_ready_for_promotion() is True

    def test_quality_not_assessed_blocks(self) -> None:
        """Reachability alone is not enough."""
        d = self._discovery(quality_estimate=None)
        assert d.is_ready_for_promotion() is False

    def test_relevance_not_assessed_blocks(self) -> None:
        """An unscored candidate has unknown relevance."""
        d = self._discovery(domain_relevance=None)
        assert d.is_ready_for_promotion() is False

    def test_off_topic_blocks(self) -> None:
        """High quality but off-topic must not be promoted."""
        d = self._discovery(domain_relevance=0.0)
        assert d.is_ready_for_promotion() is False

    def test_low_quality_blocks(self) -> None:
        d = self._discovery(quality_estimate=0.2)
        assert d.is_ready_for_promotion() is False

    def test_low_confidence_blocks(self) -> None:
        d = self._discovery(confidence=0.2)
        assert d.is_ready_for_promotion() is False


@pytest.mark.unit
class TestResolveConfidence:
    """Discovery creation must never write a NULL confidence."""

    def test_explicit_confidence_wins(self) -> None:
        from app.services.source_discovery.discoverer import _resolve_confidence

        assert _resolve_confidence({"confidence": 0.75}) == 0.75

    def test_legacy_quality_score_is_used_as_fallback(self) -> None:
        from app.services.source_discovery.discoverer import _resolve_confidence

        assert _resolve_confidence({"quality_score": 0.6}) == 0.6

    def test_none_quality_score_falls_back_to_default(self) -> None:
        """link_diffusion used to pass quality_score=None."""
        from app.services.source_discovery.discoverer import _resolve_confidence

        assert _resolve_confidence({"quality_score": None}) == 0.5

    def test_empty_dict_falls_back_to_default(self) -> None:
        from app.services.source_discovery.discoverer import _resolve_confidence

        assert _resolve_confidence({}) == 0.5


# ===========================================================================
# batch_promote gate (SQL level)
# ===========================================================================


@pytest.mark.integration
@pytest.mark.asyncio
class TestBatchPromoteGate:
    """The gate has to be enforced by the query, not by the caller."""

    @staticmethod
    def _seed(db: AsyncSession, **kwargs) -> SourceDiscovery:
        defaults = {
            "domain_id": None,
            "name": "Candidate",
            "url": "https://example.com/candidate",
            "rss_url": "https://example.com/candidate/rss",
            "fetch_strategy": "rss",
            "source_type": "rss",
            "discovery_method": "link_diffusion",
            "confidence": 0.8,
            "quality_estimate": 0.7,
            "domain_relevance": 0.5,
            "is_validated": True,
            "is_promoted": False,
        }
        defaults.update(kwargs)
        discovery = SourceDiscovery(**defaults)
        db.add(discovery)
        return discovery

    async def test_off_topic_candidate_is_not_promoted(
        self, db_session: AsyncSession
    ) -> None:
        """A high-quality but off-topic candidate is skipped."""
        from app.services.source_discovery.discoverer import SourceDiscoverer

        self._seed(
            db_session,
            name="OffTopic",
            url="https://offtopic.example.com/candidate",
            rss_url="https://offtopic.example.com/rss",
            domain_relevance=0.0,
        )
        await db_session.flush()

        discoverer = SourceDiscoverer(session=db_session)
        try:
            with patch.object(
                discoverer, "promote_to_source", new=AsyncMock()
            ) as mock_promote:
                promoted = await discoverer.batch_promote()
            assert promoted == []
            mock_promote.assert_not_awaited()
        finally:
            await discoverer.close()

    async def test_unassessed_candidate_is_not_promoted(
        self, db_session: AsyncSession
    ) -> None:
        """A candidate that was never quality-assessed is skipped."""
        from app.services.source_discovery.discoverer import SourceDiscoverer

        self._seed(
            db_session,
            name="Unassessed",
            url="https://unassessed.example.com/candidate",
            rss_url="https://unassessed.example.com/rss",
            quality_estimate=None,
            domain_relevance=None,
        )
        await db_session.flush()

        discoverer = SourceDiscoverer(session=db_session)
        try:
            with patch.object(
                discoverer, "promote_to_source", new=AsyncMock()
            ) as mock_promote:
                promoted = await discoverer.batch_promote()
            assert promoted == []
            mock_promote.assert_not_awaited()
        finally:
            await discoverer.close()

    async def test_rejected_candidate_is_not_promoted(
        self, db_session: AsyncSession
    ) -> None:
        """A rejected candidate that passes all three gates is skipped.

        Regression: ``mark_rejected`` leaves ``is_validated=True`` and the
        quality/relevance scores already written, so without a
        ``rejection_reason`` filter in ``batch_promote`` a rejected row could
        satisfy every numeric gate and get promoted anyway. Real-world hit
        (2026-11-01): the DeepSeek typosquat ``deepseeek.org`` was promoted
        with ``rejection_reason='Feed validation failed: ...'`` still set.
        """
        from app.services.source_discovery.discoverer import SourceDiscoverer

        self._seed(
            db_session,
            name="RejectedButQualified",
            url="https://rejected-qualified.example.com/candidate",
            rss_url="https://rejected-qualified.example.com/rss",
            rejection_reason="Feed validation failed: Content too short: 149 < 500",
        )
        await db_session.flush()

        discoverer = SourceDiscoverer(session=db_session)
        try:
            with patch.object(
                discoverer, "promote_to_source", new=AsyncMock()
            ) as mock_promote:
                promoted = await discoverer.batch_promote()
            assert promoted == []
            mock_promote.assert_not_awaited()
        finally:
            await discoverer.close()

    async def test_qualified_candidate_is_promoted(
        self, db_session: AsyncSession
    ) -> None:
        """A candidate passing all three gates reaches the promoter."""
        from app.services.source_discovery.discoverer import SourceDiscoverer

        self._seed(
            db_session,
            name="Qualified",
            url="https://qualified.example.com/candidate",
            rss_url="https://qualified.example.com/rss",
        )
        await db_session.flush()

        discoverer = SourceDiscoverer(session=db_session)
        try:
            with patch.object(
                discoverer, "promote_to_source", new=AsyncMock()
            ) as mock_promote:
                mock_promote.return_value = MagicMock(id=999)
                promoted = await discoverer.batch_promote()
            assert len(promoted) == 1
            mock_promote.assert_awaited_once()
        finally:
            await discoverer.close()

    async def test_article_page_is_not_promoted(
        self, db_session: AsyncSession
    ) -> None:
        """An individual article page is not a source.

        The legacy pool is full of them (SEO farms on k.sina.com.cn), and
        they pass every numeric gate -- the URL shape is what rejects them.
        """
        from app.services.source_discovery.discoverer import SourceDiscoverer

        self._seed(
            db_session,
            name="ArticlePage",
            url=(
                "https://k.sina.com.cn/"
                "article_7879923054_1d5ae156e06801krdy.html"
            ),
            rss_url=None,
            fetch_strategy="web_scrape",
        )
        await db_session.flush()

        discoverer = SourceDiscoverer(session=db_session)
        try:
            with patch.object(
                discoverer, "promote_to_source", new=AsyncMock()
            ) as mock_promote:
                promoted = await discoverer.batch_promote()
            assert promoted == []
            mock_promote.assert_not_awaited()
        finally:
            await discoverer.close()

    async def test_same_host_is_promoted_only_once(
        self, db_session: AsyncSession
    ) -> None:
        """One site, several candidate URLs -> one Source.

        The candidate pool holds the same site under many URLs (query
        parameters, sub-paths). ``sources.url`` is unique, so nothing else
        stops them from being promoted three times over.
        """
        from app.services.source_discovery.discoverer import SourceDiscoverer

        self._seed(
            db_session,
            name="KimiA",
            url="https://platform.kimi.com",
            rss_url=None,
        )
        self._seed(
            db_session,
            name="KimiB",
            url="https://platform.kimi.com/?from=header_nav",
            rss_url=None,
        )
        self._seed(
            db_session,
            name="KimiC",
            url="https://platform.kimi.com/docs",
            rss_url=None,
        )
        await db_session.flush()

        discoverer = SourceDiscoverer(session=db_session)
        try:
            with patch.object(
                discoverer, "promote_to_source", new=AsyncMock()
            ) as mock_promote:
                mock_promote.return_value = MagicMock(id=999)
                promoted = await discoverer.batch_promote()
            assert len(promoted) == 1
            assert mock_promote.await_count == 1
        finally:
            await discoverer.close()

    async def test_host_already_in_sources_is_skipped(
        self, db_session: AsyncSession
    ) -> None:
        """A site that is already a Source is not added again."""
        from app.models.source import Source
        from app.services.source_discovery.discoverer import SourceDiscoverer

        db_session.add(
            Source(
                domain_id=None,
                name="Existing",
                url="https://existing.example.com/",
                is_active=True,
                status="active",
            )
        )
        self._seed(
            db_session,
            name="SameSite",
            url="https://existing.example.com/feed",
            rss_url="https://existing.example.com/feed.xml",
        )
        await db_session.flush()

        discoverer = SourceDiscoverer(session=db_session)
        try:
            with patch.object(
                discoverer, "promote_to_source", new=AsyncMock()
            ) as mock_promote:
                promoted = await discoverer.batch_promote()
            assert promoted == []
            mock_promote.assert_not_awaited()
        finally:
            await discoverer.close()


@pytest.mark.unit
class TestProxyEndpointFilter:
    """Redirect/handler endpoints are not sources."""

    @pytest.mark.parametrize(
        "url",
        [
            "http://www.bibsonomy.org/bibtexhandler?requtask=upload&url=https://x",
            "https://example.com/go?target=https://elsewhere.com",
            "https://example.com/r?redirect=https://elsewhere.com",
        ],
    )
    def test_proxy_endpoints_are_detected(self, url: str) -> None:
        from app.services.source_discovery.discoverer import _is_proxy_endpoint

        assert _is_proxy_endpoint(url) is True

    @pytest.mark.parametrize(
        "url",
        [
            "https://www.bailian.console.aliyun.com/cli?source_channel=cn",
            "https://www.propertydealsinsight.com/deal-finder?property-type=office",
            "https://blog.postman.com/home-automation-with-mqtt",
            "https://example.com/",
        ],
    )
    def test_normal_urls_are_kept(self, url: str) -> None:
        from app.services.source_discovery.discoverer import _is_proxy_endpoint

        assert _is_proxy_endpoint(url) is False


@pytest.mark.unit
class TestArticlePageFilter:
    """``_is_article_page`` has to recognise the article shapes we saw."""

    @pytest.mark.parametrize(
        "url",
        [
            "https://k.sina.com.cn/article_7879923054_1d5ae156e06801krdy.html",
            "https://example.com/article/some-post",
            "https://example.com/2026/10/29/story.html",
            (
                "https://example.com/some/very/long/"
                "article-slug-that-is-definitely-longer-than-sixty-characters-x"
            ),
            "https://example.com/p/some-post",
            "https://example.com/thread/12345",
        ],
    )
    def test_article_urls_are_detected(self, url: str) -> None:
        from app.services.source_discovery.discoverer import SourceDiscoverer

        assert SourceDiscoverer._is_article_page(url) is True

    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com/",
            "https://example.com",
            "https://example.com/blog",
            "https://news.example.com/index.html",
            "https://example.com/rss.xml",
        ],
    )
    def test_source_urls_are_kept(self, url: str) -> None:
        from app.services.source_discovery.discoverer import SourceDiscoverer

        assert SourceDiscoverer._is_article_page(url) is False
