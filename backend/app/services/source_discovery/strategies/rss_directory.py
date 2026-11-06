"""
RSS Directory Strategy for source discovery.

Discovers RSS feeds by querying RSS aggregation directories and feed catalogs.
Supports multiple directory sources with keyword-based feed discovery.
"""
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.http_headers import browser_headers
from app.core.ssrf import ssrf_guarded_client
from app.models.source_discovery import DISCOVERY_METHODS, DISCOVERY_STATUS, SourceDiscovery

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RSSDirectoryResult:
    """Immutable result from RSS directory search."""

    url: str
    title: str | None = None
    description: str | None = None
    directory: str | None = None
    category: str | None = None
    language: str | None = None
    update_frequency: str | None = None
    subscriber_count: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "url": self.url,
            "title": self.title,
            "description": self.description,
            "directory": self.directory,
            "category": self.category,
            "language": self.language,
            "update_frequency": self.update_frequency,
            "subscriber_count": self.subscriber_count,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class RSSMetadata:
    """Parsed RSS feed metadata."""

    title: str | None = None
    description: str | None = None
    link: str | None = None
    language: str | None = None
    last_build_date: str | None = None
    generator: str | None = None
    item_count: int = 0
    categories: list[str] = field(default_factory=list)
    image_url: str | None = None
    itunes_author: str | None = None
    itunes_explicit: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "title": self.title,
            "description": self.description,
            "link": self.link,
            "language": self.language,
            "last_build_date": self.last_build_date,
            "generator": self.generator,
            "item_count": self.item_count,
            "categories": self.categories,
            "image_url": self.image_url,
            "itunes_author": self.itunes_author,
            "itunes_explicit": self.itunes_explicit,
        }


class RSSDirectoryStrategy:
    """
    Source discovery strategy using RSS directories.

    Discovers feeds from:
    - Feedly cloud API
    - Blog Catalog
    - RSS aggregator directories
    - Podcast directories (Apple Podcasts, Listen Notes)
    """

    # Directory configurations
    DIRECTORIES = {
        "feedly": {
            "name": "Feedly",
            "base_url": "https://cloud.feedly.com",
            "search_endpoint": "/v3/search/feeds",
            "enabled": True,
        },
        "blogcatalog": {
            "name": "Blog Catalog",
            "base_url": "https://www.blogcatalog.com",
            "search_endpoint": "/search",
            "enabled": True,
        },
        "podcastindex": {
            "name": "Podcast Index",
            "base_url": "https://api.podcastindex.org",
            "search_endpoint": "/api/1.0/search/bytitle",
            "enabled": True,
        },
    }

    # Content type patterns for RSS feeds
    FEED_CONTENT_TYPES = [
        "application/rss+xml",
        "application/atom+xml",
        "application/rdf+xml",
        "application/xml",
        "text/xml",
    ]

    # XML namespace patterns
    NAMESPACES = {
        "rss": "",
        "atom": "http://www.w3.org/2005/Atom",
        "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
        "dc": "http://purl.org/dc/elements/1.1/",
        "content": "http://purl.org/rss/1.0/modules/content/",
        "itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd",
        "media": "http://search.yahoo.com/mrss/",
    }

    DEFAULT_TIMEOUT = 15
    MAX_RESULTS_PER_DIRECTORY = 50

    def __init__(
        self,
        session: AsyncSession,
        timeout: int = DEFAULT_TIMEOUT,
        user_agent: str | None = None,
    ) -> None:
        """
        Initialize the RSS directory strategy.

        Args:
            session: Async database session
            timeout: HTTP request timeout in seconds
            user_agent: Custom User-Agent header for requests
        """
        self._session = session
        self._timeout = timeout
        self._discovered_feeds: set[str] = set()

        # Configure HTTP client
        headers = browser_headers(
            {"Accept": "application/json, application/rss+xml, application/xml, */*"}
        )
        if user_agent:
            headers["User-Agent"] = user_agent
        # SSRF 守卫: 目录页 URL 来自配置, 但跳发链仍须逐跳校验
        self._client = ssrf_guarded_client(
            headers=headers,
            timeout=timeout,
            follow_redirects=True,
            verify=True,
        )

    @property
    def name(self) -> str:
        """Strategy name for identification."""
        return "rss_directory"

    @property
    def discovered_feeds(self) -> set[str]:
        """Get set of discovered feed URLs."""
        return self._discovered_feeds.copy()

    def clear_cache(self) -> None:
        """Clear internal feed cache."""
        self._discovered_feeds.clear()
        logger.info("Cleared feed cache")

    async def discover(
        self,
        keywords: list[str] | None = None,
        categories: list[str] | None = None,
        limit: int | None = None,
        discovered_by_id: int | None = None,
        directories: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Discover RSS feeds from RSS directories.

        Args:
            keywords: Search keywords to find feeds
            categories: Category filters (technology, business, etc.)
            limit: Optional limit on number of discoveries to return
            discovered_by_id: Optional user ID who initiated discovery
            directories: Optional list of directory names to search (default: all enabled)

        Returns:
            List of discovery dictionaries with discovered feed information
        """
        if not keywords and not categories:
            logger.warning("No keywords or categories provided for RSS directory discovery")
            return []

        # Determine which directories to search
        if directories:
            target_dirs = {k: v for k, v in self.DIRECTORIES.items() if k in directories and v["enabled"]}
        else:
            target_dirs = {k: v for k, v in self.DIRECTORIES.items() if v["enabled"]}

        if not target_dirs:
            logger.warning("No enabled RSS directories available")
            return []

        discoveries: list[dict[str, Any]] = []

        # Search each directory
        for dir_name, dir_config in target_dirs.items():
            try:
                results = await self.search_directories(
                    keywords=keywords or [],
                    categories=categories or [],
                    directory_name=dir_name,
                    directory_config=dir_config,
                )

                for result in results:
                    if limit and len(discoveries) >= limit:
                        break

                    # Skip if already discovered
                    normalized_url = self._normalize_url(result.url)
                    if normalized_url in self._discovered_feeds:
                        logger.debug(f"Skipping already discovered feed: {normalized_url}")
                        continue

                    # Check database for existing discovery
                    existing = await self._session.execute(
                        select(SourceDiscovery).where(SourceDiscovery.url == normalized_url)
                    )
                    if existing.scalar_one_or_none():
                        logger.debug(f"Discovery already exists in database: {normalized_url}")
                        self._discovered_feeds.add(normalized_url)
                        continue

                    self._discovered_feeds.add(normalized_url)

                    # Create discovery record
                    discovery_data = {
                        "url": normalized_url,
                        "title": result.title,
                        "description": result.description,
                        "discovery_method": DISCOVERY_METHODS[3],  # "rss_directory"
                        "discovered_by_id": discovered_by_id,
                        "metadata": self._serialize_metadata(
                            {
                                "directory": result.directory,
                                "category": result.category,
                                "language": result.language,
                                "update_frequency": result.update_frequency,
                                "subscriber_count": result.subscriber_count,
                                **result.metadata,
                            }
                        ),
                        "status": DISCOVERY_STATUS[0],  # "pending"
                        "quality_score": None,
                    }

                    discoveries.append(discovery_data)
                    logger.info(f"Created discovery for feed from {dir_name}: {normalized_url}")

            except Exception as e:
                logger.error(f"Failed to search directory {dir_name}: {e}")
                continue

        return discoveries

    async def search_directories(
        self,
        keywords: list[str],
        categories: list[str],
        directory_name: str,
        directory_config: dict[str, Any],
    ) -> list[RSSDirectoryResult]:
        """
        Search a specific RSS directory for feeds.

        Args:
            keywords: Search keywords
            categories: Category filters
            directory_name: Name of the directory to search
            directory_config: Directory configuration dict

        Returns:
            List of RSS directory results
        """
        results: list[RSSDirectoryResult] = []

        try:
            if directory_name == "feedly":
                results = await self._search_feedly(keywords, categories)
            elif directory_name == "blogcatalog":
                results = await self._search_blogcatalog(keywords, categories)
            elif directory_name == "podcastindex":
                results = await self._search_podcast_index(keywords, categories)
            else:
                logger.warning(f"Unsupported directory: {directory_name}")

        except Exception as e:
            logger.error(f"Error searching {directory_name}: {e}")

        return results[: self.MAX_RESULTS_PER_DIRECTORY]

    async def _search_feedly(
        self, keywords: list[str], categories: list[str]
    ) -> list[RSSDirectoryResult]:
        """
        Search Feedly for RSS feeds.

        Feedly provides a cloud search API for feed discovery.
        """
        results: list[RSSDirectoryResult] = []

        try:
            query = " ".join(keywords)
            if categories:
                query += " " + " ".join(categories)

            url = f"{self.DIRECTORIES['feedly']['base_url']}{self.DIRECTORIES['feedly']['search_endpoint']}"

            params: dict[str, str | int] = {
                "query": query,
                "count": self.MAX_RESULTS_PER_DIRECTORY,
                "locale": "en_US",
            }

            response = await self._client.get(url, params=params)
            response.raise_for_status()

            data = response.json()

            # Parse Feedly response format
            for item in data.get("results", []):
                feed_url = item.get("feedId", "").replace("feed/", "")
                if not feed_url:
                    continue

                results.append(
                    RSSDirectoryResult(
                        url=feed_url,
                        title=item.get("title"),
                        description=item.get("description"),
                        directory="Feedly",
                        category=item.get("deliciousTags", [""])[0] if item.get("deliciousTags") else None,
                        language=item.get("language"),
                        metadata={
                            "feedly_id": item.get("id"),
                            "last_updated": item.get("lastUpdated"),
                            "velocity": item.get("velocity"),
                            "subscribers": item.get("subscribers"),
                        },
                    )
                )

            logger.info(f"Feedly search returned {len(results)} results")

        except httpx.HTTPStatusError as e:
            logger.error(f"Feedly API error: {e.response.status_code}")
        except Exception as e:
            logger.error(f"Feedly search failed: {e}")

        return results

    async def _search_blogcatalog(
        self, keywords: list[str], categories: list[str]
    ) -> list[RSSDirectoryResult]:
        """
        Search Blog Catalog for RSS feeds.

        Uses web scraping approach as Blog Catalog has limited API.
        """
        results: list[RSSDirectoryResult] = []

        try:
            query = " ".join(keywords)
            if categories:
                query += " " + " ".join(categories)

            url = f"{self.DIRECTORIES['blogcatalog']['base_url']}{self.DIRECTORIES['blogcatalog']['search_endpoint']}"

            params = {
                "q": query,
                "type": "blog",
            }

            response = await self._client.get(url, params=params)
            response.raise_for_status()

            # Parse HTML for blog listings
            html_content = response.text

            # Extract blog URLs from search results
            # Pattern matches blog profile pages or direct RSS links
            blog_pattern = re.compile(
                r'<a\s+(?:[^>]*?\s+)?href=(["\'])(/blog/[^"\']*?)\1[^>]*>(.*?)</a>',
                re.IGNORECASE,
            )

            for match in blog_pattern.finditer(html_content):
                blog_path = match.group(2)
                blog_title = match.group(3).strip()

                # Construct full URL
                blog_url = urljoin(url, blog_path)

                # Try to find RSS feed on blog page
                try:
                    blog_response = await self._client.get(blog_url, timeout=5)
                    blog_html = blog_response.text

                    # Look for RSS links in the blog page
                    rss_match = re.search(
                        r'<a\s+(?:[^>]*?\s+)?href=(["\'])([^"\']*\.(?:rss|xml|atom)[^"\']*?)\1',
                        blog_html,
                        re.IGNORECASE,
                    )

                    if rss_match:
                        feed_url = rss_match.group(2)
                        if feed_url.startswith("/"):
                            feed_url = urljoin(blog_url, feed_url)

                        results.append(
                            RSSDirectoryResult(
                                url=feed_url,
                                title=blog_title,
                                directory="BlogCatalog",
                                metadata={"blog_url": blog_url},
                            )
                        )

                except Exception as e:
                    logger.debug(f"Failed to fetch blog page {blog_url}: {e}")
                    continue

                if len(results) >= self.MAX_RESULTS_PER_DIRECTORY:
                    break

            logger.info(f"BlogCatalog search returned {len(results)} results")

        except httpx.HTTPStatusError as e:
            logger.error(f"BlogCatalog HTTP error: {e.response.status_code}")
        except Exception as e:
            logger.error(f"BlogCatalog search failed: {e}")

        return results

    async def _search_podcast_index(
        self, keywords: list[str], categories: list[str]
    ) -> list[RSSDirectoryResult]:
        """
        Search Podcast Index for podcast RSS feeds.

        Podcast Index provides an open API for podcast discovery.
        """
        results: list[RSSDirectoryResult] = []

        try:
            query = " ".join(keywords)

            url = f"{self.DIRECTORIES['podcastindex']['base_url']}{self.DIRECTORIES['podcastindex']['search_endpoint']}"

            params = {
                "q": query,
                "pretty": "true",
            }

            # Podcast Index requires authentication headers
            headers = {"User-Agent": "RSSDirectoryStrategy/1.0 (Mozilla/5.0 compatible; Chrome/126)"}

            response = await self._client.get(url, params=params, headers=headers)
            response.raise_for_status()

            data = response.json()

            # Parse Podcast Index response
            for feed in data.get("feeds", []):
                feed_url = feed.get("url")
                if not feed_url:
                    continue

                results.append(
                    RSSDirectoryResult(
                        url=feed_url,
                        title=feed.get("title"),
                        description=feed.get("description"),
                        directory="PodcastIndex",
                        category=feed.get("categories", [""])[0] if feed.get("categories") else None,
                        language=feed.get("language"),
                        metadata={
                            "podcast_index_id": feed.get("id"),
                            "author": feed.get("author"),
                            "image_url": feed.get("image"),
                            "podcast_guid": feed.get("podcastGuid"),
                        },
                    )
                )

            logger.info(f"Podcast Index search returned {len(results)} results")

        except httpx.HTTPStatusError as e:
            logger.error(f"Podcast Index API error: {e.response.status_code}")
        except Exception as e:
            logger.error(f"Podcast Index search failed: {e}")

        return results

    async def parse_rss_meta(self, url: str) -> RSSMetadata:
        """
        Parse RSS feed metadata from URL.

        Args:
            url: RSS feed URL

        Returns:
            RSSMetadata with parsed feed information
        """
        try:
            response = await self._client.get(url)
            response.raise_for_status()

            content = response.text
            content_type = response.headers.get("content-type", "")

            # Parse XML content
            return self._parse_xml_feed(content, url, content_type)

        except httpx.HTTPStatusError as e:
            logger.error(f"HTTP error fetching feed {url}: {e.response.status_code}")
        except Exception as e:
            logger.error(f"Failed to parse RSS metadata from {url}: {e}")

        return RSSMetadata()

    def _parse_xml_feed(self, content: str, url: str, content_type: str) -> RSSMetadata:
        """
        Parse XML feed content for metadata.

        Handles RSS 2.0, Atom, and RDF formats.
        """
        metadata = RSSMetadata()

        try:
            import xml.etree.ElementTree as ET

            # Parse XML
            root = ET.fromstring(content)

            # Detect feed type
            if root.tag.endswith("rss") or root.tag == "rss":
                metadata = self._parse_rss_feed(root)
            elif root.tag.endswith("feed") or root.tag == "{http://www.w3.org/2005/Atom}feed":
                metadata = self._parse_atom_feed(root)
            elif root.tag.endswith("RDF") or root.tag == "rdf:RDF":
                metadata = self._parse_rdf_feed(root)
            else:
                logger.debug(f"Unknown feed format at {url}")

            # Store link from URL if not in feed
            if not metadata.link:
                metadata = RSSMetadata(
                    title=metadata.title,
                    description=metadata.description,
                    link=url,
                    language=metadata.language,
                    last_build_date=metadata.last_build_date,
                    generator=metadata.generator,
                    item_count=metadata.item_count,
                    categories=metadata.categories,
                    image_url=metadata.image_url,
                )

        except ET.ParseError as e:
            logger.debug(f"XML parsing error for {url}: {e}")

        return metadata

    def _parse_rss_feed(self, root: ET.Element) -> RSSMetadata:
        """Parse RSS 2.0 format feed."""
        channel = root.find(".//channel") or root.find("channel")

        if channel is None:
            return RSSMetadata()

        title_elem = channel.find("title")
        desc_elem = channel.find("description")
        link_elem = channel.find("link")
        lang_elem = channel.find("language")
        date_elem = channel.find("lastBuildDate")
        gen_elem = channel.find("generator")

        # Count items
        items = channel.findall(".//item")
        item_count = len(items)

        # Extract categories
        categories = []
        for cat in channel.findall(".//category"):
            if cat.text:
                categories.append(cat.text)

        # Extract image
        image_elem = channel.find(".//image/url")
        image_url = image_elem.text if image_elem is not None else None

        return RSSMetadata(
            title=title_elem.text if title_elem is not None else None,
            description=desc_elem.text if desc_elem is not None else None,
            link=link_elem.text if link_elem is not None else None,
            language=lang_elem.text if lang_elem is not None else None,
            last_build_date=date_elem.text if date_elem is not None else None,
            generator=gen_elem.text if gen_elem is not None else None,
            item_count=item_count,
            categories=categories,
            image_url=image_url,
        )

    def _parse_atom_feed(self, root: ET.Element) -> RSSMetadata:
        """Parse Atom format feed."""
        ns = {"atom": "http://www.w3.org/2005/Atom"}

        title_elem = root.find(".//atom:title", ns) or root.find("title")
        desc_elem = root.find(".//atom:subtitle", ns) or root.find("subtitle")
        link_elem = root.find(".//atom:link[@rel='alternate']", ns)
        lang_attr = root.get("xml:lang") or root.get("lang")
        date_elem = root.find(".//atom:updated", ns) or root.find(".//atom:published", ns)
        gen_elem = root.find(".//atom:generator", ns)

        # Count entries
        entries = root.findall(".//atom:entry", ns)
        item_count = len(entries)

        # Extract categories
        categories = []
        for cat in root.findall(".//atom:category", ns):
            term = cat.get("term")
            if term:
                categories.append(term)

        # Extract logo/icon
        logo_elem = root.find(".//atom:logo", ns) or root.find(".//atom:icon", ns)
        image_url = logo_elem.text if logo_elem is not None else None

        return RSSMetadata(
            title=title_elem.text if title_elem is not None else None,
            description=desc_elem.text if desc_elem is not None else None,
            link=link_elem.get("href") if link_elem is not None else None,
            language=lang_attr,
            last_build_date=date_elem.text if date_elem is not None else None,
            generator=gen_elem.text if gen_elem is not None else None,
            item_count=item_count,
            categories=categories,
            image_url=image_url,
        )

    def _parse_rdf_feed(self, root: ET.Element) -> RSSMetadata:
        """Parse RDF format feed."""

        channel = root.find(".//channel")

        if channel is None:
            return RSSMetadata()

        title_elem = channel.find(".//title")
        desc_elem = channel.find(".//description")
        link_elem = channel.find(".//link")

        # Count items
        items = root.findall(".//item")
        item_count = len(items)

        return RSSMetadata(
            title=title_elem.text if title_elem is not None else None,
            description=desc_elem.text if desc_elem is not None else None,
            link=link_elem.text if link_elem is not None else None,
            item_count=item_count,
        )

    async def close(self) -> None:
        """Close HTTP client."""
        await self._client.aclose()
        logger.info("Closed HTTP client")

    def _normalize_url(self, url: str) -> str:
        """
        Normalize URL for consistent comparison.

        Args:
            url: URL to normalize

        Returns:
            Normalized URL
        """
        url = url.strip().lower()

        # Add scheme if missing
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"

        # Remove trailing slash
        if url.endswith("/"):
            url = url[:-1]

        return url

    def _serialize_metadata(self, metadata: dict[str, Any]) -> str:
        """
        Serialize metadata to JSON string.

        Args:
            metadata: Metadata dictionary

        Returns:
            JSON string
        """
        import json

        try:
            return json.dumps(metadata)
        except (TypeError, ValueError) as e:
            logger.warning(f"Failed to serialize metadata: {e}")
            return "{}"


__all__ = ["RSSDirectoryStrategy", "RSSDirectoryResult", "RSSMetadata"]
