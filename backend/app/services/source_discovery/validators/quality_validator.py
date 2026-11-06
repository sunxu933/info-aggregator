"""
Quality Validator for source discovery.

Provides pre-discovery quality assessment of potential sources
based on available metadata and content signals.
"""
import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class QualityScore:
    """Immutable quality assessment result."""

    overall_score: float  # 0-1
    authority_score: float  # 0-1
    originality_score: float  # 0-1
    impact_score: float  # 0-1
    confidence: float  # 0-1
    factors: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "overall_score": self.overall_score,
            "authority_score": self.authority_score,
            "originality_score": self.originality_score,
            "impact_score": self.impact_score,
            "confidence": self.confidence,
            "factors": self.factors,
            "warnings": self.warnings,
        }


class QualityValidator:
    """
    Assesses potential quality of discovered sources.

    Uses heuristics and metadata to estimate:
    - Authority (domain reputation, citations)
    - Originality (content uniqueness)
    - Impact (audience size, engagement)
    """

    # Known high-quality domain suffixes (matched against the host).
    #
    # 2026-11-01: was a set of bare TLDs {"edu", "gov", "org"}, which only ever
    # matched the last label of the host -- so `www.moj.gov.cn` resolved to TLD
    # "cn" and Chinese government sites were scored as *untrusted* (-0.1).
    # Suffix matching fixes that and covers `.gov` / `.edu` / `.org` as well.
    TRUSTED_DOMAINS = {
        ".edu",
        ".gov",
        ".org",
        ".gov.cn",
        ".edu.cn",
        ".ac.cn",
        ".mil.cn",
        ".org.cn",
    }

    # Quality indicator patterns
    QUALITY_PATTERNS = [
        re.compile(r"scholar", re.IGNORECASE),
        re.compile(r"research", re.IGNORECASE),
        re.compile(r"journal", re.IGNORECASE),
        re.compile(r"university", re.IGNORECASE),
        re.compile(r"institute", re.IGNORECASE),
    ]

    # Low-quality indicators
    LOW_QUALITY_PATTERNS = [
        re.compile(r"spam", re.IGNORECASE),
        re.compile(r"clickbait", re.IGNORECASE),
        re.compile(r"ad-block", re.IGNORECASE),
    ]

    # Weights for score aggregation
    WEIGHTS = {
        "authority": 0.4,
        "originality": 0.3,
        "impact": 0.3,
    }

    # Nested metadata containers produced by URLValidator / ContentValidator.
    # The scorers below only understand *flat* keys ("description", "author",
    # "categories", "item_count", ...), so these containers have to be
    # flattened before any signal is visible. Before 2026-11-01 they were
    # passed through untouched, which made every real signal invisible and
    # left confidence pinned at the 0.3 base.
    NESTED_METADATA_KEYS = ("html_metadata", "feed_metadata")

    def __init__(
        self,
        strict_mode: bool = False,
    ) -> None:
        """
        Initialize the quality validator.

        Args:
            strict_mode: If True, applies stricter quality thresholds
        """
        self._strict_mode = strict_mode

    def normalize_metadata(self, metadata: dict[str, Any] | None) -> dict[str, Any]:
        """
        Flatten nested metadata containers into a single flat dictionary.

        ``URLValidator`` returns HTTP metadata with the interesting bits
        nested under ``html_metadata`` / ``feed_metadata``; the scorers in this
        class only read flat keys. Without flattening, an ordinary web page
        yielded 5-6 visible fields, confidence never rose above ~0.55, and
        nothing could ever pass the 0.6 promotion gate.

        Explicit top-level keys always win over nested ones.

        Args:
            metadata: Raw metadata dictionary (may be None or non-dict)

        Returns:
            Flattened metadata dictionary (empty dict for invalid input)
        """
        if not isinstance(metadata, dict):
            return {}

        flat = dict(metadata)
        for container in self.NESTED_METADATA_KEYS:
            nested = flat.get(container)
            if not isinstance(nested, dict):
                continue
            for key, value in nested.items():
                if value is not None and flat.get(key) is None:
                    flat[key] = value
        return flat

    def assess_from_metadata(
        self,
        metadata: dict[str, Any],
        url: str | None = None,
    ) -> QualityScore:
        """
        Assess quality from discovery metadata.

        Args:
            metadata: Discovery metadata dictionary
            url: Optional source URL

        Returns:
            QualityScore with assessment results
        """
        metadata = self.normalize_metadata(metadata)

        factors: dict[str, Any] = {}
        warnings: list[str] = []

        # Authority assessment
        authority_score = self._assess_authority(metadata, url, factors, warnings)

        # Originality assessment
        originality_score = self._assess_originality(metadata, factors, warnings)

        # Impact assessment
        impact_score = self._assess_impact(metadata, factors, warnings)

        # Calculate overall score
        overall_score = (
            authority_score * self.WEIGHTS["authority"]
            + originality_score * self.WEIGHTS["originality"]
            + impact_score * self.WEIGHTS["impact"]
        )

        # Calculate confidence based on available metadata
        confidence = self._calculate_confidence(metadata)

        return QualityScore(
            overall_score=round(overall_score, 3),
            authority_score=round(authority_score, 3),
            originality_score=round(originality_score, 3),
            impact_score=round(impact_score, 3),
            confidence=round(confidence, 3),
            factors=factors,
            warnings=warnings,
        )

    def assess_from_content(
        self,
        content: str,
        content_type: str,
    ) -> QualityScore:
        """
        Assess quality from content samples.

        Args:
            content: Content sample
            content_type: Type of content (html, feed, etc.)

        Returns:
            QualityScore with assessment results
        """
        factors: dict[str, Any] = {}
        warnings: list[str] = []

        # Content-based quality indicators
        authority_score = self._assess_content_authority(content, factors, warnings)
        originality_score = self._assess_content_originality(content, factors, warnings)
        impact_score = self._assess_content_impact(content, factors, warnings)

        # Calculate overall score
        overall_score = (
            authority_score * self.WEIGHTS["authority"]
            + originality_score * self.WEIGHTS["originality"]
            + impact_score * self.WEIGHTS["impact"]
        )

        # Content-based assessment has lower confidence
        confidence = 0.5

        return QualityScore(
            overall_score=round(overall_score, 3),
            authority_score=round(authority_score, 3),
            originality_score=round(originality_score, 3),
            impact_score=round(impact_score, 3),
            confidence=round(confidence, 3),
            factors=factors,
            warnings=warnings,
        )

    def _assess_authority(
        self,
        metadata: dict[str, Any],
        url: str | None,
        factors: dict[str, Any],
        warnings: list[str],
    ) -> float:
        """
        Assess authority based on metadata.

        Args:
            metadata: Discovery metadata
            url: Optional source URL
            factors: Factors dict to update
            warnings: Warnings list to update

        Returns:
            Authority score (0-1)
        """
        score = 0.5  # Base score
        reasons: list[str] = []

        # Check domain suffix
        if url:
            from urllib.parse import urlparse

            domain = urlparse(url).netloc.lower()
            # Suffix match (".gov.cn", ".edu", ...) -- a bare last-label TLD
            # check never matched Chinese government/education sites.
            if any(domain.endswith(suffix) for suffix in self.TRUSTED_DOMAINS):
                score += 0.2
                reasons.append("trusted_tld")
            else:
                score -= 0.1

            # Check for quality patterns in domain
            if any(pattern.search(domain) for pattern in self.QUALITY_PATTERNS):
                score += 0.15
                reasons.append("quality_domain")
            elif any(pattern.search(domain) for pattern in self.LOW_QUALITY_PATTERNS):
                score -= 0.2
                warnings.append("low_quality_domain")

            factors["domain"] = domain

        # Check for subscriber count
        subscriber_count = metadata.get("subscriber_count")
        if subscriber_count:
            # Normalize log scale: log10(subscribers) / 6
            import math

            normalized = min(1.0, math.log10(max(1, subscriber_count)) / 6)
            score += normalized * 0.3
            reasons.append("subscriber_count")
            factors["subscriber_tier"] = self._get_subscriber_tier(subscriber_count)

        # Check directory authority
        # A7: 键存在但值为 None 时 .get(k, "") 返回 None，.lower() 会炸；
        # 统一用 `(get(k) or "")` 兜底。
        directory = (metadata.get("directory") or "").lower()
        if directory in ("feedly", "podcastindex"):
            score += 0.1
            reasons.append("reputable_directory")

        # Check for item count (indicates active source)
        item_count = metadata.get("item_count")
        if item_count and item_count > 10:
            score += 0.1
            reasons.append("active_source")

        factors["authority_reasons"] = reasons
        return max(0.0, min(1.0, score))

    def _assess_originality(
        self,
        metadata: dict[str, Any],
        factors: dict[str, Any],
        warnings: list[str],
    ) -> float:
        """
        Assess originality based on metadata.

        Args:
            metadata: Discovery metadata
            factors: Factors dict to update
            warnings: Warnings list to update

        Returns:
            Originality score (0-1)
        """
        score = 0.5  # Base score
        reasons: list[str] = []

        # Check for author information
        if metadata.get("author") or metadata.get("itunes_author"):
            score += 0.15
            reasons.append("has_author")

        # Check for categories (indicates curation)
        # A7: 键存在但值为 None 时 .get(k, 默认值) 返回 None 而非默认值，
        # len(None)/.lower() 会炸；统一用 `(get(k) or 默认值)` 兜底。
        categories = metadata.get("categories") or []
        if categories and len(categories) > 0:
            score += 0.1
            reasons.append("has_categories")
            factors["category_count"] = len(categories)

        # Check for description (indicates effort)
        description = metadata.get("description") or ""
        if len(description) > 100:
            score += 0.1
            reasons.append("detailed_description")

        # Check for generator (custom vs generic)
        generator = metadata.get("generator") or ""
        if generator and "wordpress" not in generator.lower():
            score += 0.05
            reasons.append("custom_generator")

        factors["originality_reasons"] = reasons
        return max(0.0, min(1.0, score))

    def _assess_impact(
        self,
        metadata: dict[str, Any],
        factors: dict[str, Any],
        warnings: list[str],
    ) -> float:
        """
        Assess impact based on metadata.

        Args:
            metadata: Discovery metadata
            factors: Factors dict to update
            warnings: Warnings list to update

        Returns:
            Impact score (0-1)
        """
        score = 0.5  # Base score
        reasons: list[str] = []

        # Check update frequency
        # A7: 同上 —— 键存在但值为 None 时不能拿 None 调 .lower()。
        update_freq = (metadata.get("update_frequency") or "").lower()
        if "daily" in update_freq or "hourly" in update_freq:
            score += 0.2
            reasons.append("high_frequency")
        elif "weekly" in update_freq:
            score += 0.1
            reasons.append("medium_frequency")

        # Check velocity (Feedly metric)
        velocity = metadata.get("velocity")
        if velocity and velocity > 10:
            score += 0.15
            reasons.append("high_velocity")

        # Check for language (English has broader reach)
        language = (metadata.get("language") or "").lower()
        if language.startswith("en"):
            score += 0.05
            reasons.append("english_content")

        factors["impact_reasons"] = reasons
        return max(0.0, min(1.0, score))

    def _assess_content_authority(
        self,
        content: str,
        factors: dict[str, Any],
        warnings: list[str],
    ) -> float:
        """
        Assess authority from content.

        Args:
            content: Content to analyze
            factors: Factors dict to update
            warnings: Warnings list to update

        Returns:
            Authority score (0-1)
        """
        score = 0.5

        # Check for citations/references
        citation_count = len(re.findall(r'(?:cite|href|src)="http', content))
        if citation_count > 5:
            score += 0.15
            factors["citation_count"] = citation_count

        # Check for structured content
        if re.search(r"<h[1-6]", content, re.IGNORECASE):
            score += 0.1

        return max(0.0, min(1.0, score))

    def _assess_content_originality(
        self,
        content: str,
        factors: dict[str, Any],
        warnings: list[str],
    ) -> float:
        """
        Assess originality from content.

        Args:
            content: Content to analyze
            factors: Factors dict to update
            warnings: Warnings list to update

        Returns:
            Originality score (0-1)
        """
        score = 0.5

        # Check for author byline
        if re.search(r'(?:author|by|byline)[\s:]+["\']?\w', content, re.IGNORECASE):
            score += 0.1

        # Check for timestamps
        if re.search(r'(?:published|date|time)[\s:]+[0-9]', content, re.IGNORECASE):
            score += 0.05

        return max(0.0, min(1.0, score))

    def _assess_content_impact(
        self,
        content: str,
        factors: dict[str, Any],
        warnings: list[str],
    ) -> float:
        """
        Assess impact from content.

        Args:
            content: Content to analyze
            factors: Factors dict to update
            warnings: Warnings list to update

        Returns:
            Impact score (0-1)
        """
        score = 0.5

        # Estimate content length impact
        word_count = len(content.split())
        factors["estimated_word_count"] = word_count

        if word_count > 500:
            score += 0.1

        return max(0.0, min(1.0, score))

    def _calculate_confidence(self, metadata: dict[str, Any]) -> float:
        """
        Calculate confidence in quality assessment.

        Args:
            metadata: Discovery metadata

        Returns:
            Confidence score (0-1)
        """
        confidence = 0.3  # Base confidence

        # More metadata = higher confidence
        metadata_count = sum(1 for v in metadata.values() if v is not None)
        confidence += min(0.5, metadata_count * 0.05)

        # Certain high-value fields increase confidence
        if metadata.get("subscriber_count"):
            confidence += 0.1
        if metadata.get("item_count"):
            confidence += 0.05

        return min(1.0, confidence)

    def _get_subscriber_tier(self, count: int) -> str:
        """
        Get subscriber count tier label.

        Args:
            count: Subscriber count

        Returns:
            Tier label string
        """
        if count >= 1_000_000:
            return "million_plus"
        if count >= 100_000:
            return "hundred_thousand_plus"
        if count >= 10_000:
            return "ten_thousand_plus"
        if count >= 1_000:
            return "thousand_plus"
        return "emerging"


__all__ = ["QualityValidator", "QualityScore"]
