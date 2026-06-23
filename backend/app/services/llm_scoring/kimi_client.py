"""
Kimi (Moonshot) LLM Client

Implements article scoring using Kimi/Moonshot API.
"""

import asyncio
import json
import logging
from typing import Any

import httpx

from .base import LLMClient
from .prompts import get_quality_scoring_prompt

logger = logging.getLogger(__name__)


class KimiClient(LLMClient):
    """Kimi (Moonshot) 客户端"""

    API_URL = "https://api.moonshot.cn/v1/chat/completions"
    DEFAULT_MODEL = "moonshot-v1-128k"
    ALTERNATIVE_MODELS = ["moonshot-v1-32k", "moonshot-v1-8k"]

    def __init__(self, api_key: str, model: str | None = None, timeout: float = 120.0):
        """
        初始化Kimi客户端

        Args:
            api_key: Moonshot API密钥
            model: 模型名称，默认使用 moonshot-v1-128k
            timeout: 请求超时时间（秒）
        """
        self.api_key = api_key
        self._model = model or self.DEFAULT_MODEL
        self.timeout = timeout

        self._client = httpx.AsyncClient(
            base_url=self.API_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout
        )

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider_name(self) -> str:
        return "kimi"

    async def score_article(self, article: dict, domain: dict) -> dict[str, Any]:
        """
        对单篇文章评分

        Args:
            article: 文章数据
            domain: 领域配置

        Returns:
            评分结果字典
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
            response = await self._client.post(
                "",
                json={
                    "model": self.model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0,
                    "max_tokens": 500
                }
            )
            response.raise_for_status()

            # 解析响应
            result = response.json()
            content = result["choices"][0]["message"]["content"]

            # 解析JSON结果
            score_data = json.loads(content)

            return {
                "depth_score": score_data.get("depth_score", 0.5),
                "uniqueness_score": score_data.get("uniqueness_score", 0.5),
                "relevance_score": score_data.get("relevance_score", 0.5),
                "reasoning": score_data.get("reasoning", ""),
                "provider": self.provider_name,
                "model": self.model
            }

        except httpx.HTTPStatusError as e:
            logger.error(f"Kimi API error: {e.response.status_code} - {e.response.text}")
            return self._fallback_score(article, domain)
        except (json.JSONDecodeError, KeyError) as e:
            logger.error(f"Failed to parse Kimi response: {e}")
            return self._fallback_score(article, domain)
        except Exception as e:
            logger.error(f"Kimi scoring error: {e}")
            return self._fallback_score(article, domain)

    def _fallback_score(self, article: dict, domain: dict) -> dict[str, Any]:
        """
        返回降级评分（当API调用失败时）

        Args:
            article: 文章数据
            domain: 领域配置

        Returns:
            默认评分结果
        """
        return {
            "depth_score": 0.5,
            "uniqueness_score": 0.5,
            "relevance_score": 0.5,
            "reasoning": "API调用失败，使用默认评分",
            "provider": self.provider_name,
            "model": self.model,
            "error": True
        }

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
        results = []

        for i in range(0, len(articles), batch_size):
            batch = articles[i:i + batch_size]
            tasks = [self.score_article(article, domain) for article in batch]

            batch_results = await asyncio.gather(*tasks, return_exceptions=True)

            for idx, result in enumerate(batch_results):
                if isinstance(result, Exception):
                    logger.error(f"Error scoring article {i + idx}: {result}")
                    results.append(self._fallback_score(batch[idx], domain))
                else:
                    results.append(result)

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
            logger.error(f"Kimi health check failed: {e}")
            return False

    async def close(self):
        """关闭HTTP客户端"""
        if self._client:
            await self._client.aclose()
