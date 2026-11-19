"""
URL Validator for source discovery.

Validates URLs as potential information sources, checking format,
accessibility, and feed detection.
"""
import logging
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.core.ssrf import validate_outbound_url_sync

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ValidationResult:
    """Immutable result of URL validation."""

    is_valid: bool
    url: str
    normalized_url: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def reason(self) -> str:
        """人类可读的失败原因（供任务层 mark_rejected 使用）。"""
        if self.errors:
            return "; ".join(self.errors)
        return "invalid URL" if not self.is_valid else ""

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "is_valid": self.is_valid,
            "url": self.url,
            "normalized_url": self.normalized_url,
            "errors": self.errors,
            "warnings": self.warnings,
            "metadata": self.metadata,
        }


class URLValidator:
    """
    Validates URLs as potential information sources.

    Checks:
    - URL format and structure
    - HTTP accessibility
    - Content-Type detection
    - RSS feed detection
    """

    # Common RSS/Atom feed path patterns
    FEED_PATTERNS = re.compile(
        r"/(?:feed|rss|atom|news|blog)(?:/|\.(?:xml|rss|atom))?$",
        re.IGNORECASE,
    )

    # Valid schemes for content sources
    VALID_SCHEMES = {"http", "https"}

    # Excluded TLDs (likely not content sources)
    EXCLUDED_TLDS = {
        "txt",
        "jpg",
        "jpeg",
        "png",
        "gif",
        "pdf",
        "zip",
        "exe",
        "dmg",
        "iso",
    }

    # Path substrings that indicate utility pages rather than content sources.
    JUNK_PATH_MARKERS = (
        "/privacy", "/terms", "/legal", "/login", "/register", "/signin",
        "/signup", "/account", "/download", "/mailto", "/contact", "/about",
        # 裸关键词（覆盖 security_privacy.html 等非标准路径）
        "privacy", "terms-of-service", "terms_and_conditions", "cookie-policy",
    )

    # 复用统一发现黑名单（search_supplement 从 discovery_blacklist.yaml 加载），
    # 确保校验阶段同样拦截已知工具站/内容农场（如 www.pdf.cn、download.csdn.net）。
    from app.services.source_discovery.strategies.search_supplement import (
        URL_BLACKLIST_HOSTS,
        URL_BLACKLIST_PATTERNS,
    )

    # Domains to exclude (social media, trackers, etc.)
    EXCLUDED_DOMAINS = {
        "twitter.com",
        "x.com",
        "facebook.com",
        "instagram.com",
        "linkedin.com",
        "youtube.com",
        "tiktok.com",
        "reddit.com",
        "pinterest.com",
        "tracking.",
        "analytics.",
        "doubleclick.net",
        "googletagmanager.com",
        "google-analytics.com",
        "fb.com",
    }

    # Valid content types for information sources
    VALID_CONTENT_TYPES = {
        "text/html",
        "application/xhtml+xml",
        "application/rss+xml",
        "application/atom+xml",
        "application/rdf+xml",
        "application/xml",
        "text/xml",
    }

    # Feed indicators in content
    FEED_INDICATORS = [
        "<rss",
        "<feed",
        '<rss version=',
        "<atom:feed",
        "<?xml",
        '<channel>',
    ]

    DEFAULT_TIMEOUT = 10
    MAX_REDIRECTS = 5

    def __init__(
        self,
        timeout: int = DEFAULT_TIMEOUT,
        max_redirects: int = MAX_REDIRECTS,
        user_agent: str | None = None,
    ) -> None:
        """
        Initialize the URL validator.

        Args:
            timeout: HTTP request timeout in seconds
            max_redirects: Maximum number of redirects to follow
            user_agent: Custom User-Agent header
        """
        self._timeout = timeout
        self._max_redirects = max_redirects

        headers = browser_headers(
            {"Accept": "text/html,application/xhtml+xml,application/rss+xml,application/atom+xml,application/xml,*/*"}
        )
        if user_agent:
            headers["User-Agent"] = user_agent

        self._client = httpx.Client(
            headers=headers,
            timeout=timeout,
            follow_redirects=False,
            max_redirects=max_redirects,
            verify=True,
        )

    def validate_format(self, url: str) -> ValidationResult:
        """
        Validate URL format without making HTTP requests.

        Args:
            url: URL to validate

        Returns:
            ValidationResult with format validation results
        """
        errors: list[str] = []
        warnings: list[str] = []
        metadata: dict[str, Any] = {}

        # Normalize URL
        normalized = self._normalize_url(url)

        # Check basic structure
        try:
            parsed = urlparse(normalized)
        except Exception as e:
            errors.append(f"Invalid URL structure: {e}")
            return ValidationResult(
                is_valid=False,
                url=url,
                normalized_url=normalized,
                errors=errors,
            )

        # Check scheme
        if parsed.scheme not in self.VALID_SCHEMES:
            errors.append(f"Invalid scheme: {parsed.scheme}")

        # Check netloc: require a real hostname and reject e-mail-style
        # userinfo artifacts (e.g. "https://mailto:user@host" produced by
        # scheme fallback from a bare "mailto:..." href).
        if (
            not parsed.netloc
            or not parsed.hostname
            or "." not in parsed.hostname
            or "@" in parsed.netloc
        ):
            errors.append("Invalid domain")

        # Check for utility pages (privacy/terms/login/download/...).
        if parsed.path:
            path_lower = parsed.path.lower()
            if any(marker in path_lower for marker in self.JUNK_PATH_MARKERS):
                errors.append("Utility page (privacy/terms/login/download)")

        # Check for excluded TLDs in path
        if parsed.path:
            tld = parsed.path.split(".")[-1].lower()
            if tld in self.EXCLUDED_TLDS:
                errors.append(f"Excluded file type: .{tld}")

        # Check for excluded domains
        if self._is_excluded_domain(normalized):
            errors.append("Domain is excluded")

        # 统一黑名单：hostname 精确/子域匹配
        host_lower = (parsed.hostname or "").lower()
        if host_lower in self.URL_BLACKLIST_HOSTS or (
            host_lower
            and host_lower.endswith(tuple(f".{h}" for h in self.URL_BLACKLIST_HOSTS))
        ):
            errors.append("Domain is blacklisted")

        # 统一黑名单：URL 路径模式
        if parsed.path and any(
            pat in parsed.path.lower() for pat in self.URL_BLACKLIST_PATTERNS
        ):
            errors.append("URL pattern is blacklisted")

        # Check for feed-like URL patterns
        is_feed_url = bool(self.FEED_PATTERNS.search(parsed.path))
        metadata["is_feed_url"] = is_feed_url
        if is_feed_url:
            warnings.append("URL appears to be a feed URL")

        is_valid = len(errors) == 0

        return ValidationResult(
            is_valid=is_valid,
            url=url,
            normalized_url=normalized,
            errors=errors,
            warnings=warnings,
            metadata=metadata,
        )

    async def validate(self, url: str, check_feed: bool = True) -> ValidationResult:
        """Async 入口：格式 + 可达性校验（阻塞 HTTP 放入线程执行）。

        任务层（discovery_tasks._validate_sources_async）以
        ``await url_validator.validate(url)`` 方式调用。
        """
        import asyncio

        return await asyncio.to_thread(self.validate_accessibility, url, check_feed)

    def validate_accessibility(
        self,
        url: str,
        check_feed: bool = True,
    ) -> ValidationResult:
        """
        Validate URL accessibility and content type.

        Args:
            url: URL to validate
            check_feed: Whether to check for RSS/Atom feed content

        Returns:
            ValidationResult with accessibility validation results
        """
        # First validate format
        format_result = self.validate_format(url)
        if not format_result.is_valid:
            return format_result

        errors: list[str] = []
        warnings: list[str] = []
        metadata: dict[str, Any] = {}

        try:
            # SSRF guard: validate every redirect hop (max 5), never let a
            # public URL silently redirect into a private address.
            current_url = format_result.normalized_url
            response: httpx.Response | None = None
            for redirect_count in range(self._max_redirects + 1):
                validate_outbound_url_sync(current_url)
                probe = self._client.get(current_url)
                if probe.status_code not in (301, 302, 303, 307, 308):
                    response = probe
                    current_url = str(probe.url)
                    break
                if redirect_count >= self._max_redirects:
                    raise ValueError("Too many redirects")
                location = probe.headers.get("location")
                if not location:
                    raise ValueError("Redirect response has no Location header")
                current_url = urljoin(current_url, location)

            if response is None:
                raise ValueError("URL validation did not produce a final response")
            response.raise_for_status()

            # Store response metadata
            metadata["status_code"] = response.status_code
            metadata["content_type"] = response.headers.get("content-type", "")
            metadata["content_length"] = len(response.content)
            metadata["final_url"] = str(response.url)

            # Check redirect
            if str(response.url) != format_result.normalized_url:
                warnings.append(f"URL redirects to {response.url}")

            # Check content type
            content_type = metadata["content_type"].split(";")[0].strip().lower()
            metadata["parsed_content_type"] = content_type

            if content_type not in self.VALID_CONTENT_TYPES:
                warnings.append(f"Unexpected content type: {content_type}")

            # Check for feed content
            if check_feed:
                is_feed = self._is_feed_content(response.text, content_type)
                metadata["is_feed"] = is_feed

                if is_feed:
                    warnings.append("Content appears to be an RSS/Atom feed")

                # Try to extract feed metadata
                if is_feed:
                    feed_meta = self._extract_feed_metadata(response.text)
                    metadata["feed_metadata"] = feed_meta

            # Extract HTML metadata
            if "text/html" in content_type:
                html_meta = self._extract_html_metadata(response.text)
                metadata["html_metadata"] = html_meta

        except httpx.HTTPStatusError as e:
            errors.append(f"HTTP {e.response.status_code}: {e.response.reason_phrase}")
            metadata["status_code"] = e.response.status_code

        except httpx.TimeoutException:
            errors.append("Request timeout")

        except httpx.NetworkError as e:
            errors.append(f"Network error: {e}")

        except Exception as e:
            errors.append(f"Validation error: {e}")

        is_valid = len(errors) == 0

        return ValidationResult(
            is_valid=is_valid,
            url=url,
            normalized_url=format_result.normalized_url,
            errors=errors,
            warnings=warnings,
            metadata=metadata,
        )

    def close(self) -> None:
        """Close HTTP client."""
        self._client.close()
        logger.info("Closed URL validator HTTP client")

    def _normalize_url(self, url: str) -> str:
        """
        Normalize URL for consistent processing.

        Args:
            url: URL to normalize

        Returns:
            Normalized URL
        """
        url = url.strip()

        # Add scheme if missing
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"

        # Convert to lowercase for scheme and host
        parsed = urlparse(url)
        scheme = parsed.scheme.lower()
        netloc = parsed.netloc.lower()

        # Rebuild URL
        normalized = f"{scheme}://{netloc}"

        if parsed.path:
            normalized += parsed.path

        if parsed.query:
            normalized += f"?{parsed.query}"

        if parsed.fragment:
            normalized += f"#{parsed.fragment}"

        return normalized

    def _is_excluded_domain(self, url: str) -> bool:
        """
        Check if URL domain is in exclusion list.

        Args:
            url: URL to check

        Returns:
            True if domain is excluded
        """
        domain = urlparse(url).netloc.lower()

        for excluded in self.EXCLUDED_DOMAINS:
            if domain == excluded or domain.endswith(f".{excluded}"):
                return True

        return False

    def _is_feed_content(self, content: str, content_type: str) -> bool:
        """
        Check if content appears to be an RSS/Atom feed.

        Args:
            content: Response content
            content_type: Content-Type header value

        Returns:
            True if content appears to be a feed
        """
        # Check content type
        if any(ct in content_type for ct in ["rss", "atom", "rdf+xml"]):
            return True

        # Check content for feed markers
        content_lower = content[:2000].lower()
        return any(marker.lower() in content_lower for marker in self.FEED_INDICATORS)

    def _extract_feed_metadata(self, content: str) -> dict[str, Any]:
        """
        Extract metadata from feed content.

        Args:
            content: Feed XML content

        Returns:
            Dictionary with feed metadata
        """
        metadata: dict[str, Any] = {}

        try:
            # Simple title extraction
            title_match = re.search(r"<title>(.*?)</title>", content, re.IGNORECASE | re.DOTALL)
            if title_match:
                metadata["title"] = title_match.group(1).strip()

            # Description extraction
            desc_match = re.search(
                r"<description>(.*?)</description>",
                content,
                re.IGNORECASE | re.DOTALL,
            )
            if desc_match:
                metadata["description"] = desc_match.group(1).strip()[:500]

            # Count items
            item_count = len(re.findall(r"<item", content, re.IGNORECASE))
            entry_count = len(re.findall(r"<entry", content, re.IGNORECASE))
            metadata["item_count"] = max(item_count, entry_count)

            # Detect format
            if "<rss" in content or '<rss version=' in content:
                metadata["format"] = "rss"
            elif "<feed" in content or "<atom:feed" in content:
                metadata["format"] = "atom"
            elif "<rdf:RDF" in content:
                metadata["format"] = "rdf"

            # Author (RSS <author> or iTunes extension)
            author_match = re.search(
                r"<(?:\w+:)?author>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</(?:\w+:)?author>",
                content,
                re.IGNORECASE | re.DOTALL,
            )
            if author_match:
                metadata["author"] = author_match.group(1).strip()[:200]

            # Categories
            categories = [
                c.strip()
                for c in re.findall(
                    r"<category(?:\s[^>]*)?>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</category>",
                    content,
                    re.IGNORECASE | re.DOTALL,
                )
                if c.strip()
            ]
            if categories:
                metadata["categories"] = categories[:20]

            # Language (xml:lang on <channel> or <feed>)
            lang_match = re.search(
                r"<(?:\w+:)?(?:channel|feed)[^>]*\bxml:lang=[\"']([^\"']+)[\"']",
                content,
                re.IGNORECASE,
            )
            if lang_match:
                metadata["language"] = lang_match.group(1).strip()[:10]

        except Exception as e:
            logger.debug(f"Error extracting feed metadata: {e}")

        return metadata

    def _extract_html_metadata(self, content: str) -> dict[str, Any]:
        """
        Extract metadata from HTML content.

        Args:
            content: HTML content

        Returns:
            Dictionary with HTML metadata
        """
        metadata: dict[str, Any] = {}

        try:
            # Title
            title_match = re.search(r"<title>(.*?)</title>", content, re.IGNORECASE | re.DOTALL)
            if title_match:
                metadata["title"] = title_match.group(1).strip()

            # Meta description
            desc_match = re.search(
                r'<meta\s+name=["\']description["\']\s+content=(["\'])([^"\']*?)\1',
                content,
                re.IGNORECASE,
            )
            if desc_match:
                metadata["description"] = desc_match.group(2).strip()

            # Look for RSS links
            rss_match = re.search(
                r'<link\s+(?:[^>]*?\s+)?(?:type=(["\'])application/(?:rss|atom)\+xml\1[^>]*href=(["\'])([^"\']*?)\2)',
                content,
                re.IGNORECASE,
            )
            if rss_match:
                metadata["rss_link"] = rss_match.group(3)

            # Look for canonical URL
            canonical_match = re.search(
                r'<link\s+(?:[^>]*?\s+)?rel=["\']canonical["\'][^>]*href=(["\'])([^"\']*?)\1',
                content,
                re.IGNORECASE,
            )
            if canonical_match:
                metadata["canonical_url"] = canonical_match.group(2)

            # Author -- the strongest "original content" signal we can get
            # without parsing the page body.
            author_match = re.search(
                r'<meta\s+(?:name|property)=["\'](?:author|og:article:author|'
                r'og:author|article:author)["\']\s+content=(["\'])([^"\']*?)\1',
                content,
                re.IGNORECASE,
            )
            if author_match:
                metadata["author"] = author_match.group(2).strip()[:200]

            # Keywords / categories -- indicates curated, topical publishing.
            keywords_match = re.search(
                r'<meta\s+name=["\']keywords["\']\s+content=(["\'])([^"\']*?)\1',
                content,
                re.IGNORECASE,
            )
            if keywords_match:
                categories = [
                    c.strip()
                    for c in keywords_match.group(2).split(",")
                    if c.strip()
                ]
                if categories:
                    metadata["categories"] = categories[:20]

            # Language -- <html lang="zh-CN">
            lang_match = re.search(
                r"<html[^>]*\blang=[\"']([^\"']+)[\"']",
                content,
                re.IGNORECASE,
            )
            if lang_match:
                metadata["language"] = lang_match.group(1).strip()[:10]

            # Generator -- WordPress/Drupal vs a bare static site.
            generator_match = re.search(
                r'<meta\s+name=["\']generator["\']\s+content=(["\'])([^"\']*?)\1',
                content,
                re.IGNORECASE,
            )
            if generator_match:
                metadata["generator"] = generator_match.group(2).strip()[:200]

        except Exception as e:
            logger.debug(f"Error extracting HTML metadata: {e}")

        return metadata


__all__ = ["URLValidator", "ValidationResult"]

from app.core.http_headers import browser_headers
