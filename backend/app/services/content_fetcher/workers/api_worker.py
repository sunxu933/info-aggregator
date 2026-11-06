"""
API worker for fetching content from APIs.

Handles RESTful API calls and JSON responses.
"""

from datetime import datetime
from typing import Any

import httpx

from app.core.http_headers import browser_headers
from app.core.ssrf import ssrf_guarded_client, validate_outbound_url
from app.models.source import Source
from app.utils.logger import get_logger

from ..models import ArticleData
from ..parsers import ArticleParser

logger = get_logger(__name__)


class APIWorker:
    """
    Worker for fetching content from APIs.

    Handles API authentication, pagination, and response parsing.
    """

    DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    DEFAULT_TIMEOUT = 30
    MAX_ITEMS = 100

    # Common API response structures
    # 显式标注内层 dict 的值类型：否则各结构体的 dict 字面量类型因
    # dict 不变性 join 成 object，下游 structure["xxx_field"] 报不可索引
    RESPONSE_STRUCTURES: dict[str, dict[str, str | None]] = {
        "medium": {
            "items_path": "data",
            "title_field": "title",
            "url_field": "url",
            "published_field": "createdAt",
            "author_field": "author.name",
        },
        "dev_to": {
            "items_path": None,  # Response is array
            "title_field": "title",
            "url_field": "url",
            "published_field": "published_at",
            "author_field": "user.name",
        },
        "generic": {
            "items_path": "items",
            "title_field": "title",
            "url_field": "link",
            "published_field": "date",
            "author_field": "author",
        },
    }

    def __init__(self, article_parser: ArticleParser) -> None:
        """
        Initialize the API worker.

        Args:
            article_parser: Article parser for content extraction
        """
        self.article_parser = article_parser
        self._logger = logger

        # HTTP client
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None:
            # SSRF 守卫: API 端点来自信源配置, 跳发链逐跳校验
            self._client = ssrf_guarded_client(
                timeout=self.DEFAULT_TIMEOUT,
                headers=browser_headers({"User-Agent": self.DEFAULT_USER_AGENT}),
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        """Close HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None

    async def fetch(self, source: Source) -> list[ArticleData] | None:
        """
        Fetch articles from an API source.

        Args:
            source: Source with API configuration

        Returns:
            List of ArticleData objects; None 表示 fetch 过程发生异常
            （区别于"成功但 0 篇"的空列表，调用方据此记 FAILED 而非 PARTIAL）
        """
        if not source.url:
            self._logger.warning(f"Source {source.id} has no URL")
            return []

        try:
            # SSRF guard: API endpoints must resolve publicly.
            await validate_outbound_url(source.url)

            # Get API configuration from metadata.
            # 历史 bug: 这里读的是 source.metadata —— 那是 SQLAlchemy 声明式
            # 类级 MetaData 对象, 没有 .get(), 一调用就 AttributeError, 又被
            # 外层 except 吞成 "0 篇文章"。API 类信源因此全军覆没。
            # 与 web_worker._use_playwright 的修复同款: 读 discovery_metadata。
            api_config = (getattr(source, "discovery_metadata", None) or {}).get("api_config", {})

            # Determine API type
            api_type = api_config.get("type", "generic")

            # Fetch and parse API response
            items = await self.fetch_api_items(
                source.url,
                api_config,
            )

            if not items:
                self._logger.warning(f"No items returned from API {source.url}")
                return []

            # Convert items to ArticleData
            articles = []
            for item in items[: self.MAX_ITEMS]:
                try:
                    article = self._parse_api_item(item, source, api_type)
                    if article and article.url:
                        articles.append(article)
                except Exception as e:
                    self._logger.debug(f"Error parsing API item: {e}")
                    continue

            self._logger.info(
                f"Fetched {len(articles)} articles from API source {source.id}"
            )

            return articles

        except Exception as e:
            # A5: 异常必须返回 None（而非 []）。返回 [] 会被上游当成
            # "页面正常但没新文章"，把失败污染成健康抓取的语义。
            self._logger.error(f"Error fetching API source {source.id}: {e}")
            return None

    async def fetch_api_items(
        self,
        url: str,
        config: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """
        Fetch items from an API endpoint.

        Args:
            url: API endpoint URL
            config: API configuration

        Returns:
            List of item dictionaries
        """
        # SSRF guard at the lowest-level API entry point as well.
        await validate_outbound_url(url)

        client = await self._get_client()

        # Build request parameters
        headers = config.get("headers", {})
        params = config.get("params", {})
        auth = config.get("auth")

        # Build auth if provided
        request_auth = None
        if auth:
            auth_type = auth.get("type")
            if auth_type == "bearer":
                headers["Authorization"] = f'Bearer {auth.get("token")}'
            elif auth_type == "basic":
                request_auth = (
                    auth.get("username"),
                    auth.get("password"),
                )

        try:
            response = await client.get(
                url,
                headers=headers,
                params=params,
                auth=request_auth,
            )
            response.raise_for_status()

            data = response.json()

            # Extract items based on response structure
            items_path = config.get("items_path")
            if items_path:
                items = self._extract_by_path(data, items_path)
            else:
                # Assume response is the items array
                items = data if isinstance(data, list) else [data]

            return items if isinstance(items, list) else []

        except httpx.HTTPError as e:
            self._logger.error(f"HTTP error fetching API {url}: {e}")
            return []
        except Exception as e:
            self._logger.error(f"Error parsing API response from {url}: {e}")
            return []

    def _extract_by_path(self, data: dict[str, Any], path: str) -> Any:
        """
        Extract value from nested dictionary using dot notation.

        Args:
            data: Dictionary to extract from
            path: Dot-separated path (e.g., "data.items")

        Returns:
            Extracted value or None
        """
        keys = path.split(".")
        # 逐层下钻时 value 会从 dict 变成任意 JSON 值，用 Any 承接
        value: Any = data

        for key in keys:
            if isinstance(value, dict):
                value = value.get(key)
            else:
                return None

        return value

    def _parse_api_item(
        self,
        item: dict[str, Any],
        source: Source,
        api_type: str,
    ) -> ArticleData | None:
        """
        Parse an API item into ArticleData.

        Args:
            item: API item dictionary
            source: Source instance
            api_type: API type for field mapping

        Returns:
            ArticleData object or None
        """
        # Get field mappings
        structure = self.RESPONSE_STRUCTURES.get(
            api_type,
            self.RESPONSE_STRUCTURES["generic"],
        )

        # Or use custom mappings from source metadata (见 fetch 上方的历史 bug 注释)
        api_config = (getattr(source, "discovery_metadata", None) or {}).get("api_config", {})
        title_field = api_config.get("title_field", structure["title_field"])
        url_field = api_config.get("url_field", structure["url_field"])
        published_field = api_config.get(
            "published_field",
            structure["published_field"],
        )
        author_field = api_config.get("author_field", structure["author_field"])
        content_field = api_config.get("content_field", "content")
        excerpt_field = api_config.get("excerpt_field", "excerpt")

        # Extract fields
        title = self._extract_by_path(item, title_field) or ""
        url = self._extract_by_path(item, url_field) or ""

        if not title or not url:
            return None

        # Parse published date
        published_at = self._parse_date(
            self._extract_by_path(item, published_field)
        )

        # Extract other fields
        author = self._extract_by_path(item, author_field)
        content = self._extract_by_path(item, content_field)
        excerpt = self._extract_by_path(item, excerpt_field)

        # Build metadata
        metadata = {
            "source_type": "api",
            "api_type": api_type,
            "raw_item": item,
        }

        return ArticleData(
            title=str(title),
            url=str(url),
            content=content,
            excerpt=excerpt,
            author=str(author) if author else None,
            published_at=published_at,
            source_id=source.id,
            domain_id=source.domain_id,
            metadata=metadata,
        )

    def _parse_date(self, date_value: Any) -> datetime | None:
        """
        Parse date from various formats.

        Args:
            date_value: Date value (string, timestamp, etc.)

        Returns:
            DateTime object or None
        """
        if date_value is None:
            return None

        if isinstance(date_value, datetime):
            return date_value

        if isinstance(date_value, (int, float)):
            # Unix timestamp
            try:
                return datetime.fromtimestamp(date_value)
            except (ValueError, OSError):
                pass

        if isinstance(date_value, str):
            # Try common ISO formats
            from datetime import datetime as dt

            formats = [
                "%Y-%m-%dT%H:%M:%SZ",
                "%Y-%m-%dT%H:%M:%S.%fZ",
                "%Y-%m-%dT%H:%M:%S%z",
                "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d",
            ]

            for fmt in formats:
                try:
                    return dt.strptime(date_value, fmt)
                except ValueError:
                    continue

        return None
