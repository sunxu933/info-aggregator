"""
Relevance Scorer - Embedding-based semantic similarity scoring.

Calculates cosine similarity between article embeddings and domain centroids
to determine how relevant an article is to a specific knowledge domain.
"""


import numpy as np

from app.services.embedding import get_embedding_service
from app.utils.logger import get_logger

logger = get_logger(__name__)


class RelevanceScorer:
    """
    基于嵌入向量的相关性评分器

    使用余弦相似度计算文章与领域主题的相关性分数。
    """

    def __init__(self, embedding_service=None):
        """
        初始化相关性评分器

        Args:
            embedding_service: 可选的嵌入服务实例，如果不提供则使用默认单例
        """
        self.embedding = embedding_service or get_embedding_service()
        self._domain_centroids: dict[int, np.ndarray] = {}

    async def calculate_relevance(
        self,
        article_embedding: np.ndarray,
        domain_centroid: np.ndarray,
    ) -> float:
        """
        计算余弦相似度

        Args:
            article_embedding: 文章嵌入向量
            domain_centroid: 领域中心向量

        Returns:
            相似度分数 (0-1)
        """
        # 确保向量是numpy数组
        article_vec = np.asarray(article_embedding).flatten()
        domain_vec = np.asarray(domain_centroid).flatten()

        # 计算余弦相似度: dot(a,b) / (norm(a) * norm(b))
        dot_product = np.dot(article_vec, domain_vec)
        norm_a = np.linalg.norm(article_vec)
        norm_b = np.linalg.norm(domain_vec)

        if norm_a == 0 or norm_b == 0:
            logger.warning("Zero vector encountered in similarity calculation")
            return 0.0

        similarity = dot_product / (norm_a * norm_b)

        # 确保结果在[0, 1]范围内
        return float(max(0.0, min(1.0, similarity)))

    async def calculate_for_article(
        self,
        article: dict,
        domain: dict,
    ) -> float:
        """
        为文章计算相关性分数

        Args:
            article: 文章数据，应包含title, content等字段
            domain: 领域数据，应包含embedding向量

        Returns:
            相关性分数 (0-1)
        """
        try:
            # 获取或生成文章嵌入
            article_embedding = article.get("embedding")
            if article_embedding is None:
                # 从文章内容生成嵌入
                text = self._prepare_article_text(article)
                article_embedding = await self.embedding.encode(text)

            # 获取领域中心向量
            domain_centroid = domain.get("embedding")
            if domain_centroid is None:
                logger.warning(f"Domain {domain.get('id')} missing embedding")
                return 0.5

            # 计算相似度
            return await self.calculate_relevance(article_embedding, domain_centroid)

        except Exception as e:
            logger.error(f"Error calculating relevance for article {article.get('id')}: {e}")
            return 0.5

    async def batch_calculate(
        self,
        articles: list[dict],
        domain: dict,
        batch_size: int = 32,
    ) -> list[float]:
        """
        批量计算文章相关性

        Args:
            articles: 文章列表
            domain: 领域数据
            batch_size: 批处理大小

        Returns:
            相关性分数列表
        """
        scores = []

        # 获取领域中心向量一次
        domain_centroid = domain.get("embedding")
        if domain_centroid is None:
            logger.warning(f"Domain {domain.get('id')} missing embedding")
            return [0.5] * len(articles)

        # 分批处理
        for i in range(0, len(articles), batch_size):
            batch = articles[i:i + batch_size]

            # 批量获取文章嵌入
            texts = [self._prepare_article_text(article) for article in batch]

            try:
                embeddings = await self.embedding.batch_encode(texts)

                # 计算每个文章的相似度
                for _article, embedding in zip(batch, embeddings, strict=False):
                    score = await self.calculate_relevance(embedding, domain_centroid)
                    scores.append(score)

            except Exception as e:
                logger.error(f"Error in batch {i//batch_size}: {e}")
                # 为失败的批次使用默认分数
                scores.extend([0.5] * len(batch))

        return scores

    def _prepare_article_text(self, article: dict) -> str:
        """
        准备用于嵌入生成的文本

        Args:
            article: 文章数据

        Returns:
            组合后的文本字符串
        """
        parts = []

        # 标题权重最高
        title = article.get("title", "")
        if title:
            parts.append(f"标题: {title}")

        # 摘要
        excerpt = article.get("excerpt", "")
        if excerpt:
            parts.append(f"摘要: {excerpt}")

        # 完整内容（可能截断以避免超过上下文限制）
        content = article.get("content", "")
        if content:
            # 取前2000字符
            parts.append(f"内容: {content[:2000]}")

        return "\n\n".join(parts)

    def set_domain_centroid(self, domain_id: int, centroid: np.ndarray):
        """
        缓存领域中心向量

        Args:
            domain_id: 领域ID
            centroid: 领域中心向量
        """
        self._domain_centroids[domain_id] = np.asarray(centroid)

    def get_domain_centroid(self, domain_id: int) -> np.ndarray | None:
        """
        获取缓存的领域中心向量

        Args:
            domain_id: 领域ID

        Returns:
            领域中心向量或None
        """
        return self._domain_centroids.get(domain_id)

    def clear_cache(self):
        """清除缓存的领域中心向量"""
        self._domain_centroids.clear()

    async def close(self):
        """关闭评分器并释放资源"""
        if hasattr(self.embedding, "close"):
            await self.embedding.close()
