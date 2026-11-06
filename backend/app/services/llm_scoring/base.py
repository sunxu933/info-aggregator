"""
LLM Client Base Class

Abstract base class defining the interface for LLM scoring clients.

All providers speak the same OpenAI-compatible ``/chat/completions`` protocol
and return the same JSON scoring payload, so the whole request/parse/fallback
pipeline lives here. A concrete client only declares four class attributes:

    API_URL, DEFAULT_MODEL, ALTERNATIVE_MODEL, DISPLAY_NAME

plus ``provider_name``.

Before this consolidation the three clients (DeepSeek / Kimi / GLM) were
87-91% identical copies: every fix to the JSON parser, the retry policy or
the fallback behaviour had to be applied three times, and they had already
drifted apart.
"""

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, cast

import httpx

from .parsing import coerce_reasoning, coerce_score, extract_json_object
from .prompts import get_quality_scoring_prompt

if TYPE_CHECKING:
    from types import TracebackType

logger = logging.getLogger(__name__)

# Status codes worth another attempt: rate limiting and transient server faults.
_RETRYABLE_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})


class LLMClient(ABC):
    """LLM客户端基类"""

    # --- provider-specific configuration (override in subclasses) ---
    API_URL: str = ""
    DEFAULT_MODEL: str = ""
    ALTERNATIVE_MODEL: str = ""
    DISPLAY_NAME: str = ""

    def __init__(self, api_key: str, model: str | None = None, timeout: float = 120.0):
        """
        初始化LLM客户端

        Args:
            api_key: API密钥
            model: 模型名称，默认使用该提供商的默认模型
            timeout: 请求超时时间（秒）
        """
        self.api_key = api_key
        self._model = model or self.DEFAULT_MODEL
        self.timeout = timeout

        self._client = httpx.AsyncClient(
            base_url=self.API_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )

    @property
    def model(self) -> str:
        """模型名称"""
        return self._model

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """提供商名称"""
        pass

    async def chat(
        self,
        prompt: str,
        *,
        max_tokens: int = 1000,
        temperature: float = 0,
        system: str | None = None,
    ) -> str:
        """发一条 chat 请求并返回文本内容。

        评分之外还需要 LLM 的场景（翻译、摘要等）。三家客户端的差异只在
        API_URL 和默认模型，所以这个通用入口放在基类里一次实现。

        Args:
            prompt: 用户提示词
            max_tokens: 最大生成 token 数
            temperature: 采样温度（翻译用 0，保证可复现）
            system: 可选的 system 提示

        Returns:
            模型返回的文本

        Raises:
            httpx.HTTPStatusError: 接口返回错误状态
            ValueError: 返回体里没有可读的内容
        """
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        response = await self._post_chat(
            self._client,
            {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
        )
        response.raise_for_status()

        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ValueError(f"{self.provider_name} returned an unexpected envelope") from exc

        if not isinstance(content, str) or not content.strip():
            raise ValueError(f"{self.provider_name} returned empty content")
        return content

    async def _post_chat(
        self,
        client: httpx.AsyncClient,
        payload: dict[str, Any],
        attempts: int = 2,
        backoff: float = 1.5,
    ) -> httpx.Response:
        """
        POST a chat-completion request, retrying transient failures.

        The scoring clients used to issue exactly one attempt, so a single
        429/5xx/timeout dropped the article into the fallback path. Retrying
        with a short backoff covers the common transient cases without turning
        a rate limit into a retry storm.

        Raises:
            httpx.HTTPStatusError: for non-retryable status codes.
            httpx.HTTPError: when every attempt failed at the transport level.
        """
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                response = await client.post("", json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                logger.warning(
                    "%s request failed (attempt %d/%d): %s",
                    self.provider_name, attempt, attempts, exc,
                )
            else:
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    status_code = exc.response.status_code
                    if status_code not in _RETRYABLE_STATUS or attempt >= attempts:
                        raise
                    last_error = exc
                    logger.warning(
                        "%s returned %d (attempt %d/%d)",
                        self.provider_name, status_code, attempt, attempts,
                    )
                else:
                    return response
            if attempt < attempts:
                await asyncio.sleep(backoff * attempt)

        assert last_error is not None
        raise last_error

    async def score_article(self, article: dict, domain: dict) -> dict[str, Any]:
        """
        对单篇文章评分

        Args:
            article: 文章数据，包含 title, content_summary, full_content, published_at 等字段
            domain: 领域配置，包含 keywords 等字段

        Returns:
            评分结果字典，包含 depth_score, uniqueness_score, relevance_score, reasoning
        """
        # 准备输入数据
        title = article.get("title", "")
        summary = article.get("content_summary", "")[:500]
        content_preview = article.get("full_content", "")[:500]
        keywords = ", ".join(domain.get("keywords", []))
        published_date = article.get("published_at", "")

        # 生成Prompt
        prompt = get_quality_scoring_prompt(
            title=title,
            summary=summary,
            content_preview=content_preview,
            keywords=keywords,
            published_date=published_date,
            language="zh"
        )

        try:
            response = await self._post_chat(
                self._client,
                {
                    "model": self.model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0,
                    "max_tokens": 500
                },
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(f"{self.DISPLAY_NAME} API error: {e.response.status_code} - {e.response.text}")
            return self._fallback_score(article, domain, retryable=True)
        except Exception as e:
            logger.error(f"{self.DISPLAY_NAME} scoring error: {e}")
            return self._fallback_score(article, domain, retryable=True)

        # A malformed envelope (not JSON at all, or a shape we do not know)
        # is a protocol/API problem, not a scoring problem: retry it.
        try:
            result = response.json()
            content = result["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            logger.error(f"{self.DISPLAY_NAME} returned an unexpected response envelope: {e}")
            return self._fallback_score(article, domain, retryable=True)

        # The response arrived but its content is not a JSON object we can
        # read (usually a markdown fence or surrounding prose). Score with the
        # documented defaults and flag it, instead of dropping the article:
        # a skipped article never receives a p2 score and is re-billed on
        # every scoring tick.
        try:
            score_data = extract_json_object(content)
        except ValueError as e:
            logger.warning(f"Failed to parse {self.DISPLAY_NAME} response: {e}")
            return self._fallback_score(article, domain, retryable=False, parse_failed=True)

        return {
            "depth_score": coerce_score(score_data.get("depth_score")),
            "uniqueness_score": coerce_score(score_data.get("uniqueness_score")),
            "relevance_score": coerce_score(score_data.get("relevance_score")),
            "reasoning": coerce_reasoning(score_data.get("reasoning")),
            "provider": self.provider_name,
            "model": self.model
        }

    def _fallback_score(
        self, article: dict, domain: dict, retryable: bool = True, parse_failed: bool = False
    ) -> dict[str, Any]:
        """
        返回降级评分（当API调用失败或响应无法解析时）

        Args:
            article: 文章数据
            domain: 领域配置
            retryable: True 表示可重试的调用失败（网络/限流/5xx），调用方
                应跳过该文章并在下一轮重试；False 表示响应已收到但无法解析，
                调用方应直接落库默认分，避免无限重试与重复计费。
            parse_failed: 标记"响应收到但不是可识别的 JSON"。不设 error 标志
                （否则该文章永远拿不到 p2 分数且每轮重复计费），但保留标记
                便于上层统计解析失败率。

        Returns:
            默认评分结果
        """
        result = {
            "depth_score": 0.5,
            "uniqueness_score": 0.5,
            "relevance_score": 0.5,
            "reasoning": "API调用失败，使用默认评分",
            "provider": self.provider_name,
            "model": self.model,
        }
        if retryable:
            result["error"] = True
        if parse_failed:
            result["parse_failed"] = True
        return result

    async def batch_score(
        self,
        articles: list[dict],
        domain: dict,
        batch_size: int = 5
    ) -> list[dict[str, Any]]:
        """
        批量评分文章

        Args:
            articles: 文章列表
            domain: 领域配置
            batch_size: 每批处理的数量

        Returns:
            评分结果列表
        """
        results: list[dict[str, Any]] = []

        for i in range(0, len(articles), batch_size):
            batch = articles[i:i + batch_size]
            tasks = [self.score_article(article, domain) for article in batch]

            batch_results = await asyncio.gather(*tasks, return_exceptions=True)

            for idx, result in enumerate(batch_results):
                if isinstance(result, Exception):
                    logger.error(f"Error scoring article {i + idx}: {result}")
                    results.append(self._fallback_score(batch[idx], domain))
                else:
                    # gather(return_exceptions=True) 时理论上非 Exception 的
                    # BaseException（如子任务被取消）也会走到这里；正常运行
                    # 只会是 dict，cast 仅为收窄类型
                    results.append(cast("dict[str, Any]", result))

            # 添加延迟避免速率限制
            if i + batch_size < len(articles):
                await asyncio.sleep(0.5)

        return results

    async def health_check(self) -> bool:
        """
        健康检查，验证API连接是否正常

        Returns:
            bool: 连接是否正常
        """
        try:
            response = await self._client.post(
                "",
                json={
                    "model": self.model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 10
                },
                timeout=10.0
            )
            return response.status_code == 200
        except Exception as e:
            logger.error(f"{self.DISPLAY_NAME} health check failed: {e}")
            return False

    async def close(self) -> None:
        """关闭HTTP客户端"""
        if self._client:
            await self._client.aclose()

    async def __aenter__(self) -> "LLMClient":
        """异步上下文管理器入口"""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: "TracebackType | None",
    ) -> None:
        """异步上下文管理器退出，清理资源"""
        await self.close()
