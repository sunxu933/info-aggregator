"""
Content Validator for source discovery.

Validates that discovered sources contain appropriate content
for the information aggregation system.
"""
import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin

import httpx

from app.core.ssrf import validate_outbound_url_sync

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ContentValidationResult:
    """Immutable result of content validation."""

    is_valid: bool
    url: str
    content_type: str | None = None
    is_feed: bool = False
    has_content: bool = False
    content_length: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    feed_info: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "is_valid": self.is_valid,
            "url": self.url,
            "content_type": self.content_type,
            "is_feed": self.is_feed,
            "has_content": self.has_content,
            "content_length": self.content_length,
            "errors": self.errors,
            "warnings": self.warnings,
            "metadata": self.metadata,
            "error": self.error,
            "feed_info": self.feed_info,
        }


class ContentValidator:
    """
    Validates content of discovered sources.

    Checks:
    - Content type is appropriate
    - Content exists and is not empty
    - Content appears to be structured articles/posts
    - Feed content is valid XML
    """

    # Minimum content lengths
    MIN_HTML_LENGTH = 500
    MIN_FEED_LENGTH = 200

    # Maximum content lengths (to avoid huge files)
    MAX_HTML_LENGTH = 10_000_000  # 10MB
    MAX_FEED_LENGTH = 5_000_000  # 5MB

    # Patterns that indicate spam/low-quality content
    SPAM_PATTERNS = [
        re.compile(r"buy\s+now", re.IGNORECASE),
        re.compile(r"click\s+here", re.IGNORECASE),
        re.compile(r"winner\s+!", re.IGNORECASE),
        re.compile(r"congratulations", re.IGNORECASE),
        re.compile(r"\$\$\$", re.IGNORECASE),
    ]

    # Patterns that indicate valid article content
    ARTICLE_PATTERNS = [
        re.compile(r"<article", re.IGNORECASE),
        re.compile(r"<h[1-6]", re.IGNORECASE),
        re.compile(r"<p>", re.IGNORECASE),
        re.compile(r'class="content"', re.IGNORECASE),
        re.compile(r'id="content"', re.IGNORECASE),
        re.compile(r"<div\s+class=\"post", re.IGNORECASE),
    ]

    # Feed content markers
    FEED_MARKERS = [
        "<rss",
        "<feed",
        '<rss version=',
        "<atom:feed",
        "<?xml",
        "<channel>",
    ]

    DEFAULT_TIMEOUT = 15

    def __init__(
        self,
        timeout: int = DEFAULT_TIMEOUT,
        user_agent: str | None = None,
    ) -> None:
        """
        Initialize the content validator.

        Args:
            timeout: HTTP request timeout in seconds
            user_agent: Custom User-Agent header
        """
        self._timeout = timeout

        headers = browser_headers(
            {"Accept": "text/html,application/xhtml+xml,application/rss+xml,application/atom+xml,*/*"}
        )
        if user_agent:
            headers["User-Agent"] = user_agent

        self._client = httpx.Client(
            headers=headers,
            timeout=timeout,
            follow_redirects=False,
            verify=True,
        )

    async def validate_url(self, url: str) -> ContentValidationResult:
        """
        Validate content at a given URL.

        Args:
            url: URL to validate

        Returns:
            ContentValidationResult with validation details
        """
        # N7 (2026-11-06): 同步 httpx.Client 的整段请求链丢进线程池 —— 此前
        # 直接在事件循环里跑, 单请求 15s×多跳会卡停同进程所有 async 任务
        # (与 url_validator 的 to_thread 模式一致)。
        return await asyncio.to_thread(self._validate_url_sync, url)

    def _validate_url_sync(self, url: str) -> ContentValidationResult:
        """Blocking implementation of :meth:`validate_url` (runs in a thread)."""
        errors: list[str] = []
        warnings: list[str] = []
        metadata: dict[str, Any] = {}

        try:
            # SSRF guard: validate every redirect hop (max 5).
            # 探测请求本身就会拿到最终页 —— 非 3xx 响应直接复用, 不再整体
            # 重抓一遍 (曾对每个候选 URL 双倍流量与延迟)。
            current_url = url
            response = None
            for _ in range(5):
                validate_outbound_url_sync(current_url)
                resp = self._client.get(current_url)
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    response = None
                    if not location:
                        current_url = str(resp.url)
                        break
                    current_url = urljoin(current_url, location)
                    continue
                response = resp
                current_url = str(resp.url)
                break

            if response is None:
                # 重定向跳数耗尽或 3xx 无 location: 兜底重取一次
                validate_outbound_url_sync(current_url)
                response = self._client.get(current_url)
            response.raise_for_status()

            content = response.text
            content_type = response.headers.get("content-type", "")

            # Determine if feed or HTML
            is_feed = self._is_feed_content(content, content_type)

            # Check content length
            content_length = len(content)
            min_length = self.MIN_FEED_LENGTH if is_feed else self.MIN_HTML_LENGTH
            max_length = self.MAX_FEED_LENGTH if is_feed else self.MAX_HTML_LENGTH

            if content_length < min_length:
                errors.append(f"Content too short: {content_length} < {min_length}")

            if content_length > max_length:
                errors.append(f"Content too large: {content_length} > {max_length}")

            # Check for actual content
            has_content = self._has_meaningful_content(content, is_feed)
            if not has_content:
                errors.append("No meaningful content found")

            # Check for spam indicators
            spam_score = self._calculate_spam_score(content)
            if spam_score > 0.3:
                warnings.append(f"High spam score: {spam_score:.2f}")
            metadata["spam_score"] = spam_score

            # Extract feed metadata if applicable
            if is_feed:
                feed_meta = self._extract_feed_info(content)
                metadata["feed_info"] = feed_meta
            else:
                html_meta = self._extract_html_info(content)
                metadata["html_info"] = html_meta

            # Store additional metadata
            metadata["status_code"] = response.status_code
            metadata["final_url"] = str(response.url)
            metadata["redirected"] = str(response.url) != url

            is_valid = len(errors) == 0 and has_content

            return ContentValidationResult(
                is_valid=is_valid,
                url=url,
                content_type=content_type,
                is_feed=is_feed,
                has_content=has_content,
                content_length=content_length,
                errors=errors,
                warnings=warnings,
                metadata=metadata,
                error="; ".join(errors) if errors else (None if is_valid else "Validation failed"),
                feed_info=metadata.get("feed_info"),
            )

        except httpx.HTTPStatusError as e:
            errors.append(f"HTTP {e.response.status_code}: {e.response.reason_phrase}")
        except httpx.TimeoutException:
            errors.append("Request timeout")
        except httpx.NetworkError as e:
            errors.append(f"Network error: {e}")
        except Exception as e:
            errors.append(f"Validation error: {e}")

        return ContentValidationResult(
            is_valid=False,
            url=url,
            errors=errors,
        )

    async def validate_feed(self, url: str) -> ContentValidationResult:
        """验证 RSS/Atom feed 并提取 feed 元数据（任务层调用）。"""
        result = await self.validate_url(url)
        return ContentValidationResult(
            is_valid=result.is_valid,
            url=result.url,
            content_type=result.content_type,
            is_feed=result.is_feed,
            has_content=result.has_content,
            content_length=result.content_length,
            errors=result.errors,
            warnings=result.warnings,
            metadata=result.metadata,
            error=result.error,
            feed_info=result.metadata.get("feed_info") or result.feed_info,
        )

    def validate_content(
        self,
        content: str,
        content_type: str,
    ) -> ContentValidationResult:
        """
        Validate provided content directly.

        Args:
            content: Content to validate
            content_type: Content-Type header value

        Returns:
            ContentValidationResult with validation details
        """
        errors: list[str] = []
        warnings: list[str] = []
        metadata: dict[str, Any] = {}

        # Determine if feed or HTML
        is_feed = self._is_feed_content(content, content_type)

        # Check content length
        content_length = len(content)
        min_length = self.MIN_FEED_LENGTH if is_feed else self.MIN_HTML_LENGTH

        if content_length < min_length:
            errors.append(f"Content too short: {content_length} < {min_length}")

        # Check for meaningful content
        has_content = self._has_meaningful_content(content, is_feed)
        if not has_content:
            errors.append("No meaningful content found")

        # Check for spam
        spam_score = self._calculate_spam_score(content)
        if spam_score > 0.3:
            warnings.append(f"High spam score: {spam_score:.2f}")
        metadata["spam_score"] = spam_score

        is_valid = len(errors) == 0 and has_content

        return ContentValidationResult(
            is_valid=is_valid,
            url="",
            content_type=content_type,
            is_feed=is_feed,
            has_content=has_content,
            content_length=content_length,
            errors=errors,
            warnings=warnings,
            metadata=metadata,
        )

    def close(self) -> None:
        """Close HTTP client."""
        self._client.close()
        logger.info("Closed content validator HTTP client")

    def _is_feed_content(self, content: str, content_type: str) -> bool:
        """
        Check if content appears to be a feed.

        Args:
            content: Response content
            content_type: Content-Type header value

        Returns:
            True if content appears to be a feed
        """
        # Check content type
        if any(ct in content_type.lower() for ct in ["rss", "atom", "rdf+xml"]):
            return True

        # Check content for feed markers
        content_lower = content[:1000].lower()
        return any(marker.lower() in content_lower for marker in self.FEED_MARKERS)

    def _has_meaningful_content(self, content: str, is_feed: bool) -> bool:
        """
        Check if content has meaningful text content.

        Args:
            content: Content to check
            is_feed: Whether content is a feed

        Returns:
            True if meaningful content exists
        """
        if not content or len(content.strip()) == 0:
            return False

        if is_feed:
            # For feeds, check for items/entries
            return bool(
                re.search(r"<item", content, re.IGNORECASE)
                or re.search(r"<entry", content, re.IGNORECASE)
            )
        else:
            # For HTML, check for article patterns
            content_lower = content.lower()
            return any(
                pattern.search(content_lower) is not None
                for pattern in self.ARTICLE_PATTERNS
            )

    def _calculate_spam_score(self, content: str) -> float:
        """
        Calculate spam score based on content patterns.

        Args:
            content: Content to analyze

        Returns:
            Spam score between 0 and 1
        """
        if not content:
            return 0.0

        content_lower = content.lower()
        matches = sum(
            1 for pattern in self.SPAM_PATTERNS if pattern.search(content_lower)
        )

        # Normalize by content length
        normalized = matches / max(1, len(content) // 1000)
        return min(1.0, normalized * 0.5)

    def _extract_feed_info(self, content: str) -> dict[str, Any]:
        """
        Extract information from feed content.

        Args:
            content: Feed XML content

        Returns:
            Dictionary with feed information
        """
        info: dict[str, Any] = {}

        try:
            # Title
            title_match = re.search(r"<title>(.*?)</title>", content, re.IGNORECASE | re.DOTALL)
            if title_match:
                info["title"] = title_match.group(1).strip()

            # Description
            desc_match = re.search(
                r"<description>(.*?)</description>",
                content,
                re.IGNORECASE | re.DOTALL,
            )
            if desc_match:
                info["description"] = desc_match.group(1).strip()[:500]

            # Item count
            item_count = len(re.findall(r"<item", content, re.IGNORECASE))
            entry_count = len(re.findall(r"<entry", content, re.IGNORECASE))
            info["item_count"] = max(item_count, entry_count)

            # Format
            if "<rss" in content:
                info["format"] = "rss"
            elif "<feed" in content:
                info["format"] = "atom"
            elif "<rdf:RDF" in content:
                info["format"] = "rdf"

        except Exception as e:
            logger.debug(f"Error extracting feed info: {e}")

        return info

    def _extract_html_info(self, content: str) -> dict[str, Any]:
        """
        Extract information from HTML content.

        Args:
            content: HTML content

        Returns:
            Dictionary with HTML information
        """
        info: dict[str, Any] = {}

        try:
            # Title
            title_match = re.search(r"<title>(.*?)</title>", content, re.IGNORECASE | re.DOTALL)
            if title_match:
                info["title"] = title_match.group(1).strip()

            # Meta description
            desc_match = re.search(
                r'<meta\s+name=["\']description["\']\s+content=(["\'])([^"\']*?)\1',
                content,
                re.IGNORECASE,
            )
            if desc_match:
                info["description"] = desc_match.group(2).strip()

            # Check for article structure
            info["has_article_tag"] = bool(re.search(r"<article", content, re.IGNORECASE))
            info["has_heading"] = bool(re.search(r"<h[1-6]", content, re.IGNORECASE))

            # Estimate paragraph count
            para_count = len(re.findall(r"<p>", content, re.IGNORECASE))
            info["paragraph_count"] = para_count

        except Exception as e:
            logger.debug(f"Error extracting HTML info: {e}")

        return info


__all__ = ["ContentValidator", "ContentValidationResult"]

from app.core.http_headers import browser_headers
