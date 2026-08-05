"""
Scoring Pipeline - End-to-end article scoring workflow.

⚠ NOT WIRED INTO PRODUCTION (as of 2026-08-04):
    This pipeline is fully implemented and tested (see test_scoring_pipeline.py)
    but is **not called by the Celery scoring tasks**. The active production
    scoring path lives inline in ``app/tasks/scoring_tasks.py``.

    See the tech-debt note at the top of ``scoring_tasks.py`` for why re-wiring
    is deferred (ORM/dict data-model mismatch + algorithm divergence). This
    module is retained as a ready-to-use design; the migration path is to
    port the task's inline relevance/importance logic into the service-layer
    scorers (``stage1/``) first, then switch the tasks to call this pipeline.

Orchestrates the complete two-stage scoring process including:
- Stage 1: Fast heuristic scoring
- Candidate selection
- Stage 2: LLM-based deep analysis
- Score aggregation and ranking
"""

from typing import Any

from app.db.redis import get_redis
from app.services.scoring.aggregator import ScoreAggregator
from app.services.scoring.cache import ScoreCache
from app.services.scoring.ranker import Ranker
from app.services.scoring.stage1 import HeuristicScorer, RelevanceScorer, TimelinessScorer
from app.services.scoring.stage2 import Stage2Scorer
from app.utils.logger import get_logger

logger = get_logger(__name__)


class ScoringPipeline:
    """
    评分流程管道

    协调完整的两阶段评分流程。
    """

    # 默认配置
    DEFAULT_CANDIDATE_COUNT = 100
    DEFAULT_TOP_N = 20
    DEFAULT_MIN_STAGE1_SCORE = 0.5
    DEFAULT_BATCH_SIZE = 10

    def __init__(
        self,
        redis_client=None,
        embedding_service=None,
        llm_provider: str = "deepseek",
        llm_api_key: str | None = None,
        candidate_count: int = DEFAULT_CANDIDATE_COUNT,
        top_n: int = DEFAULT_TOP_N,
        min_stage1_score: float = DEFAULT_MIN_STAGE1_SCORE,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ):
        """
        初始化评分流程

        Args:
            redis_client: Redis客户端
            embedding_service: 嵌入服务
            llm_provider: LLM提供商
            llm_api_key: LLM API密钥
            candidate_count: 候选文章数量
            top_n: 最终Top N数量
            min_stage1_score: 最低阶段一分数
            batch_size: LLM批处理大小
        """
        self.redis = redis_client
        self.candidate_count = candidate_count
        self.top_n = top_n
        self.min_stage1_score = min_stage1_score
        self.batch_size = batch_size

        # 初始化评分组件
        self.relevance_scorer = RelevanceScorer(embedding_service)
        self.timeliness_scorer = TimelinessScorer()
        self.heuristic_scorer = HeuristicScorer()

        self.stage2_scorer = Stage2Scorer(
            provider=llm_provider,
            api_key=llm_api_key,
            redis_client=redis_client,
        )

        self.aggregator = ScoreAggregator()
        self.ranker = Ranker(top_n=top_n, candidate_n=candidate_count)
        self.cache = ScoreCache(redis_client)

    async def score_articles(
        self,
        articles: list[dict],
        domain: dict,
        use_cache: bool = True,
    ) -> list[dict]:
        """
        完整的两阶段评分流程

        Args:
            articles: 待评分文章列表
            domain: 领域配置
            use_cache: 是否使用缓存

        Returns:
            评分后的文章列表 (已排序)
        """
        logger.info(f"Starting scoring pipeline for {len(articles)} articles")

        try:
            # 阶段一: 快速启发式评分
            articles = await self._run_stage1(articles, domain, use_cache)

            # 选择候选文章进入阶段二
            candidates = self.ranker.select_candidates(
                articles,
                n=self.candidate_count,
                min_score=self.min_stage1_score,
            )

            logger.info(f"Selected {len(candidates)} candidates for stage 2")

            # 阶段二: LLM深度分析
            if candidates:
                candidates = await self._run_stage2(candidates, domain, use_cache)

                # 将阶段二分数合并回原文章列表
                articles = self._merge_stage2_results(articles, candidates)

            # 聚合分数
            articles = await self.aggregator.aggregate_articles(articles)

            # 排序选择Top N
            ranked_articles = self.ranker.select_top_n(articles, n=self.top_n)

            logger.info(f"Scoring pipeline completed. Top {len(ranked_articles)} articles selected")

            return ranked_articles

        except Exception as e:
            logger.error(f"Scoring pipeline failed: {e}")
            raise

    async def _run_stage1(
        self,
        articles: list[dict],
        domain: dict,
        use_cache: bool = True,
    ) -> list[dict]:
        """
        执行阶段一评分

        Args:
            articles: 文章列表
            domain: 领域配置
            use_cache: 是否使用缓存

        Returns:
            添加了阶段一分数的文章列表
        """
        logger.info("Running Stage 1 scoring...")

        for article in articles:
            article_id = article.get("id")

            # 检查缓存
            if use_cache:
                cached_score = await self.cache.get_stage1_score(article_id)
                if cached_score is not None:
                    article["stage1_score"] = cached_score
                    continue

            # 计算相关性分数
            try:
                relevance = await self.relevance_scorer.calculate_for_article(article, domain)
            except Exception as e:
                logger.warning(f"Relevance scoring failed for article {article_id}: {e}")
                relevance = 0.5

            # 计算时效性分数
            try:
                timeliness = await self.timeliness_scorer.calculate_for_article(article)
            except Exception as e:
                logger.warning(f"Timeliness scoring failed for article {article_id}: {e}")
                timeliness = 0.5

            # 计算启发式分数
            try:
                heuristic = self.heuristic_scorer.calculate_heuristic(article)
            except Exception as e:
                logger.warning(f"Heuristic scoring failed for article {article_id}: {e}")
                heuristic = 0.5

            # 存储分数
            article["p1_relevance_score"] = relevance
            article["p1_timeliness_score"] = timeliness
            article["p1_importance_score"] = heuristic
            article["heuristic_score"] = heuristic
            article["timeliness_score"] = timeliness

            # 计算阶段一聚合分数
            stage1_score = self.aggregator.aggregate_stage1(article)
            article["stage1_score"] = stage1_score

            # 缓存结果
            if use_cache:
                await self.cache.set_stage1_score(
                    article_id,
                    relevance,
                    timeliness,
                    heuristic,
                    stage1_score,
                )

        logger.info("Stage 1 scoring completed")
        return articles

    async def _run_stage2(
        self,
        candidates: list[dict],
        domain: dict,
        use_cache: bool = True,
    ) -> list[dict]:
        """
        执行阶段二评分

        Args:
            candidates: 候选文章列表
            domain: 领域配置
            use_cache: 是否使用缓存

        Returns:
            添加了阶段二分数的文章列表
        """
        logger.info("Running Stage 2 scoring...")

        # 检查缓存并分离未缓存的
        cached = []
        to_score = []

        for article in candidates:
            article_id = article.get("id")

            if use_cache:
                cached_result = await self.cache.get_stage2_score(article_id)
                if cached_result:
                    article["depth_score"] = cached_result.get("depth")
                    article["uniqueness_score"] = cached_result.get("uniqueness")
                    article["p2_relevance_score"] = cached_result.get("relevance")
                    article["stage2_confidence"] = cached_result.get("confidence")
                    article["stage2_reasoning"] = cached_result.get("reasoning")
                    cached.append(article)
                    continue

            to_score.append(article)

        logger.info(f"Stage 2 cache: {len(cached)} cached, {len(to_score)} to score")

        # 批量LLM评分
        if to_score:
            try:
                results = await self.stage2_scorer.score_candidates(
                    to_score,
                    domain,
                    batch_size=self.batch_size,
                )

                # 合并结果
                for article, result in zip(to_score, results, strict=False):
                    article["depth_score"] = result.get("depth_score")
                    article["uniqueness_score"] = result.get("uniqueness_score")
                    article["p2_relevance_score"] = result.get("relevance_score")
                    article["stage2_confidence"] = result.get("confidence")
                    article["stage2_reasoning"] = result.get("reasoning")

                    # 缓存结果
                    if use_cache and not result.get("error"):
                        await self.cache.set_stage2_score(
                            article.get("id"),
                            result.get("depth_score"),
                            result.get("uniqueness_score"),
                            result.get("relevance_score"),
                            result.get("confidence"),
                            result.get("reasoning"),
                        )

            except Exception as e:
                logger.error(f"Stage 2 LLM scoring failed: {e}")
                # 为失败的文章设置默认分数
                for article in to_score:
                    article["depth_score"] = 0.5
                    article["uniqueness_score"] = 0.5
                    article["p2_relevance_score"] = 0.5
                    article["stage2_confidence"] = 0.0
                    article["stage2_reasoning"] = "LLM评分失败"

        logger.info("Stage 2 scoring completed")
        return cached + to_score

    def _merge_stage2_results(
        self,
        all_articles: list[dict],
        candidates: list[dict],
    ) -> list[dict]:
        """
        将阶段二结果合并回原文章列表

        Args:
            all_articles: 所有文章列表
            candidates: 包含阶段二分数的候选文章

        Returns:
            更新后的文章列表
        """
        candidate_map = {a.get("id"): a for a in candidates}

        for article in all_articles:
            article_id = article.get("id")
            if article_id in candidate_map:
                candidate = candidate_map[article_id]
                article["depth_score"] = candidate.get("depth_score")
                article["uniqueness_score"] = candidate.get("uniqueness_score")
                article["p2_relevance_score"] = candidate.get("p2_relevance_score")
                article["stage2_confidence"] = candidate.get("stage2_confidence")
                article["stage2_reasoning"] = candidate.get("stage2_reasoning")

        return all_articles

    async def score_single_article(
        self,
        article: dict,
        domain: dict,
        run_stage2: bool = True,
        use_cache: bool = True,
    ) -> dict:
        """
        评分单篇文章

        Args:
            article: 文章数据
            domain: 领域配置
            run_stage2: 是否运行阶段二
            use_cache: 是否使用缓存

        Returns:
            评分后的文章
        """
        article_id = article.get("id")

        # 阶段一评分
        if use_cache:
            cached = await self.cache.get_stage1_score(article_id)
            if cached:
                article["stage1_score"] = cached
            else:
                article = await self._run_stage1([article], domain, use_cache)
                article = article[0] if article else article
        else:
            article = (await self._run_stage1([article], domain, use_cache))[0]

        # 阶段二评分
        if run_stage2:
            if use_cache:
                cached = await self.cache.get_stage2_score(article_id)
                if cached:
                    article["depth_score"] = cached.get("depth")
                    article["uniqueness_score"] = cached.get("uniqueness")
                    article["p2_relevance_score"] = cached.get("relevance")
                    article["stage2_confidence"] = cached.get("confidence")
                    article["stage2_reasoning"] = cached.get("reasoning")
                else:
                    result = await self.stage2_scorer.score_single_article(article, domain)
                    article["depth_score"] = result.get("depth_score")
                    article["uniqueness_score"] = result.get("uniqueness_score")
                    article["p2_relevance_score"] = result.get("relevance_score")
                    article["stage2_confidence"] = result.get("confidence")
                    article["stage2_reasoning"] = result.get("reasoning")
            else:
                result = await self.stage2_scorer.score_single_article(article, domain)
                article["depth_score"] = result.get("depth_score")
                article["uniqueness_score"] = result.get("uniqueness_score")
                article["p2_relevance_score"] = result.get("relevance_score")
                article["stage2_confidence"] = result.get("confidence")
                article["stage2_reasoning"] = result.get("reasoning")

        # 聚合最终分数
        article["stage1_score"] = self.aggregator.aggregate_stage1(article)
        article["stage2_score"] = self.aggregator.aggregate_stage2(article) if article.get("depth_score") else None
        article["final_score"] = self.aggregator.calculate_final(article)

        return article

    async def get_pipeline_stats(self) -> dict[str, Any]:
        """
        获取流程统计信息

        Returns:
            流程统计
        """
        cache_stats = await self.cache.get_cache_stats()

        return {
            "cache": cache_stats,
            "config": {
                "candidate_count": self.candidate_count,
                "top_n": self.top_n,
                "min_stage1_score": self.min_stage1_score,
                "batch_size": self.batch_size,
            },
        }

    async def close(self):
        """关闭流程并释放资源"""
        if self.stage2_scorer:
            await self.stage2_scorer.close()
        if self.relevance_scorer:
            await self.relevance_scorer.close()


async def create_scoring_pipeline(
    llm_provider: str = "deepseek",
    llm_api_key: str | None = None,
    candidate_count: int = 100,
    top_n: int = 20,
    **kwargs
) -> ScoringPipeline:
    """
    创建评分流程管道的工厂函数

    Args:
        llm_provider: LLM提供商
        llm_api_key: LLM API密钥
        candidate_count: 候选文章数量
        top_n: 最终Top N数量
        **kwargs: 其他配置参数

    Returns:
        ScoringPipeline实例
    """
    redis_client = await get_redis()

    return ScoringPipeline(
        redis_client=redis_client,
        llm_provider=llm_provider,
        llm_api_key=llm_api_key,
        candidate_count=candidate_count,
        top_n=top_n,
        **kwargs
    )
