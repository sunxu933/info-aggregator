"""
Score Cache - Redis-based caching for scoring results.

Provides caching for both Stage 1 and Stage 2 scores to avoid
recomputation and improve performance.
"""

import json
from datetime import timedelta

from app.utils.logger import get_logger

logger = get_logger(__name__)


class ScoreCache:
    """
    评分缓存 - Redis存储

    缓存评分结果以避免重复计算。
    """

    # 缓存过期时间
    STAGE1_TTL = timedelta(hours=24)    # 阶段一分数缓存1天
    STAGE2_TTL = timedelta(days=7)     # 阶段二分数缓存7天
    AGGREGATED_TTL = timedelta(hours=12)  # 聚合分数缓存12小时

    # 缓存键前缀
    STAGE1_PREFIX = "score:stage1"
    STAGE2_PREFIX = "score:stage2"
    AGGREGATED_PREFIX = "score:aggregated"

    def __init__(self, redis_client=None):
        """
        初始化评分缓存

        Args:
            redis_client: Redis客户端实例
        """
        self.redis = redis_client

    async def get_score(self, article_id: int) -> dict | None:
        """
        获取缓存的评分(所有阶段)

        Args:
            article_id: 文章ID

        Returns:
            缓存的评分结果或None
        """
        if not self.redis:
            return None

        try:
            key = self._make_key(self.AGGREGATED_PREFIX, article_id)
            cached_data = await self.redis.get(key)

            if cached_data:
                return json.loads(cached_data)

        except Exception as e:
            logger.warning(f"Failed to get cached score for article {article_id}: {e}")

        return None

    async def set_score(self, article_id: int, score: dict):
        """
        缓存评分结果(所有阶段)

        Args:
            article_id: 文章ID
            score: 评分结果
        """
        if not self.redis:
            return

        try:
            key = self._make_key(self.AGGREGATED_PREFIX, article_id)
            ttl_seconds = int(self.AGGREGATED_TTL.total_seconds())

            await self.redis.setex(
                key,
                ttl_seconds,
                json.dumps(score, ensure_ascii=False),
            )

            logger.debug(f"Cached aggregated score for article {article_id}")

        except Exception as e:
            logger.warning(f"Failed to cache score for article {article_id}: {e}")

    async def get_stage1_score(self, article_id: int) -> float | None:
        """
        获取阶段一分数

        Args:
            article_id: 文章ID

        Returns:
            阶段一分数或None
        """
        cached = await self.get_score(article_id)
        if cached:
            return cached.get("stage1_score")
        return None

    async def set_stage1_score(
        self,
        article_id: int,
        relevance: float,
        timeliness: float,
        heuristic: float,
        aggregated: float,
    ):
        """
        缓存阶段一分数

        Args:
            article_id: 文章ID
            relevance: 相关性分数
            timeliness: 时效性分数
            heuristic: 启发式分数
            aggregated: 聚合分数
        """
        if not self.redis:
            return

        try:
            key = self._make_key(self.STAGE1_PREFIX, article_id)
            ttl_seconds = int(self.STAGE1_TTL.total_seconds())

            data = {
                "relevance": relevance,
                "timeliness": timeliness,
                "heuristic": heuristic,
                "aggregated": aggregated,
            }

            await self.redis.setex(
                key,
                ttl_seconds,
                json.dumps(data, ensure_ascii=False),
            )

            logger.debug(f"Cached stage1 score for article {article_id}")

        except Exception as e:
            logger.warning(f"Failed to cache stage1 score for article {article_id}: {e}")

    async def get_stage2_score(self, article_id: int) -> dict | None:
        """
        获取阶段二分数

        Args:
            article_id: 文章ID

        Returns:
            阶段二评分结果或None
        """
        if not self.redis:
            return None

        try:
            key = self._make_key(self.STAGE2_PREFIX, article_id)
            cached_data = await self.redis.get(key)

            if cached_data:
                return json.loads(cached_data)

        except Exception as e:
            logger.warning(f"Failed to get cached stage2 score for article {article_id}: {e}")

        return None

    async def set_stage2_score(
        self,
        article_id: int,
        depth: float,
        uniqueness: float,
        relevance: float,
        confidence: float,
        reasoning: str | None = None,
    ):
        """
        缓存阶段二分数

        Args:
            article_id: 文章ID
            depth: 深度分数
            uniqueness: 独特性分数
            relevance: 相关性分数
            confidence: 置信度
            reasoning: 推理说明
        """
        if not self.redis:
            return

        try:
            key = self._make_key(self.STAGE2_PREFIX, article_id)
            ttl_seconds = int(self.STAGE2_TTL.total_seconds())

            data = {
                "depth": depth,
                "uniqueness": uniqueness,
                "relevance": relevance,
                "confidence": confidence,
                "reasoning": reasoning,
            }

            await self.redis.setex(
                key,
                ttl_seconds,
                json.dumps(data, ensure_ascii=False, default=str),
            )

            logger.debug(f"Cached stage2 score for article {article_id}")

        except Exception as e:
            logger.warning(f"Failed to cache stage2 score for article {article_id}: {e}")

    async def invalidate_article(self, article_id: int):
        """
        使文章缓存失效

        Args:
            article_id: 文章ID
        """
        if not self.redis:
            return

        try:
            # 删除所有相关缓存
            keys = [
                self._make_key(self.STAGE1_PREFIX, article_id),
                self._make_key(self.STAGE2_PREFIX, article_id),
                self._make_key(self.AGGREGATED_PREFIX, article_id),
            ]

            await self.redis.delete(*keys)
            logger.info(f"Invalidated cache for article {article_id}")

        except Exception as e:
            logger.warning(f"Failed to invalidate cache for article {article_id}: {e}")

    async def invalidate_domain(self, domain_id: int):
        """
        使领域相关缓存失效

        Args:
            domain_id: 领域ID
        """
        if not self.redis:
            return

        try:
            # 使用scan查找所有相关键
            pattern = f"{self.STAGE1_PREFIX}:domain:{domain_id}:*"
            keys = []

            async for key in self.redis.scan_iter(match=pattern):
                keys.append(key)

            if keys:
                await self.redis.delete(*keys)
                logger.info(f"Invalidated {len(keys)} cache entries for domain {domain_id}")

        except Exception as e:
            logger.warning(f"Failed to invalidate cache for domain {domain_id}: {e}")

    async def clear_all(self):
        """清除所有评分缓存"""
        if not self.redis:
            return

        try:
            patterns = [
                f"{self.STAGE1_PREFIX}:*",
                f"{self.STAGE2_PREFIX}:*",
                f"{self.AGGREGATED_PREFIX}:*",
            ]

            total_deleted = 0
            for pattern in patterns:
                keys = []
                async for key in self.redis.scan_iter(match=pattern):
                    keys.append(key)

                if keys:
                    await self.redis.delete(*keys)
                    total_deleted += len(keys)

            logger.info(f"Cleared {total_deleted} score cache entries")

        except Exception as e:
            logger.error(f"Failed to clear score cache: {e}")

    async def get_cache_stats(self) -> dict:
        """
        获取缓存统计信息

        Returns:
            缓存统计
        """
        if not self.redis:
            return {"total": 0, "stage1": 0, "stage2": 0, "aggregated": 0}

        try:
            stats = {}

            for prefix, name in [
                (self.STAGE1_PREFIX, "stage1"),
                (self.STAGE2_PREFIX, "stage2"),
                (self.AGGREGATED_PREFIX, "aggregated"),
            ]:
                pattern = f"{prefix}:*"
                keys = []
                async for key in self.redis.scan_iter(match=pattern):
                    keys.append(key)
                stats[name] = len(keys)

            stats["total"] = sum(stats.values())
            return stats

        except Exception as e:
            logger.error(f"Failed to get cache stats: {e}")
            return {"error": str(e)}

    async def warm_cache(
        self,
        article_scores: dict[int, dict],
        score_type: str = "aggregated",
    ):
        """
        预热缓存

        批量设置缓存数据。

        Args:
            article_scores: 文章ID到评分的映射
            score_type: 分数类型 (stage1, stage2, aggregated)
        """
        if not self.redis or not article_scores:
            return

        try:
            prefix_map = {
                "stage1": self.STAGE1_PREFIX,
                "stage2": self.STAGE2_PREFIX,
                "aggregated": self.AGGREGATED_PREFIX,
            }

            prefix = prefix_map.get(score_type, self.AGGREGATED_PREFIX)

            for article_id, score_data in article_scores.items():
                key = self._make_key(prefix, article_id)
                ttl_seconds = int(self.AGGREGATED_TTL.total_seconds())

                await self.redis.setex(
                    key,
                    ttl_seconds,
                    json.dumps(score_data, ensure_ascii=False, default=str),
                )

            logger.info(f"Warmed cache with {len(article_scores)} {score_type} scores")

        except Exception as e:
            logger.error(f"Failed to warm cache: {e}")

    def _make_key(self, prefix: str, article_id: int) -> str:
        """
        生成缓存键

        Args:
            prefix: 键前缀
            article_id: 文章ID

        Returns:
            完整缓存键
        """
        return f"{prefix}:{article_id}"

    async def check_cache_hit_rate(self, sample_size: int = 100) -> dict:
        """
        检查缓存命中率

        Args:
            sample_size: 样本大小

        Returns:
            命中率统计
        """
        # 这是一个简化实现，实际应用中可能需要更复杂的采样逻辑
        stats = await self.get_cache_stats()
        total = stats.get("total", 0)

        return {
            "total_cached": total,
            "sample_size": sample_size,
            "estimated_hit_rate": min(1.0, total / max(sample_size, 1)),
        }
