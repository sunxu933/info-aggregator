"""
Title-based deduplication using string similarity.

Uses Levenshtein distance and cosine similarity for title comparison.
"""

import asyncio
from typing import cast

import numpy as np

from app.utils.lazy_import import LazyAttr
from app.utils.logger import get_logger

from ..models import ArticleData

logger = get_logger(__name__)

# scikit-learn drags scipy in with it (~95 MB resident). Only the title
# comparison path needs it, so resolve it lazily instead of at import time.
TfidfVectorizer = LazyAttr("sklearn.feature_extraction.text", "TfidfVectorizer")
cosine_similarity = LazyAttr("sklearn.metrics.pairwise", "cosine_similarity")


class TitleDeduplicator:
    """
    Deduplicator based on title similarity.

    Uses multiple similarity metrics to detect duplicate or near-duplicate titles.
    """

    # Similarity threshold for considering titles as duplicates
    DEFAULT_THRESHOLD = 0.85

    def __init__(self, threshold: float = DEFAULT_THRESHOLD) -> None:
        """
        Initialize the title deduplicator.

        Args:
            threshold: Similarity threshold (0-1)
        """
        self.threshold = threshold
        self._logger = logger

    def set_similarity_threshold(self, threshold: float) -> None:
        """
        Set the similarity threshold for duplicate detection.

        Args:
            threshold: Similarity threshold (0-1), where 1.0 is exact match

        Raises:
            ValueError: If threshold is not between 0 and 1
        """
        if not 0 <= threshold <= 1:
            raise ValueError(f"Threshold must be between 0 and 1, got {threshold}")
        self.threshold = threshold

    def check_title_similarity(self, title1: str, title2: str) -> bool:
        """
        Check if two titles are similar above the threshold.

        Args:
            title1: First title
            title2: Second title

        Returns:
            True if similarity >= threshold, False otherwise
        """
        similarity = self.calculate_similarity(title1, title2)
        return bool(similarity >= self.threshold)

    def calculate_similarity(self, title1: str, title2: str) -> float:
        """
        Calculate similarity between two titles.

        Uses a combination of Levenshtein ratio and TF-IDF cosine similarity.

        Args:
            title1: First title
            title2: Second title

        Returns:
            Similarity score (0-1)
        """
        # Normalize titles
        t1 = self._normalize_title(title1)
        t2 = self._normalize_title(title2)

        if not t1 or not t2:
            return 0.0

        # Quick check for exact match
        if t1 == t2:
            return 1.0

        # Calculate Levenshtein ratio
        lev_ratio = self._levenshtein_ratio(t1, t2)

        # Calculate TF-IDF cosine similarity
        # _cosine_similarity 经 LazyAttr 动态解析返回 ndarray，下标取值是
        # np.float64（float 的子类），cast 收窄为 float（恒等操作）
        cosine_sim = cast(float, self._cosine_similarity([t1], [t2])[0])

        # Combine scores (weighted average)
        # Give more weight to Levenshtein for short titles
        if len(t1) < 30 or len(t2) < 30:
            combined = 0.7 * lev_ratio + 0.3 * cosine_sim
        else:
            combined = 0.5 * lev_ratio + 0.5 * cosine_sim

        return round(combined, 4)

    async def find_duplicates(
        self,
        articles: list[ArticleData],
    ) -> list[tuple[ArticleData, ArticleData]]:
        """
        Find articles with duplicate titles.

        Args:
            articles: List of articles to check

        Returns:
            List of (article, duplicate) tuples
        """
        # N7 (2026-11-06): O(N²) 的全对比较 + 每对重新 fit TfidfVectorizer +
        # O(len²) 纯 Python Levenshtein 曾把事件循环卡住分钟级。改为:
        #   1) 整段计算放线程池 (不阻塞事件循环);
        #   2) 归一化标题一次性算好, TF-IDF 矩阵一次 fit 得到全对 cosine;
        #   3) cosine 上界不足以达到阈值的对直接跳过 Levenshtein DP。
        # 重复判定 (>= threshold) 与旧逐对实现一致; cosine 分值因语料级
        # idf 与旧的两两拟合略有差异, 但只影响阈值边缘的极少数对。
        return await asyncio.to_thread(self._find_duplicates_sync, articles)

    def _find_duplicates_sync(
        self,
        articles: list[ArticleData],
    ) -> list[tuple[ArticleData, ArticleData]]:
        """Blocking implementation of :meth:`find_duplicates` (runs in a thread)."""
        duplicates: list[tuple[ArticleData, ArticleData]] = []
        norms = [self._normalize_title(a.title) for a in articles]
        sim = self._pairwise_combined_matrix(norms)

        seen_titles: dict[str, ArticleData] = {}
        for i, article in enumerate(articles):
            # Check against seen titles (与旧实现一致: 按插入顺序, 命中即止)
            for j, (seen_title, seen_article) in enumerate(seen_titles.items()):
                if sim[i, j] >= self.threshold:
                    duplicates.append((article, seen_article))
                    break

            # Add to seen titles if not found as duplicate
            seen_titles[article.title] = article

        return duplicates

    def _normalize_title(self, title: str) -> str:
        """
        Normalize title for comparison.

        Args:
            title: Title to normalize

        Returns:
            Normalized title
        """
        if not title:
            return ""

        import re

        # Convert to lowercase
        normalized = title.lower()

        # Remove extra whitespace
        normalized = re.sub(r"\s+", " ", normalized).strip()

        # Remove common punctuation (but keep word separators)
        normalized = re.sub(r'[^\w\s]', ' ', normalized)

        # Remove common stop words at start/end
        stop_words = {"a", "an", "the", "on", "in", "at", "to", "for", "of", "and"}

        words = normalized.split()

        # Remove stop words from start
        while words and words[0] in stop_words:
            words.pop(0)

        # Remove stop words from end
        while words and words[-1] in stop_words:
            words.pop()

        return " ".join(words)

    def _levenshtein_ratio(self, s1: str, s2: str) -> float:
        """
        Calculate Levenshtein distance ratio.

        Args:
            s1: First string
            s2: Second string

        Returns:
            Similarity ratio (0-1)
        """
        if s1 == s2:
            return 1.0

        if not s1 or not s2:
            return 0.0

        # Calculate Levenshtein distance
        distance = self._levenshtein_distance(s1, s2)

        # Calculate ratio
        max_len = max(len(s1), len(s2))
        ratio = 1.0 - (distance / max_len)

        return round(ratio, 4)

    def _levenshtein_distance(self, s1: str, s2: str) -> int:
        """
        Calculate Levenshtein distance between two strings.

        Args:
            s1: First string
            s2: Second string

        Returns:
            Edit distance
        """
        if len(s1) < len(s2):
            return self._levenshtein_distance(s2, s1)

        if len(s2) == 0:
            return len(s1)

        previous_row = list(range(len(s2) + 1))

        for i, c1 in enumerate(s1):
            current_row = [i + 1]

            for j, c2 in enumerate(s2):
                # Calculate insertions, deletions, and substitutions
                insertions = previous_row[j + 1] + 1
                deletions = current_row[j] + 1
                substitutions = previous_row[j] + (c1 != c2)

                current_row.append(min(insertions, deletions, substitutions))

            previous_row = current_row

        return previous_row[-1]

    def _pairwise_combined_matrix(self, norms: list[str]) -> np.ndarray:
        """全对组合相似度矩阵 (lev+cosine 加权, 判定口径与 calculate_similarity 一致)。

        cosine 一次 fit 全语料; 对「即使 Levenshtein=1.0 也达不到阈值」的对
        直接跳过 O(len²) 的 DP —— 实测不相关标题的 cosine 接近 0, 绝大多数
        对都会被剪掉。
        """
        n = len(norms)
        sim = np.zeros((n, n))
        if n < 2:
            return sim
        cos = self._batch_cosine_matrix(norms)
        threshold = self.threshold
        for i in range(n):
            t1 = norms[i]
            if not t1:
                continue
            for j in range(i + 1, n):
                t2 = norms[j]
                if not t2:
                    continue
                if t1 == t2:
                    combined = 1.0
                else:
                    # 与 calculate_similarity 相同的加权: 短标题偏重 Levenshtein
                    if len(t1) < 30 or len(t2) < 30:
                        w_lev, w_cos = 0.7, 0.3
                    else:
                        w_lev, w_cos = 0.5, 0.5
                    c = float(cos[i, j])
                    # 上界剪枝: combined 最大值 w_lev*1.0 + w_cos*c 仍 < 阈值
                    if w_lev + w_cos * c < threshold:
                        continue
                    combined = w_lev * self._levenshtein_ratio(t1, t2) + w_cos * c
                sim[i, j] = combined
                sim[j, i] = combined
        return sim

    def _batch_cosine_matrix(self, norms: list[str]) -> np.ndarray:
        """一次 fit 的全对 TF-IDF cosine 矩阵。"""
        try:
            vectorizer = TfidfVectorizer(
                analyzer="char_wb",
                ngram_range=(2, 3),
                min_df=1,
            )
            matrix = vectorizer.fit_transform(norms)
            # sklearn 的 TfidfVectorizer/cosine_similarity 经 LazyAttr 动态解析，
            # 静态类型为 Any；运行时返回 ndarray，cast 收窄
            return cast("np.ndarray", np.nan_to_num(cosine_similarity(matrix)))
        except Exception as e:
            self._logger.warning(f"TF-IDF similarity calculation failed: {e}")
            # Fallback to simple word overlap
            n = len(norms)
            m = np.zeros((n, n))
            for i in range(n):
                for j in range(i + 1, n):
                    v = self._simple_overlap(norms[i], norms[j])
                    m[i, j] = m[j, i] = v
            return m

    def _cosine_similarity(
        self,
        titles1: list[str],
        titles2: list[str],
    ) -> np.ndarray:
        """
        Calculate TF-IDF cosine similarity between title lists.

        Args:
            titles1: First list of titles
            titles2: Second list of titles

        Returns:
            Array of similarity scores
        """
        if not titles1 or not titles2:
            return np.array([])

        try:
            # Create TF-IDF vectors
            vectorizer = TfidfVectorizer(
                analyzer="char_wb",
                ngram_range=(2, 3),
                min_df=1,
            )

            # Fit on all titles
            all_titles = titles1 + titles2
            tfidf_matrix = vectorizer.fit_transform(all_titles)

            # Split back
            split_idx = len(titles1)
            matrix1 = tfidf_matrix[:split_idx]
            matrix2 = tfidf_matrix[split_idx:]

            # Calculate cosine similarity
            similarities = cosine_similarity(matrix1, matrix2)

            # LazyAttr 动态解析，静态类型 Any；运行时 diagonal() 返回 ndarray
            return cast("np.ndarray", similarities.diagonal())

        except Exception as e:
            self._logger.warning(f"TF-IDF similarity calculation failed: {e}")
            # Fallback to simple overlap
            return np.array([
                self._simple_overlap(t1, t2)
                for t1, t2 in zip(titles1, titles2, strict=False)
            ])

    def _simple_overlap(self, s1: str, s2: str) -> float:
        """Calculate simple word overlap ratio."""
        words1 = set(s1.split())
        words2 = set(s2.split())

        if not words1 or not words2:
            return 0.0

        intersection = words1.intersection(words2)
        union = words1.union(words2)

        return len(intersection) / len(union) if union else 0.0

    async def find_duplicate_groups(
        self,
        articles: list[ArticleData],
    ) -> list[list[ArticleData]]:
        """
        Find groups of articles with similar titles.

        Uses clustering to group similar titles together.

        Args:
            articles: List of articles to group

        Returns:
            List of article groups (each group has similar titles)
        """
        if len(articles) < 2:
            return []

        # N7: 与 _find_duplicates_sync 同款优化 —— 线程池 + 批量 TF-IDF + 剪枝
        norms = [self._normalize_title(a.title) for a in articles]
        return await asyncio.to_thread(self._find_duplicate_groups_sync, norms, articles)

    def _find_duplicate_groups_sync(
        self,
        norms: list[str],
        articles: list[ArticleData],
    ) -> list[list[ArticleData]]:
        """Blocking implementation of :meth:`find_duplicate_groups` (thread)."""
        similarity_matrix = self._pairwise_combined_matrix(norms)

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

        return article_groups

    def _find_connected_components(
        self,
        matrix: np.ndarray,
        threshold: float,
    ) -> list[list[int]]:
        """
        Find connected components in similarity matrix.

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
