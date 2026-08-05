"""
RSS feed parser service.

Handles RSS/Atom feed parsing and extraction of feed metadata and entries.
"""

import contextlib
import re
from datetime import datetime
from typing import Any
from urllib.parse import urljoin, urlparse

import feedparser
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source import Source
from app.utils.logger import get_logger

logger = get_logger(__name__)


class RSSParserService:
    """
    Service for parsing RSS and Atom feeds.

    Extracts feed metadata and individual entries from RSS/Atom feeds.
    """

    # User agent for feed requests
    USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

    def __init__(self, db_session: AsyncSession) -> None:
        """
        Initialize the RSS parser service.

        Args:
            db_session: Async database session
        """
        self.session = db_session
        self._logger = logger

    def parse_feed(self, feed_url: str, content: str | None = None) -> dict[str, Any]:
        """
        Parse an RSS/Atom feed.

        Args:
            feed_url: URL of the feed
            content: Optional feed content (if already fetched)

        Returns:
            Dictionary with parsed feed data:
                - feed_info: Feed metadata
                - entries: List of feed entries
                - errors: List of parsing errors
        """
        result = {
            "feed_info": {},
            "entries": [],
            "errors": [],
        }

        try:
            feed = feedparser.parse(content) if content else feedparser.parse(feed_url)

            # Check for errors
            if feed.get("bozo"):
                # bozo=1 means there was a parsing error
                # Some feeds are still usable despite this
                if feed.get("bozo_exception"):
                    result["errors"].append(str(feed.bozo_exception))

            # Extract feed metadata
            result["feed_info"] = self._extract_feed_info(feed, feed_url)

            # Extract entries
            result["entries"] = [
                self._extract_entry(entry, result["feed_info"])
                for entry in feed.entries[:50]  # Limit to 50 entries
            ]

            self._logger.info(
                f"Parsed feed {feed_url}: {len(result['entries'])} entries"
            )

        except Exception as e:
            self._logger.error(f"Error parsing feed {feed_url}: {e}")
            result["errors"].append(str(e))

        return result

    def _extract_feed_info(self, feed: feedparser.FeedParserDict, feed_url: str) -> dict:
        """
        Extract feed metadata.

        Args:
            feed: Parsed feed object
            feed_url: Original feed URL

        Returns:
            Dictionary with feed metadata
        """
        feed_info = {
            "title": feed.feed.get("title", ""),
            "link": feed.feed.get("link", ""),
            "description": feed.feed.get("description", ""),
            "feed_url": feed_url,
            "language": feed.feed.get("language", ""),
        }

        # Get the actual site URL from the feed
        if feed.feed.get("link"):
            feed_info["site_url"] = feed.feed.link

        # Try to get a better site URL
        for link in getattr(feed.feed, "links", []):
            if link.get("rel") == "alternate" and link.get("type", "").startswith(
                "text/html"
            ):
                feed_info["site_url"] = link.get("href", feed_info.get("site_url", ""))
                break

        # Extract domain
        if feed_info.get("site_url"):
            parsed = urlparse(feed_info["site_url"])
            feed_info["domain"] = parsed.netloc.replace("www.", "")
        else:
            parsed = urlparse(feed_url)
            feed_info["domain"] = parsed.netloc.replace("www.", "")

        # Check if feed has author information
        if feed.feed.get("author"):
            feed_info["author"] = feed.feed.author

        # Get feed icon/logo
        if feed.feed.get("image"):
            feed_info["image"] = feed.feed.image.get("href", "")

        # Get update frequency info
        if feed.feed.get("updated"):
            feed_info["updated"] = feed.feed.updated

        return feed_info

    def _extract_entry(
        self, entry: feedparser.FeedParserDict, feed_info: dict
    ) -> dict[str, Any]:
        """
        Extract information from a feed entry.

        Args:
            entry: Feed entry object
            feed_info: Feed metadata for context

        Returns:
            Dictionary with entry data
        """
        entry_data = {
            "title": entry.get("title", ""),
            "link": entry.get("link", ""),
            "summary": entry.get("summary", ""),
            "description": entry.get("description", ""),
            "content": "",
            "author": entry.get("author", ""),
            "published": None,
            "updated": None,
            "tags": [],
            "id": entry.get("id", ""),
        }

        # Get full content
        if hasattr(entry, "content") and entry.content:
            for content in entry.content:
                if content.get("type") == "text/html":
                    entry_data["content"] = content.get("value", "")
                    break

        # Fallback to summary if no content
        if not entry_data["content"] and entry_data["summary"]:
            entry_data["content"] = entry_data["summary"]

        # Parse dates
        if entry.get("published_parsed"):
            with contextlib.suppress(TypeError, ValueError):
                entry_data["published"] = datetime(*entry.published_parsed[:6])

        if entry.get("updated_parsed"):
            with contextlib.suppress(TypeError, ValueError):
                entry_data["updated"] = datetime(*entry.updated_parsed[:6])

        # Extract tags/categories
        for tag in entry.get("tags", []):
            if isinstance(tag, dict):
                term = tag.get("term", tag.get("label", ""))
                if term:
                    entry_data["tags"].append(term)

        # If no ID, use link as ID
        if not entry_data["id"] and entry_data["link"]:
            entry_data["id"] = entry_data["link"]

        # Extract author from author_detail if available
        if hasattr(entry, "author_detail"):
            entry_data["author"] = entry.author_detail.get("name", entry.get("author", ""))

        return entry_data

    def discover_feeds(self, html_content: str, base_url: str) -> list[str]:
        """
        Discover RSS/Atom feeds in HTML content.

        Looks for <link> tags with type="application/rss+xml" or
        type="application/atom+xml".

        Args:
            html_content: HTML content to search
            base_url: Base URL for resolving relative links

        Returns:
            List of discovered feed URLs
        """
        feeds = []

        # Pattern to find feed links
        patterns = [
            r'<link[^>]+type=["\']application/(rss|atom)\+xml["\'][^>]+>',
            r'<link[^>]+href=["\']([^"\']+)["\'][^>]+type=["\']application/(rss|atom)\+xml["\']',
            r'<link[^>]+type=["\']application/(rss|atom)\+xml["\'][^>]+href=["\']([^"\']+)["\']',
        ]

        for pattern in patterns:
            matches = re.finditer(pattern, html_content, re.IGNORECASE)
            for match in matches:
                # Try to extract href
                href_match = re.search(r'href=["\']([^"\']+)["\']', match.group())
                if href_match:
                    feed_url = href_match.group(1)
                    # Resolve relative URLs
                    if not feed_url.startswith("http"):
                        feed_url = urljoin(base_url, feed_url)
                    if feed_url not in feeds:
                        feeds.append(feed_url)

        self._logger.debug(f"Discovered {len(feeds)} feeds in {base_url}")
        return feeds

    def validate_feed(self, feed_url: str) -> dict[str, Any]:
        """
        Validate if a URL is a proper RSS/Atom feed.

        Args:
            feed_url: URL to validate

        Returns:
            Dictionary with validation result:
                - is_valid: Whether URL is a valid feed
                - feed_type: Type (rss, atom, rdf, unknown)
                - error: Error message if invalid
        """
        result = {
            "is_valid": False,
            "feed_type": "unknown",
            "error": None,
        }

        try:
            feed = feedparser.parse(feed_url)

            # Check if we got any entries
            if not feed.entries:
                result["error"] = "No entries found"
                return result

            # Try to determine feed type
            version = feed.get("version", "").lower()

            if "rss" in version or feed.get("namespaces", {}).get("rss"):
                result["feed_type"] = "rss"
            elif "atom" in version or feed.get("namespaces", {}).get("atom"):
                result["feed_type"] = "atom"
            elif "rdf" in version:
                result["feed_type"] = "rdf"

            # Consider valid if we have entries and a title or link
            if feed.entries and (feed.feed.get("title") or feed.feed.get("link")):
                result["is_valid"] = True
            else:
                result["error"] = "Missing required feed elements"

        except Exception as e:
            result["error"] = str(e)

        return result

    async def create_source_from_feed(
        self, feed_url: str, domain_id: int | None = None
    ) -> Source | None:
        """
        Create a Source from an RSS feed URL.

        Args:
            feed_url: RSS feed URL
            domain_id: Optional domain ID

        Returns:
            Created Source instance or None
        """
        from app.services.source_management.manager import SourceManager

        # Parse the feed
        parsed = self.parse_feed(feed_url)

        if not parsed["feed_info"] or parsed["errors"]:
            self._logger.warning(f"Failed to parse feed {feed_url}: {parsed['errors']}")
            return None

        feed_info = parsed["feed_info"]

        # Extract source name from feed
        name = feed_info.get("title") or feed_info.get("domain", "Unknown Feed")

        # Get site URL (prefer HTML link over feed URL)
        site_url = feed_info.get("site_url") or feed_url

        source_data = {
            "name": name,
            "url": site_url,
            "rss_url": feed_url,
            "source_type": "rss",
            "domain_id": domain_id,
            "discovery_method": "rss_subscription",
            "discovery_metadata": {
                "feed_title": feed_info.get("title"),
                "feed_description": feed_info.get("description"),
                "feed_language": feed_info.get("language"),
                "feed_image": feed_info.get("image"),
            },
        }

        try:
            manager = SourceManager(self.session)
            source = await manager.add_source(source_data)
            await self.session.commit()
            await self.session.refresh(source)

            self._logger.info(f"Created source from feed: {source.name}")
            return source

        except ValueError as e:
            self._logger.error(f"Failed to create source from feed: {e}")
            return None

    async def update_feed_entries(
        self, source: Source
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """
        Fetch and parse latest entries from a source's RSS feed.

        Args:
            source: Source instance with rss_url

        Returns:
            Tuple of (entries list, errors list)
        """
        if not source.rss_url:
            return [], ["No RSS URL configured for this source"]

        parsed = self.parse_feed(source.rss_url)

        return parsed["entries"], parsed["errors"]

    def get_feed_fingerprint(self, feed_url: str) -> str | None:
        """
        Get a fingerprint for a feed to detect changes.

        Uses feed title, description, and a few entry IDs to create
        a fingerprint that changes when content changes.

        Args:
            feed_url: Feed URL to fingerprint

        Returns:
            Fingerprint hash or None
        """
        import hashlib

        try:
            feed = feedparser.parse(feed_url)

            if not feed.feed:
                return None

            # Create fingerprint from feed metadata
            fingerprint_parts = [
                feed.feed.get("title", ""),
                feed.feed.get("description", ""),
            ]

            # Add IDs of first 3 entries
            for entry in feed.entries[:3]:
                fingerprint_parts.append(entry.get("id", entry.get("link", "")))

            fingerprint = "|".join(fingerprint_parts)
            return hashlib.md5(fingerprint.encode()).hexdigest()

        except Exception:
            return None
