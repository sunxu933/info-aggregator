"""
Stage 2 Scorer - LLM-based deep analysis scoring.

Implements the second stage of scoring using LLMs for:
- Content depth analysis
- Uniqueness/originality assessment
- Refined relevance scoring
"""

from typing import Any

from app.services.llm_scoring import BatchScorer, create_llm_client
from app.utils.logger import get_logger

logger = get_logger(__name__)


class Stage2Scorer:
    """
    阶段二评分器 - LLM深度分析

    使用大语言模型对候选文章进行深度质量分析。
    """

    # LLM评分维度
    DIMENSION_DEPTH = "depth"           # 内容深度
    DIMENSION_UNIQUENESS = "uniqueness" # 独特性
    DIMENSION_RELEVANCE = "relevance"   # 相关性精排

    def __init__(
        self,
        provider: str = "deepseek",
        api_key: str | None = None,
        redis_client=None,
    ):
        """
        初始化阶段二评分器

        Args:
            provider: LLM提供商 (deepseek, kimi, glm)
            api_key: API密钥
            redis_client: Redis客户端(可选，用于缓存)
        """
        self.provider = provider

        try:
            self.llm_client = create_llm_client(
                provider=provider,
                api_key=api_key,
            )
        except Exception as e:
            logger.error(f"Failed to create LLM client: {e}")
            self.llm_client = None

        self.batch_scorer = BatchScorer(
            self.llm_client,
            redis_client,
        ) if self.llm_client else None

    async def score_candidates(
        self,
        candidates: list[dict],
        domain: dict,
        batch_size: int = 10,
    ) -> list[dict[str, Any]]:
        """
        对候选文章进行LLM评分

        Args:
            candidates: 候选文章列表，应包含必要的文章信息
            domain: 领域配置
            batch_size: 每批处理的数量

        Returns:
            评分结果列表
        """
        if self.batch_scorer is None:
            logger.warning("LLM scorer not available, using default scores")
            return self._default_scores(candidates)

        try:
            results = await self.batch_scorer.batch_score(
                articles=candidates,
                domain=domain,
                batch_size=batch_size,
            )
            return results

        except Exception as e:
            logger.error(f"Stage 2 scoring failed: {e}")
            return self._default_scores(candidates)

    async def calculate_depth_scores(self, llm_results: list[dict]) -> list[float]:
        """
        提取深度分数

        Args:
            llm_results: LLM评分结果列表

        Returns:
            深度分数列表
        """
        return [r.get("depth_score", 0.5) for r in llm_results]

    async def calculate_uniqueness_scores(self, llm_results: list[dict]) -> list[float]:
        """
        提取独特性分数

        Args:
            llm_results: LLM评分结果列表

        Returns:
            独特性分数列表
        """
        return [r.get("uniqueness_score", 0.5) for r in llm_results]

    async def refine_relevance_scores(self, llm_results: list[dict]) -> list[float]:
        """
        提取相关性精排分数

        Args:
            llm_results: LLM评分结果列表

        Returns:
            精排相关性分数列表
        """
        return [r.get("relevance_score", 0.5) for r in llm_results]

    async def score_single_article(
        self,
        article: dict,
        domain: dict,
    ) -> dict[str, Any]:
        """
        单篇文章评分

        Args:
            article: 文章数据
            domain: 领域配置

        Returns:
            评分结果
        """
        if self.llm_client is None:
            return self._default_score(article)

        try:
            result = await self.llm_client.score_article(article, domain)
            return result

        except Exception as e:
            logger.error(f"Single article scoring failed: {e}")
            return self._default_score(article)

    def extract_reasoning(self, llm_result: dict) -> str | None:
        """
        提取评分推理说明

        Args:
            llm_result: LLM评分结果

        Returns:
            推理文本或None
        """
        return llm_result.get("reasoning")

    def calculate_confidence(self, llm_result: dict) -> float:
        """
        计算评分置信度

        基于各维度分数的一致性。

        Args:
            llm_result: LLM评分结果

        Returns:
            置信度分数 (0-1)
        """
        scores = [
            llm_result.get("depth_score", 0.5),
            llm_result.get("uniqueness_score", 0.5),
            llm_result.get("relevance_score", 0.5),
        ]

        if not scores:  # pragma: no cover - scores is always a 3-element list literal above
            return 0.5

        # 计算标准差
        import statistics
        try:
            std_dev = statistics.stdev(scores)
            # 标准差越小，置信度越高
            confidence = max(0.0, 1.0 - std_dev)
            return confidence
        except statistics.StatisticsError:
            return 0.5

    async def batch_score_with_retry(
        self,
        candidates: list[dict],
        domain: dict,
        max_retries: int = 2,
        batch_size: int = 10,
    ) -> list[dict[str, Any]]:
        """
        带重试的批量评分

        Args:
            candidates: 候选文章列表
            domain: 领域配置
            max_retries: 最大重试次数
            batch_size: 批处理大小

        Returns:
            评分结果列表
        """
        last_error = None

        for attempt in range(max_retries + 1):
            try:
                results = await self.score_candidates(
                    candidates=candidates,
                    domain=domain,
                    batch_size=batch_size,
                )
                return results

            except Exception as e:
                last_error = e
                logger.warning(f"Scoring attempt {attempt + 1} failed: {e}")

                # 如果是最后一次尝试，返回默认分数
                if attempt == max_retries:
                    break

        # 所有尝试都失败，返回默认分数
        logger.error(f"All scoring attempts failed: {last_error}")
        return self._default_scores(candidates)

    def _default_scores(self, candidates: list[dict]) -> list[dict[str, Any]]:
        """
        返回默认评分

        Args:
            candidates: 候选文章列表

        Returns:
            默认评分结果列表
        """
        return [self._default_score(article) for article in candidates]

    def _default_score(self, article: dict) -> dict[str, Any]:
        """
        返回单个文章的默认评分

        Args:
            article: 文章数据

        Returns:
            默认评分结果
        """
        return {
            "article_id": article.get("id"),
            "depth_score": 0.5,
            "uniqueness_score": 0.5,
            "relevance_score": 0.5,
            "confidence": 0.0,
            "reasoning": "LLM评分不可用，使用默认值",
            "provider": self.provider,
            "error": True,
        }

    async def get_score_explanation(
        self,
        article: dict,
        domain: dict,
    ) -> str | None:
        """
        获取评分解释

        生成人类可读的评分解释。

        Args:
            article: 文章数据
            domain: 领域配置

        Returns:
            评分解释文本
        """
        result = await self.score_single_article(article, domain)

        reasoning = self.extract_reasoning(result)
        if reasoning:
            return reasoning

        # 生成基本解释
        return f"""
        文章评分结果:
        - 内容深度: {result.get('depth_score', 0.5):.2f}
        - 独特性: {result.get('uniqueness_score', 0.5):.2f}
        - 相关性: {result.get('relevance_score', 0.5):.2f}
        - 置信度: {result.get('confidence', 0.5):.2f}
        """

    async def close(self):
        """关闭评分器并释放资源"""
        if self.batch_scorer:
            await self.batch_scorer.close()
        if self.llm_client and hasattr(self.llm_client, "close"):
            await self.llm_client.close()

    def __del__(self):
        """析构函数"""
        # 注意：异步清理应该在显式的close()方法中完成
        pass
