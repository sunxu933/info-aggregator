"""
Content fetchers for different source types.

Provides specialized fetchers for RSS feeds, HTML pages, etc.
"""
from app.services.content_fetcher.fetchers.base import BaseFetcher, FetchError
from app.services.content_fetcher.fetchers.html_fetcher import HTMLFetcher
from app.services.content_fetcher.fetchers.rss_fetcher import RSSFetcher

__all__ = [
    "BaseFetcher",
    "FetchError",
    "RSSFetcher",
    "HTMLFetcher",
]
