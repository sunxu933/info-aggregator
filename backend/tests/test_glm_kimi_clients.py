"""
Tests for GLM and Kimi LLM Clients - Additional coverage for
score_article, batch_score, health_check, fallback, and close.

Extends tests/test_services_llm_scoring.py with more detailed tests.
"""

import json
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest

from app.services.llm_scoring.glm_client import GLMClient
from app.services.llm_scoring.kimi_client import KimiClient

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_article() -> dict[str, Any]:
    """Sample article data for testing."""
    return {
        "id": "article-001",
        "title": "AI技术发展趋势",
        "content_summary": "AI领域的技术发展分析",
        "full_content": "这是一篇关于AI技术发展的深度分析文章",
        "published_at": "2024-03-15T10:30:00Z",
    }


@pytest.fixture
def mock_domain() -> dict[str, Any]:
    """Sample domain configuration for testing."""
    return {
        "id": 1,
        "name": "AI",
        "keywords": ["AI", "机器学习"],
    }


@pytest.fixture
def mock_llm_response() -> dict[str, Any]:
    """Sample LLM API response."""
    return {
        "choices": [
            {
                "message": {
                    "content": json.dumps({
                        "depth_score": 0.85,
                        "uniqueness_score": 0.78,
                        "relevance_score": 0.92,
                        "reasoning": "深度分析文章"
                    })
                }
            }
        ]
    }


# ---------------------------------------------------------------------------
# GLM Client Additional Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGLMClientAdditional:
    """Additional GLM client tests for improved coverage."""

    def test_default_model(self) -> None:
        """Test default model is glm-4-plus."""
        client = GLMClient(api_key="test-key")
        assert client.model == "glm-4-plus"

    def test_custom_model(self) -> None:
        """Test custom model configuration."""
        client = GLMClient(api_key="test-key", model="glm-4-flash")
        assert client.model == "glm-4-flash"

    def test_alternative_models(self) -> None:
        """Test alternative models constant."""
        assert "glm-4" in GLMClient.ALTERNATIVE_MODELS
        assert "glm-4-flash" in GLMClient.ALTERNATIVE_MODELS

    def test_custom_timeout(self) -> None:
        """Test custom timeout configuration."""
        client = GLMClient(api_key="test-key", timeout=60.0)
        assert client.timeout == 60.0

    async def test_score_article_http_status_error(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test fallback on HTTP status error."""
        client = GLMClient(api_key="test-key")

        mock_response = Mock()
        mock_response.status_code = 429
        mock_response.text = "Rate limited"
        mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "Rate limited", request=Mock(), response=mock_response
        )

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True
            assert result["provider"] == "glm"

    async def test_score_article_json_decode_error(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test fallback on JSON decode error."""
        client = GLMClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": "not valid json"}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            # Unparsable content -> default score, flagged, but not retried.
            assert result["parse_failed"] is True
            assert "error" not in result

    async def test_score_article_key_error(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test fallback on KeyError in response parsing."""
        client = GLMClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {"no_choices_key": []}
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True

    async def test_score_article_generic_exception(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test fallback on generic exception."""
        client = GLMClient(api_key="test-key")

        with patch.object(
            client._client, "post", side_effect=Exception("Connection error")
        ):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True

    async def test_score_article_with_missing_fields(
        self, mock_domain: dict, mock_llm_response: dict
    ) -> None:
        """Test scoring article with missing optional fields."""
        client = GLMClient(api_key="test-key")

        incomplete_article = {"title": "Test"}

        mock_response = Mock()
        mock_response.json.return_value = mock_llm_response
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(incomplete_article, mock_domain)

            assert result["depth_score"] == 0.85

    async def test_batch_score_with_delay(
        self, mock_article: dict, mock_domain: dict, mock_llm_response: dict
    ) -> None:
        """Test batch scoring with delay between batches."""
        client = GLMClient(api_key="test-key")

        articles = [mock_article, {**mock_article, "id": "2"}, {**mock_article, "id": "3"}]

        mock_response = Mock()
        mock_response.json.return_value = mock_llm_response
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response), patch(
            "app.services.llm_scoring.base.asyncio.sleep"
        ) as mock_sleep:
            results = await client.batch_score(articles, mock_domain, batch_size=2)

            assert len(results) == 3
            # 3 articles with batch_size=2 -> 2 batches -> 1 sleep
            assert mock_sleep.call_count == 1

    async def test_batch_score_no_delay_for_single_batch(
        self, mock_article: dict, mock_domain: dict, mock_llm_response: dict
    ) -> None:
        """Test no delay when all articles fit in one batch."""
        client = GLMClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = mock_llm_response
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response), patch(
            "app.services.llm_scoring.base.asyncio.sleep"
        ) as mock_sleep:
            results = await client.batch_score(
                [mock_article], mock_domain, batch_size=5
            )

            assert len(results) == 1
            mock_sleep.assert_not_called()

    async def test_batch_score_handles_exception_in_gather(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test batch scoring handles exceptions from asyncio.gather."""
        client = GLMClient(api_key="test-key")

        articles = [mock_article, {**mock_article, "id": "2"}]

        call_count = 0

        async def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                mock_resp = Mock()
                mock_resp.json.return_value = {
                    "choices": [{"message": {"content": '{"depth_score": 0.8, "uniqueness_score": 0.7, "relevance_score": 0.9, "reasoning": "test"}'}}]
                }
                mock_resp.raise_for_status = Mock()
                return mock_resp
            raise RuntimeError("API error")

        with patch.object(client._client, "post", side_effect=side_effect):
            results = await client.batch_score(articles, mock_domain, batch_size=5)

            assert len(results) == 2
            assert results[0]["depth_score"] == 0.8
            # Second should be fallback
            assert results[1]["depth_score"] == 0.5
            assert results[1]["error"] is True

    async def test_batch_score_score_article_raises(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """batch_score catches exceptions from score_article directly."""
        client = GLMClient(api_key="test-key")

        articles = [mock_article, {**mock_article, "id": "2"}]

        async def boom(*args, **kwargs):
            raise RuntimeError("unexpected crash")

        with patch.object(client, "score_article", side_effect=boom):
            results = await client.batch_score(articles, mock_domain, batch_size=5)

            assert len(results) == 2
            assert all("depth_score" in r for r in results)

    async def test_health_check_success(self) -> None:
        """Test health check returns True on success."""
        client = GLMClient(api_key="test-key")

        mock_response = Mock()
        mock_response.status_code = 200

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.health_check()

            assert result is True

    async def test_health_check_failure(self) -> None:
        """Test health check returns False on failure."""
        client = GLMClient(api_key="test-key")

        with patch.object(
            client._client, "post", side_effect=Exception("Connection error")
        ):
            result = await client.health_check()

            assert result is False

    async def test_close(self) -> None:
        """Test client cleanup."""
        client = GLMClient(api_key="test-key")
        mock_client = AsyncMock()
        client._client = mock_client

        await client.close()

        mock_client.aclose.assert_called_once()

    async def test_fallback_score_structure(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test fallback score has all required fields."""
        client = GLMClient(api_key="test-key")

        with patch.object(
            client._client, "post", side_effect=Exception("API error")
        ):
            result = await client.score_article(mock_article, mock_domain)

            assert "depth_score" in result
            assert "uniqueness_score" in result
            assert "relevance_score" in result
            assert "reasoning" in result
            assert "provider" in result
            assert "model" in result
            assert "error" in result
            assert result["provider"] == "glm"
            assert result["model"] == "glm-4-plus"


# ---------------------------------------------------------------------------
# Kimi Client Additional Tests
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestKimiClientAdditional:
    """Additional Kimi client tests for improved coverage."""

    def test_default_model(self) -> None:
        """Test default model is moonshot-v1-128k."""
        client = KimiClient(api_key="test-key")
        assert client.model == "moonshot-v1-128k"

    def test_custom_model(self) -> None:
        """Test custom model configuration."""
        client = KimiClient(api_key="test-key", model="moonshot-v1-32k")
        assert client.model == "moonshot-v1-32k"

    def test_alternative_models(self) -> None:
        """Test alternative models constant."""
        assert "moonshot-v1-32k" in KimiClient.ALTERNATIVE_MODELS
        assert "moonshot-v1-8k" in KimiClient.ALTERNATIVE_MODELS

    def test_custom_timeout(self) -> None:
        """Test custom timeout configuration."""
        client = KimiClient(api_key="test-key", timeout=90.0)
        assert client.timeout == 90.0

    async def test_score_article_http_status_error(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test fallback on HTTP status error."""
        client = KimiClient(api_key="test-key")

        mock_response = Mock()
        mock_response.status_code = 500
        mock_response.text = "Internal server error"
        mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "Server error", request=Mock(), response=mock_response
        )

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True
            assert result["provider"] == "kimi"

    async def test_score_article_json_decode_error(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test fallback on JSON decode error."""
        client = KimiClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": "{invalid json}"}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            # Unparsable content -> default score, flagged, but not retried.
            assert result["parse_failed"] is True
            assert "error" not in result

    async def test_score_article_key_error(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test fallback on KeyError in response parsing."""
        client = KimiClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {"missing_choices": []}
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True

    async def test_score_article_generic_exception(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test fallback on generic exception."""
        client = KimiClient(api_key="test-key")

        with patch.object(
            client._client, "post", side_effect=Exception("Timeout")
        ):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True

    async def test_batch_score_with_delay(
        self, mock_article: dict, mock_domain: dict, mock_llm_response: dict
    ) -> None:
        """Test batch scoring with delay between batches."""
        client = KimiClient(api_key="test-key")

        articles = [
            mock_article,
            {**mock_article, "id": "2"},
            {**mock_article, "id": "3"},
            {**mock_article, "id": "4"},
        ]

        mock_response = Mock()
        mock_response.json.return_value = mock_llm_response
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response), patch(
            "app.services.llm_scoring.base.asyncio.sleep"
        ) as mock_sleep:
            results = await client.batch_score(articles, mock_domain, batch_size=2)

            assert len(results) == 4
            # 4 articles with batch_size=2 -> 2 batches -> 1 sleep
            assert mock_sleep.call_count == 1

    async def test_batch_score_empty(self) -> None:
        """Test batch scoring with empty list."""
        client = KimiClient(api_key="test-key")

        results = await client.batch_score([], {})

        assert results == []

    async def test_batch_score_handles_exception_in_gather(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test batch scoring handles exceptions from asyncio.gather."""
        client = KimiClient(api_key="test-key")

        articles = [mock_article, {**mock_article, "id": "2"}]

        call_count = 0

        async def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("API error")
            mock_resp = Mock()
            mock_resp.json.return_value = {
                "choices": [{"message": {"content": '{"depth_score": 0.8, "uniqueness_score": 0.7, "relevance_score": 0.9, "reasoning": "test"}'}}]
            }
            mock_resp.raise_for_status = Mock()
            return mock_resp

        with patch.object(client._client, "post", side_effect=side_effect):
            results = await client.batch_score(articles, mock_domain, batch_size=5)

            assert len(results) == 2
            assert results[0]["depth_score"] == 0.5
            assert results[0]["error"] is True
            assert results[1]["depth_score"] == 0.8

    async def test_batch_score_score_article_raises(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """batch_score catches exceptions from score_article directly."""
        client = KimiClient(api_key="test-key")

        articles = [mock_article, {**mock_article, "id": "2"}]

        async def boom(*args, **kwargs):
            raise RuntimeError("unexpected crash")

        with patch.object(client, "score_article", side_effect=boom):
            results = await client.batch_score(articles, mock_domain, batch_size=5)

            assert len(results) == 2
            assert all("depth_score" in r for r in results)

    async def test_health_check_success(self) -> None:
        """Test health check returns True on success."""
        client = KimiClient(api_key="test-key")

        mock_response = Mock()
        mock_response.status_code = 200

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.health_check()

            assert result is True

    async def test_health_check_failure(self) -> None:
        """Test health check returns False on failure."""
        client = KimiClient(api_key="test-key")

        with patch.object(
            client._client, "post", side_effect=Exception("Connection error")
        ):
            result = await client.health_check()

            assert result is False

    async def test_close(self) -> None:
        """Test client cleanup."""
        client = KimiClient(api_key="test-key")
        mock_client = AsyncMock()
        client._client = mock_client

        await client.close()

        mock_client.aclose.assert_called_once()

    async def test_fallback_score_structure(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test fallback score has all required fields."""
        client = KimiClient(api_key="test-key")

        with patch.object(
            client._client, "post", side_effect=Exception("API error")
        ):
            result = await client.score_article(mock_article, mock_domain)

            assert "depth_score" in result
            assert "uniqueness_score" in result
            assert "relevance_score" in result
            assert "reasoning" in result
            assert "provider" in result
            assert "model" in result
            assert "error" in result
            assert result["provider"] == "kimi"
            assert result["model"] == "moonshot-v1-128k"

    async def test_score_article_with_missing_fields(
        self, mock_domain: dict, mock_llm_response: dict
    ) -> None:
        """Test scoring article with missing optional fields."""
        client = KimiClient(api_key="test-key")

        incomplete_article = {"title": "Test"}

        mock_response = Mock()
        mock_response.json.return_value = mock_llm_response
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(incomplete_article, mock_domain)

            assert result["depth_score"] == 0.85

    async def test_score_article_response_with_partial_fields(
        self, mock_article: dict, mock_domain: dict
    ) -> None:
        """Test scoring with LLM response missing some score fields."""
        client = KimiClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": '{"depth_score": 0.9}'}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.9
            assert result["uniqueness_score"] == 0.5
            assert result["relevance_score"] == 0.5
