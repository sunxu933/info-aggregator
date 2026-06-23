"""
Base fetcher interface for content fetching.

Defines the abstract interface that all content fetchers must implement.
"""
from abc import ABC, abstractmethod
from typing import Any

from app.models.source import Source


class BaseFetcher(ABC):
    """
    Abstract base class for content fetchers.

    All fetchers must implement the fetch method which returns
    a list of article entries from the source.
    """

    @abstractmethod
    async def fetch(self, source: Source) -> list[dict[str, Any]]:
        """
        Fetch content from a source.

        Args:
            source: Source to fetch from

        Returns:
            List of article entry dictionaries with keys:
                - title: Article title
                - url: Article URL
                - content: Article content
                - excerpt: Short excerpt
                - author: Author name
                - published: Publication date
                - tags: List of tags
                - language: Language code
                - word_count: Estimated word count

        Raises:
            FetchError: If fetching fails
        """
        pass

    async def validate_source(self, source: Source) -> bool:
        """
        Validate if a source can be fetched.

        Args:
            source: Source to validate

        Returns:
            True if source is valid for fetching
        """
        return source.is_healthy()


class FetchError(Exception):
    """Exception raised when fetching fails."""
    pass
