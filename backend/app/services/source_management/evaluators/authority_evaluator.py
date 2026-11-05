"""
Authority evaluator for information sources.

Evaluates the authority/reliability of a source based on:
- Domain age (older domains tend to be more established) — RDAP 真实查询
- HTTPS usage (indicates proper security setup) — URL scheme 检查
- Author/about pages (indicates legitimate publication) — httpx 真实探测
- Seed whitelist (trusted sources) — 域名白名单查表
- Structured data (Schema.org presence) — JSON-LD 真实解析

P0 #4 修复 (2026-06-30):
- 域名年龄: 旧版按 TLD 启发式猜 10 年/2 年 → 新版 RDAP HTTP 查询真实注册日期
- 作者/关于页: 旧版只查社交域名黑名单 → 新版 httpx 真实探测 /author /about
- schema.org: 旧版按域名白名单返固定分 → 新版 bs4 解析 application/ld+json

注意: 不装 python-whois — Windows socket 端口 43 经常被 ISP 屏蔽超时,
RDAP (RFC 7480-7485) 是 IETF 推荐的 WHOIS 替代协议, 走 443, 跨平台稳。
"""

import json
import re
from datetime import UTC, datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.http_headers import browser_headers
from app.core.ssrf import ssrf_guarded_client
from app.models.source import Source
from app.utils.logger import get_logger

logger = get_logger(__name__)


# Trusted seed sources whitelist
# - 16 international trusted media + universities (original)
# - 11 China domain roots (Phase 1, 2026-07-01: keep list, 10 brands)
#   autodesk.com, mohurd.gov.cn, szu.edu.cn, iot-cas.com, home-touch.cn,
#   ugreen.cn, berkeley.edu, glodon.com, tsinghua.edu.cn, pwc.co.uk, hezhihulian.com
SEED_WHITELIST = {
    # International (original)
    "techcrunch.com",
    "wired.com",
    "arstechnica.com",
    "theverge.com",
    "nytimes.com",
    "washingtonpost.com",
    "bbc.com",
    "reuters.com",
    "apnews.com",
    "nature.com",
    "science.org",
    "ieee.org",
    "acm.org",
    "stanford.edu",
    "mit.edu",
    "harvard.edu",
    # China 10 brands (Phase 1, 2026-07-01)
    "autodesk.com",
    "mohurd.gov.cn",
    "szu.edu.cn",
    "iot-cas.com",
    "home-touch.cn",
    "ugreen.cn",
    "berkeley.edu",
    "glodon.com",
    "tsinghua.edu.cn",
    "pwc.co.uk",
    "hezhihulian.com",
}

# Aggregate/republishing patterns
AGGREGATE_PATTERNS = [
    r"aggregat",
    r"syndicat",
    r"republish",
    r"content\ssize\s*partner",
    r"sponsored\scontent",
]


class AuthorityEvaluator:
    """
    Evaluates source authority based on multiple signals.

    Authority score is calculated as:
    - Domain age (0-0.3 points): min(age_years / 20, 0.3)
    - HTTPS (0-0.2 points): if uses HTTPS
    - Author/about pages (0-0.2 points): 0.1 each
    - Seed whitelist (0-0.2 points): if in trusted list
    - Structured data (0-0.1 points): based on Schema.org presence
    """

    def __init__(self, db_session: AsyncSession) -> None:
        """
        Initialize the authority evaluator.

        Args:
            db_session: Async database session
        """
        self.session = db_session
        self._logger = logger
        self._http_client: httpx.AsyncClient | None = None

    async def _get_http_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._http_client is None:
            # SSRF 守卫: 探测目标域名来自抓取内容, 请求前必须过黑名单
            self._http_client = ssrf_guarded_client(
                timeout=10.0,
                follow_redirects=True,
                headers=browser_headers(),
            )
        return self._http_client

    async def close(self) -> None:
        """Close HTTP client if open."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None

    async def calculate_authority_score(self, source: Source) -> float:
        """
        Calculate authority score for a source.

        Args:
            source: Source instance

        Returns:
            Authority score between 0 and 1
        """
        scores: dict[str, float] = {}

        # Domain age score
        domain_age = await self.get_domain_age(source.url)
        scores["domain_age"] = min(domain_age / 20.0, 0.3)

        # HTTPS score
        scores["https"] = 0.2 if self.check_https(source.url) else 0.0

        # Author and about page scores
        has_author = await self.check_author_page(source.url)
        has_about = await self.check_about_page(source.url)
        scores["author_about"] = (0.1 if has_author else 0.0) + (
            0.1 if has_about else 0.0
        )

        # Seed whitelist score
        scores["seed_whitelist"] = await self.check_seed_whitelist(source.url)

        # Structured data score
        scores["structured_data"] = await self.check_schema_org(source.url)

        # Aggregate all scores
        total = sum(scores.values())

        self._logger.debug(f"Authority scores for {source.name}: {scores}")

        return round(total, 4)

    def extract_domain(self, url: str) -> str:
        """
        Extract domain from URL.

        Args:
            url: Full URL

        Returns:
            Domain name
        """
        try:
            from urllib.parse import urlparse

            parsed = urlparse(url)
            return parsed.netloc.lower().replace("www.", "")
        except Exception:
            return ""

    async def get_domain_age(self, url: str) -> float:
        """
        Get domain age in years by RDAP (Registration Data Access Protocol).

        旧版按 TLD 启发式猜 10 年/2 年 (假实现)。新版走 IETF 2015 推荐的
        RDAP 协议 (HTTP/JSON, 端口 443, 跨平台)。rdap.org 是 IANA 引导服务,
        自动 302 跳到正确 TLD RDAP 端点。

        降级: 域名不在 RDAP 引导 (如 .edu / 部分 ccTLD)、网络超时、解析失败
        都返回 1.0 + warning log, 不抛异常 (必须保持 evaluator 空安全)。

        Args:
            url: Source URL

        Returns:
            Domain age in years (0.0 - ∞)
        """
        domain = self.extract_domain(url)
        if not domain:
            return 1.0

        # 进程内缓存（实例级，batch 多次调用复用）
        if not hasattr(self, "_domain_age_cache"):
            self._domain_age_cache: dict[str, float] = {}
        if domain in self._domain_age_cache:
            return self._domain_age_cache[domain]

        try:
            client = await self._get_http_client()
            resp = await client.get(
                f"https://rdap.org/domain/{domain}",
                timeout=5.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                reg_date_str = next(
                    (
                        e.get("eventDate")
                        for e in data.get("events", [])
                        if e.get("eventAction") == "registration"
                    ),
                    None,
                )
                if reg_date_str:
                    # RDAP 返回 ISO 8601 (e.g. "2005-06-10T22:56:20Z")
                    created = datetime.fromisoformat(
                        reg_date_str.replace("Z", "+00:00")
                    )
                    now = datetime.now(created.tzinfo)
                    age_years = max(0.0, (now - created).days / 365.25)
                    self._domain_age_cache[domain] = age_years
                    return age_years
            elif resp.status_code in (404, 422):
                # rdap.org 不支持该 TLD 引导 (.edu / 部分 ccTLD)
                self._logger.debug(
                    f"RDAP bootstrap miss for {domain} (status={resp.status_code}), using default"
                )
        except (httpx.HTTPError, ValueError, KeyError) as e:
            self._logger.warning(f"RDAP lookup failed for {domain}: {e}")
        except Exception as e:
            # 必须保持 evaluator 空安全 (design intent: never raise).
            # 早期版本只捕 (HTTPError, ValueError, KeyError), 任意其它异常
            # (如缓存写入 RuntimeError / RDAP payload 结构异常) 会穿透,
            # 导致整个 authority 评估链路中断。扩大为兜底捕获以兑现
            # "降级返回 1.0 + 不缓存" 的契约。
            self._logger.warning(
                f"RDAP lookup unexpected error for {domain}: {e}", exc_info=True
            )

        # 降级默认 1 年 + 不缓存 (下次可重试)
        return 1.0

    def check_https(self, url: str) -> bool:
        """
        Check if URL uses HTTPS.

        Args:
            url: URL to check

        Returns:
            True if using HTTPS
        """
        return url.startswith("https://")

    async def _probe_pages(self, url: str) -> tuple[bool, bool]:
        """
        真实探测 /author 和 /about 两个常见页面是否可达 (2xx 算存在)。

        旧版只查社交域名黑名单, 无法区分正规站点 vs 临时博客。
        新版走 httpx GET, 5s 超时, 共享一次探测的缓存。

        Args:
            url: Source URL

        Returns:
            (has_author, has_about) 元组
        """
        domain = self.extract_domain(url)
        if not domain:
            return False, False

        # 社交平台无传统 /author /about 页, 直接 False 跳过 HTTP
        social_blacklist = {
            "twitter.com", "x.com", "facebook.com", "instagram.com",
            "youtube.com", "tiktok.com", "linkedin.com", "reddit.com",
        }
        if domain in social_blacklist:
            return False, False

        # 实例级缓存 (同域名复用一次探测结果)
        if not hasattr(self, "_page_check_cache"):
            self._page_check_cache: dict[str, tuple[bool, bool]] = {}
        if domain in self._page_check_cache:
            return self._page_check_cache[domain]

        base = f"https://{domain}"
        has_author = False
        has_about = False
        try:
            client = await self._get_http_client()
            for path, holder_var in (("/author", "author"), ("/about", "about")):
                try:
                    r = await client.get(f"{base}{path}", timeout=5.0)
                    ok = 200 <= r.status_code < 300
                    if holder_var == "author":
                        has_author = ok
                    else:
                        has_about = ok
                except httpx.HTTPError as e:
                    self._logger.debug(
                        f"{path} probe failed for {domain}: {e}"
                    )
        except Exception as e:
            # _get_http_client 自身的兜底 (理论上不该抛)
            self._logger.warning(f"page probe session failed for {domain}: {e}")

        self._page_check_cache[domain] = (has_author, has_about)
        return has_author, has_about

    async def check_author_page(self, url: str) -> bool:
        """
        Check if source has an /author page (真实 HTTP 探测).

        Args:
            url: Source URL

        Returns:
            True if /author 返回 2xx
        """
        has_author, _ = await self._probe_pages(url)
        return has_author

    async def check_about_page(self, url: str) -> bool:
        """
        Check if source has an /about page (真实 HTTP 探测).

        Args:
            url: Source URL

        Returns:
            True if /about 返回 2xx
        """
        _, has_about = await self._probe_pages(url)
        return has_about

    async def check_seed_whitelist(self, url: str) -> float:
        """
        Check if domain is in the trusted seed whitelist.

        Args:
            url: Source URL

        Returns:
            0.2 if in whitelist, 0.0 otherwise
        """
        domain = self.extract_domain(url)

        # Check exact match
        if domain in SEED_WHITELIST:
            return 0.2

        # Check subdomain match
        for whitelisted in SEED_WHITELIST:
            if domain.endswith(f".{whitelisted}"):
                return 0.2

        return 0.0

    async def check_schema_org(self, url: str) -> float:
        """
        Check if source uses structured data (Schema.org JSON-LD).

        旧版按域名白名单返固定分 (heuristic, 假)。新版拉首页 HTML, 用 bs4
        提取 <script type="application/ld+json">, 解析 JSON payload 找
        @type 命中以下类型之一给 0.1, 否则 0.0。

        命中类型 (5 类核心):
        - NewsArticle / Article / Report / ScholarlyArticle (内容类)
        - Organization / NewsMediaOrganization / WebSite / Person (实体类)

        降级: 抓不到首页 / 解析失败 / 无 JSON-LD 都返 0.0 + debug log。

        Args:
            url: Source URL

        Returns:
            0.1 if has meaningful schema, else 0.0
        """
        domain = self.extract_domain(url)
        if not domain:
            return 0.0

        # 实例级缓存
        if not hasattr(self, "_schema_cache"):
            self._schema_cache: dict[str, float] = {}
        if domain in self._schema_cache:
            return self._schema_cache[domain]

        target_types = {
            "NewsArticle", "Article", "Report", "ScholarlyArticle",
            "Organization", "NewsMediaOrganization", "WebSite", "Person",
        }
        score = 0.0
        try:
            client = await self._get_http_client()
            resp = await client.get(f"https://{domain}/", timeout=8.0)
            if 200 <= resp.status_code < 300:
                soup = BeautifulSoup(resp.text, "html.parser")
                for tag in soup.find_all(
                    "script", attrs={"type": "application/ld+json"}
                ):
                    raw = tag.string or tag.get_text() or ""
                    if not raw.strip():
                        continue
                    try:
                        payload = json.loads(raw)
                    except (ValueError, TypeError):
                        continue
                    types_found = self._extract_jsonld_types(payload)
                    if types_found & target_types:
                        score = 0.1
                        break
        except httpx.HTTPError as e:
            self._logger.debug(f"schema.org fetch failed for {domain}: {e}")
        except Exception as e:
            # bs4 / 其他意外 — 仍保持 evaluator 不崩
            self._logger.warning(f"schema.org parse error for {domain}: {e}")

        self._schema_cache[domain] = score
        return score

    @staticmethod
    def _extract_jsonld_types(payload: Any) -> set[str]:
        """
        递归提取 JSON-LD payload 里所有 @type 字符串。

        JSON-LD 的 @type 可以是 str / list[str] / dict, 还可以通过
        @graph 嵌套数组, 所以必须递归。

        Args:
            payload: 解析后的 JSON-LD dict / list / scalar

        Returns:
            所有 @type 的 set
        """
        types: set[str] = set()
        if isinstance(payload, dict):
            t = payload.get("@type")
            if isinstance(t, str):
                types.add(t)
            elif isinstance(t, list):
                types.update(x for x in t if isinstance(x, str))
            for v in payload.values():
                types.update(AuthorityEvaluator._extract_jsonld_types(v))
        elif isinstance(payload, list):
            for item in payload:
                types.update(AuthorityEvaluator._extract_jsonld_types(item))
        return types

    async def check_aggregate_patterns(self, url: str, content: str | None = None) -> bool:
        """
        Check if source shows aggregate/republishing patterns.

        Args:
            url: Source URL
            content: Optional HTML content to check

        Returns:
            True if aggregate patterns detected
        """
        domain = self.extract_domain(url)

        # Known aggregators
        known_aggregators = {
            "google news",
            "news.google.com",
            "feedspot.com",
            "alltop.com",
        }

        if domain in known_aggregators:
            return True

        if content:
            for pattern in AGGREGATE_PATTERNS:
                if re.search(pattern, content, re.IGNORECASE):
                    return True

        return False

    async def update_source_authority(
        self, source: Source, force: bool = False
    ) -> Source:
        """
        Update authority score for a source.

        Args:
            source: Source instance
            force: Force recalculation even if recently calculated

        Returns:
            Updated Source instance
        """
        # Check if recently updated (cache for 7 days)
        if not force and source.authority_confidence and source.updated_at:
            # updated_at 是 timestamptz 列, asyncpg 读回 aware datetime;
            # naive 值(测试桩/历史对象)按 UTC 归一, 避免 TypeError。
            updated_at = source.updated_at
            if updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=UTC)
            days_since_update = (datetime.now(UTC) - updated_at).days
            if days_since_update < 7:
                return source

        # Calculate new score
        score = await self.calculate_authority_score(source)

        # Update source
        source.authority_score = score * 100  # Convert to 0-100
        source.authority_samples += 1
        source.authority_confidence = min(
            0.5 + (source.authority_samples * 0.05), 0.95
        )

        return source

    async def batch_update_authority(
        self, sources: list[Source], force: bool = False
    ) -> dict[str, Any]:
        """
        Batch update authority scores for multiple sources.

        Args:
            sources: List of Source instances
            force: Force recalculation

        Returns:
            Statistics dictionary
        """
        stats = {"total": len(sources), "updated": 0, "skipped": 0, "errors": 0}

        for source in sources:
            try:
                old_score = source.authority_score
                updated = await self.update_source_authority(source, force=force)

                if updated.authority_score != old_score:
                    stats["updated"] += 1
                else:
                    stats["skipped"] += 1

            except Exception as e:
                self._logger.error(f"Error updating authority for source {source.id}: {e}")
                stats["errors"] += 1

        return stats
