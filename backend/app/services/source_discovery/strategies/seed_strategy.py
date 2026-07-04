"""
Seed Strategy for source discovery.

Loads sources from a predefined seed list, supports manual seed addition,
and whitelist management.
"""
import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.ext.asyncio import AsyncSession

# P0 #7 (2026-06-30): removed unused DISCOVERY_STATUS import.
# 原 seed_strategy 返回的 dict 含 `status` 字段, 但下游 discoverer
# 用 is_validated 表达, status 写入 dict 后即被丢弃.
# 现在字典字段直接对齐 SourceDiscovery 模型, 不再需要这个常量.

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SeedSource:
    """Immutable data class representing a seed source."""

    url: str
    title: str | None = None
    description: str | None = None
    category: str | None = None
    tags: list[str] | None = None
    language: str | None = None
    metadata: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "url": self.url,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "tags": self.tags or [],
            "language": self.language,
            "metadata": self.metadata or {},
        }


class SeedStrategy:
    """
    Source discovery strategy using seed lists.

    Loads sources from predefined seed lists, supports manual addition
    of new seeds, and manages whitelisted sources.
    """

    # Default seed sources - can be overridden via config
    DEFAULT_SEEDS: list[SeedSource] = [
        # Empty by default — seeds are added per-domain via init scripts.
        # Example:
        # SeedSource(
        #     url="https://example.com/feed",
        #     title="Example",
        #     ...
        # ),
    ]

    def __init__(
        self,
        session: AsyncSession,
        seeds: list[SeedSource] | None = None,
        enable_whitelist: bool = True,
    ) -> None:
        """
        Initialize the seed strategy.

        Args:
            session: Async database session
            seeds: Optional list of seed sources (defaults to DEFAULT_SEEDS)
            enable_whitelist: Whether to enable whitelist filtering
        """
        self._session = session
        self._seeds = seeds or self.DEFAULT_SEEDS
        self._enable_whitelist = enable_whitelist
        self._whitelist: set[str] = set()
        self._blacklist: set[str] = set()
        self._metadata: dict[str, dict[str, Any]] = {}

    @property
    def name(self) -> str:
        """Strategy name for identification."""
        return "seed_strategy"

    @property
    def whitelist(self) -> set[str]:
        """Get current whitelist URLs."""
        return self._whitelist.copy()

    @property
    def blacklist(self) -> set[str]:
        """Get current blacklist URLs."""
        return self._blacklist.copy()

    def add_to_whitelist(self, url: str) -> None:
        """
        Add a URL to the whitelist.

        Args:
            url: URL to whitelist
        """
        normalized_url = self._normalize_url(url)
        self._whitelist.add(normalized_url)
        logger.info(f"Added URL to whitelist: {normalized_url}")

    def add_to_blacklist(self, url: str) -> None:
        """
        Add a URL to the blacklist.

        Args:
            url: URL to blacklist
        """
        normalized_url = self._normalize_url(url)
        self._blacklist.add(normalized_url)
        logger.info(f"Added URL to blacklist: {normalized_url}")

    def remove_from_whitelist(self, url: str) -> None:
        """
        Remove a URL from the whitelist.

        Args:
            url: URL to remove from whitelist
        """
        normalized_url = self._normalize_url(url)
        self._whitelist.discard(normalized_url)
        logger.info(f"Removed URL from whitelist: {normalized_url}")

    def remove_from_blacklist(self, url: str) -> None:
        """
        Remove a URL from the blacklist.

        Args:
            url: URL to remove from blacklist
        """
        normalized_url = self._normalize_url(url)
        self._blacklist.discard(normalized_url)
        logger.info(f"Removed URL from blacklist: {normalized_url}")

    def add_seed(
        self,
        url: str,
        title: str | None = None,
        description: str | None = None,
        category: str | None = None,
        tags: list[str] | None = None,
        language: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> SeedSource:
        """
        Manually add a new seed source.

        Args:
            url: Source URL
            title: Optional source title
            description: Optional source description
            category: Optional source category
            tags: Optional list of tags
            language: Optional ISO 639-1 language code
            metadata: Optional metadata dictionary

        Returns:
            The created SeedSource

        Raises:
            ValueError: If URL is invalid or already exists
        """
        normalized_url = self._normalize_url(url)

        if not self._is_valid_url(normalized_url):
            raise ValueError(f"Invalid URL: {url}")

        if any(seed.url == normalized_url for seed in self._seeds):
            raise ValueError(f"Seed source already exists: {normalized_url}")

        seed = SeedSource(
            url=normalized_url,
            title=title,
            description=description,
            category=category,
            tags=tags,
            language=language,
            metadata=metadata,
        )

        self._seeds.append(seed)
        logger.info(f"Added new seed source: {normalized_url}")
        return seed

    def remove_seed(self, url: str) -> bool:
        """
        Remove a seed source by URL.

        Args:
            url: URL of seed to remove

        Returns:
            True if removed, False if not found
        """
        normalized_url = self._normalize_url(url)
        original_length = len(self._seeds)
        self._seeds = [seed for seed in self._seeds if seed.url != normalized_url]

        if len(self._seeds) < original_length:
            logger.info(f"Removed seed source: {normalized_url}")
            return True
        return False

    async def discover(
        self,
        discovered_by_id: int | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        Discover sources from seed list.

        Args:
            discovered_by_id: Optional user ID who initiated discovery
            limit: Optional limit on number of discoveries to return

        Returns:
            List of discovery dictionaries with seed source information
        """
        from app.models.source_discovery import SourceDiscovery

        discoveries: list[dict[str, Any]] = []
        seeds_to_process = self._seeds[:limit] if limit else self._seeds

        for seed in seeds_to_process:
            # Skip if blacklisted
            if seed.url in self._blacklist:
                logger.debug(f"Skipping blacklisted URL: {seed.url}")
                continue

            # Skip if whitelist enabled and not whitelisted
            if self._enable_whitelist and self._whitelist and seed.url not in self._whitelist:
                logger.debug(f"Skipping non-whitelisted URL: {seed.url}")
                continue

            # Check if already exists in database
            existing = await self._session.execute(
                select(SourceDiscovery).where(
                    SourceDiscovery.url == seed.url,
                    SourceDiscovery.discovery_method == "manual",
                )
            )
            if existing.scalar_one_or_none():
                logger.debug(f"Discovery already exists for URL: {seed.url}")
                continue

            # P0 #7 (2026-06-30): 字段名对齐 SourceDiscovery 模型.
            # 旧版字典 key (title/discovered_by_id/suggested_category/
            # suggested_tags/status/quality_score) 与模型字段 (name/
            # discovery_metadata/keywords/is_validated/quality_estimate) 不一致,
            # 导致孤儿字段被 discoverer 翻译层静默丢弃.
            # 现在直接用模型字段, discovered_by_id / suggested_category
            # 合并进 discovery_metadata 保留审计信息.
            domain_name = urlparse(seed.url).netloc or seed.url
            discovery_metadata: dict[str, Any] = {}
            # 注意: discovery_metadata 列是 JSON dict, 直接用 seed.metadata (dict).
            # 不要调 _serialize_metadata (那个返回 JSON str 是为旧 storage 设计).
            if seed.metadata:
                discovery_metadata.update(seed.metadata)
            if discovered_by_id is not None:
                discovery_metadata["discovered_by_id"] = discovered_by_id
            if seed.category:
                discovery_metadata["suggested_category"] = seed.category

            discovery_data = {
                "name": seed.title or domain_name,  # name NOT NULL, 兜底域名
                "url": seed.url,
                "description": seed.description,
                "discovery_method": "manual",
                "discovery_source": "seed",
                "discovery_metadata": discovery_metadata or None,
                # keywords 是 JSON dict, 包成 {"tags": [...]} 格式
                "keywords": (
                    {"tags": list(seed.tags)}
                    if seed.tags
                    else None
                ),
                # is_validated 默认 False = "pending" 状态, 无需显式写
                # quality_estimate 默认 None, 无需显式写
            }

            discoveries.append(discovery_data)
            logger.info(f"Created discovery for seed URL: {seed.url}")

        return discoveries

    def validate(self, url: str) -> dict[str, Any]:
        """
        Validate a URL as a potential seed source.

        Args:
            url: URL to validate

        Returns:
            Validation result dictionary with keys:
            - valid: bool - Whether URL is valid
            - url: str - Normalized URL
            - errors: list[str] - List of validation errors (if any)
            - warnings: list[str] - List of warnings (if any)
        """
        errors: list[str] = []
        warnings: list[str] = []

        # Normalize URL
        normalized_url = self._normalize_url(url)

        # Check validity
        if not self._is_valid_url(normalized_url):
            errors.append(f"Invalid URL format: {url}")

        # Check blacklist
        if normalized_url in self._blacklist:
            errors.append(f"URL is blacklisted: {normalized_url}")

        # Check whitelist
        if self._enable_whitelist and self._whitelist and normalized_url not in self._whitelist:
            warnings.append(f"URL is not whitelisted: {normalized_url}")

        # Check for duplicates
        if any(seed.url == normalized_url for seed in self._seeds):
            warnings.append(f"URL already exists in seeds: {normalized_url}")

        return {
            "valid": len(errors) == 0,
            "url": normalized_url,
            "errors": errors,
            "warnings": warnings,
        }

    def get_seeds(self, include_metadata: bool = False) -> list[dict[str, Any]]:
        """
        Get all seed sources.

        Args:
            include_metadata: Whether to include metadata in output

        Returns:
            List of seed source dictionaries
        """
        return [
            seed.to_dict() if include_metadata else {"url": seed.url, "title": seed.title}
            for seed in self._seeds
        ]

    def get_seed_count(self) -> int:
        """
        Get the total number of seed sources.

        Returns:
            Number of seed sources
        """
        return len(self._seeds)

    def _normalize_url(self, url: str) -> str:
        """
        Normalize URL for consistent comparison.

        Args:
            url: URL to normalize

        Returns:
            Normalized URL
        """
        url = url.strip().lower()
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        # Remove trailing slash
        if url.endswith("/"):
            url = url[:-1]
        return url

    def _is_valid_url(self, url: str) -> bool:
        """
        Check if URL has valid format.

        Args:
            url: URL to validate

        Returns:
            True if URL format is valid
        """
        if not url:
            return False
        if not url.startswith(("http://", "https://")):
            return False
        # Basic domain validation
        if "://" not in url:
            return False
        parts = url.split("://", 1)[1].split("/")
        if not parts or not parts[0]:
            return False
        return "." in parts[0]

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


# Import statement for discover method
from sqlalchemy import select
