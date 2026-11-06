"""
Unit tests for APIWorker.

Covers all public methods, error handling, edge cases, and date parsing.
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services.content_fetcher.models import ArticleData
from app.services.content_fetcher.workers.api_worker import APIWorker

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_source(
    source_id: int = 1,
    url: str = "https://example.com/v1/articles",
    source_type: str = "api",
    domain_id: int = 10,
    metadata: dict | None = None,
) -> MagicMock:
    """Create a mock Source object."""
    # 生产代码从 discovery_metadata 读 api_config (source.metadata 是
    # SQLAlchemy 类级 MetaData, 历史 bug), 因此 mock 该字段。
    source = MagicMock(spec=["id", "url", "source_type", "domain_id", "discovery_metadata"])
    source.id = source_id
    source.url = url
    source.source_type = source_type
    source.domain_id = domain_id
    source.discovery_metadata = metadata or {}
    return source


def _make_article_parser() -> MagicMock:
    """Create a mock ArticleParser."""
    return MagicMock()


# ---------------------------------------------------------------------------
# __init__ and client lifecycle
# ---------------------------------------------------------------------------


class TestAPIWorkerInit:
    """Tests for APIWorker initialization."""

    def test_init_stores_parser(self) -> None:
        parser = _make_article_parser()
        worker = APIWorker(article_parser=parser)
        assert worker.article_parser is parser

    def test_init_client_is_none(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        assert worker._client is None

    @pytest.mark.asyncio
    async def test_get_client_creates_client(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        client = await worker._get_client()
        assert isinstance(client, httpx.AsyncClient)
        await worker.close()

    @pytest.mark.asyncio
    async def test_get_client_returns_same_instance(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        client1 = await worker._get_client()
        client2 = await worker._get_client()
        assert client1 is client2
        await worker.close()

    @pytest.mark.asyncio
    async def test_close_sets_client_none(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        await worker._get_client()
        await worker.close()
        assert worker._client is None

    @pytest.mark.asyncio
    async def test_close_when_no_client(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        # Should not raise
        await worker.close()


# ---------------------------------------------------------------------------
# fetch
# ---------------------------------------------------------------------------


class TestAPIWorkerFetch:
    """Tests for APIWorker.fetch method."""

    @pytest.mark.asyncio
    async def test_fetch_returns_empty_when_no_url(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(url=None)
        result = await worker.fetch(source)
        assert result == []

    @pytest.mark.asyncio
    async def test_fetch_returns_empty_when_empty_url(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(url="")
        result = await worker.fetch(source)
        assert result == []

    @pytest.mark.asyncio
    async def test_fetch_returns_articles_from_api(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(
            metadata={
                "api_config": {
                    "type": "generic",
                    "items_path": "items",
                },
            },
        )

        api_items = [
            {
                "title": "Test Article",
                "link": "https://example.com/article/1",
                "date": "2024-01-15",
                "author": "John Doe",
                "content": "Article content here.",
            },
        ]

        with patch.object(
            worker, "fetch_api_items", new_callable=AsyncMock, return_value=api_items
        ):
            articles = await worker.fetch(source)

        assert len(articles) == 1
        assert isinstance(articles[0], ArticleData)
        assert articles[0].title == "Test Article"
        assert articles[0].url == "https://example.com/article/1"

    @pytest.mark.asyncio
    async def test_fetch_returns_empty_when_no_items(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {"type": "generic"}})

        with patch.object(
            worker, "fetch_api_items", new_callable=AsyncMock, return_value=[]
        ):
            articles = await worker.fetch(source)

        assert articles == []

    @pytest.mark.asyncio
    async def test_fetch_skips_items_without_url(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(
            metadata={"api_config": {"type": "generic", "items_path": "items"}},
        )

        api_items = [
            {"title": "No URL Article", "link": "", "date": "2024-01-15"},
            {"title": "Valid Article", "link": "https://example.com/a", "date": "2024-01-15"},
        ]

        with patch.object(
            worker, "fetch_api_items", new_callable=AsyncMock, return_value=api_items
        ):
            articles = await worker.fetch(source)

        assert len(articles) == 1
        assert articles[0].title == "Valid Article"

    @pytest.mark.asyncio
    async def test_fetch_skips_items_without_title(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(
            metadata={"api_config": {"type": "generic", "items_path": "items"}},
        )

        api_items = [
            {"title": "", "link": "https://example.com/no-title"},
        ]

        with patch.object(
            worker, "fetch_api_items", new_callable=AsyncMock, return_value=api_items
        ):
            articles = await worker.fetch(source)

        assert articles == []

    @pytest.mark.asyncio
    async def test_fetch_limits_to_max_items(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {"type": "generic"}})

        api_items = [
            {"title": f"Article {i}", "link": f"https://example.com/a/{i}"}
            for i in range(200)
        ]

        with patch.object(
            worker, "fetch_api_items", new_callable=AsyncMock, return_value=api_items
        ):
            articles = await worker.fetch(source)

        assert len(articles) == worker.MAX_ITEMS

    @pytest.mark.asyncio
    async def test_fetch_handles_exception(self) -> None:
        """A5: fetch 异常返回 None（区别于"成功但 0 篇"的 []）。"""
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source()

        with patch.object(
            worker, "fetch_api_items", new_callable=AsyncMock, side_effect=Exception("boom")
        ):
            articles = await worker.fetch(source)

        assert articles is None

    @pytest.mark.asyncio
    async def test_fetch_skips_items_that_raise_parse_error(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {"type": "generic"}})

        api_items = [
            {"title": "Good", "link": "https://example.com/good"},
            {"bad": "item"},
        ]

        with patch.object(
            worker, "fetch_api_items", new_callable=AsyncMock, return_value=api_items
        ):
            # _parse_api_item should raise for bad item (no title/url), but be caught
            articles = await worker.fetch(source)

        # The second item has no title or url, so it's skipped
        assert len(articles) == 1

    @pytest.mark.asyncio
    async def test_fetch_uses_default_api_config(self) -> None:
        """When metadata has no api_config, default type is 'generic'."""
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={})

        with patch.object(
            worker, "fetch_api_items", new_callable=AsyncMock, return_value=[]
        ):
            await worker.fetch(source)

    @pytest.mark.asyncio
    async def test_fetch_skips_items_with_unexpected_exception_during_parse(self) -> None:
        """Items that raise an unexpected exception in _parse_api_item are skipped."""
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {"type": "generic"}})

        good_item = {"title": "Good", "link": "https://example.com/good"}
        bad_item = {"title": "Boom", "link": "https://example.com/boom"}

        call_count = 0

        original_parse = worker._parse_api_item

        def patched_parse(item, src, api_type):
            nonlocal call_count
            call_count += 1
            if item is bad_item:
                raise RuntimeError("unexpected parse failure")
            return original_parse(item, src, api_type)

        with patch.object(
            worker, "fetch_api_items", new_callable=AsyncMock, return_value=[good_item, bad_item]
        ), patch.object(worker, "_parse_api_item", side_effect=patched_parse):
            articles = await worker.fetch(source)

        assert len(articles) == 1
        assert articles[0].title == "Good"


# ---------------------------------------------------------------------------
# fetch_api_items
# ---------------------------------------------------------------------------


class TestFetchApiItems:
    """Tests for APIWorker.fetch_api_items."""

    @pytest.mark.asyncio
    async def test_fetch_items_with_items_path(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "data": {"items": [{"title": "A", "url": "https://example.com/a"}]}
        }
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(worker, "_get_client", return_value=mock_client):
            items = await worker.fetch_api_items(
                "https://example.com",
                {"items_path": "data.items"},
            )

        assert len(items) == 1
        assert items[0]["title"] == "A"

    @pytest.mark.asyncio
    async def test_fetch_items_when_response_is_array(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        mock_response = MagicMock()
        mock_response.json.return_value = [
            {"title": "A", "url": "https://example.com/a"},
            {"title": "B", "url": "https://example.com/b"},
        ]
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(worker, "_get_client", return_value=mock_client):
            items = await worker.fetch_api_items(
                "https://example.com",
                {},
            )

        assert len(items) == 2

    @pytest.mark.asyncio
    async def test_fetch_items_when_response_is_single_dict(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        mock_response = MagicMock()
        mock_response.json.return_value = {"title": "A", "url": "https://example.com/a"}
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(worker, "_get_client", return_value=mock_client):
            items = await worker.fetch_api_items(
                "https://example.com",
                {},
            )

        assert len(items) == 1

    @pytest.mark.asyncio
    async def test_fetch_items_with_bearer_auth(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        mock_response = MagicMock()
        mock_response.json.return_value = []
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        config = {
            "auth": {
                "type": "bearer",
                "token": "test-token-123",
            },
        }

        with patch.object(worker, "_get_client", return_value=mock_client):
            await worker.fetch_api_items("https://example.com", config)

        call_kwargs = mock_client.get.call_args
        headers = call_kwargs.kwargs.get("headers") or call_kwargs[1].get("headers", {})
        assert "Authorization" in headers
        assert headers["Authorization"] == "Bearer test-token-123"

    @pytest.mark.asyncio
    async def test_fetch_items_with_basic_auth(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        mock_response = MagicMock()
        mock_response.json.return_value = []
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        config = {
            "auth": {
                "type": "basic",
                "username": "user",
                "password": "pass",
            },
        }

        with patch.object(worker, "_get_client", return_value=mock_client):
            await worker.fetch_api_items("https://example.com", config)

        call_kwargs = mock_client.get.call_args
        auth = call_kwargs.kwargs.get("auth") or call_kwargs[1].get("auth")
        assert auth == ("user", "pass")

    @pytest.mark.asyncio
    async def test_fetch_items_with_custom_headers_and_params(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        mock_response = MagicMock()
        mock_response.json.return_value = []
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        config = {
            "headers": {"X-Custom": "value"},
            "params": {"page": 1},
        }

        with patch.object(worker, "_get_client", return_value=mock_client):
            await worker.fetch_api_items("https://example.com", config)

        call_kwargs = mock_client.get.call_args
        headers = call_kwargs.kwargs.get("headers") or call_kwargs[1].get("headers", {})
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params", {})
        assert headers.get("X-Custom") == "value"
        assert params.get("page") == 1

    @pytest.mark.asyncio
    async def test_fetch_items_returns_empty_on_http_error(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.HTTPError("connection error"))

        with patch.object(worker, "_get_client", return_value=mock_client):
            items = await worker.fetch_api_items("https://example.com", {})

        assert items == []

    @pytest.mark.asyncio
    async def test_fetch_items_returns_empty_on_generic_error(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=ValueError("bad json"))

        with patch.object(worker, "_get_client", return_value=mock_client):
            items = await worker.fetch_api_items("https://example.com", {})

        assert items == []

    @pytest.mark.asyncio
    async def test_fetch_items_returns_empty_when_items_not_list(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        mock_response = MagicMock()
        mock_response.json.return_value = {"items": "not-a-list"}
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(worker, "_get_client", return_value=mock_client):
            items = await worker.fetch_api_items(
                "https://example.com",
                {"items_path": "items"},
            )

        assert items == []

    @pytest.mark.asyncio
    async def test_fetch_items_basic_auth_sends_request_auth_tuple(self) -> None:
        """Verify basic auth builds a (username, password) tuple passed as auth kwarg."""
        worker = APIWorker(article_parser=_make_article_parser())
        mock_response = MagicMock()
        mock_response.json.return_value = []
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        config = {
            "auth": {
                "type": "basic",
                "username": "myuser",
                "password": "mypassword",
            },
        }

        with patch.object(worker, "_get_client", return_value=mock_client):
            await worker.fetch_api_items("https://example.com", config)

        call_kwargs = mock_client.get.call_args
        auth = call_kwargs.kwargs.get("auth") or call_kwargs[1].get("auth")
        assert auth == ("myuser", "mypassword")
        # Ensure headers do not contain Authorization for basic auth
        headers = call_kwargs.kwargs.get("headers") or call_kwargs[1].get("headers", {})
        assert "Authorization" not in headers


# ---------------------------------------------------------------------------
# _extract_by_path
# ---------------------------------------------------------------------------


class TestExtractByPath:
    """Tests for APIWorker._extract_by_path."""

    def test_simple_key(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        data = {"name": "test"}
        assert worker._extract_by_path(data, "name") == "test"

    def test_nested_path(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        data = {"a": {"b": {"c": "deep"}}}
        assert worker._extract_by_path(data, "a.b.c") == "deep"

    def test_missing_key_returns_none(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        data = {"a": "test"}
        assert worker._extract_by_path(data, "b") is None

    def test_partial_path_returns_dict(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        data = {"a": {"b": "value"}}
        assert worker._extract_by_path(data, "a") == {"b": "value"}

    def test_non_dict_mid_path_returns_none(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        data = {"a": "string", "b": "value"}
        assert worker._extract_by_path(data, "a.b") is None

    def test_empty_path(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        data = {"a": "test"}
        # Empty path splits to [""], which won't match
        result = worker._extract_by_path(data, "")
        # Empty string key won't be found
        assert result is None


# ---------------------------------------------------------------------------
# _parse_api_item
# ---------------------------------------------------------------------------


class TestParseApiItem:
    """Tests for APIWorker._parse_api_item."""

    def test_parse_with_generic_type(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {}})
        item = {
            "title": "Test Title",
            "link": "https://example.com/article",
            "date": "2024-01-15",
            "author": "Jane",
            "content": "Full content",
            "excerpt": "Short summary",
        }

        result = worker._parse_api_item(item, source, "generic")

        assert result is not None
        assert result.title == "Test Title"
        assert result.url == "https://example.com/article"
        assert result.content == "Full content"
        assert result.excerpt == "Short summary"
        assert result.author == "Jane"
        assert result.source_id == source.id
        assert result.domain_id == source.domain_id
        assert result.metadata["source_type"] == "api"
        assert result.metadata["api_type"] == "generic"
        assert result.metadata["raw_item"] == item

    def test_parse_with_medium_type(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {}})
        item = {
            "title": "Medium Post",
            "url": "https://medium.com/post/123",
            "createdAt": "2024-03-01T12:00:00Z",
            "author": {"name": "Author Name"},
        }

        result = worker._parse_api_item(item, source, "medium")

        assert result is not None
        assert result.title == "Medium Post"
        assert result.url == "https://medium.com/post/123"

    def test_parse_with_dev_to_type(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {}})
        item = {
            "title": "Dev Post",
            "url": "https://dev.to/post/123",
            "published_at": "2024-03-01",
            "user": {"name": "Dev Author"},
        }

        result = worker._parse_api_item(item, source, "dev_to")

        assert result is not None
        assert result.title == "Dev Post"

    def test_parse_returns_none_when_no_title(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {}})
        item = {"link": "https://example.com/article"}

        result = worker._parse_api_item(item, source, "generic")
        assert result is None

    def test_parse_returns_none_when_no_url(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {}})
        item = {"title": "No URL"}

        result = worker._parse_api_item(item, source, "generic")
        assert result is None

    def test_parse_with_custom_field_mappings(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(
            metadata={
                "api_config": {
                    "title_field": "headline",
                    "url_field": "web_url",
                    "published_field": "pub_date",
                    "author_field": "writer",
                    "content_field": "body",
                    "excerpt_field": "summary",
                },
            },
        )
        item = {
            "headline": "Custom Title",
            "web_url": "https://example.com/custom",
            "pub_date": "2024-01-01",
            "writer": "Custom Author",
            "body": "Body text",
            "summary": "Brief",
        }

        result = worker._parse_api_item(item, source, "generic")

        assert result is not None
        assert result.title == "Custom Title"
        assert result.url == "https://example.com/custom"
        assert result.author == "Custom Author"
        assert result.content == "Body text"
        assert result.excerpt == "Brief"

    def test_parse_with_unknown_api_type_falls_back_to_generic(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {}})
        item = {
            "title": "Unknown Type",
            "link": "https://example.com/unknown",
            "date": "2024-01-01",
        }

        result = worker._parse_api_item(item, source, "unknown_type")

        assert result is not None
        assert result.metadata["api_type"] == "unknown_type"

    def test_parse_without_author_returns_none_author(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {}})
        item = {
            "title": "No Author",
            "link": "https://example.com/no-author",
        }

        result = worker._parse_api_item(item, source, "generic")

        assert result is not None
        assert result.author is None

    def test_parse_without_content_returns_none_content(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {}})
        item = {
            "title": "No Content",
            "link": "https://example.com/no-content",
        }

        result = worker._parse_api_item(item, source, "generic")

        assert result is not None
        assert result.content is None

    def test_parse_uses_default_content_and_excerpt_fields(self) -> None:
        """When no custom content_field/excerpt_field, defaults 'content' and 'excerpt' are used."""
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {}})
        item = {
            "title": "Default Fields",
            "link": "https://example.com/default-fields",
            "content": "Default body text",
            "excerpt": "Default summary",
        }

        result = worker._parse_api_item(item, source, "generic")

        assert result is not None
        assert result.content == "Default body text"
        assert result.excerpt == "Default summary"

    def test_parse_author_as_dict_converts_to_string(self) -> None:
        """When author field resolves to a non-string (e.g. dict), str() is applied."""
        worker = APIWorker(article_parser=_make_article_parser())
        source = _make_source(metadata={"api_config": {}})
        item = {
            "title": "Dict Author",
            "link": "https://example.com/dict-author",
            "author": {"name": "Author Name"},
        }

        result = worker._parse_api_item(item, source, "generic")

        assert result is not None
        assert result.author == str({"name": "Author Name"})


# ---------------------------------------------------------------------------
# _parse_date
# ---------------------------------------------------------------------------


class TestParseDate:
    """Tests for APIWorker._parse_date."""

    def test_none_returns_none(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        assert worker._parse_date(None) is None

    def test_datetime_passthrough(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        dt = datetime(2024, 1, 15, 12, 0, 0)
        assert worker._parse_date(dt) == dt

    def test_unix_timestamp_int(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        result = worker._parse_date(1705312800)
        assert result is not None
        assert isinstance(result, datetime)

    def test_unix_timestamp_float(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        result = worker._parse_date(1705312800.5)
        assert result is not None
        assert isinstance(result, datetime)

    def test_invalid_timestamp_returns_none(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        # Extremely large value that causes OSError
        result = worker._parse_date(99999999999999999)
        assert result is None

    def test_iso_format_with_z(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        result = worker._parse_date("2024-01-15T12:00:00Z")
        assert result is not None
        assert result.year == 2024
        assert result.month == 1
        assert result.day == 15

    def test_iso_format_with_milliseconds(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        result = worker._parse_date("2024-01-15T12:00:00.123Z")
        assert result is not None

    def test_iso_format_without_timezone(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        result = worker._parse_date("2024-01-15T12:00:00")
        assert result is not None

    def test_date_only_format(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        result = worker._parse_date("2024-01-15")
        assert result is not None

    def test_unparseable_string_returns_none(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        result = worker._parse_date("not-a-date")
        assert result is None

    def test_unsupported_type_returns_none(self) -> None:
        worker = APIWorker(article_parser=_make_article_parser())
        result = worker._parse_date([2024, 1, 15])
        assert result is None

    def test_iso_format_with_timezone_offset(self) -> None:
        """Test parsing ISO format with numeric timezone offset (%Y-%m-%dT%H:%M:%S%z)."""
        worker = APIWorker(article_parser=_make_article_parser())
        result = worker._parse_date("2024-01-15T12:00:00+05:30")
        assert result is not None
        assert result.year == 2024
        assert result.month == 1
        assert result.day == 15

    def test_negative_large_unix_timestamp_returns_none(self) -> None:
        """A very large negative unix timestamp causes OSError and should return None."""
        worker = APIWorker(article_parser=_make_article_parser())
        result = worker._parse_date(-99999999999999999)
        assert result is None
