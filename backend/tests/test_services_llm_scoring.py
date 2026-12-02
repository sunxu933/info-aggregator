"""
Tests for LLM-based article quality scoring service.

Covers LLM client factory, provider clients (DeepSeek, Kimi, GLM),
prompt generation, score parsing, batch scoring with mocks.
"""

import json
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest

from app.services.llm_scoring.base import LLMClient
from app.services.llm_scoring.deepseek_client import DeepSeekClient
from app.services.llm_scoring.factory import (
    API_KEY_ENV_MAP,
    LLMProvider,
    check_provider_configured,
    create_client_from_config,
    create_llm_client,
    get_available_providers,
)
from app.services.llm_scoring.glm_client import GLMClient
from app.services.llm_scoring.kimi_client import KimiClient
from app.services.llm_scoring.prompts import get_quality_scoring_prompt


# Test Fixtures
@pytest.fixture
def mock_article() -> dict[str, Any]:
    """Sample article data for testing."""
    return {
        "id": "article-001",
        "title": "AI技术发展趋势分析2024",
        "content_summary": "本文分析了2024年人工智能领域的技术发展，包括大语言模型、多模态AI、边缘计算等方向",
        "full_content": "这是一篇关于AI技术发展的深度分析文章，包含大量数据分析和行业洞察。文章详细介绍了大语言模型的技术突破，多模态AI的应用场景，以及边缘计算在AI部署中的重要性。作者基于多年的行业经验，提供了独到的见解和预测。",
        "published_at": "2024-03-15T10:30:00Z",
        "url": "https://example.com/ai-trends-2024",
    }


@pytest.fixture
def mock_domain() -> dict[str, Any]:
    """Sample domain configuration for testing."""
    return {
        "id": 1,
        "name": "人工智能",
        "keywords": ["人工智能", "AI", "机器学习", "深度学习", "大模型"],
        "description": "AI领域的最新技术动态和发展趋势",
    }


@pytest.fixture
def mock_llm_response() -> dict[str, Any]:
    """Sample LLM API response for testing."""
    return {
        "choices": [
            {
                "message": {
                    "content": json.dumps({
                        "depth_score": 0.85,
                        "uniqueness_score": 0.78,
                        "relevance_score": 0.92,
                        "reasoning": "文章有深度分析，包含行业洞察，与AI领域高度相关"
                    })
                }
            }
        ]
    }


# Factory Pattern Tests
@pytest.mark.unit
class TestLLMClientFactory:
    """Test LLM client factory pattern."""

    def test_get_available_providers(self) -> None:
        """Test getting list of available providers."""
        providers = get_available_providers()

        assert isinstance(providers, list)
        assert "deepseek" in providers
        assert "kimi" in providers
        assert "glm" in providers

    def test_api_key_env_map(self) -> None:
        """Test API key environment variable mapping."""
        assert API_KEY_ENV_MAP[LLMProvider.DEEPSEEK] == "DEEPSEEK_API_KEY"
        assert API_KEY_ENV_MAP[LLMProvider.KIMI] == "KIMI_API_KEY"
        assert API_KEY_ENV_MAP[LLMProvider.GLM] == "GLM_API_KEY"

    @patch("app.services.llm_scoring.factory.settings.deepseek_api_key", "test-deepseek-key")
    @patch("app.services.llm_scoring.factory.settings.scoring_model", "")
    def test_create_deepseek_client_from_env(self) -> None:
        """Test creating DeepSeek client from the provider key.

        key 与模型都直接 patch settings: 工厂读的是**已加载的 settings 对象**
        (来自 .env), 不是 os.environ —— 本机有 .env 时 patch.dict 侥幸通过,
        CI(无 .env) 则 "API key not found"。两个都要钉住, 否则用例依赖
        开发机的 .env 内容。
        """
        client = create_llm_client("deepseek")

        assert isinstance(client, DeepSeekClient)
        assert client.model == DeepSeekClient.DEFAULT_MODEL

    @patch("app.services.llm_scoring.factory.settings.kimi_api_key", "test-kimi-key")
    @patch("app.services.llm_scoring.factory.settings.scoring_model", "")
    def test_create_kimi_client_from_env(self) -> None:
        """Test creating Kimi client from the provider key."""
        client = create_llm_client("kimi")

        assert isinstance(client, KimiClient)
        assert client.model == KimiClient.DEFAULT_MODEL

    @patch("app.services.llm_scoring.factory.settings.glm_api_key", "test-glm-key")
    @patch("app.services.llm_scoring.factory.settings.scoring_model", "")
    def test_create_glm_client_from_env(self) -> None:
        """Test creating GLM client from the provider key."""
        client = create_llm_client("glm")

        assert isinstance(client, GLMClient)
        assert client.model == GLMClient.DEFAULT_MODEL

    def test_create_client_with_api_key(self) -> None:
        """Test creating client with explicit API key."""
        client = create_llm_client("deepseek", api_key="explicit-key")

        assert isinstance(client, DeepSeekClient)
        assert client.api_key == "explicit-key"

    def test_create_client_with_custom_model(self) -> None:
        """Test creating client with custom model."""
        client = create_llm_client("deepseek", api_key="test-key", model="deepseek-chat")

        assert client.model == "deepseek-chat"

    def test_create_client_with_enum_provider(self) -> None:
        """Test creating client using LLMProvider enum."""
        client = create_llm_client(LLMProvider.KIMI, api_key="test-key")

        assert isinstance(client, KimiClient)

    def test_create_client_unsupported_provider(self) -> None:
        """Test creating client with unsupported provider raises error."""
        with pytest.raises(ValueError, match="Unsupported LLM provider"):
            create_llm_client("unknown_provider")

    def test_create_client_missing_api_key(self) -> None:
        """Test creating client without API key raises error."""
        # Ensure no API keys are configured.
        from app.core.config import settings

        saved = {
            name: getattr(settings, name)
            for name in (
                "scoring_api_key",
                "deepseek_api_key",
                "kimi_api_key",
                "glm_api_key",
            )
        }
        for name in saved:
            setattr(settings, name, "")

        try:
            with pytest.raises(ValueError, match="API key not found"):
                create_llm_client("deepseek")
        finally:
            for name, value in saved.items():
                setattr(settings, name, value)

    def test_create_client_constructor_failure_logs_and_reraises(self) -> None:
        """When the underlying client constructor raises, factory logs and re-raises."""
        from unittest.mock import patch
        with patch(
            "app.services.llm_scoring.factory.DeepSeekClient",
            side_effect=RuntimeError("ctor boom"),
        ), pytest.raises(RuntimeError, match="ctor boom"):
            create_llm_client(LLMProvider.DEEPSEEK, api_key="test-key")

    def test_create_client_kimi_constructor_failure(self) -> None:
        """Kimi client constructor failure is logged and re-raised."""
        from unittest.mock import patch
        with patch(
            "app.services.llm_scoring.factory.KimiClient",
            side_effect=RuntimeError("kimi boom"),
        ), pytest.raises(RuntimeError, match="kimi boom"):
            create_llm_client(LLMProvider.KIMI, api_key="test-key")

    def test_create_client_glm_constructor_failure(self) -> None:
        """GLM client constructor failure is logged and re-raised."""
        from unittest.mock import patch
        with patch(
            "app.services.llm_scoring.factory.GLMClient",
            side_effect=RuntimeError("glm boom"),
        ), pytest.raises(RuntimeError, match="glm boom"):
            create_llm_client(LLMProvider.GLM, api_key="test-key")

    def test_create_client_from_config(self) -> None:
        """Test creating client from configuration dictionary."""
        config = {
            "provider": "kimi",
            "api_key": "config-key",
            "model": "moonshot-v1-32k",
            "timeout": 90.0,
        }

        client = create_client_from_config(config)

        assert isinstance(client, KimiClient)
        assert client.model == "moonshot-v1-32k"

    def test_create_client_from_config_missing_provider(self) -> None:
        """Test creating client from config without provider raises error."""
        config = {"api_key": "test-key"}

        with pytest.raises(ValueError, match="must contain 'provider' field"):
            create_client_from_config(config)

    @patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test-key"}, clear=True)
    def test_check_provider_configured(self) -> None:
        """Test checking if provider is configured."""
        from app.core.config import settings

        saved = {
            name: getattr(settings, name)
            for name in ("deepseek_api_key", "kimi_api_key", "glm_api_key")
        }
        settings.deepseek_api_key = "configured"
        settings.kimi_api_key = ""
        try:
            assert check_provider_configured("deepseek") is True
            assert check_provider_configured("kimi") is False
        finally:
            for name, value in saved.items():
                setattr(settings, name, value)

    @patch.dict("os.environ", {}, clear=True)
    def test_check_provider_configured_invalid(self) -> None:
        """Test checking configuration for invalid provider returns False."""
        assert check_provider_configured("invalid") is False


# DeepSeek Client Tests
@pytest.mark.unit
class TestDeepSeekClient:
    """Test DeepSeek LLM client."""

    def test_client_properties(self) -> None:
        """Test client basic properties."""
        client = DeepSeekClient(api_key="test-key")

        assert client.model == DeepSeekClient.DEFAULT_MODEL
        assert client.provider_name == "deepseek"
        assert client.api_key == "test-key"
        assert client.timeout == 120.0

    def test_client_custom_model(self) -> None:
        """Test client with custom model."""
        client = DeepSeekClient(api_key="test-key", model="deepseek-chat")

        assert client.model == "deepseek-chat"

    def test_client_custom_timeout(self) -> None:
        """Test client with custom timeout."""
        client = DeepSeekClient(api_key="test-key", timeout=60.0)

        assert client.timeout == 60.0

    async def test_score_article_success(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any], mock_llm_response: dict[str, Any]
    ) -> None:
        """Test successful article scoring."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = mock_llm_response
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.85
            assert result["uniqueness_score"] == 0.78
            assert result["relevance_score"] == 0.92
            assert "reasoning" in result
            assert result["provider"] == "deepseek"
            assert "error" not in result

    async def test_score_article_with_missing_fields(
        self, mock_domain: dict[str, Any], mock_llm_response: dict[str, Any]
    ) -> None:
        """Test scoring article with missing optional fields."""
        client = DeepSeekClient(api_key="test-key")

        incomplete_article = {"title": "Test"}

        mock_response = Mock()
        mock_response.json.return_value = mock_llm_response
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(incomplete_article, mock_domain)

            # Should still work with missing fields
            assert "depth_score" in result

    async def test_score_article_http_error_fallback(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test fallback score on HTTP error."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.raise_for_status.side_effect = Exception("HTTP 500")

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True
            assert "API调用失败" in result["reasoning"]

    async def test_score_article_json_parse_error_fallback(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test fallback score on JSON parse error."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {"choices": [{"message": {"content": "invalid json"}}]}
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            # An unparsable response is scored with the documented defaults
            # instead of being dropped: a skipped article never receives a p2
            # score and is re-billed on every scoring tick.
            assert result["parse_failed"] is True
            assert "error" not in result

    async def test_batch_score(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any], mock_llm_response: dict[str, Any]
    ) -> None:
        """Test batch scoring of multiple articles."""
        client = DeepSeekClient(api_key="test-key")

        articles = [mock_article, {**mock_article, "id": "article-002"}]

        mock_response = Mock()
        mock_response.json.return_value = mock_llm_response
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            results = await client.batch_score(articles, mock_domain, batch_size=2)

            assert len(results) == 2
            assert all("depth_score" in r for r in results)

    async def test_batch_score_with_errors(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test batch scoring handles individual errors."""
        client = DeepSeekClient(api_key="test-key")

        articles = [mock_article, {**mock_article, "id": "article-002"}]

        # First call succeeds, second fails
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
            else:
                raise Exception("API Error")

        with patch.object(client._client, "post", side_effect=side_effect):
            results = await client.batch_score(articles, mock_domain)

            assert len(results) == 2
            # First result should have score, second should be fallback
            assert results[0].get("depth_score") == 0.8
            assert results[1].get("depth_score") == 0.5
            assert results[1].get("error") is True

    async def test_batch_score_score_article_raises(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """batch_score catches exceptions from score_article and uses fallback."""
        client = DeepSeekClient(api_key="test-key")

        articles = [mock_article, {**mock_article, "id": "article-002"}]

        async def boom(*args, **kwargs):
            raise RuntimeError("unexpected crash")

        with patch.object(client, "score_article", side_effect=boom):
            results = await client.batch_score(articles, mock_domain)

            assert len(results) == 2
            assert all("depth_score" in r for r in results)

    async def test_health_check_success(self) -> None:
        """Test health check returns True on success."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.status_code = 200

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.health_check()

            assert result is True

    async def test_health_check_failure(self) -> None:
        """Test health check returns False on failure."""
        client = DeepSeekClient(api_key="test-key")

        with patch.object(client._client, "post", side_effect=Exception("Connection error")):
            result = await client.health_check()

            assert result is False

    async def test_score_article_http_status_error(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test fallback score on httpx.HTTPStatusError."""
        import httpx

        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.status_code = 429
        mock_response.text = "Rate limit exceeded"
        http_error = httpx.HTTPStatusError(
            "Too Many Requests",
            request=Mock(),
            response=mock_response,
        )
        mock_response.raise_for_status.side_effect = http_error

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["uniqueness_score"] == 0.5
            assert result["relevance_score"] == 0.5
            assert result["error"] is True
            assert "API调用失败" in result["reasoning"]
            assert result["provider"] == "deepseek"

    async def test_score_article_json_decode_error(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test fallback score on json.JSONDecodeError from response content."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": "{invalid json structure"}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            # Unparsable content -> default score, flagged, but not retried.
            assert result["parse_failed"] is True
            assert "error" not in result

    async def test_score_article_key_error(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test fallback score on KeyError from unexpected response structure."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {"data": "unexpected structure"}
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True

    def test_fallback_score_all_fields(self) -> None:
        """Test _fallback_score returns all expected fields with correct values."""
        client = DeepSeekClient(api_key="test-key")

        result = client._fallback_score({}, {})

        assert result["depth_score"] == 0.5
        assert result["uniqueness_score"] == 0.5
        assert result["relevance_score"] == 0.5
        assert result["reasoning"] == "API调用失败，使用默认评分"
        assert result["provider"] == "deepseek"
        assert result["model"] == DeepSeekClient.DEFAULT_MODEL
        assert result["error"] is True

    async def test_health_check_timeout_parameter(self) -> None:
        """Test health_check passes timeout parameter to the API call."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.status_code = 200

        with patch.object(client._client, "post", return_value=mock_response) as mock_post:
            result = await client.health_check()

            assert result is True
            mock_post.assert_called_once()
            call_kwargs = mock_post.call_args[1]
            assert call_kwargs["timeout"] == 10.0

    async def test_close(self) -> None:
        """Test client cleanup."""
        client = DeepSeekClient(api_key="test-key")

        mock_client = AsyncMock()
        client._client = mock_client

        await client.close()

        mock_client.aclose.assert_called_once()


# Kimi Client Tests
@pytest.mark.unit
class TestKimiClient:
    """Test Kimi (Moonshot) LLM client."""

    def test_client_properties(self) -> None:
        """Test client basic properties."""
        client = KimiClient(api_key="test-key")

        assert client.model == KimiClient.DEFAULT_MODEL
        assert client.provider_name == "kimi"
        assert client.api_key == "test-key"

    def test_api_url(self) -> None:
        """Test correct API URL is used."""
        assert "moonshot.cn" in KimiClient.API_URL

    async def test_score_article_success(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any], mock_llm_response: dict[str, Any]
    ) -> None:
        """Test successful article scoring with Kimi."""
        client = KimiClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = mock_llm_response
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.85
            assert result["provider"] == "kimi"

    async def test_score_article_fallback_on_error(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test fallback score on error."""
        client = KimiClient(api_key="test-key")

        with patch.object(client._client, "post", side_effect=Exception("API Error")):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True

    async def test_score_article_http_status_error(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test fallback score on httpx.HTTPStatusError."""
        import httpx

        client = KimiClient(api_key="test-key")

        mock_response = Mock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"
        http_error = httpx.HTTPStatusError(
            "Server Error",
            request=Mock(),
            response=mock_response,
        )
        mock_response.raise_for_status.side_effect = http_error

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["uniqueness_score"] == 0.5
            assert result["relevance_score"] == 0.5
            assert result["error"] is True
            assert "API调用失败" in result["reasoning"]
            assert result["provider"] == "kimi"

    async def test_score_article_json_decode_error(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test fallback score on json.JSONDecodeError from response content."""
        client = KimiClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": "{broken json"}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            # Unparsable content -> default score, flagged, but not retried.
            assert result["parse_failed"] is True
            assert "error" not in result

    async def test_score_article_key_error(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test fallback score on KeyError from unexpected response structure."""
        client = KimiClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {"unexpected_key": "no choices"}
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True

    def test_fallback_score_all_fields(self) -> None:
        """Test _fallback_score returns all expected fields with correct values."""
        client = KimiClient(api_key="test-key")

        result = client._fallback_score({}, {})

        assert result["depth_score"] == 0.5
        assert result["uniqueness_score"] == 0.5
        assert result["relevance_score"] == 0.5
        assert result["reasoning"] == "API调用失败，使用默认评分"
        assert result["provider"] == "kimi"
        assert result["model"] == KimiClient.DEFAULT_MODEL
        assert result["error"] is True

    async def test_batch_score_with_mixed_results(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any], mock_llm_response: dict[str, Any]
    ) -> None:
        """Test batch scoring where some items succeed and some fail."""
        client = KimiClient(api_key="test-key")

        articles = [mock_article, {**mock_article, "id": "article-002"}, {**mock_article, "id": "article-003"}]

        call_count = 0

        async def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                raise Exception("API Error for second article")
            mock_resp = Mock()
            mock_resp.json.return_value = mock_llm_response
            mock_resp.raise_for_status = Mock()
            return mock_resp

        with patch.object(client._client, "post", side_effect=side_effect):
            results = await client.batch_score(articles, mock_domain)

            assert len(results) == 3
            assert results[0]["depth_score"] == 0.85
            assert results[1]["depth_score"] == 0.5
            assert results[1]["error"] is True
            assert results[2]["depth_score"] == 0.85

    async def test_health_check_success(self) -> None:
        """Test health check returns True on success."""
        client = KimiClient(api_key="test-key")

        mock_response = Mock()
        mock_response.status_code = 200

        with patch.object(client._client, "post", return_value=mock_response) as mock_post:
            result = await client.health_check()

            assert result is True
            call_kwargs = mock_post.call_args[1]
            assert call_kwargs["timeout"] == 10.0

    async def test_health_check_failure(self) -> None:
        """Test health check returns False on failure."""
        client = KimiClient(api_key="test-key")

        with patch.object(client._client, "post", side_effect=Exception("Connection error")):
            result = await client.health_check()

            assert result is False

    async def test_close(self) -> None:
        """Test client cleanup."""
        client = KimiClient(api_key="test-key")

        mock_client = AsyncMock()
        client._client = mock_client

        await client.close()

        mock_client.aclose.assert_called_once()


# GLM Client Tests
@pytest.mark.unit
class TestGLMClient:
    """Test GLM (Zhipu AI) LLM client."""

    def test_client_properties(self) -> None:
        """Test client basic properties."""
        client = GLMClient(api_key="test-key")

        assert client.model == GLMClient.DEFAULT_MODEL
        assert client.provider_name == "glm"
        assert client.api_key == "test-key"

    def test_api_url(self) -> None:
        """Test correct API URL is used."""
        assert "bigmodel.cn" in GLMClient.API_URL

    async def test_score_article_success(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any], mock_llm_response: dict[str, Any]
    ) -> None:
        """Test successful article scoring with GLM."""
        client = GLMClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = mock_llm_response
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.85
            assert result["provider"] == "glm"

    async def test_score_article_fallback_on_error(
        self, mock_article: dict[str, Any], mock_domain: dict[str, Any]
    ) -> None:
        """Test fallback score on error."""
        client = GLMClient(api_key="test-key")

        with patch.object(client._client, "post", side_effect=Exception("API Error")):
            result = await client.score_article(mock_article, mock_domain)

            assert result["depth_score"] == 0.5
            assert result["error"] is True


# Prompt Generation Tests
@pytest.mark.unit
class TestPromptGeneration:
    """Test prompt generation for LLM scoring."""

    def test_get_quality_scoring_prompt_chinese(self) -> None:
        """Test generating Chinese scoring prompt."""
        prompt = get_quality_scoring_prompt(
            title="AI技术发展",
            summary="这是一篇关于AI的文章",
            content_preview="详细内容...",
            keywords="人工智能,机器学习",
            published_date="2024-03-15",
            language="zh",
        )

        assert "AI技术发展" in prompt
        assert "这是一篇关于AI的文章" in prompt
        assert "人工智能,机器学习" in prompt
        assert "2024-03-15" in prompt
        assert "深度评分" in prompt
        assert "独特性评分" in prompt
        assert "相关性精排" in prompt

    def test_prompt_is_genre_aware(self) -> None:
        """2026-11-29 文体感知校准: 公文不再被"分析型"锚定系统性压低。

        离线 A/B (生产 40 篇分层样本): 政策域深度中位 0.21→0.75 (噪声底
        0.055), AI 域变化全在噪声内。守卫三处关键措辞, 防提示词回退。
        """
        prompt = get_quality_scoring_prompt(
            title="某市住房公积金政策调整通知",
            summary="全文",
            content_preview="正文",
            keywords="房地产政策",
            published_date="2026-11-28",
            language="zh",
        )
        # 文体分诊 + 文体内上限锚定
        assert "先判断文体" in prompt
        assert "同文体内的信息密度上限" in prompt
        # 公文可上 0.7-0.9 的明确许可
        assert "0.7-0.9" in prompt
        # 相关性精排未动
        assert "相关性精排" in prompt

    def test_get_quality_scoring_prompt_english(self) -> None:
        """Test generating English scoring prompt."""
        prompt = get_quality_scoring_prompt(
            title="AI Development",
            summary="An article about AI",
            content_preview="Detailed content...",
            keywords="AI,ML",
            published_date="2024-03-15",
            language="en",
        )

        assert "AI Development" in prompt
        assert "An article about AI" in prompt
        assert "Depth Score" in prompt
        assert "Uniqueness Score" in prompt
        assert "Relevance Score" in prompt

    def test_get_quality_scoring_prompt_with_none_values(self) -> None:
        """Test prompt generation handles None values gracefully."""
        prompt = get_quality_scoring_prompt(
            title=None,
            summary=None,
            content_preview=None,
            keywords=None,
            published_date=None,
            language="zh",
        )

        # None values should be replaced with "N/A"
        assert "N/A" in prompt

    def test_prompt_contains_scoring_criteria(self) -> None:
        """Test prompt includes scoring criteria ranges."""
        prompt = get_quality_scoring_prompt(
            title="Test", summary="Test", content_preview="Test", keywords="test", published_date="2024"
        )

        # Check scoring ranges are present
        assert "0.9-1.0" in prompt
        assert "0.7-0.9" in prompt
        assert "0.5-0.7" in prompt
        assert "0.3-0.5" in prompt
        assert "0-0.3" in prompt

    def test_prompt_contains_json_format(self) -> None:
        """Test prompt specifies JSON output format."""
        prompt = get_quality_scoring_prompt(
            title="Test", summary="Test", content_preview="Test", keywords="test", published_date="2024"
        )

        assert "JSON" in prompt
        assert "depth_score" in prompt
        assert "uniqueness_score" in prompt
        assert "relevance_score" in prompt
        assert "reasoning" in prompt

    def test_prompt_none_title_replaced_with_na(self) -> None:
        """Test that None title is replaced with N/A."""
        prompt = get_quality_scoring_prompt(
            title=None, summary="some summary", content_preview="content",
            keywords="kw", published_date="2024", language="zh",
        )
        assert "N/A" in prompt
        assert "some summary" in prompt

    def test_prompt_none_summary_replaced_with_na(self) -> None:
        """Test that None summary is replaced with N/A."""
        prompt = get_quality_scoring_prompt(
            title="Title", summary=None, content_preview="content",
            keywords="kw", published_date="2024", language="zh",
        )
        assert "N/A" in prompt
        assert "Title" in prompt

    def test_prompt_none_content_preview_replaced_with_na(self) -> None:
        """Test that None content_preview is replaced with N/A."""
        prompt = get_quality_scoring_prompt(
            title="Title", summary="Summary", content_preview=None,
            keywords="kw", published_date="2024", language="zh",
        )
        assert "N/A" in prompt

    def test_prompt_none_keywords_replaced_with_na(self) -> None:
        """Test that None keywords is replaced with N/A."""
        prompt = get_quality_scoring_prompt(
            title="Title", summary="Summary", content_preview="Content",
            keywords=None, published_date="2024", language="zh",
        )
        assert "N/A" in prompt

    def test_prompt_none_published_date_replaced_with_na(self) -> None:
        """Test that None published_date is replaced with N/A."""
        prompt = get_quality_scoring_prompt(
            title="Title", summary="Summary", content_preview="Content",
            keywords="kw", published_date=None, language="zh",
        )
        assert "N/A" in prompt

    def test_prompt_empty_string_title_replaced_with_na(self) -> None:
        """Test that empty string title is replaced with N/A (falsy value)."""
        prompt = get_quality_scoring_prompt(
            title="", summary="Summary", content_preview="Content",
            keywords="kw", published_date="2024", language="zh",
        )
        assert "N/A" in prompt

    def test_prompt_empty_string_summary_replaced_with_na(self) -> None:
        """Test that empty string summary is replaced with N/A (falsy value)."""
        prompt = get_quality_scoring_prompt(
            title="Title", summary="", content_preview="Content",
            keywords="kw", published_date="2024", language="zh",
        )
        assert "N/A" in prompt

    def test_prompt_empty_string_content_preview_replaced_with_na(self) -> None:
        """Test that empty string content_preview is replaced with N/A (falsy value)."""
        prompt = get_quality_scoring_prompt(
            title="Title", summary="Summary", content_preview="",
            keywords="kw", published_date="2024", language="zh",
        )
        assert "N/A" in prompt

    def test_prompt_empty_string_keywords_replaced_with_na(self) -> None:
        """Test that empty string keywords is replaced with N/A (falsy value)."""
        prompt = get_quality_scoring_prompt(
            title="Title", summary="Summary", content_preview="Content",
            keywords="", published_date="2024", language="zh",
        )
        assert "N/A" in prompt

    def test_prompt_empty_string_published_date_replaced_with_na(self) -> None:
        """Test that empty string published_date is replaced with N/A (falsy value)."""
        prompt = get_quality_scoring_prompt(
            title="Title", summary="Summary", content_preview="Content",
            keywords="kw", published_date="", language="zh",
        )
        assert "N/A" in prompt

    def test_english_prompt_with_none_values(self) -> None:
        """Test English prompt generation with None values produces N/A."""
        prompt = get_quality_scoring_prompt(
            title=None, summary=None, content_preview=None,
            keywords=None, published_date=None, language="en",
        )
        assert "N/A" in prompt
        assert "Depth Score" in prompt
        assert "Uniqueness Score" in prompt
        assert "Relevance Score" in prompt

    def test_english_prompt_with_empty_string_values(self) -> None:
        """Test English prompt generation with empty string values produces N/A."""
        prompt = get_quality_scoring_prompt(
            title="", summary="", content_preview="",
            keywords="", published_date="", language="en",
        )
        assert "N/A" in prompt


# Score Parsing Tests
@pytest.mark.unit
class TestScoreParsing:
    """Test parsing of LLM score responses."""

    async def test_parse_valid_json_response(self) -> None:
        """Test parsing valid JSON response."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": '{"depth_score": 0.75, "uniqueness_score": 0.80, "relevance_score": 0.85, "reasoning": "Test reasoning"}'
                    }
                }
            ]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article({}, {})

            assert result["depth_score"] == 0.75
            assert result["uniqueness_score"] == 0.80
            assert result["relevance_score"] == 0.85
            assert result["reasoning"] == "Test reasoning"

    async def test_parse_response_with_missing_fields(self) -> None:
        """Test parsing response with missing optional fields uses defaults."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": '{"depth_score": 0.75}'}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article({}, {})

            assert result["depth_score"] == 0.75
            # Missing fields should default to 0.5
            assert result["uniqueness_score"] == 0.5
            assert result["relevance_score"] == 0.5

    async def test_parse_malformed_json_response(self) -> None:
        """Test parsing malformed JSON returns fallback score."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": "not valid json"}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article({}, {})

            assert result["depth_score"] == 0.5
            # Unparsable content -> default score, flagged, but not retried.
            assert result["parse_failed"] is True
            assert "error" not in result

    async def test_parse_response_with_extra_whitespace(self) -> None:
        """Test parsing response with extra whitespace."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [
                {"message": {"content": '  {  "depth_score"  :  0.75  }  '}}
            ]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article({}, {})

            assert result["depth_score"] == 0.75


# Base Class Interface Tests
@pytest.mark.unit
class TestLLMClientInterface:
    """Test LLM client base class interface compliance."""

    def test_all_clients_implement_interface(self) -> None:
        """Test all provider clients implement required interface."""
        clients = [
            DeepSeekClient(api_key="test-key"),
            KimiClient(api_key="test-key"),
            GLMClient(api_key="test-key"),
        ]

        for client in clients:
            assert isinstance(client, LLMClient)
            assert hasattr(client, "model")
            assert hasattr(client, "provider_name")
            assert hasattr(client, "score_article")
            assert hasattr(client, "batch_score")
            assert hasattr(client, "health_check")
            assert hasattr(client, "close")

    async def test_all_clients_support_context_manager(self) -> None:
        """Test all clients support async context manager."""
        clients = [
            DeepSeekClient(api_key="test-key"),
            KimiClient(api_key="test-key"),
            GLMClient(api_key="test-key"),
        ]

        for client in clients:
            mock_client = AsyncMock()
            client._client = mock_client

            async with client:
                pass

            mock_client.aclose.assert_called_once()

    async def test_health_check_is_inherited_from_base(self) -> None:
        """The concrete clients inherit the base health check.

        The base used to answer ``True`` unconditionally, which made the
        check useless. It now performs a real request and reports the
        provider's answer.
        """
        from app.services.llm_scoring.base import LLMClient

        class TestableLLMClient(LLMClient):
            API_URL = "https://example.invalid/v1/chat/completions"
            DEFAULT_MODEL = "test"

            @property
            def provider_name(self) -> str:
                return "test"

        test_client = TestableLLMClient(api_key="test-key")
        mock_response = Mock()
        mock_response.status_code = 200
        with patch.object(test_client._client, "post", return_value=mock_response):
            result = await test_client.health_check()

        assert result is True
        await test_client.close()


# Content Truncation Tests
@pytest.mark.unit
class TestContentHandling:
    """Test content handling and truncation."""

    async def test_long_content_uses_section_coverage(self) -> None:
        """Long articles include beginning, middle and end instead of only a prefix."""
        client = DeepSeekClient(api_key="test-key")

        long_article = {
            "title": "Test",
            "content_summary": "x" * 1000,  # 1000 characters
            "full_content": "y" * 9000,
            "published_at": "2024-01-01",
        }

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": '{"depth_score": 0.5}'}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response) as mock_post:
            await client.score_article(long_article, {})

            call_args = mock_post.call_args
            sent_content = call_args[1]["json"]["messages"][0]["content"]
            assert "[开头]" in sent_content
            assert "[中部]" in sent_content
            assert "[结尾]" in sent_content
            assert len(sent_content) > 2000

    async def test_empty_content_handling(self) -> None:
        """Test handling of empty content fields."""
        client = DeepSeekClient(api_key="test-key")

        empty_article = {
            "title": "",
            "content_summary": "",
            "full_content": "",
            "published_at": "",
        }

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": '{"depth_score": 0.5}'}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            result = await client.score_article(empty_article, {})

            # Should handle gracefully
            assert "depth_score" in result


# Batch Processing Tests
@pytest.mark.unit
class TestBatchProcessing:
    """Test batch processing functionality."""

    async def test_batch_with_delay_between_batches(self) -> None:
        """Test batch processing adds delay between batches."""
        client = DeepSeekClient(api_key="test-key")

        articles = [{"id": i} for i in range(12)]  # 12 articles with batch_size=5

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": '{"depth_score": 0.5}'}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response), patch(
            "app.services.llm_scoring.base.asyncio.sleep"
        ) as mock_sleep:
            await client.batch_score(articles, {}, batch_size=5)

            # Should have sleep calls between batches (3 batches = 2 delays)
            assert mock_sleep.call_count == 2

    async def test_empty_batch(self) -> None:
        """Test batch processing with empty list."""
        client = DeepSeekClient(api_key="test-key")

        results = await client.batch_score([], {}, batch_size=5)

        assert results == []

    async def test_single_item_batch(self) -> None:
        """Test batch processing with single item."""
        client = DeepSeekClient(api_key="test-key")

        mock_response = Mock()
        mock_response.json.return_value = {
            "choices": [{"message": {"content": '{"depth_score": 0.8}'}}]
        }
        mock_response.raise_for_status = Mock()

        with patch.object(client._client, "post", return_value=mock_response):
            results = await client.batch_score([{"id": 1}], {})

            assert len(results) == 1
            assert results[0]["depth_score"] == 0.8
