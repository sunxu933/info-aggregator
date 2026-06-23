"""
Data models for content fetcher module.

Defines result types and data structures used across the fetcher components.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class FetchStatus(Enum):
    """Status of a fetch operation."""

    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class ArticleData:
    """
    Raw article data before storage.

    Attributes:
        title: Article title
        url: Article URL
        content: Full article content
        excerpt: Short excerpt/summary
        author: Article author
        published_at: Original publication date
        source_id: Source ID
        domain_id: Domain ID
        metadata: Additional metadata
    """

    title: str
    url: str
    content: str | None = None
    excerpt: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    source_id: int | None = None
    domain_id: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __hash__(self) -> int:
        """Hash based on URL for deduplication in sets."""
        return hash(self.url)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "title": self.title,
            "url": self.url,
            "content": self.content,
            "excerpt": self.excerpt,
            "author": self.author,
            "published_at": self.published_at,
            "source_id": self.source_id,
            "domain_id": self.domain_id,
            "metadata": self.metadata,
        }


@dataclass
class FetchResult:
    """
    Result of a fetch operation.

    Attributes:
        source_id: Source ID that was fetched
        status: Fetch status
        articles: List of articles fetched
        errors: List of errors encountered
        fetch_time: Time taken for fetch operation
        metadata: Additional metadata about the fetch
    """

    source_id: int
    status: FetchStatus
    articles: list[ArticleData] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    fetch_time: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def article_count(self) -> int:
        """Number of articles fetched."""
        return len(self.articles)

    @property
    def success(self) -> bool:
        """Whether fetch was successful."""
        return self.status == FetchStatus.SUCCESS

    @property
    def partial_success(self) -> bool:
        """Whether fetch was partially successful."""
        return self.status == FetchStatus.PARTIAL

    def add_error(self, error: str) -> None:
        """Add an error to the result."""
        self.errors.append(error)
