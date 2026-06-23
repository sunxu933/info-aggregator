"""
LLM Client Base Class

Abstract base class defining the interface for LLM scoring clients.
"""

from abc import ABC, abstractmethod
from typing import Any


class LLMClient(ABC):
    """LLM客户端基类"""

    @property
    @abstractmethod
    def model(self) -> str:
        """模型名称"""
        pass

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """提供商名称"""
        pass

    @abstractmethod
    async def score_article(self, article: dict, domain: dict) -> dict[str, Any]:
        """
        对单篇文章评分

        Args:
            article: 文章数据，包含 title, content_summary, full_content, published_at 等字段
            domain: 领域配置，包含 keywords 等字段

        Returns:
            评分结果字典，包含 depth_score, uniqueness_score, relevance_score, reasoning
        """
        pass

    @abstractmethod
    async def batch_score(self, articles: list[dict], domain: dict, batch_size: int = 5) -> list[dict[str, Any]]:
        """
        批量评分文章

        Args:
            articles: 文章列表
            domain: 领域配置
            batch_size: 每批处理的数量

        Returns:
            评分结果列表
        """
        pass

    async def health_check(self) -> bool:
        """
        健康检查，验证API连接是否正常

        Returns:
            bool: 连接是否正常
        """
        return True

    async def __aenter__(self):
        """异步上下文管理器入口"""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """异步上下文管理器退出，清理资源"""
        await self.close()

    async def close(self):
        """
        关闭客户端，释放资源

        子类应重写此方法以实现具体的清理逻辑
        """
        pass  # pragma: no cover - base default, overridden by concrete clients
