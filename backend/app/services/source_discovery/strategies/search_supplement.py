"""Search Supplement Strategy for source discovery.

Uses keyless HTML search engines to discover additional sources beyond those
found by other strategies.

Backend chain (2026-11-01, in order):
1. **Bing China** (https://cn.bing.com/search) — primary. SERP pages carry the
   real target URLs directly: either plain ``href`` values or
   ``bing.com/ck/a?...&u=a1<base64url>`` tracking wrappers (decoded back to the
   target by :meth:`SearchSupplementStrategy._resolve_bing_url`).
2. **Sogou** (https://www.sogou.com/web) — fallback. Organic results hide the
   real URL behind ``/link?url=...`` redirects; one extra small GET per result
   resolves them (302 follow, or a tiny JS/meta page containing the real URL in
   plain text — verified by ``scripts/_probe_redirect_body.py``).
3. **360** (https://www.so.com/s) — last resort, same redirect scheme via
   ``/link?m=...``.

Baidu (https://www.baidu.com/s) was removed on 2026-11-01: it consistently
serves its ``wappass`` anti-bot captcha page to this deployment (1,488 bytes,
zero parseable results — see ``scripts/_probe_baidu_endpoints.py`` and
``scripts/_probe_search_backends.py``), so the old HTML path produced ~0
candidates. DuckDuckGo is unreachable from this network (connect timeout).

Keyless engines are chosen because:
- No API key required (HTML scraping)
- Directly accessible from corporate networks (no proxy needed)
- Chinese search results are ideal for the 房产科技 PropTech domain
"""

import asyncio
import base64
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

import requests
import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ssrf import validate_outbound_url_sync
from app.models.source_discovery import SourceDiscovery

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Phase 2 (2026-07-01): Discovery-time blacklist to prevent 160 quarantined
# source types from re-entering via search_supplement. Source: Phase 0 audit.
# Config file: app/config/discovery_blacklist.yaml (editable, no code change).
# ---------------------------------------------------------------------------

_BLACKLIST_CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "discovery_blacklist.yaml"


def _load_blacklist_config() -> tuple[set[str], list[str]]:
    """Load hostname and URL pattern blacklist from YAML config.

    Returns:
        (hostname_set, pattern_list) — both lowercase. Empty sets if file missing
        (fail-open: log warning, do not crash strategy on missing config).
    """
    try:
        with _BLACKLIST_CONFIG_PATH.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except FileNotFoundError:
        logger.warning(
            f"Discovery blacklist config not found at {_BLACKLIST_CONFIG_PATH}; "
            "running with empty blacklist (fail-open)"
        )
        return set(), []
    except yaml.YAMLError as e:
        logger.error(f"Discovery blacklist config parse error: {e}; running empty")
        return set(), []

    hosts = {h.strip().lower() for h in data.get("hostname_blacklist", []) if h.strip()}
    patterns = [p.strip() for p in data.get("url_pattern_blacklist", []) if p.strip()]
    logger.info(
        f"Loaded discovery blacklist: {len(hosts)} hostnames, {len(patterns)} URL patterns"
    )
    return hosts, patterns


# Module-level: loaded once at import time. Re-import the module to reload.
URL_BLACKLIST_HOSTS: set[str]
URL_BLACKLIST_PATTERNS: list[str]
URL_BLACKLIST_HOSTS, URL_BLACKLIST_PATTERNS = _load_blacklist_config()

# Whitelist: 11 brands (Phase 1, 2026-07-01) and selected trust roots. These
# domains are NEVER blocked, even if their URL paths collide with a blacklist
# pattern. Example: iot-cas.com hosts a product page at ``/article/123`` — it
# must not be eaten by the ``/article/`` pattern ban meant for php.cn tutorials.
URL_WHITELIST_HOSTS: set[str] = {
    # 11 brands kept from Phase 0 (matches authority_evaluator.SEED_WHITELIST)
    "autodesk.com", "mohurd.gov.cn", "szu.edu.cn", "iot-cas.com",
    "home-touch.cn", "ugreen.cn", "berkeley.edu", "glodon.com",
    "tsinghua.edu.cn", "pwc.co.uk", "hezhihulian.com",
    # International trust roots (subset of SEED_WHITELIST) — global news / universities
    "techcrunch.com", "wired.com", "arstechnica.com", "theverge.com",
    "nytimes.com", "washingtonpost.com", "bbc.com", "reuters.com",
    "apnews.com", "nature.com", "science.org", "ieee.org", "acm.org",
    "stanford.edu", "mit.edu", "harvard.edu",
}

# Hosts that belong to the search engines' own SERP/portal surfaces. Results
# pointing here are never content pages — dropped at parse time. NOTE:
# ``baidu.com`` is intentionally NOT in this list. We no longer scrape Baidu,
# so baidu.com URLs surfacing in Bing/Sogou results (e.g. baijiahao content
# pages) are exactly what the discovery blacklist exists to catch and count —
# they must reach ``_filter_results``, not die silently here.
_ENGINE_HOST_SUFFIXES = (
    "bing.com", "microsoft.com", "sogou.com", "so.com", "360.cn",
)


def _is_engine_host(url: str) -> bool:
    """True when *url* points at one of the search engines themselves."""
    if not url:
        return False
    try:
        hostname = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return any(hostname == h or hostname.endswith("." + h) for h in _ENGINE_HOST_SUFFIXES)


@dataclass(frozen=True)
class SearchResult:
    """Immutable result from search engine."""

    url: str
    title: str | None = None
    description: str | None = None
    query: str | None = None
    rank: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "url": self.url,
            "title": self.title,
            "description": self.description,
            "query": self.query,
            "rank": self.rank,
            "metadata": self.metadata,
        }


class SearchSupplementStrategy:
    """
    Source discovery strategy using keyless HTML search engines.

    Primary backend is Bing China; Sogou and 360 act as fallbacks (see module
    docstring for the evidence-backed backend chain). Backends are tried in
    :data:`SEARCH_BACKENDS` order per query; the first backend that parses at
    least one raw result wins. A backend is marked dead for the lifetime of
    this strategy instance after :data:`BACKEND_FAILURE_THRESHOLD` consecutive
    failures (network error, or a SERP that parsed to zero results — the
    captcha/block-page signature).

    No API key required. Works directly from corporate networks that block
    DuckDuckGo but allow Bing/Sogou/360.

    Unlike rss_directory (which searches known RSS directories/registries),
    this strategy searches for domain-relevant content sources: industry sites,
    tech blogs, news platforms, and solution providers. The discovered URLs
    are later checked for RSS feeds during validation.

    Queries are built from domain keywords and are locale-aware:
    Chinese keywords → Chinese query patterns (资讯, 行业, 解决方案...)
    English keywords → English query patterns (news, industry, blog...)
    """

    # Backend chain: tried in this order per query. Names map to
    # ``_search_<name>`` methods below.
    SEARCH_BACKENDS: tuple[str, ...] = ("bing", "sogou", "so360")

    # Keyless HTML search endpoints
    BING_SEARCH_URL = "https://cn.bing.com/search"
    SOGOU_SEARCH_URL = "https://www.sogou.com/web"
    SO360_SEARCH_URL = "https://www.so.com/s"

    # Default rate limits
    DEFAULT_DAILY_LIMIT = 100
    DEFAULT_RESULTS_PER_QUERY = 10

    # Timeouts (seconds): SERP fetch vs. per-result redirect resolution
    REQUEST_TIMEOUT = 30
    REDIRECT_RESOLVE_TIMEOUT = 15

    # Consecutive failures before a backend is marked dead for this instance.
    # "Failure" = RequestException OR a SERP that parsed to zero results (the
    # captcha signature). Threshold 2 tolerates a single legit no-result query.
    BACKEND_FAILURE_THRESHOLD = 2

    # User agent for search requests
    USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    )

    def __init__(
        self,
        session: AsyncSession,
        api_key: str = "",
        search_engine_id: str = "",
        daily_limit: int = DEFAULT_DAILY_LIMIT,
        results_per_query: int = DEFAULT_RESULTS_PER_QUERY,
    ) -> None:
        """
        Initialize the search supplement strategy (keyless HTML engines).

        Note: ``api_key`` and ``search_engine_id`` are accepted for backwards
        compatibility with callers/tests built around the old Google Custom
        Search API path. They are unused — the strategy scrapes keyless HTML
        search endpoints directly and requires no API credentials.

        Args:
            session: Async database session
            api_key: Deprecated, unused (was for Google Custom Search API).
            search_engine_id: Deprecated, unused (was for Google CSE).
            daily_limit: Daily query limit
            results_per_query: Number of results per query
        """
        self._session = session
        self._daily_limit = daily_limit
        self._results_per_query = results_per_query

        self._queries_today = 0
        self._reset_time = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        self._discovered_urls: set[str] = set()
        # Phase 2: per-strategy blacklist hit counter (key = "hostname:foo" or "pattern:/p/")
        self._blacklist_hits: dict[str, int] = {}
        # Backend health tracking (per instance, typically one Celery task)
        self._dead_backends: set[str] = set()
        self._backend_failures: dict[str, int] = {}

        logger.info(
            "Initialized SearchSupplementStrategy "
            f"(backends: {' → '.join(self.SEARCH_BACKENDS)}) — direct connect, no proxy needed"
        )

    @property
    def name(self) -> str:
        """Strategy name for identification."""
        return "search_supplement"

    @property
    def queries_remaining(self) -> int:
        """Get remaining queries for today."""
        self._check_daily_reset()
        return max(0, self._daily_limit - self._queries_today)

    @property
    def discovered_urls(self) -> set[str]:
        """Get set of discovered URLs."""
        return self._discovered_urls.copy()

    def clear_cache(self) -> None:
        """Clear internal URL cache, blacklist counters and backend health."""
        self._discovered_urls.clear()
        self._blacklist_hits.clear()
        self._backend_failures.clear()
        self._dead_backends.clear()
        logger.info("Cleared URL cache + blacklist hit counters + backend health state")

    def blacklist_hits(self) -> dict[str, int]:
        """Return a copy of per-key blacklist hit counts for observability.

        Keys are formatted as ``hostname:foo.bar`` or ``pattern:/p/``. Reset on
        :meth:`clear_cache`; otherwise cumulative for the lifetime of the strategy
        instance (typically one Celery task).
        """
        return dict(self._blacklist_hits)

    def backend_health(self) -> dict[str, Any]:
        """Return backend health state for observability.

        Keys: ``dead`` (backends marked dead this instance) and
        ``failures`` (consecutive failure counts per backend). Reset on
        :meth:`clear_cache`.
        """
        return {
            "dead": set(self._dead_backends),
            "failures": dict(self._backend_failures),
        }

    def _is_blacklisted(self, url: str) -> tuple[bool, str]:
        """Check whether a URL hits the discovery-time blacklist.

        Order matters and is stable: **whitelist → hostname → path pattern**.
        Whitelisted hosts (11 brands + international trust roots) are never
        blocked, even if their paths match a pattern — this prevents
        pattern-based false positives (e.g. ``iot-cas.com/article/123`` must
        not be eaten by the ``/article/`` ban intended for php.cn tutorials).

        Two ban checks, in order (hostname wins on conflict to keep the log
        line informative — a hostname match implies a whole-class ban, a path
        match only bans a single article slug):

        1. **Hostname** (subdomain match): ``foo.bar.example.com`` matches
           ``example.com``; also matches the exact blocklist entry.
        2. **URL path** (substring): any blocklist pattern that appears in the
           URL path component counts as a hit.

        Side effect: when a hit is found, ``self._blacklist_hits[reason]`` is
        incremented. The caller is free to ignore the return value if it only
        needs the boolean; observability comes for free.

        Args:
            url: URL string. Should already be normalized (lowercase, no
                trailing slash) — but the method is defensive and lowercases
                the hostname itself.

        Returns:
            ``(is_blocked, reason_key)`` — ``reason_key`` is empty when
            ``is_blocked`` is ``False``.
        """
        if not url:
            return False, ""

        try:
            parsed = urlparse(url)
        except ValueError:
            return False, ""

        hostname = (parsed.hostname or "").lower()
        path = parsed.path or ""

        # Whitelist check first (subdomain match, like blacklist)
        for allowed in URL_WHITELIST_HOSTS:
            if hostname == allowed or hostname.endswith("." + allowed):
                return False, ""

        for blocked in URL_BLACKLIST_HOSTS:
            if hostname == blocked or hostname.endswith("." + blocked):
                reason = f"hostname:{blocked}"
                self._blacklist_hits[reason] = self._blacklist_hits.get(reason, 0) + 1
                return True, reason

        for pattern in URL_BLACKLIST_PATTERNS:
            if pattern in path:
                reason = f"pattern:{pattern}"
                self._blacklist_hits[reason] = self._blacklist_hits.get(reason, 0) + 1
                return True, reason

        return False, ""

    def _is_single_article_url(self, url: str) -> bool:
        """Detect URLs that point to a single article/entry, not a list page.

        The HTML fetcher needs *list/channel* pages (blog index, news section)
        to discover multiple article links. Single-article landing pages and
        encyclopedia entries yield zero follow-up articles and end up as
        permanently failing sources. This heuristic filters them at discovery
        time so they never enter the source table.

        Whitelisted hosts (major brands / trust roots) are exempt: their
        ``/article/123`` paths may legitimately be a content hub.

        Args:
            url: URL string (already normalized lowercase).

        Returns:
            True if the URL looks like a single article / wiki entry.
        """
        if not url:
            return False
        try:
            parsed = urlparse(url)
        except ValueError:
            return False
        hostname = (parsed.hostname or "").lower()
        path = parsed.path or ""

        # Exempt whitelisted hosts (same logic as _is_blacklisted).
        for allowed in URL_WHITELIST_HOSTS:
            if hostname == allowed or hostname.endswith("." + allowed):
                return False

        # Encyclopedia / wiki entries (baike.baidu.com/item/...) — not news feeds.
        if "/item/" in path:
            return True

        # Date-stamped single articles: /2026/0715/..., /2025-02/..., /t20241230_...
        import re as _re
        date_patterns = [
            r"/\d{4}/\d{2,4}/",      # /2026/0715/
            r"/\d{4}-\d{2}-?\d{0,2}/",  # /2025-02/ or /2025-02-13/
            r"/t\d{6,}",               # /t20241230_
            r"/content_\d{6,}",        # /content_37849345
            r"/info/\d+/\d+",         # /info/1069/15564
            r"/art/\d{4}/",            # /art/2026/
            r"/(art_)?[a-z0-9]{6,}\.(html|shtml|htm)$",  # /xxx12345.html
            r"/showinfo\.asp", r"/qadetail", r"/pressroom/",
        ]
        return any(_re.search(pat, path) for pat in date_patterns)

    async def discover(
        self,
        keywords: list[str] | None = None,
        queries: list[str] | None = None,
        site_filter: str | None = None,
        limit: int | None = None,
        discovered_by_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        Discover sources using keyless HTML search queries.

        Uses domain-relevant queries (e.g. "智慧建筑 行业", "PropTech news")
        to find industry content sources. The strategy is not looking for
        RSS feeds directly — that's handled by other strategies. Instead,
        it finds relevant websites that can later be validated for RSS feeds.

        Args:
            keywords: Keywords to build queries from
            queries: Pre-built search queries
            site_filter: Optional site: filter
            limit: Optional limit on discoveries to return
            discovered_by_id: Optional user ID who initiated discovery

        Returns:
            List of discovery dictionaries
        """
        if not keywords and not queries:
            logger.warning("No keywords or queries provided for search discovery")
            return []

        # Build queries
        if queries is None:
            queries = self._build_queries(keywords or [], site_filter)

        discoveries: list[dict[str, Any]] = []

        for query in queries:
            if limit and len(discoveries) >= limit:
                break

            # Check rate limit
            if not self.check_rate_limit():
                logger.warning("Rate limit reached for search API")
                break

            # Run web search (sync chain — quick HTML scrape)
            # N7: 用 to_thread 把同步 requests 链丢进线程池。单个查询最多可
            # 阻塞 30s×多后端 + 每结果一次重定向解析 —— 直接在事件循环里跑
            # 会把同进程所有 async 任务 (DB、其他抓取) 全部卡停。
            try:
                remaining = (limit - len(discoveries)) if limit else self._results_per_query
                results = await asyncio.to_thread(
                    self._search_web,
                    query=query,
                    num_results=remaining,
                )
            except Exception as e:
                logger.warning(f"Search failed for '{query}': {e}")
                results = []

            # Process search results
            for result in results:
                if limit and len(discoveries) >= limit:
                    break

                # Skip if already discovered
                normalized_url = self._normalize_url(result.url)
                if normalized_url in self._discovered_urls:
                    continue

                # Check database for existing discovery
                existing = await self._session.execute(
                    select(SourceDiscovery).where(SourceDiscovery.url == normalized_url)
                )
                sd = existing.scalar_one_or_none()
                if sd:
                    self._discovered_urls.add(normalized_url)
                    continue

                self._discovered_urls.add(normalized_url)

                # Create discovery record
                discovery_data = {
                    "url": normalized_url,
                    "title": result.title,
                    "description": result.description,
                    "discovery_method": "search_supplement",
                    "discovered_by_id": discovered_by_id,
                    "discovery_source": "search_supplement",
                    "fetch_strategy": "web_scrape",
                    "source_type": "web",
                    # 溯源信息放在 "discovery_metadata" 里。discoverer 的翻译层
                    # 两个键都认(见 _extract_discovery_metadata), 以前只认
                    # "metadata", 于是这段 query/rank 被静默丢弃。
                    "discovery_metadata": {
                        "query": result.query,
                        "rank": result.rank,
                        "source": result.metadata.get("backend", "search"),
                        **result.metadata,
                    },
                    # 搜索结果的置信度天然低: 只知道"搜到了", 还没验证过
                    # 页面本身的质量与主题匹配度。真正的分数由
                    # validate_sources_task 补齐。
                    "confidence": 0.4,
                    "quality_estimate": None,
                    "is_validated": False,
                    # last_checked 列为 TIMESTAMP WITHOUT TIME ZONE，写 naive UTC
                    "last_checked": datetime.now(UTC).replace(tzinfo=None),
                }

                discoveries.append(discovery_data)
                logger.info(f"Created discovery from search: {normalized_url}")

        return discoveries

    # ------------------------------------------------------------------
    # Backend chain orchestration
    # ------------------------------------------------------------------

    def _search_web(
        self,
        query: str,
        num_results: int = 10,
    ) -> list[SearchResult]:
        """Run one query through the backend chain and return filtered results.

        Backends are tried in :data:`SEARCH_BACKENDS` order, skipping backends
        marked dead earlier in this instance. The first backend yielding at
        least one raw result wins; its results pass through the discovery-time
        blacklist / single-article filter (:meth:`_filter_results`).

        Failure handling: a backend that raises ``requests.RequestException``
        (network/HTTP error) or parses a SERP to zero results (the captcha /
        block-page signature) records one failure. After
        :data:`BACKEND_FAILURE_THRESHOLD` consecutive failures the backend is
        marked dead for this instance and skipped. Any success resets the
        failure counter.

        Args:
            query: Search query string
            num_results: Number of results to return

        Returns:
            Filtered list of SearchResult objects (possibly empty).
        """
        self._queries_today += 1

        for backend in [b for b in self.SEARCH_BACKENDS if b not in self._dead_backends]:
            searcher = self._backend_searcher(backend)
            if searcher is None:
                logger.error(f"Unknown search backend '{backend}' in SEARCH_BACKENDS")
                continue

            try:
                raw_results = searcher(query, num_results)
            except requests.RequestException as e:
                logger.warning(f"Search backend '{backend}' request failed for '{query}': {e}")
                self._record_backend_failure(backend)
                continue
            except Exception as e:
                # Parser bug — log and let the next backend serve this query.
                logger.error(f"Search backend '{backend}' error for '{query}': {e}")
                self._record_backend_failure(backend)
                continue

            if not raw_results:
                self._record_backend_failure(backend)
                continue

            self._record_backend_success(backend)
            results = self._filter_results(raw_results, query)[:num_results]
            logger.info(
                f"Search backend '{backend}' for '{query}' returned {len(results)} results"
                f" (blacklist_hits so far: {sum(self._blacklist_hits.values())})"
            )
            return results

        logger.warning(f"All search backends failed or exhausted for '{query}'")
        return []

    def _backend_searcher(self, backend: str) -> Callable[[str, int], list[SearchResult]] | None:
        """Resolve a backend name to its bound search method.

        Built fresh at call time (not cached in ``__init__``) so that
        ``patch.object(strategy, "_search_bing")`` and friends keep working.
        """
        searchers: dict[str, Callable[[str, int], list[SearchResult]]] = {
            "bing": self._search_bing,
            "sogou": self._search_sogou,
            "so360": self._search_so360,
        }
        return searchers.get(backend)

    def _record_backend_failure(self, backend: str) -> None:
        """Record one failure; mark the backend dead past the threshold."""
        count = self._backend_failures.get(backend, 0) + 1
        self._backend_failures[backend] = count
        if count >= self.BACKEND_FAILURE_THRESHOLD and backend not in self._dead_backends:
            self._dead_backends.add(backend)
            logger.warning(
                f"Search backend '{backend}' marked dead for this instance after "
                f"{count} consecutive failures"
            )

    def _record_backend_success(self, backend: str) -> None:
        """Record a success (resets the consecutive failure counter)."""
        self._backend_failures[backend] = 0

    def _filter_results(
        self,
        results: list[SearchResult],
        query: str,
    ) -> list[SearchResult]:
        """Apply the discovery-time gates shared by all backends.

        In order: hostname/pattern blacklist (with hit counter), then the
        single-article/encyclopedia-entry heuristic. Kept here — not inside
        the backend parsers — so backend liveness is judged on raw parse
        results, never on how many URLs our own filters happened to eat.
        """
        kept: list[SearchResult] = []
        for result in results:
            is_blocked, reason = self._is_blacklisted(result.url)
            if is_blocked:
                logger.info(
                    f"Blacklisted discovery result: reason={reason} url={result.url} query='{query}'"
                )
                continue

            # Skip single-article / encyclopedia landing pages: the HTML
            # fetcher needs list/channel pages to harvest multiple articles.
            # See MEMORY: "source URL must be a list/blog index, not a single
            # article URL". These were the root cause of 34 suspended sources.
            if self._is_single_article_url(result.url):
                logger.info(
                    f"Skip single-article URL (not a list page): {result.url} query='{query}'"
                )
                continue

            kept.append(result)
        return kept

    def _http_headers(self) -> dict[str, str]:
        """Standard headers for all keyless search HTTP calls."""
        return {
            "User-Agent": self.USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }

    # ------------------------------------------------------------------
    # Backend 1: Bing (primary — real URLs directly in the SERP)
    # ------------------------------------------------------------------

    def _search_bing(
        self,
        query: str,
        num_results: int = 10,
    ) -> list[SearchResult]:
        """Search Bing China and parse ``<li class="b_algo">`` result blocks.

        Bing SERPs (verified 2026-11-01, ``scripts/_probe_search_backends.py``)
        carry real target URLs either as plain hrefs or as
        ``bing.com/ck/a?...&u=a1<base64url>`` tracking wrappers; both are
        handled by :meth:`_resolve_bing_url`. Result titles live in
        ``<h2><a>``; snippets in the first ``<p>`` of the block.

        Args:
            query: Search query string
            num_results: Number of results to return

        Returns:
            List of SearchResult objects (engine-internal results dropped).
        """
        resp = requests.get(
            self.BING_SEARCH_URL,
            params={"q": query, "count": str(min(max(num_results, 1), 15))},
            headers=self._http_headers(),
            timeout=self.REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        html = resp.text

        results: list[SearchResult] = []
        for block_match in re.finditer(r'<li[^>]*class="b_algo[^"]*".*?</li>', html, re.DOTALL):
            if len(results) >= num_results:
                break
            block = block_match.group(0)

            link = re.search(
                r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
                block,
                re.DOTALL,
            )
            if not link:
                continue

            real_url = self._resolve_bing_url(link.group(1).replace("&amp;", "&"))
            if not real_url or _is_engine_host(real_url):
                continue

            title = re.sub(r"<[^>]+>", "", link.group(2)).strip() or real_url
            snippet = ""
            snippet_match = re.search(r"<p[^>]*>(.*?)</p>", block, re.DOTALL)
            if snippet_match:
                snippet = re.sub(r"<[^>]+>", "", snippet_match.group(1)).strip()

            results.append(
                SearchResult(
                    url=real_url,
                    title=title,
                    description=snippet or title,
                    query=query,
                    rank=len(results) + 1,
                    metadata={"backend": "bing"},
                )
            )

        if not results:
            logger.warning(
                f"Bing SERP parsed 0 results for '{query}' (html_bytes={len(html)})"
            )
        return results

    def _resolve_bing_url(self, url: str) -> str:
        """Resolve a Bing tracking URL to its real target.

        Plain hrefs pass through unchanged. ``bing.com/ck/a?...&u=a1<payload>``
        wrappers are decoded: strip the ``a1`` prefix and base64url-decode the
        remainder. Anything else (e.g. internal bing.com URLs without ``u=``)
        also passes through — the parser drops engine-internal hosts separately.

        Args:
            url: Raw href from a Bing SERP.

        Returns:
            The real target URL, or the input unchanged when decoding is not
            applicable / fails.
        """
        try:
            parsed = urlparse(url)
        except ValueError:
            return url
        hostname = (parsed.hostname or "").lower()
        if not (hostname == "bing.com" or hostname.endswith(".bing.com")):
            return url
        u_values = parse_qs(parsed.query).get("u", [""])
        u = u_values[0] if u_values else ""
        if not u.startswith("a1"):
            return url
        payload = u[2:]
        payload += "=" * (-len(payload) % 4)
        try:
            decoded = base64.urlsafe_b64decode(payload).decode("utf-8", "replace")
        except Exception:
            return url
        # Garbage payloads can decode to empty/non-URL strings — keep the
        # original (the parser drops engine-internal leftovers anyway).
        return decoded if decoded.startswith(("http://", "https://")) else url

    # ------------------------------------------------------------------
    # Backends 2 & 3: Sogou / 360 (fallbacks — redirect-wrapped URLs)
    # ------------------------------------------------------------------

    def _search_sogou(
        self,
        query: str,
        num_results: int = 10,
    ) -> list[SearchResult]:
        """Search Sogou (fallback backend).

        Organic results hide the real URL behind ``/link?url=...`` redirects.
        See :meth:`_parse_redirect_engine_results` for the shared parsing and
        resolution logic.
        """
        resp = requests.get(
            self.SOGOU_SEARCH_URL,
            params={"query": query},
            headers=self._http_headers(),
            timeout=self.REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        return self._parse_redirect_engine_results(
            resp.text, query, num_results, backend="sogou"
        )

    def _search_so360(
        self,
        query: str,
        num_results: int = 10,
    ) -> list[SearchResult]:
        """Search 360 (so.com, last-resort backend).

        Same redirect scheme as Sogou via ``/link?m=...``; shares the parsing
        and resolution logic.
        """
        resp = requests.get(
            self.SO360_SEARCH_URL,
            params={"q": query},
            headers=self._http_headers(),
            timeout=self.REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        return self._parse_redirect_engine_results(
            resp.text, query, num_results, backend="so360"
        )

    def _parse_redirect_engine_results(
        self,
        html: str,
        query: str,
        num_results: int,
        backend: str,
    ) -> list[SearchResult]:
        """Parse a Sogou/360 SERP whose real URLs hide behind redirect endpoints.

        Both engines wrap every organic result in a redirect that resolves to
        the real URL via one extra small GET per result — either an HTTP 302
        chain or a ~220–290 byte JS/meta page containing the real URL in plain
        text (verified 2026-11-01, ``scripts/_probe_redirect_body.py``). Results
        whose redirect cannot be resolved are skipped.

        Args:
            html: Raw SERP HTML.
            query: Search query string (for provenance).
            num_results: Number of results to return.
            backend: Backend name for metadata ("sogou" or "so360").

        Returns:
            List of SearchResult objects (engine-internal results dropped).
        """
        results: list[SearchResult] = []
        for link in re.finditer(
            r'<h3[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.DOTALL
        ):
            if len(results) >= num_results:
                break

            href = link.group(1).replace("&amp;", "&")
            real_url = self._resolve_engine_redirect(href)
            if not real_url or _is_engine_host(real_url):
                continue

            title = re.sub(r"<[^>]+>", "", link.group(2)).strip() or real_url
            results.append(
                SearchResult(
                    url=real_url,
                    title=title,
                    description=title,
                    query=query,
                    rank=len(results) + 1,
                    metadata={"backend": backend},
                )
            )

        if not results:
            logger.warning(
                f"{backend} SERP parsed 0 results for '{query}' (html_bytes={len(html)})"
            )
        return results

    def _resolve_engine_redirect(self, href: str) -> str | None:
        """Resolve a Sogou/360 redirect href to the real target URL.

        Args:
            href: Raw href from the SERP — either absolute
                (``https://www.so.com/link?m=...``) or engine-relative
                (``/link?url=...``).

        Returns:
            The real target URL, or ``None`` when the href is unusable or the
            redirect cannot be resolved.
        """
        if href.startswith("http"):
            # Direct off-engine URLs need no resolution at all.
            return href if not _is_engine_host(href) else self._resolve_redirect_page(href)
        if href.startswith("/link?url="):
            return self._resolve_redirect_page(f"https://www.sogou.com{href}")
        if href.startswith("/link?m="):
            return self._resolve_redirect_page(f"https://www.so.com{href}")
        return None

    def _resolve_redirect_page(self, url: str) -> str | None:
        """Follow an engine redirect endpoint and extract the real target URL.

        Two resolution modes (both observed in the wild):

        1. A 302/303 redirect chain — ``requests`` follows it, and the final
           URL is off-engine, so return it directly.
        2. A 200 page (~220–290 bytes) containing the target in plain text:
           ``window.location.replace("REAL_URL")`` or a ``noscript`` meta
           refresh (``content="0;URL='REAL_URL'"``) — extract via regex.

        Args:
            url: Absolute redirect endpoint URL.

        Returns:
            The real target URL, or ``None`` when resolution fails.
        """
        current_url = url
        try:
            for redirect_count in range(6):
                validate_outbound_url_sync(current_url)
                resp = requests.get(
                    current_url,
                    headers=self._http_headers(),
                    timeout=self.REDIRECT_RESOLVE_TIMEOUT,
                    allow_redirects=False,
                )
                if resp.status_code not in (301, 302, 303, 307, 308):
                    break
                if redirect_count >= 5:
                    return None
                location = resp.headers.get("location")
                if not location:
                    return None
                current_url = urljoin(current_url, location)
                if not _is_engine_host(current_url):
                    validate_outbound_url_sync(current_url)
                    return current_url
            else:
                return None

            final_url = str(resp.url or "")
            if final_url and not _is_engine_host(final_url):
                validate_outbound_url_sync(final_url)
                return final_url

            match = re.search(r'window\.location\.replace\("([^"]+)"\)', resp.text)
            if match:
                target = match.group(1)
                validate_outbound_url_sync(target)
                return target
            match = re.search(r"URL='([^']+)'", resp.text, re.IGNORECASE)
            if match:
                target = match.group(1)
                validate_outbound_url_sync(target)
                return target
            return None
        except (requests.RequestException, ValueError) as e:
            logger.info(f"Redirect resolve failed for {url[:120]}: {e}")
            return None

    # ------------------------------------------------------------------
    # Rate limiting / lifecycle / query building
    # ------------------------------------------------------------------

    def check_rate_limit(self) -> bool:
        """
        Check if rate limit allows for more queries.

        Returns:
            True if queries can be made
        """
        self._check_daily_reset()
        return self._queries_today < self._daily_limit

    def close(self) -> None:
        """Close HTTP client (no persistent client; nothing to close)."""
        logger.debug("SearchSupplementStrategy closed (no persistent client)")

    def _build_queries(
        self,
        keywords: list[str],
        site_filter: str | None = None,
    ) -> list[str]:
        """
        Build search queries from keywords, focused on domain-relevant sources.

        Unlike rss_directory (which searches known RSS directories), this
        strategy searches for domain-relevant content. The goal is to discover
        industry sites, tech blogs, and news platforms — not to find RSS feeds
        directly. RSS discovery is handled by other strategies.

        Queries are locale-aware: Chinese keywords get Chinese patterns,
        English/numeric keywords get English patterns.

        Args:
            keywords: Keywords to build from
            site_filter: Optional site: filter

        Returns:
            List of query strings
        """
        queries: list[str] = []

        # Patterns for Chinese keywords — find industry content sites
        cn_patterns = [
            "{keyword}",
            "{keyword} 最新",
            "{keyword} 资讯",
            "{keyword} 行业",
            "{keyword} 解决方案",
            "{keyword} 平台",
        ]

        # Patterns for English/numeric keywords
        en_patterns = [
            "{keyword}",
            "{keyword} latest",
            "{keyword} news",
            "{keyword} industry",
            "{keyword} solutions",
            "{keyword} platform",
            "{keyword} blog",
        ]

        def _is_chinese(kw: str) -> bool:
            """Check if keyword is primarily Chinese."""
            cn_chars = sum(1 for c in kw if '\u4e00' <= c <= '\u9fff')
            return cn_chars >= len(kw) * 0.5

        for keyword in keywords:
            patterns = cn_patterns if _is_chinese(keyword) else en_patterns

            for pattern in patterns:
                query = pattern.format(keyword=keyword)
                if site_filter:
                    query = f"site:{site_filter} {query}"
                queries.append(query)

        return queries

    def _check_daily_reset(self) -> None:
        """Check and reset daily counters if needed."""
        now = datetime.now(UTC)
        if now > self._reset_time + timedelta(days=1):
            self._queries_today = 0
            self._reset_time = now.replace(hour=0, minute=0, second=0, microsecond=0)
            logger.info("Reset daily search query counter")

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

        if url.endswith("/"):
            url = url[:-1]

        return url


__all__ = ["SearchSupplementStrategy", "SearchResult"]
