"""
Batch Scorer

Manages batch article scoring with caching, progress tracking, and error handling.
"""

import hashlib
import json
import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from .base import LLMClient

logger = logging.getLogger(__name__)


class ScoreStats:
    """评分统计结果"""

    def __init__(
        self,
        total: int = 0,
        successful: int = 0,
        failed: int = 0,
        cached: int = 0,
        avg_depth: float = 0.0,
        avg_uniqueness: float = 0.0,
        avg_relevance: float = 0.0
    ):
        self.total = total
        self.successful = successful
        self.failed = failed
        self.cached = cached
        self.avg_depth = avg_depth
        self.avg_uniqueness = avg_uniqueness
        self.avg_relevance = avg_relevance

    def to_dict(self) -> dict[str, Any]:
        """转换为字典"""
        return {
            "total": self.total,
            "successful": self.successful,
            "failed": self.failed,
            "cached": self.cached,
            "avg_depth": round(self.avg_depth, 3),
            "avg_uniqueness": round(self.avg_uniqueness, 3),
            "avg_relevance": round(self.avg_relevance, 3)
        }


class BatchScorer:
    """
    批量评分器 - 管理LLM调用、缓存、进度
    """

    # 默认缓存过期时间：7天
    DEFAULT_CACHE_TTL = timedelta(days=7)

    def __init__(
        self,
        llm_client: LLMClient,
        redis_client=None,
        cache_ttl: timedelta = DEFAULT_CACHE_TTL
    ):
        """
        初始化批量评分器

        Args:
            llm_client: LLM客户端实例
            redis_client: Redis客户端（可选，用于缓存）
            cache_ttl: 缓存过期时间
        """
        self.llm = llm_client
        self.redis = redis_client
        self.cache_ttl = cache_ttl

    async def batch_score(
        self,
        articles: list[dict],
        domain: dict,
        batch_size: int = 10,
        use_cache: bool = True,
        progress_callback: Callable | None = None
    ) -> list[dict[str, Any]]:
        """
        批量评分文章

        Args:
            articles: 文章列表，每篇文章应包含 id, title, content_summary, full_content 等字段
            domain: 领域配置
            batch_size: 每批处理的数量
            use_cache: 是否使用缓存
            progress_callback: 进度回调函数，接收 (current, total) 参数

        Returns:
            评分结果列表，按文章顺序返回
        """
        total = len(articles)
        results = [None] * total
        pending_indices = []
        cached_count = 0

        # 第一阶段：检查缓存
        if use_cache:
            for idx, article in enumerate(articles):
                article_id = article.get("id")
                if article_id:
                    cached_score = await self._get_cached_score(article_id)
                    if cached_score:
                        results[idx] = cached_score
                        cached_count += 1
                        if progress_callback:
                            progress_callback(idx + 1, total)
                    else:
                        pending_indices.append((idx, article))
                else:
                    pending_indices.append((idx, article))

            logger.info(f"Found {cached_count} cached scores out of {total} articles")
        else:
            pending_indices = [(idx, article) for idx, article in enumerate(articles)]

        # 第二阶段：批量调用LLM
        if pending_indices:
            pending_articles = [article for _, article in pending_indices]

            try:
                batch_results = await self.llm.batch_score(
                    pending_articles,
                    domain,
                    batch_size=batch_size
                )

                # 将结果填入正确位置
                for (idx, article), score in zip(pending_indices, batch_results, strict=False):
                    results[idx] = score

                    # 缓存结果
                    article_id = article.get("id")
                    if article_id and use_cache and not score.get("error"):
                        await self._cache_score(article_id, score)

                    if progress_callback:
                        progress_callback(len([r for r in results if r is not None]), total)

            except Exception as e:
                logger.error(f"Batch scoring failed: {e}")
                # 填充失败位置为默认值
                for idx, article in pending_indices:
                    if results[idx] is None:
                        results[idx] = self._default_score(article, domain)

        return results

    def _get_cache_key(self, article_id: str) -> str:
        """
        生成缓存键

        Args:
            article_id: 文章ID

        Returns:
            缓存键
        """
        return f"llm_score:{self.llm.provider_name}:{self.llm.model}:{article_id}"

    def _get_content_hash(self, article: dict) -> str:
        """
        生成文章内容哈希，用于内容级别的缓存

        Args:
            article: 文章数据

        Returns:
            内容哈希值
        """
        content_str = json.dumps({
            "title": article.get("title", ""),
            "content": article.get("full_content", "") or article.get("content_summary", "")
        }, sort_keys=True, ensure_ascii=False)

        return hashlib.sha256(content_str.encode()).hexdigest()[:16]

    def _get_content_cache_key(self, content_hash: str) -> str:
        """
        生成基于内容哈希的缓存键

        Args:
            content_hash: 内容哈希

        Returns:
            内容缓存键
        """
        return f"llm_score:content:{self.llm.provider_name}:{self.llm.model}:{content_hash}"

    async def _get_cached_score(self, article_id: str) -> dict[str, Any] | None:
        """
        获取缓存评分

        Args:
            article_id: 文章ID

        Returns:
            缓存的评分结果，如果不存在则返回None
        """
        if not self.redis:
            return None

        try:
            cache_key = self._get_cache_key(article_id)
            cached_data = await self.redis.get(cache_key)

            if cached_data:
                return json.loads(cached_data)
        except Exception as e:
            logger.warning(f"Failed to get cached score for article {article_id}: {e}")

        return None

    async def _cache_score(self, article_id: str, score: dict[str, Any]):
        """
        缓存评分结果

        Args:
            article_id: 文章ID
            score: 评分结果
        """
        if not self.redis:
            return

        try:
            cache_key = self._get_cache_key(article_id)
            ttl_seconds = int(self.cache_ttl.total_seconds())

            await self.redis.setex(
                cache_key,
                ttl_seconds,
                json.dumps(score, ensure_ascii=False)
            )
            logger.debug(f"Cached score for article {article_id}")
        except Exception as e:
            logger.warning(f"Failed to cache score for article {article_id}: {e}")

    async def cache_scores(
        self,
        article_scores: dict[str, dict[str, Any]],
        mark_cached: bool = True
    ) -> int:
        """
        批量缓存评分结果

        Args:
            article_scores: 文章ID到评分结果的映射
            mark_cached: 是否在结果中标记为已缓存

        Returns:
            成功缓存的数量
        """
        if not self.redis:
            logger.warning("No Redis client available for caching")
            return 0

        cached_count = 0
        ttl_seconds = int(self.cache_ttl.total_seconds())

        try:
            # 使用管道批量操作
            pipeline = self.redis.pipeline()

            for article_id, score in article_scores.items():
                cache_key = self._get_cache_key(article_id)
                score_data = dict(score)

                # 标记为已缓存（用于区分新计算的评分）
                if mark_cached:
                    score_data["cached"] = True

                pipeline.setex(
                    cache_key,
                    ttl_seconds,
                    json.dumps(score_data, ensure_ascii=False)
                )
                cached_count += 1

            await pipeline.execute()
            logger.info(f"Batch cached {cached_count} scores")

        except Exception as e:
            logger.error(f"Failed to batch cache scores: {e}")

        return cached_count

    def _default_score(self, article: dict, domain: dict) -> dict[str, Any]:
        """
        返回默认评分（当评分失败时）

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
            "reasoning": "评分失败，使用默认值",
            "provider": self.llm.provider_name,
            "model": self.llm.model,
            "error": True
        }

    async def clear_cache(self, article_id: str | None = None):
        """
        清除缓存

        Args:
            article_id: 要清除的文章ID，如果为None则清除该LLM的所有缓存
        """
        if not self.redis:
            logger.warning("No Redis client available for cache clearing")
            return

        try:
            if article_id:
                cache_key = self._get_cache_key(article_id)
                await self.redis.delete(cache_key)
                logger.info(f"Cleared cache for article {article_id}")
            else:
                # 清除该LLM提供商的所有缓存
                pattern = f"llm_score:{self.llm.provider_name}:{self.llm.model}:*"
                keys = []
                async for key in self.redis.scan_iter(match=pattern):
                    keys.append(key)

                if keys:
                    await self.redis.delete(*keys)
                    logger.info(f"Cleared {len(keys)} cached scores")
        except Exception as e:
            logger.error(f"Failed to clear cache: {e}")

    def aggregate_results(self, results: list[dict[str, Any]]) -> ScoreStats:
        """
        聚合评分结果，计算统计信息

        Args:
            results: 评分结果列表

        Returns:
            ScoreStats: 统计结果
        """
        total = len(results)
        successful = 0
        failed = 0
        cached = 0

        depth_sum = 0.0
        uniqueness_sum = 0.0
        relevance_sum = 0.0
        valid_count = 0

        for result in results:
            if not result:
                failed += 1
                continue

            if result.get("error"):
                failed += 1
            else:
                successful += 1

            if result.get("cached"):
                cached += 1

            # 累加分数（仅对有效结果）
            depth = result.get("depth_score", 0.0)
            uniqueness = result.get("uniqueness_score", 0.0)
            relevance = result.get("relevance_score", 0.0)

            if all(isinstance(v, (int, float)) for v in [depth, uniqueness, relevance]):
                depth_sum += depth
                uniqueness_sum += uniqueness
                relevance_sum += relevance
                valid_count += 1

        # 计算平均值
        avg_depth = depth_sum / valid_count if valid_count > 0 else 0.0
        avg_uniqueness = uniqueness_sum / valid_count if valid_count > 0 else 0.0
        avg_relevance = relevance_sum / valid_count if valid_count > 0 else 0.0

        return ScoreStats(
            total=total,
            successful=successful,
            failed=failed,
            cached=cached,
            avg_depth=avg_depth,
            avg_uniqueness=avg_uniqueness,
            avg_relevance=avg_relevance
        )

    async def batch_score_with_stats(
        self,
        articles: list[dict],
        domain: dict,
        batch_size: int = 10,
        use_cache: bool = True,
        progress_callback: Callable | None = None
    ) -> tuple[list[dict[str, Any]], ScoreStats]:
        """
        批量评分文章并返回统计信息

        Args:
            articles: 文章列表
            domain: 领域配置
            batch_size: 每批处理的数量
            use_cache: 是否使用缓存
            progress_callback: 进度回调函数

        Returns:
            (评分结果列表, 统计信息)
        """
        results = await self.batch_score(
            articles=articles,
            domain=domain,
            batch_size=batch_size,
            use_cache=use_cache,
            progress_callback=progress_callback
        )

        stats = self.aggregate_results(results)

        return results, stats

    async def get_cache_stats(self) -> dict[str, Any]:
        """
        获取缓存统计信息

        Returns:
            缓存统计信息
        """
        if not self.redis:
            return {"cached_count": 0, "provider": self.llm.provider_name}

        try:
            pattern = f"llm_score:{self.llm.provider_name}:{self.llm.model}:*"
            keys = []
            async for key in self.redis.scan_iter(match=pattern):
                keys.append(key)

            return {
                "cached_count": len(keys),
                "provider": self.llm.provider_name,
                "model": self.llm.model
            }
        except Exception as e:
            logger.error(f"Failed to get cache stats: {e}")
            return {"cached_count": 0, "provider": self.llm.provider_name}

    async def close(self):
        """关闭评分器，释放资源"""
        if self.llm:
            await self.llm.close()
