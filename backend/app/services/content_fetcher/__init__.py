"""
Content fetcher module for collecting articles from various sources.

This module provides a unified interface for fetching content from:
- RSS feeds
- Web pages (via crawling)
- APIs

It includes deduplication at four levels:
1. URL hash deduplication
2. Content hash deduplication
3. Title similarity deduplication
4. Vector similarity deduplication
"""

from .deduplicator import (
    CrossSourceDeduplicator,
    HashDeduplicator,
    TitleDeduplicator,
    VectorDeduplicator,
)
from .fetcher import ContentFetcher
from .models import ArticleData, FetchResult, FetchStatus
from .parsers import ArticleParser
from .storage import ArticleStorage
from .workers import APIWorker, RSSWorker, WebWorker

__all__ = [
    # Main fetcher
    "ContentFetcher",
    # Models
    "FetchResult",
    "ArticleData",
    "FetchStatus",
    # Workers
    "RSSWorker",
    "WebWorker",
    "APIWorker",
    # Parsers
    "ArticleParser",
    # Deduplicators
    "HashDeduplicator",
    "TitleDeduplicator",
    "VectorDeduplicator",
    "CrossSourceDeduplicator",
    # Storage
    "ArticleStorage",
]
