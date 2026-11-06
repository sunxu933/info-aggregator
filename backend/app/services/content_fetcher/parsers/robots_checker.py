"""
RobotsChecker — async robots.txt compliance wrapper.

Uses urllib.robotparser with httpx-based async fetching and
per-domain caching. Supports can_fetch check and Crawl-Delay
extraction as required by RFC 9309 (Robots Exclusion Protocol).

Usage:
    checker = RobotsChecker()
    if await checker.can_fetch("https://example.com/article/123"):
        delay = await checker.get_crawl_delay("https://example.com")
        ...
    else:
        logger.warning("Blocked by robots.txt: https://example.com/article/123")
"""

import logging
import urllib.robotparser
from typing import cast
from urllib.parse import urlparse

import httpx

from app.core.ssrf import ssrf_guarded_client

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
ROBOTS_TXT_CACHE_TTL = 3600  # 1 hour cache per domain
# A14: _cache 以域名为键只增不减，长跑进程随抓取域名数无界增长。
# 命中时顺带清理过期项；总量超上限再删最旧的一批。
ROBOTS_TXT_CACHE_MAX_ENTRIES = 1000


class RobotsChecker:
    """
    Async robots.txt checker with per-domain caching.

    Attributes:
        user_agent: User-Agent string to match against robots.txt rules
        cache: Dict mapping domain -> (RobotFileParser, fetch_time)
    """

    def __init__(self, user_agent: str = DEFAULT_USER_AGENT) -> None:
        self.user_agent = user_agent
        self._cache: dict[str, tuple[urllib.robotparser.RobotFileParser, float]] = {}
        self._http_client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Lazy-init shared httpx client."""
        if self._http_client is None:
            # SSRF 守卫: robots.txt 与页面同源, 跳发链逐跳校验
            self._http_client = ssrf_guarded_client(
                timeout=10.0,
                follow_redirects=True,
                headers={"User-Agent": self.user_agent},
            )
        return self._http_client

    def _extract_domain(self, url: str) -> str:
        """Extract netloc (domain) from URL; return empty if invalid."""
        parsed = urlparse(url)
        return parsed.netloc.lower()

    async def can_fetch(self, url: str) -> bool:
        """
        Check whether the given URL is allowed by robots.txt.

        Args:
            url: Fully qualified URL to check

        Returns:
            True if allowed or if robots.txt is unavailable (fail-open),
            False if explicitly disallowed.
        """
        domain = self._extract_domain(url)
        if not domain:
            return True  # No domain = no robots.txt to check

        rp = await self._get_robot_parser(domain)
        if rp is None:
            return True  # Fail-open: robots.txt not available

        return rp.can_fetch(self.user_agent, url)

    async def get_crawl_delay(self, url: str, default: float = 1.0) -> float:
        """
        Get the Crawl-Delay value from robots.txt for this domain.

        Args:
            url: URL (only domain part is used)
            default: Default delay if not specified or unavailable

        Returns:
            Crawl-Delay in seconds
        """
        domain = self._extract_domain(url)
        if not domain:
            return default

        rp = await self._get_robot_parser(domain)
        if rp is None:
            return default

        delay = rp.crawl_delay(self.user_agent)
        # urllib.robotparser 解析 Crawl-Delay 时只会产出 int/float（非数字直接
        # 跳过），typeshed 为兼容旧版本多声明了 str；cast 为恒等操作
        return cast(float, delay) if delay is not None else default

    async def _get_robot_parser(self, domain: str) -> urllib.robotparser.RobotFileParser | None:
        """
        Get or create a RobotFileParser for the given domain.

        Fetches robots.txt on first access and caches the parser.
        Subsequent calls return the cached parser (TTL = ROBOTS_TXT_CACHE_TTL).

        Args:
            domain: Domain name (e.g. "example.com")

        Returns:
            RobotFileParser instance or None if fetch failed
        """
        import time

        now = time.time()

        # A14: 顺带淘汰过期项 + 超容量最旧项，防止 _cache 无界增长
        self._evict_cache(now)

        # Check cache
        cached = self._cache.get(domain)
        if cached is not None:
            rp, fetch_time = cached
            if now - fetch_time < ROBOTS_TXT_CACHE_TTL:
                return rp

        # Fetch robots.txt
        rp = urllib.robotparser.RobotFileParser()
        robots_url = f"https://{domain}/robots.txt"

        try:
            client = await self._get_client()
            response = await client.get(robots_url)
            if response.status_code == 200:
                content = response.text
                rp.parse(content.splitlines())
                logger.debug(f"Fetched robots.txt for {domain} ({len(content)} bytes)")
            elif response.status_code == 404:
                # No robots.txt = no restrictions (empty ruleset)
                rp.parse([])
                logger.debug(f"No robots.txt for {domain} (404)")
            else:
                logger.warning(
                    f"robots.txt fetch for {domain} returned {response.status_code}"
                )
                # Fail-open: allow all
                rp.parse([])
        except httpx.TimeoutException:
            logger.warning(f"robots.txt fetch timed out for {domain}")
            rp.parse([])  # Fail-open
        except Exception as e:
            logger.warning(f"robots.txt fetch failed for {domain}: {e}")
            rp.parse([])  # Fail-open

        # Cache (even on failure: empty ruleset means allow all)
        self._cache[domain] = (rp, now)
        return rp

    def _evict_cache(self, now: float) -> None:
        """淘汰过期项；总量超限时再删最旧的一批（内存有界）。

        _cache 以域名为键只增不减。dict 保持插入序，最旧的条目排最前。
        """
        expired = [
            domain
            for domain, (_rp, fetch_time) in self._cache.items()
            if now - fetch_time >= ROBOTS_TXT_CACHE_TTL
        ]
        for domain in expired:
            self._cache.pop(domain, None)

        if len(self._cache) <= ROBOTS_TXT_CACHE_MAX_ENTRIES:
            return
        overflow = len(self._cache) - ROBOTS_TXT_CACHE_MAX_ENTRIES
        for domain in list(self._cache.keys())[:overflow]:
            self._cache.pop(domain, None)

    async def close(self) -> None:
        """Close the shared HTTP client."""
        if self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None
