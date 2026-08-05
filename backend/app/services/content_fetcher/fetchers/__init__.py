"""
Content fetchers for different source types — **LEGACY FALLBACK PATH**.

⚠ Deprecation notice (2026-08):
    This package is the **emergency-rollback fallback**, NOT the active fetch
    path. The production code path is ``content_fetcher/workers/`` (used by
    ``ContentFetcher`` via ``app/tasks/fetch_tasks.py::_service_fetch_source_async``),
    which implements the full 4-layer dedup + vector dedup + ArticleStorage.

    These fetchers are only reached when the env var ``USE_LEGACY_FETCHER=true``
    is set (default ``false``), via ``_legacy_fetch_source_async``. That path
    performs URL-uniqueness dedup only (no 4-layer, no vector).

    Do not add new features here. New fetcher logic belongs in ``workers/``.
    This package is retained solely as a safety net for production rollback.

Historically provided specialized fetchers for RSS feeds, HTML pages, etc.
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
