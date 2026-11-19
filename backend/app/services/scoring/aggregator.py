"""
Score Aggregator - Combines scores from all scoring dimensions.

Implements weighted aggregation of scores from different stages
and dimensions to produce final ranking scores.
"""

from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)


def _first_not_none(*values: Any) -> Any:
    """Return the first value that is not None.

    ``a or b`` cannot be used for score fallbacks: a legitimate score of
    0.0 is falsy, so ``article.get("p1_relevance_score") or fallback`` silently
    replaced a real 0.0 with the fallback (and then with the 0.5 default),
    inflating the aggregate of the weakest articles.
    """
    for value in values:
        if value is not None:
            return value
    return None


class ScoreAggregator:
    """
    分数聚合器

    根据设计文档的权重聚合各维度分数，计算最终排名分数。
    """

    # ===== 阶段一权重 =====
    STAGE1_RELEVANCE_WEIGHT = 0.40
    STAGE1_TIMELINESS_WEIGHT = 0.30
    STAGE1_HEURISTIC_WEIGHT = 0.30

    # ===== 阶段二权重 =====
    # 设计 6.3: 5 维直接加和 (主 3 维度各 0.25, 保留维度 0.20 + 0.05)
    STAGE2_DEPTH_WEIGHT = 0.25
    STAGE2_UNIQUENESS_WEIGHT = 0.25
    STAGE2_RELEVANCE_WEIGHT = 0.25

    # ===== 最终聚合权重 =====
    FINAL_STAGE1_WEIGHT = 0.30
    FINAL_STAGE2_WEIGHT = 0.70

    # ===== 阶段二中保留的阶段一维度权重 =====
    STAGE2_TIMELINESS_RETENTION = 0.20
    STAGE2_HEURISTIC_RETENTION = 0.05

    def __init__(
        self,
        stage1_relevance_weight: float = STAGE1_RELEVANCE_WEIGHT,
        stage1_timeliness_weight: float = STAGE1_TIMELINESS_WEIGHT,
        stage1_heuristic_weight: float = STAGE1_HEURISTIC_WEIGHT,
        stage2_depth_weight: float = STAGE2_DEPTH_WEIGHT,
        stage2_uniqueness_weight: float = STAGE2_UNIQUENESS_WEIGHT,
        stage2_relevance_weight: float = STAGE2_RELEVANCE_WEIGHT,
    ):
        """
        初始化分数聚合器

        Args:
            stage1_relevance_weight: 阶段一相关性权重
            stage1_timeliness_weight: 阶段一时效性权重
            stage1_heuristic_weight: 阶段一启发式权重
            stage2_depth_weight: 阶段二深度权重
            stage2_uniqueness_weight: 阶段二独特性权重
            stage2_relevance_weight: 阶段二相关性权重
        """
        # 归一化阶段一权重
        s1_total = stage1_relevance_weight + stage1_timeliness_weight + stage1_heuristic_weight
        self.s1_relevance_w = stage1_relevance_weight / s1_total
        self.s1_timeliness_w = stage1_timeliness_weight / s1_total
        self.s1_heuristic_w = stage1_heuristic_weight / s1_total

        # 阶段二LLM权重: 直接使用 (设计 6.3 为 0.25/0.25/0.25, 加和 0.75,
        # 与保留维度 0.20 + 0.05 一起总 1.0, 不需要归一化)。
        self.s2_depth_w = stage2_depth_weight
        self.s2_uniqueness_w = stage2_uniqueness_weight
        self.s2_relevance_w = stage2_relevance_weight

        logger.info("ScoreAggregator initialized with custom weights")

    def aggregate_stage1(self, article: dict) -> float:
        """
        聚合阶段一分数

        权重:
        - 相关性: 40%
        - 时效性: 30%
        - 启发式: 30%

        Args:
            article: 文章数据，应包含阶段一评分字段

        Returns:
            阶段一聚合分数 (0-1)
        """
        relevance = _first_not_none(
            article.get("p1_relevance_score"),
            article.get("relevance_score_stage1"),
        )
        timeliness = _first_not_none(
            article.get("p1_timeliness_score"),
            article.get("timeliness_score"),
        )
        heuristic = _first_not_none(
            article.get("p1_importance_score"),
            article.get("heuristic_score"),
        )

        # 处理None值
        relevance = relevance if relevance is not None else 0.5
        timeliness = timeliness if timeliness is not None else 0.5
        heuristic = heuristic if heuristic is not None else 0.5

        stage1_score = (
            relevance * self.s1_relevance_w +
            timeliness * self.s1_timeliness_w +
            heuristic * self.s1_heuristic_w
        )

        return float(max(0.0, min(1.0, stage1_score)))

    def aggregate_stage2(self, article: dict) -> float:
        """
        聚合阶段二分数 (设计 6.3)

        权重 (5 维直接加和, 总和 1.0):
        - 深度: 25%
        - 独特性: 25%
        - 相关性精排: 25%
        - 保留时效性: 20%
        - 保留启发式: 5%

        Args:
            article: 文章数据，应包含阶段二评分字段 (depth_score / uniqueness_score)
                和阶段一保留字段 (p1_timeliness_score / p1_importance_score)

        Returns:
            阶段二聚合分数 (0-1)
        """
        depth = article.get("depth_score")
        uniqueness = article.get("uniqueness_score")
        relevance_s2 = _first_not_none(
            article.get("p2_relevance_score"),
            article.get("relevance_score_stage2"),
        )

        # 阶段一的时效性和启发式分数 (在阶段二中以 20% + 5% 形式保留)
        timeliness = _first_not_none(
            article.get("p1_timeliness_score"),
            article.get("timeliness_score"),
        )
        heuristic = _first_not_none(
            article.get("p1_importance_score"),
            article.get("heuristic_score"),
        )

        # 处理None值
        depth = depth if depth is not None else 0.5
        uniqueness = uniqueness if uniqueness is not None else 0.5
        relevance_s2 = relevance_s2 if relevance_s2 is not None else 0.5
        timeliness = timeliness if timeliness is not None else 0.5
        heuristic = heuristic if heuristic is not None else 0.5

        # 5 维直接加和: depth(0.25) + uniqueness(0.25) + relevance(0.25)
        #                 + timeliness(0.20) + heuristic(0.05) = 1.00
        stage2_score = (
            depth * self.s2_depth_w
            + uniqueness * self.s2_uniqueness_w
            + relevance_s2 * self.s2_relevance_w
            + timeliness * self.STAGE2_TIMELINESS_RETENTION
            + heuristic * self.STAGE2_HEURISTIC_RETENTION
        )

        return float(max(0.0, min(1.0, stage2_score)))

    @staticmethod
    def _has_stage2(article: dict) -> bool:
        """判断文章是否参与阶段二聚合。

        A11: 统一口径 —— depth_score 或 p2_raw_score 任一存在即视为
        有阶段二分数。calculate_final 与 aggregate_articles 必须用同一
        判定，否则 final 按 stage2 加权、stage2_score 却是 None 的
        口径不一致（之前 aggregate_articles 只看 depth_score）。
        """
        return (
            article.get("depth_score") is not None
            or article.get("p2_raw_score") is not None
        )

    def calculate_final(self, article: dict) -> float:
        """
        计算最终分数

        阶段一30% + 阶段二70%

        Args:
            article: 文章数据

        Returns:
            最终分数 (0-1)
        """
        stage1_score = self.aggregate_stage1(article)

        # 检查是否有阶段二分数
        if self._has_stage2(article):
            stage2_score = self.aggregate_stage2(article)
            final_score = (
                stage1_score * self.FINAL_STAGE1_WEIGHT +
                stage2_score * self.FINAL_STAGE2_WEIGHT
            )
        else:
            # 只有阶段一分数
            final_score = stage1_score

        return float(max(0.0, min(1.0, final_score)))

    async def aggregate_articles(self, articles: list[dict]) -> list[dict]:
        """
        批量聚合文章分数

        Args:
            articles: 文章列表

        Returns:
            更新后的文章列表
        """
        for article in articles:
            try:
                # 计算各阶段分数
                article["stage1_score"] = self.aggregate_stage1(article)

                # A11: 与 calculate_final 用同一 stage2 判定口径。
                # 之前只看 depth_score —— 只有 p2_raw_score 没有 depth 的
                # 文章，final 按 stage2 加权、stage2_score 却是 None。
                # 没有 depth 的文章走 aggregate_stage2 的默认值路径
                # （depth 缺省 0.5）。
                if self._has_stage2(article):
                    article["stage2_score"] = self.aggregate_stage2(article)
                else:
                    article["stage2_score"] = None

                # 计算最终分数
                article["final_score"] = self.calculate_final(article)

            except Exception as e:
                logger.error(f"Error aggregating scores for article {article.get('id')}: {e}")
                article["stage1_score"] = 0.5
                article["stage2_score"] = None
                article["final_score"] = 0.5

        return articles

    def calculate_score_breakdown(self, article: dict) -> dict[str, Any]:
        """
        计算分数分解详情

        Args:
            article: 文章数据

        Returns:
            分数分解详情
        """
        return {
            "stage1": {
                "relevance": _first_not_none(article.get("p1_relevance_score"), 0.5),
                "timeliness": _first_not_none(article.get("p1_timeliness_score"), 0.5),
                "heuristic": _first_not_none(article.get("p1_importance_score"), 0.5),
                "aggregated": self.aggregate_stage1(article),
            },
            "stage2": {
                "depth": _first_not_none(article.get("depth_score"), 0.5),
                "uniqueness": _first_not_none(article.get("uniqueness_score"), 0.5),
                "relevance": _first_not_none(article.get("p2_relevance_score"), 0.5),
                "aggregated": self.aggregate_stage2(article) if self._has_stage2(article) else None,
            },
            "final": {
                "score": self.calculate_final(article),
                "stage1_weight": self.FINAL_STAGE1_WEIGHT,
                "stage2_weight": self.FINAL_STAGE2_WEIGHT,
            },
        }

    def set_stage1_weights(
        self,
        relevance: float,
        timeliness: float,
        heuristic: float,
    ) -> None:
        """
        设置阶段一权重

        Args:
            relevance: 相关性权重
            timeliness: 时效性权重
            heuristic: 启发式权重
        """
        total = relevance + timeliness + heuristic
        self.s1_relevance_w = relevance / total
        self.s1_timeliness_w = timeliness / total
        self.s1_heuristic_w = heuristic / total
        logger.info(f"Stage 1 weights updated: relevance={self.s1_relevance_w:.2f}, "
                   f"timeliness={self.s1_timeliness_w:.2f}, heuristic={self.s1_heuristic_w:.2f}")

    def set_stage2_weights(
        self,
        depth: float,
        uniqueness: float,
        relevance: float,
    ) -> None:
        """
        设置阶段二权重

        Args:
            depth: 深度权重
            uniqueness: 独特性权重
            relevance: 相关性权重
        """
        total = depth + uniqueness + relevance
        if total <= 0:
            raise ValueError("Stage 2 weights must have a positive sum")
        scale = 0.75 / total
        self.s2_depth_w = depth * scale
        self.s2_uniqueness_w = uniqueness * scale
        self.s2_relevance_w = relevance * scale
        logger.info(f"Stage 2 weights updated: depth={self.s2_depth_w:.2f}, "
                   f"uniqueness={self.s2_uniqueness_w:.2f}, relevance={self.s2_relevance_w:.2f}")
