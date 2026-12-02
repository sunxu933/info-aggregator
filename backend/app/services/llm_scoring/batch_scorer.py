"""
Batch Scorer

Manages batch article scoring with caching, progress tracking, and error handling.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

from .base import LLMClient
from .prompts import QUALITY_SCORING_PROMPT_VERSION

if TYPE_CHECKING:
    from redis.asyncio import Redis

logger = logging.getLogger(__name__)

# A10: 「读取-判断-自增」必须原子完成。之前的 INCRBY → 判断 → DECRBY 是
# 三次独立往返，并发批次同时越过判断点时会一起拿到 allowed=True，
# 日限额被打穿。Lua 脚本在 Redis 单线程内原子执行，判断与回滚不可能被打断。
# KEYS[1] = 日计数键; ARGV[1] = increment; ARGV[2] = daily_limit; ARGV[3] = TTL 秒
# 返回: {allowed(1/0), incr 后的 count}
_DAILY_LIMIT_LUA = """
local count = redis.call('INCRBY', KEYS[1], ARGV[1])
if count == tonumber(ARGV[1]) then
    redis.call('EXPIRE', KEYS[1], ARGV[3])
end
if count > tonumber(ARGV[2]) then
    redis.call('DECRBY', KEYS[1], ARGV[1])
    return {0, count}
end
return {1, count}
"""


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
        redis_client: Redis | None = None,
        cache_ttl: timedelta = DEFAULT_CACHE_TTL,
        daily_limit: int | None = None,
    ):
        """
        初始化批量评分器

        Args:
            llm_client: LLM客户端实例
            redis_client: Redis客户端（可选，用于缓存）
            cache_ttl: 缓存过期时间
            daily_limit: 当日 LLM 调用上限（None = 从 settings 读；0 = 禁用）
        """
        self.llm = llm_client
        self.redis = redis_client
        self.cache_ttl = cache_ttl

        # Cost control: read daily_limit from settings if not provided
        if daily_limit is None:
            try:
                from app.core.config import get_settings
                daily_limit = get_settings().scoring_daily_limit
            except Exception:
                daily_limit = 200  # safe default if settings unavailable
        self.daily_limit = daily_limit
        try:
            from app.core.config import get_settings
            self.alert_threshold = get_settings().scoring_alert_threshold
        except Exception:
            self.alert_threshold = 0.8
        try:
            from app.core.config import get_settings
            self.per_user_daily_limit = get_settings().scoring_daily_limit_per_user
        except Exception:
            self.per_user_daily_limit = 0
        self._owner_id: str | None = None

        # 预注册日限额 Lua 脚本（redis-py 会自动处理 EVALSHA → EVAL 降级）。
        # 注册失败或注册结果不可调用（测试桩/极端环境）不致命：运行时
        # 退回非原子路径。
        self._daily_limit_script = None
        if redis_client is not None:
            try:
                script = redis_client.register_script(_DAILY_LIMIT_LUA)
                if callable(script):
                    self._daily_limit_script = script
            except Exception:
                self._daily_limit_script = None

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
        owner = domain.get("user_id")
        self._owner_id = str(owner) if owner is not None else None
        # 占位 None 会在下面按文章顺序全部替换；最终不会残留 None
        results: list[dict[str, Any] | None] = [None] * total
        pending_indices = []  # list of (idx, article, content_hash)
        cached_count = 0

        # 第一阶段：检查缓存（按 content_hash 语义去重，跨 article_id 也命中）
        if use_cache:
            for idx, article in enumerate(articles):
                content_hash = self._get_content_hash(article, domain)
                cached_score = await self._get_cached_score(content_hash=content_hash)
                if cached_score:
                    results[idx] = cached_score
                    cached_count += 1
                    if progress_callback:
                        progress_callback(idx + 1, total)
                else:
                    pending_indices.append((idx, article, content_hash))

            logger.info(f"Found {cached_count} cached scores out of {total} articles")
        else:
            pending_indices = [(idx, article, self._get_content_hash(article, domain)) for idx, article in enumerate(articles)]

        # 第二阶段：批量调用LLM
        # 2a) Cost control: 先检查日限额，超限直接降级为 default_score（不消耗 LLM 预算）
        if pending_indices:
            allowed, current_count = await self._check_and_increment_daily(
                len(pending_indices)
            )
            if allowed:
                allowed, current_count = await self._check_and_increment_owner(
                    len(pending_indices)
                )
                if not allowed:
                    await self._rollback_daily_quota(
                        len(pending_indices), include_owner=False
                    )
            if not allowed:
                logger.error(
                    f"LLM daily limit ({self.daily_limit}) exceeded "
                    f"(current={current_count}), degrading {len(pending_indices)} articles to default scores"
                )
                for idx, article, _ in pending_indices:
                    results[idx] = self._default_score(article, domain)
                # cached 的位置在阶段一已填，此处 pending 也已填 —— 不会残留 None
                return cast("list[dict[str, Any]]", results)

            # 2b) 实际调用 LLM
            pending_articles = [article for _, article, _ in pending_indices]

            try:
                batch_results = await self.llm.batch_score(
                    pending_articles,
                    domain,
                    batch_size=batch_size
                )
            except Exception as e:
                # LLM 调用整体失败 → 降级为 default 分数（与日限额超限同一降级路径）。
                # A10: 这批额度是先 incr 的，但 LLM 调用实际没有发生 ——
                # 必须 decrby 回滚，否则幽灵计数挤掉后续批次的真实额度。
                await self._rollback_daily_quota(len(pending_indices))
                logger.error(
                    f"LLM batch_score failed ({e}), degrading "
                    f"{len(pending_indices)} articles to default scores"
                )
                for idx, article, _ in pending_indices:
                    results[idx] = self._default_score(article, domain)
                # cached 的位置在阶段一已填，此处 pending 也已填 —— 不会残留 None
                return cast("list[dict[str, Any]]", results)

            # 将结果填入正确位置
            for (idx, article, content_hash), score in zip(pending_indices, batch_results, strict=False):
                results[idx] = score

                # 缓存结果（按 content_hash 语义键，跨 article_id 复用）。
                # parse_failed 的结果不缓存: 那是"拿到了但没读懂"的中性分,
                # 缓存 7 天等于把一次性格式故障固化一周。
                if use_cache and not score.get("error") and not score.get("parse_failed"):
                    await self._cache_score(content_hash, score, article_id=article.get("id"))

                if progress_callback:
                    progress_callback(len([r for r in results if r is not None]), total)

        # cached + 全部 pending 均已填分 —— 不会残留 None，cast 仅为收窄返回类型
        return cast("list[dict[str, Any]]", results)

    def _get_cache_key(self, article_id: str) -> str:
        """
        基于 article_id 的缓存键（保留旧接口以兼容历史调用方）。

        新代码应优先使用 :meth:`_get_content_cache_key`（基于 content_hash 语义去重），
        同一内容跨 article_id 也能命中缓存。
        """
        return f"llm_score:{self.llm.provider_name}:{self.llm.model}:{article_id}"

    def _get_content_hash(self, article: dict, domain: dict | None = None) -> str:
        content_str = json.dumps({
            "title": article.get("title", ""),
            "content": article.get("full_content", "") or article.get("content_summary", ""),
            "domain": {
                "id": (domain or {}).get("id"),
                "name": (domain or {}).get("name"),
                "description": (domain or {}).get("description"),
                "keywords": (domain or {}).get("keywords"),
                "semantic_config": (domain or {}).get("semantic_config"),
            },
            "prompt_version": QUALITY_SCORING_PROMPT_VERSION,
        }, sort_keys=True, ensure_ascii=False)

        return hashlib.sha256(content_str.encode()).hexdigest()[:16]

    def _get_content_cache_key(self, content_hash: str) -> str:
        """
        生成基于内容哈希的缓存键（推荐用法，语义去重）。
        """
        return f"llm_score:content:{self.llm.provider_name}:{self.llm.model}:{content_hash}"

    def _daily_counter_key(self) -> str:
        """Return Redis key for today's LLM call counter (UTC)."""
        return f"llm:calls:{datetime.now(UTC).strftime('%Y-%m-%d')}"

    def _owner_counter_key(self) -> str:
        return (
            f"llm:calls:user:{self._owner_id}:"
            f"{datetime.now(UTC).strftime('%Y-%m-%d')}"
        )

    async def _check_and_increment_owner(self, increment: int) -> tuple[bool, int]:
        if (
            self.per_user_daily_limit <= 0
            or not self.redis
            or self._owner_id is None
        ):
            return True, -1
        try:
            allowed, count = await self._run_daily_limit_check(
                self._owner_counter_key(), increment
            )
            return bool(allowed), count
        except Exception as exc:
            logger.warning(f"Failed to check per-user daily limit (fail-open): {exc}")
            return True, -1

    async def _check_and_increment_daily(self, increment: int = 1) -> tuple[bool, int]:
        """
        Increment daily LLM call counter and check against limit.

        A10: 判定走 Lua 脚本原子完成（并发批次不再越过限额）；脚本机制
        不可用时退回非原子的 incrby/decrby 路径（语义一致，只是不原子）。

        Args:
            increment: How many calls this batch will make (default 1).

        Returns:
            (allowed, current_count). When allowed is False the caller should
            degrade to default scores (skip LLM). current_count=-1 means Redis
            is unavailable (fail-open).
        """
        if self.daily_limit <= 0 or not self.redis:
            return True, -1
        try:
            key = self._daily_counter_key()
            allowed, count = await self._run_daily_limit_check(key, increment)

            if not allowed:
                # 超限：脚本/回退路径内部已回滚计数，这里直接降级
                return False, count

            usage_ratio = count / self.daily_limit
            if usage_ratio >= self.alert_threshold:
                logger.warning(
                    f"LLM daily usage at {count}/{self.daily_limit} "
                    f"({usage_ratio:.0%}), threshold={self.alert_threshold:.0%}"
                )
            return True, count
        except Exception as e:
            logger.warning(f"Failed to check daily limit (fail-open): {e}")
            return True, -1

    async def _run_daily_limit_check(self, key: str, increment: int) -> tuple[int, int]:
        """
        原子执行日限额「读取-判断-自增」，返回 (allowed, count)。

        优先走预注册的 Lua 脚本；脚本调用失败（测试桩 / 老代理不支持
        EVAL 等）退回非原子的 incrby/decrby 路径 —— 判定方向保守
        （宁可少用额度也不放行超额批次）。
        """
        if self._daily_limit_script is not None:
            try:
                result = await self._daily_limit_script(
                    keys=[key],
                    args=[increment, self.daily_limit, 48 * 3600],
                )
                return int(result[0]), int(result[1])
            except Exception as script_err:
                logger.warning(
                    "Daily-limit Lua script unavailable (%s), "
                    "falling back to non-atomic path",
                    script_err,
                )

        # ── 非原子回退路径（与脚本同语义）───────────────────────────
        # 调用方 _check_and_increment_daily 在 redis 为空时已 fail-open 返回，
        # 这里必然非 None；cast 仅为收窄类型，不改运行时行为
        redis = cast("Redis", self.redis)
        count = await redis.incrby(key, increment)
        if count == increment:
            # First call today — set 48h TTL (covers date rollover + grace)
            await redis.expire(key, 48 * 3600)

        if count > self.daily_limit:
            # Roll back the increment so retries tomorrow see the right number
            # (best-effort; if Redis is down here, the next batch will correct it).
            #
            # NOTE: this used to be ``async with contextlib.suppress(...)``.
            # ``contextlib.suppress`` is a *synchronous* context manager, so
            # the ``async with`` raised AttributeError, the outer except
            # turned it into fail-open, and the daily limit was silently
            # never enforced (the counter ran to 711 against a limit of 200).
            try:
                await redis.decrby(key, increment)
            except Exception as rollback_err:  # noqa: BLE001 - best effort
                logger.warning(
                    "Failed to roll back the daily LLM counter: %s", rollback_err
                )
            return 0, count

        return 1, count

    async def _rollback_daily_quota(
        self, amount: int, include_owner: bool = True
    ) -> None:
        if not self.redis or amount <= 0:
            return
        try:
            await self.redis.decrby(self._daily_counter_key(), amount)
        except Exception as e:
            logger.warning("Failed to roll back daily LLM quota: %s", e)
        if include_owner and self._owner_id is not None:
            try:
                await self.redis.decrby(self._owner_counter_key(), amount)
            except Exception as e:
                logger.warning("Failed to roll back per-user LLM quota: %s", e)

    async def _get_cached_score(
        self,
        article_id: str | None = None,
        content_hash: str | None = None,
    ) -> dict[str, Any] | None:
        """
        获取缓存评分。优先按 content_hash 查（语义去重，跨 article_id 命中），
        退化到 article_id（兼容旧数据）。
        """
        if not self.redis:
            return None

        # Try content_hash first (new behavior)
        keys_to_try = []
        if content_hash:
            keys_to_try.append(("content_hash", self._get_content_cache_key(content_hash)))
        if article_id:
            keys_to_try.append(("article_id", self._get_cache_key(article_id)))

        try:
            for label, cache_key in keys_to_try:
                cached_data = await self.redis.get(cache_key)
                if cached_data:
                    # 缓存写入端 json.dumps 的一定是评分 dict
                    return cast("dict[str, Any]", json.loads(cached_data))
        except Exception as e:
            logger.warning(f"Failed to get cached score (article_id={article_id}): {e}")

        return None

    async def _cache_score(
        self,
        cache_key_or_id: str,
        score: dict[str, Any],
        article_id: str | None = None,
    ) -> None:
        """
        缓存评分结果。

        主键（必传）：content_hash — 语义去重，未来相同内容会命中
        副键（可选）：article_id — 让其他系统按 article_id 也能查到

        Args:
            cache_key_or_id: 主键（约定为 content_hash）
            score: 评分结果
            article_id: 文章ID（可选，写入 article_id→content_hash 索引）
        """
        if not self.redis:
            return

        content_hash = cache_key_or_id
        try:
            ttl_seconds = int(self.cache_ttl.total_seconds())
            content_key = self._get_content_cache_key(content_hash)

            # 主键 + 副键 一起写
            pipeline = self.redis.pipeline()
            pipeline.setex(
                content_key,
                ttl_seconds,
                json.dumps(score, ensure_ascii=False),
            )
            if article_id:
                pipeline.setex(
                    self._get_cache_key(article_id),
                    ttl_seconds,
                    json.dumps(score, ensure_ascii=False),
                )
            await pipeline.execute()
            logger.debug(f"Cached score for content_hash={content_hash[:8]}... article_id={article_id}")
        except Exception as e:
            logger.warning(f"Failed to cache score for content_hash={content_hash[:8]}...: {e}")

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

    async def clear_cache(self, article_id: str | None = None) -> None:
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
                patterns = (
                    f"llm_score:{self.llm.provider_name}:{self.llm.model}:*",
                    f"llm_score:content:{self.llm.provider_name}:{self.llm.model}:*",
                )
                keys = set()
                for pattern in patterns:
                    async for key in self.redis.scan_iter(match=pattern):
                        keys.add(key)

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
            patterns = (
                f"llm_score:{self.llm.provider_name}:{self.llm.model}:*",
                f"llm_score:content:{self.llm.provider_name}:{self.llm.model}:*",
            )
            keys = set()
            for pattern in patterns:
                async for key in self.redis.scan_iter(match=pattern):
                    keys.add(key)

            return {
                "cached_count": len(keys),
                "provider": self.llm.provider_name,
                "model": self.llm.model
            }
        except Exception as e:
            logger.error(f"Failed to get cache stats: {e}")
            return {"cached_count": 0, "provider": self.llm.provider_name}

    async def close(self) -> None:
        """关闭评分器，释放资源"""
        if self.llm:
            await self.llm.close()
