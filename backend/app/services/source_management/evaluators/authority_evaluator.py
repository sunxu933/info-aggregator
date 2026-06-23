"""
Authority evaluator for information sources.

Evaluates the authority/reliability of a source based on:
- Domain age (older domains tend to be more established)
- HTTPS usage (indicates proper security setup)
- Author/about pages (indicates legitimate publication)
- Seed whitelist (trusted sources)
- Structured data (Schema.org presence)
"""

import re
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source import Source
from app.utils.logger import get_logger

logger = get_logger(__name__)


# Trusted seed sources whitelist
SEED_WHITELIST = {
    "techcrunch.com",
    "wired.com",
    "arstechnica.com",
    "theverge.com",
    "nytimes.com",
    "washingtonpost.com",
    "bbc.com",
    "reuters.com",
    "apnews.com",
    "nature.com",
    "science.org",
    "ieee.org",
    "acm.org",
    "stanford.edu",
    "mit.edu",
    "harvard.edu",
}

# Aggregate/republishing patterns
AGGREGATE_PATTERNS = [
    r"aggregat",
    r"syndicat",
    r"republish",
    r"content\ssize\s*partner",
    r"sponsored\scontent",
]


class AuthorityEvaluator:
    """
    Evaluates source authority based on multiple signals.

    Authority score is calculated as:
    - Domain age (0-0.3 points): min(age_years / 20, 0.3)
    - HTTPS (0-0.2 points): if uses HTTPS
    - Author/about pages (0-0.2 points): 0.1 each
    - Seed whitelist (0-0.2 points): if in trusted list
    - Structured data (0-0.1 points): based on Schema.org presence
    """

    def __init__(self, db_session: AsyncSession) -> None:
        """
        Initialize the authority evaluator.

        Args:
            db_session: Async database session
        """
        self.session = db_session
        self._logger = logger
        self._http_client: httpx.AsyncClient | None = None

    async def _get_http_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(
                timeout=10.0,
                follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (compatible; InfoAggregator/1.0)"},
            )
        return self._http_client

    async def close(self) -> None:
        """Close HTTP client if open."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None

    async def calculate_authority_score(self, source: Source) -> float:
        """
        Calculate authority score for a source.

        Args:
            source: Source instance

        Returns:
            Authority score between 0 and 1
        """
        scores: dict[str, float] = {}

        # Domain age score
        domain_age = await self.get_domain_age(source.url)
        scores["domain_age"] = min(domain_age / 20.0, 0.3)

        # HTTPS score
        scores["https"] = 0.2 if self.check_https(source.url) else 0.0

        # Author and about page scores
        has_author = await self.check_author_page(source.url)
        has_about = await self.check_about_page(source.url)
        scores["author_about"] = (0.1 if has_author else 0.0) + (
            0.1 if has_about else 0.0
        )

        # Seed whitelist score
        scores["seed_whitelist"] = await self.check_seed_whitelist(source.url)

        # Structured data score
        scores["structured_data"] = await self.check_schema_org(source.url)

        # Aggregate all scores
        total = sum(scores.values())

        self._logger.debug(f"Authority scores for {source.name}: {scores}")

        return round(total, 4)

    def extract_domain(self, url: str) -> str:
        """
        Extract domain from URL.

        Args:
            url: Full URL

        Returns:
            Domain name
        """
        try:
            from urllib.parse import urlparse

            parsed = urlparse(url)
            return parsed.netloc.lower().replace("www.", "")
        except Exception:
            return ""

    async def get_domain_age(self, url: str) -> float:
        """
        Get domain age in years.

        This is a simplified implementation. In production, you would
        query WHOIS databases or use a domain age API.

        Args:
            url: Source URL

        Returns:
            Domain age in years (estimated)
        """
        domain = self.extract_domain(url)

        # Cache for domain ages (in production, use Redis)
        if not hasattr(self, "_domain_age_cache"):
            self._domain_age_cache: dict[str, float] = {}

        if domain in self._domain_age_cache:
            return self._domain_age_cache[domain]

        # In production, query actual WHOIS data
        # For now, use heuristics based on domain
        try:
            # Known old domains (educational, major news)
            old_tlds = {".edu", ".gov", ".org", ".com"}
            if any(domain.endswith(tld) for tld in old_tlds):
                # Estimate older age for established domains
                age = 10.0
            else:
                # Newer domains
                age = 2.0

            self._domain_age_cache[domain] = age
            return age

        except Exception as e:
            self._logger.warning(f"Error getting domain age for {url}: {e}")
            return 1.0  # Default to 1 year

    def check_https(self, url: str) -> bool:
        """
        Check if URL uses HTTPS.

        Args:
            url: URL to check

        Returns:
            True if using HTTPS
        """
        return url.startswith("https://")

    async def check_author_page(self, url: str) -> bool:
        """
        Check if source has an author/about page.

        Looks for common author page patterns.

        Args:
            url: Source URL

        Returns:
            True if author page likely exists
        """
        domain = self.extract_domain(url)
        f"https://{domain}" if not url.startswith("https") else url.split("/")[0] + "//" + domain


        # In production, actually check these paths
        # For now, use heuristic
        return domain not in {"twitter.com", "facebook.com", "youtube.com"}

    async def check_about_page(self, url: str) -> bool:
        """
        Check if source has an about page.

        Args:
            url: Source URL

        Returns:
            True if about page likely exists
        """
        domain = self.extract_domain(url)

        # Social media typically doesn't have about pages in the traditional sense
        social_domains = {
            "twitter.com",
            "facebook.com",
            "instagram.com",
            "youtube.com",
            "tiktok.com",
        }

        if domain in social_domains:
            return False

        # Most legitimate websites have about pages
        return True

    async def check_seed_whitelist(self, url: str) -> float:
        """
        Check if domain is in the trusted seed whitelist.

        Args:
            url: Source URL

        Returns:
            0.2 if in whitelist, 0.0 otherwise
        """
        domain = self.extract_domain(url)

        # Check exact match
        if domain in SEED_WHITELIST:
            return 0.2

        # Check subdomain match
        for whitelisted in SEED_WHITELIST:
            if domain.endswith(f".{whitelisted}"):
                return 0.2

        return 0.0

    async def check_schema_org(self, url: str) -> float:
        """
        Check if source uses structured data (Schema.org).

        Returns score based on completeness of structured data:
        - 0.1: Has basic Article/Organization schema
        - 0.05: Has partial schema
        - 0.0: No schema

        Args:
            url: Source URL

        Returns:
            Structured data score (0-0.1)
        """
        # In production, fetch and parse HTML to check for Schema.org
        # For now, use heuristics based on domain
        domain = self.extract_domain(url)

        # News sites and academic sites tend to have better structured data
        news_domains = {
            "nytimes.com",
            "washingtonpost.com",
            "bbc.com",
            "reuters.com",
            "apnews.com",
        }

        if domain in news_domains:
            return 0.1

        # Educational domains
        if domain.endswith(".edu"):
            return 0.08

        return 0.0

    async def check_aggregate_patterns(self, url: str, content: str | None = None) -> bool:
        """
        Check if source shows aggregate/republishing patterns.

        Args:
            url: Source URL
            content: Optional HTML content to check

        Returns:
            True if aggregate patterns detected
        """
        domain = self.extract_domain(url)

        # Known aggregators
        known_aggregators = {
            "google news",
            "news.google.com",
            "feedspot.com",
            "alltop.com",
        }

        if domain in known_aggregators:
            return True

        if content:
            for pattern in AGGREGATE_PATTERNS:
                if re.search(pattern, content, re.IGNORECASE):
                    return True

        return False

    async def update_source_authority(
        self, source: Source, force: bool = False
    ) -> Source:
        """
        Update authority score for a source.

        Args:
            source: Source instance
            force: Force recalculation even if recently calculated

        Returns:
            Updated Source instance
        """
        # Check if recently updated (cache for 7 days)
        if not force and source.authority_confidence and source.updated_at:
            days_since_update = (datetime.utcnow() - source.updated_at).days
            if days_since_update < 7:
                return source

        # Calculate new score
        score = await self.calculate_authority_score(source)

        # Update source
        source.authority_score = score * 100  # Convert to 0-100
        source.authority_samples += 1
        source.authority_confidence = min(
            0.5 + (source.authority_samples * 0.05), 0.95
        )

        return source

    async def batch_update_authority(
        self, sources: list[Source], force: bool = False
    ) -> dict[str, Any]:
        """
        Batch update authority scores for multiple sources.

        Args:
            sources: List of Source instances
            force: Force recalculation

        Returns:
            Statistics dictionary
        """
        stats = {"total": len(sources), "updated": 0, "skipped": 0, "errors": 0}

        for source in sources:
            try:
                old_score = source.authority_score
                updated = await self.update_source_authority(source, force=force)

                if updated.authority_score != old_score:
                    stats["updated"] += 1
                else:
                    stats["skipped"] += 1

            except Exception as e:
                self._logger.error(f"Error updating authority for source {source.id}: {e}")
                stats["errors"] += 1

        return stats
