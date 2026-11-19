"""
Vector-based deduplication using semantic similarity.

Uses embeddings to detect semantically similar content.
"""


from typing import cast

import numpy as np

from app.services.embedding.base import EmbeddingService
from app.services.embedding.factory import get_embedding_service
from app.utils.logger import get_logger

from ..models import ArticleData

logger = get_logger(__name__)


class VectorDeduplicator:
    """
    Deduplicator based on vector similarity.

    Uses text embeddings to detect semantically similar content.
    """

    # Similarity threshold for considering content as duplicates
    DEFAULT_THRESHOLD = 0.90

    # Maximum batch size for encoding (to avoid API limits)
    MAX_BATCH_SIZE = 100

    # Default embedding dimension fallback
    DEFAULT_EMBEDDING_DIM = 384

    def __init__(
        self,
        embedding_service: EmbeddingService | None = None,
        threshold: float = DEFAULT_THRESHOLD,
    ) -> None:
        """
        Initialize the vector deduplicator.

        Args:
            embedding_service: Service for generating embeddings
            threshold: Similarity threshold (0-1)
        """
        self.embedding_service = embedding_service
        self.threshold = threshold
        self._logger = logger
        self._embedding_cache: dict[str, np.ndarray | None] = {}

        # Validate threshold
        if not 0 <= threshold <= 1:
            raise ValueError(f"Threshold must be between 0 and 1, got {threshold}")

        # Warn if no embedding service
        if not embedding_service:
            self._logger.warning("No embedding service provided, vector deduplication disabled")

    async def check_vector_similarity(
        self,
        content1: str,
        content2: str,
    ) -> float:
        """
        Calculate semantic similarity between two texts.

        Public method for checking vector similarity.

        Args:
            content1: First content
            content2: Second content

        Returns:
            Similarity score (0-1)
        """
        if not self.embedding_service:
            self._logger.warning("Cannot check similarity: no embedding service")
            return 0.0

        if not content1 or not content2:
            return 0.0

        try:
            # Generate embeddings
            embeddings = await self.batch_encode([content1, content2])

            if len(embeddings) < 2 or embeddings[0] is None or embeddings[1] is None:
                # 拿不到向量（该层不可用/内容为空占位）：诚实返回 0，
                # 不能拿 None 去算余弦相似度
                return 0.0

            # Calculate cosine similarity
            similarity = self.calculate_cosine_similarity(embeddings[0], embeddings[1])

            return round(similarity, 4)

        except Exception as e:
            self._logger.error(f"Error calculating vector similarity: {e}")
            return 0.0

    async def check_similarity(
        self,
        content1: str,
        content2: str,
    ) -> float:
        """
        Alias for check_vector_similarity for backward compatibility.

        Args:
            content1: First content
            content2: Second content

        Returns:
            Similarity score (0-1)
        """
        return await self.check_vector_similarity(content1, content2)

    def calculate_cosine_similarity(
        self,
        vec1: np.ndarray,
        vec2: np.ndarray,
    ) -> float:
        """
        Calculate cosine similarity between two vectors.

        Public method for vector similarity calculation.

        Args:
            vec1: First vector
            vec2: Second vector

        Returns:
            Similarity score (0-1)
        """
        # Flatten if needed
        v1 = vec1.flatten()
        v2 = vec2.flatten()

        # Calculate dot product and norms
        dot_product = np.dot(v1, v2)
        norm1 = np.linalg.norm(v1)
        norm2 = np.linalg.norm(v2)

        # Avoid division by zero
        if norm1 == 0 or norm2 == 0:
            return 0.0

        return float(dot_product / (norm1 * norm2))

    def _cosine_similarity(self, vec1: np.ndarray, vec2: np.ndarray) -> float:
        """
        Internal alias for calculate_cosine_similarity.

        Args:
            vec1: First vector
            vec2: Second vector

        Returns:
            Similarity score (0-1)
        """
        return self.calculate_cosine_similarity(vec1, vec2)

    async def batch_encode(
        self,
        contents: list[str],
    ) -> list[np.ndarray | None]:
        """
        Generate embeddings for multiple texts.

        Handles large batches by splitting into smaller chunks.

        历史 bug: 这里把空内容过滤掉后才发给 embedding API，返回的向量
        序列与 ``contents`` 下标错位 —— 调用方拿 ``embeddings[i]`` 算出的
        是别人的相似度；文章靠后时直接越界 IndexError，又被外层 except
        吞成空结果，整个向量去重层静默失效。

        现在对空内容返回占位 ``None``（保持下标对齐），且不给 API 发空请求。

        Args:
            contents: List of texts to encode

        Returns:
            与 ``contents`` 下标对齐的向量列表；空内容或该批拿不到向量的
            位置为 None（调用方必须把 None 视为"无向量，跳过比较"）
        """
        if not self.embedding_service:
            raise RuntimeError("No embedding service available")

        results: list[np.ndarray | None] = [None] * len(contents)
        for index, content in enumerate(contents):
            if content in self._embedding_cache:
                results[index] = self._embedding_cache[content]

        valid_indices = [
            i
            for i, content in enumerate(contents)
            if content and content.strip() and content not in self._embedding_cache
        ]
        if not valid_indices:
            return results

        try:
            for start in range(0, len(valid_indices), self.MAX_BATCH_SIZE):
                batch_indices = valid_indices[start:start + self.MAX_BATCH_SIZE]
                embeddings = await self.embedding_service.batch_encode(
                    [contents[j] for j in batch_indices]
                )

                if isinstance(embeddings, list):
                    embeddings = np.array(embeddings)
                if len(embeddings) == 0:
                    continue

                for offset, j in enumerate(batch_indices):
                    if offset >= len(embeddings):
                        break
                    vector = np.asarray(embeddings[offset])
                    results[j] = vector
                    self._embedding_cache[contents[j]] = vector

            return results

        except Exception as e:
            self._logger.error(f"Error generating embeddings: {e}")

            # 整体失败时全部置 None：调用方把 None 视为"该层不可用"并跳过
            # 向量比较。之前这里返回零向量，每对相似度都算出 0.0，向量层
            # 静默退化成 no-op 还装作跑过了；返回 None 是诚实的结果。
            return [None] * len(contents)

    def _get_embedding_dimension(self) -> int:
        """
        Get the embedding dimension from the service or use default.

        Returns:
            int: The embedding dimension
        """
        if self.embedding_service and hasattr(self.embedding_service, 'dimension'):
            # hasattr 已确认属性存在；EmbeddingService 未静态声明 dimension，
            # 运行时按约定是 int，cast 收窄
            return cast(int, self.embedding_service.dimension)
        return self.DEFAULT_EMBEDDING_DIM

    async def find_duplicates(
        self,
        articles: list[ArticleData],
    ) -> list[tuple[ArticleData, ArticleData]]:
        """
        Find articles with semantically similar content.

        Args:
            articles: List of articles to check

        Returns:
            List of (article, duplicate) tuples
        """
        if not self.embedding_service or len(articles) < 2:
            return []

        try:
            # Prepare content for comparison
            # Use title + excerpt for efficiency
            contents = [
                self._prepare_article_content(a)
                for a in articles
            ]

            # Generate embeddings
            embeddings = await self.batch_encode(contents)

            if not embeddings:
                return []

            # Find duplicates
            duplicates = []

            for i in range(len(articles)):
                for j in range(i + 1, len(articles)):
                    # 空内容文章没有向量（占位 None）：跳过比较。
                    # 拿错位向量算相似度或直接越界都是老 bug 的根源。
                    # 上面的 None 检查已保证非空；mypy 无法收窄下标表达式，cast。
                    if embeddings[i] is None or embeddings[j] is None:
                        continue
                    similarity = self.calculate_cosine_similarity(
                        cast("np.ndarray", embeddings[i]),
                        cast("np.ndarray", embeddings[j]),
                    )

                    if similarity >= self.threshold:
                        duplicates.append((articles[i], articles[j]))
                        self._logger.debug(
                            f"Found duplicate pair: {articles[i].title[:50]}... "
                            f"with similarity {similarity:.4f}"
                        )

            return duplicates

        except Exception as e:
            self._logger.error(f"Error finding vector duplicates: {e}")
            return []

    async def find_duplicate_groups(
        self,
        articles: list[ArticleData],
    ) -> list[list[ArticleData]]:
        """
        Find groups of semantically similar articles.

        Args:
            articles: List of articles to group

        Returns:
            List of article groups
        """
        if not self.embedding_service or len(articles) < 2:
            return []

        try:
            # Prepare content
            contents = [
                self._prepare_article_content(a)
                for a in articles
            ]

            # Generate embeddings
            embeddings = await self.batch_encode(contents)

            if not embeddings:
                return []

            # Build similarity matrix
            n = len(articles)
            similarity_matrix = np.zeros((n, n))

            for i in range(n):
                for j in range(i + 1, n):
                    # 空内容占位 None：相似度保持 0，不参与成组
                    # 上面的 None 检查已保证非空；mypy 无法收窄下标表达式，cast。
                    if embeddings[i] is None or embeddings[j] is None:
                        continue
                    sim = self.calculate_cosine_similarity(
                        cast("np.ndarray", embeddings[i]),
                        cast("np.ndarray", embeddings[j]),
                    )
                    similarity_matrix[i, j] = sim
                    similarity_matrix[j, i] = sim

            # Find connected components above threshold
            groups = self._find_connected_components(
                similarity_matrix,
                self.threshold,
            )

            # Convert to article groups
            article_groups = []
            for group_indices in groups:
                if len(group_indices) > 1:
                    article_groups.append([articles[i] for i in group_indices])
                    self._logger.debug(
                        f"Found duplicate group of size {len(group_indices)}"
                    )

            return article_groups

        except Exception as e:
            self._logger.error(f"Error finding duplicate groups: {e}")
            return []

    def _prepare_article_content(self, article: ArticleData) -> str:
        """
        Prepare article content for embedding.

        Args:
            article: Article to prepare

        Returns:
            Prepared content string
        """
        parts = []

        if article.title:
            parts.append(article.title)

        if article.excerpt:
            parts.append(article.excerpt)

        # Fallback to content if no excerpt
        if not parts and article.content:
            # Use first 500 chars for efficiency
            parts.append(article.content[:500])

        return " ".join(parts) if parts else ""

    def _find_connected_components(
        self,
        matrix: np.ndarray,
        threshold: float,
    ) -> list[list[int]]:
        """
        Find connected components in similarity matrix.

        Uses DFS to find clusters of similar articles.

        Args:
            matrix: Similarity matrix
            threshold: Threshold for edge connection

        Returns:
            List of connected component indices
        """
        n = matrix.shape[0]
        visited = [False] * n
        components = []

        def dfs(node: int, component: list[int]) -> None:
            visited[node] = True
            component.append(node)

            for neighbor in range(n):
                if not visited[neighbor] and matrix[node, neighbor] >= threshold:
                    dfs(neighbor, component)

        for i in range(n):
            if not visited[i]:
                component: list[int] = []
                dfs(i, component)
                if component:
                    components.append(component)

        return components

    async def deduplicate_by_content(
        self,
        articles: list[ArticleData],
        keep_first: bool = True,
    ) -> list[ArticleData]:
        """
        Remove duplicates based on content similarity.

        Args:
            articles: List of articles to deduplicate
            keep_first: Whether to keep the first article in each duplicate group

        Returns:
            Deduplicated list of articles
        """
        if not self.embedding_service or len(articles) < 2:
            return articles

        # Find duplicate groups
        duplicate_groups = await self.find_duplicate_groups(articles)

        if not duplicate_groups:
            return articles

        # Collect indices to remove
        to_remove = set()

        for group in duplicate_groups:
            if keep_first:
                # Keep first, remove rest
                for article in group[1:]:
                    # Find index in original list
                    try:
                        idx = articles.index(article)
                        to_remove.add(idx)
                    except ValueError:
                        continue
            else:
                # Remove all (unlikely scenario)
                for article in group:
                    try:
                        idx = articles.index(article)
                        to_remove.add(idx)
                    except ValueError:
                        continue

        removed_count = len(to_remove)
        self._logger.info(f"Removed {removed_count} duplicate articles via vector deduplication")

        # Return filtered list
        return [
            article for i, article in enumerate(articles)
            if i not in to_remove
        ]

    async def check_article_duplicate(
        self,
        article: ArticleData,
        existing_articles: list[ArticleData],
    ) -> bool:
        """
        Check if an article is duplicate of any existing articles.

        Args:
            article: Article to check
            existing_articles: List of existing articles to compare against

        Returns:
            True if duplicate found
        """
        if not self.embedding_service or not existing_articles:
            return False

        for existing in existing_articles:
            similarity = await self.check_vector_similarity(
                self._prepare_article_content(article),
                self._prepare_article_content(existing),
            )

            if similarity >= self.threshold:
                self._logger.debug(
                    f"Article '{article.title[:50]}...' is duplicate of "
                    f"'{existing.title[:50]}...' (similarity: {similarity:.4f})"
                )
                return True

        return False

    async def get_similarity_matrix(
        self,
        articles: list[ArticleData],
    ) -> np.ndarray:
        """
        Get full similarity matrix for a list of articles.

        Args:
            articles: List of articles

        Returns:
            Similarity matrix (n x n)
        """
        if not self.embedding_service or len(articles) < 2:
            return np.array([])

        try:
            contents = [
                self._prepare_article_content(a)
                for a in articles
            ]

            embeddings = await self.batch_encode(contents)

            if not embeddings or all(e is None for e in embeddings):
                # 一个向量都拿不到（该层不可用）：诚实返回空矩阵
                return np.array([])

            n = len(articles)
            similarity_matrix = np.zeros((n, n))

            for i in range(n):
                for j in range(i + 1, n):
                    # 空内容占位 None：相似度保持 0
                    # 上面的 None 检查已保证非空；mypy 无法收窄下标表达式，cast。
                    if embeddings[i] is None or embeddings[j] is None:
                        continue
                    sim = self.calculate_cosine_similarity(
                        cast("np.ndarray", embeddings[i]),
                        cast("np.ndarray", embeddings[j]),
                    )
                    similarity_matrix[i, j] = sim
                    similarity_matrix[j, i] = sim

            return similarity_matrix

        except Exception as e:
            self._logger.error(f"Error generating similarity matrix: {e}")
            return np.array([])


# Convenience function for creating a vector deduplicator
async def create_vector_deduplicator(
    provider: str | None = None,
    threshold: float = VectorDeduplicator.DEFAULT_THRESHOLD,
) -> VectorDeduplicator:
    """
    Create a VectorDeduplicator with an embedding service.

    Args:
        provider: Embedding provider name (jina, zhipu, openai)
        threshold: Similarity threshold

    Returns:
        Configured VectorDeduplicator instance
    """
    try:
        embedding_service = get_embedding_service()
        return VectorDeduplicator(
            embedding_service=embedding_service,
            threshold=threshold,
        )
    except Exception as e:
        logger.error(f"Failed to create vector deduplicator: {e}")
        # Return deduplicator without embedding service
        return VectorDeduplicator(embedding_service=None, threshold=threshold)
