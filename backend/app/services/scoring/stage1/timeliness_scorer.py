"""
Timeliness Scorer - Time-based exponential decay scoring.

Implements exponential decay functions to score content freshness.
Different decay rates for different content types (news vs reports).
"""

import math
from datetime import UTC, datetime
from typing import cast

from app.utils.logger import get_logger
from app.utils.timeutils import utcnow_naive

logger = get_logger(__name__)


def _to_naive_utc(dt: datetime) -> datetime:
    """把任意 datetime 归一成 naive UTC（本模块内部统一比较口径）。

    A12: aware 输入必须**先 astimezone(UTC) 再抹 tzinfo** —— 直接
    ``replace(tzinfo=None)`` 会把本地时区（东八区 +08:00）的墙上时间
    当成 UTC，文章年龄凭空偏 8 小时。naive 输入按项目约定视为 UTC
    原样返回（DB 的 published_at 列存 naive UTC）。
    """
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


class TimelinessScorer:
    """
    时效性评分器 - 指数衰减函数

    根据文章发布时间计算时效性分数，使用指数衰减模型。
    不同类型的内容使用不同的半衰期参数。
    """

    # 半衰期配置(天)
    NEWS_HALF_LIFE = 5      # 新闻类内容半衰期5天
    REPORT_HALF_LIFE = 30   # 深度报告类半衰期30天
    REFERENCE_HALF_LIFE = 180  # 参考资料/文档类半衰期180天

    def __init__(self) -> None:
        """初始化时效性评分器"""
        # 半衰期可以经 set_half_life() 设成小数，统一按 float 记
        self._half_lives: dict[str, float] = {
            "news": self.NEWS_HALF_LIFE,
            "report": self.REPORT_HALF_LIFE,
            "reference": self.REFERENCE_HALF_LIFE,
        }

    def calculate_lambda(self, half_life_days: float) -> float:
        """
        计算衰减系数λ

        Args:
            half_life_days: 半衰期(天)

        Returns:
            衰减系数λ
        """
        if half_life_days <= 0:
            raise ValueError("Half-life must be positive")

        # λ = ln(2) / 半衰期
        return math.log(2) / half_life_days

    async def calculate_timeliness(
        self,
        published_at: datetime | None,
        article_type: str = "news",
        reference_time: datetime | None = None,
    ) -> float:
        """
        计算时效性分数

        使用指数衰减函数: timeliness = exp(-λ × age_days)

        Args:
            published_at: 文章发布时间
            article_type: 文章类型 (news, report, reference)
            reference_time: 参考时间，默认为当前时间

        Returns:
            时效性分数 (0-1)
        """
        if published_at is None:
            logger.warning("No published_at date, returning default timeliness")
            return 0.5

        # 使用参考时间或当前时间；A12: 默认参考时间用 naive UTC
        # （之前是本地 naive datetime.now()，非 UTC 机器上所有文章年龄
        # 系统性偏移），并把 published_at / reference_time 统一归一成
        # naive UTC，aware 与 naive 混算会直接 TypeError。
        ref_time = (
            _to_naive_utc(reference_time)
            if reference_time is not None
            else utcnow_naive()
        )
        published = _to_naive_utc(published_at)

        # 计算文章年龄(天)
        age = ref_time - published
        age_days = max(0, age.total_seconds() / 86400)  # 转换为天数

        # 获取对应类型的半衰期
        half_life = self._half_lives.get(article_type, self.NEWS_HALF_LIFE)

        # 计算衰减系数
        lambda_val = self.calculate_lambda(half_life)

        # 计算时效性分数
        timeliness = math.exp(-lambda_val * age_days)

        return float(max(0.0, min(1.0, timeliness)))

    async def calculate_for_article(self, article: dict) -> float:
        """
        为文章计算时效性分数

        自动检测文章类型并计算时效性。

        Args:
            article: 文章数据，应包含published_at和type字段

        Returns:
            时效性分数 (0-1)
        """
        published_at = article.get("published_at")
        if isinstance(published_at, str):
            try:
                # ISO 'Z' 结尾会解析出 aware datetime；
                # calculate_timeliness 内部会统一归一成 naive UTC
                published_at = datetime.fromisoformat(published_at.replace('Z', '+00:00'))
            except ValueError:
                logger.warning(f"Invalid published_at format: {published_at}")
                return 0.5

        # 推断文章类型
        article_type = self._infer_article_type(article)

        return await self.calculate_timeliness(published_at, article_type)

    async def batch_calculate(
        self,
        articles: list[dict],
        reference_time: datetime | None = None,
    ) -> list[float]:
        """
        批量计算时效性分数

        Args:
            articles: 文章列表
            reference_time: 参考时间

        Returns:
            时效性分数列表
        """
        scores = []

        for article in articles:
            try:
                score = await self.calculate_for_article(article)
                scores.append(score)
            except Exception as e:
                logger.error(f"Error calculating timeliness for article {article.get('id')}: {e}")
                scores.append(0.5)

        return scores

    def _infer_article_type(self, article: dict) -> str:
        """
        推断文章类型

        根据内容特征推断文章是新闻、报告还是参考资料。

        Args:
            article: 文章数据

        Returns:
            文章类型 (news, report, reference)
        """
        # 1. 检查显式类型标记
        explicit_type = article.get("type", article.get("article_type"))
        if explicit_type in self._half_lives:
            # 能命中 _half_lives（键都是 str）说明 explicit_type 等于某个
            # 类型名，必为 str；cast 仅收窄 Any
            return cast(str, explicit_type)

        # 2. 基于内容长度推断
        word_count = article.get("word_count", 0)
        if word_count > 2000:
            return "report"
        elif word_count < 500:
            return "news"

        # 3. 基于标题关键词推断
        title = article.get("title", "").lower()
        report_keywords = ["报告", "研究", "分析", "深度", "白皮书", "指南"]
        if any(keyword in title for keyword in report_keywords):
            return "report"

        # 4. 基于来源类型推断
        source_type = article.get("source_type", "")
        if "report" in source_type.lower() or "research" in source_type.lower():
            return "report"

        # 默认为新闻类型
        return "news"

    def set_half_life(self, article_type: str, days: float) -> None:
        """
        设置特定类型内容的半衰期

        Args:
            article_type: 文章类型
            days: 半衰期天数
        """
        if days <= 0:
            raise ValueError("Half-life must be positive")
        self._half_lives[article_type] = days

    def get_half_life(self, article_type: str) -> float | None:
        """
        获取特定类型内容的半衰期

        Args:
            article_type: 文章类型

        Returns:
            半衰期天数或None
        """
        return self._half_lives.get(article_type)

    def calculate_age_percentile(
        self,
        published_at: datetime,
        article_type: str = "news",
    ) -> float:
        """
        计算文章年龄相对于半衰期的百分比

        用于判断文章是否"过时"。

        Args:
            published_at: 文章发布时间
            article_type: 文章类型

        Returns:
            年龄百分比 (0-1+, 1表示等于半衰期)
        """
        if published_at is None:
            return 0.0

        # A12: 与 calculate_timeliness 同口径 —— naive UTC 比较
        age_days = (utcnow_naive() - _to_naive_utc(published_at)).total_seconds() / 86400
        half_life = self._half_lives.get(article_type, self.NEWS_HALF_LIFE)

        return age_days / half_life if half_life > 0 else 0.0

    async def calculate_boost_factor(
        self,
        published_at: datetime,
        article_type: str = "news",
        max_boost: float = 1.5,
    ) -> float:
        """
        计算新鲜度加成因子

        新鲜文章获得额外加成，用于排序时提升新鲜内容。

        Args:
            published_at: 文章发布时间
            article_type: 文章类型
            max_boost: 最大加成倍数

        Returns:
            加成因子 (1.0 - max_boost)
        """
        timeliness = await self.calculate_timeliness(published_at, article_type)

        # 线性插值: timeliness=1时为max_boost，timeliness=0时为1.0
        boost = 1.0 + (max_boost - 1.0) * timeliness

        return boost
