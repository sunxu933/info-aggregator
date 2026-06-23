"""
Ranker - Article ranking and selection utilities.

Handles top-N selection, candidate filtering, and deduplication.
"""

from collections import defaultdict

from app.utils.logger import get_logger

logger = get_logger(__name__)


class Ranker:
    """
    文章排序器

    处理文章排序、候选选择和去重逻辑。
    """

    # 默认配置
    DEFAULT_TOP_N = 20
    DEFAULT_CANDIDATE_N = 100
    DEFAULT_MIN_SCORE = 0.5

    def __init__(
        self,
        top_n: int = DEFAULT_TOP_N,
        candidate_n: int = DEFAULT_CANDIDATE_N,
        min_score: float = DEFAULT_MIN_SCORE,
    ):
        """
        初始化排序器

        Args:
            top_n: 最终Top N数量
            candidate_n: 候选文章数量
            min_score: 最低分数阈值
        """
        self.top_n = top_n
        self.candidate_n = candidate_n
        self.min_score = min_score

    def select_top_n(self, articles: list[dict], n: int | None = None) -> list[dict]:
        """
        选择Top N文章

        按final_score降序排序，处理并列情况。

        Args:
            articles: 文章列表
            n: 返回数量，默认使用初始化时的top_n

        Returns:
            Top N文章列表
        """
        n = n or self.top_n

        if not articles:
            return []

        # 按final_score降序排序
        sorted_articles = sorted(
            articles,
            key=lambda a: (
                a.get("final_score", 0.0),
                a.get("published_at"),  # 相同分数时，较新的优先
            ),
            reverse=True,
        )

        # 处理并列: 如果第n名和第n+1名分数相同，都包含
        if len(sorted_articles) > n:
            nth_score = sorted_articles[n - 1].get("final_score", 0.0)
            # 找到所有分数>=第n名的文章
            for i in range(n, len(sorted_articles)):
                if sorted_articles[i].get("final_score", 0.0) >= nth_score - 0.001:  # 浮点容差
                    n = i + 1
                else:
                    break

        return sorted_articles[:n]

    def select_candidates(
        self,
        articles: list[dict],
        n: int | None = None,
        min_score: float | None = None,
        use_stage1: bool = True,
    ) -> list[dict]:
        """
        筛选候选文章(进入阶段二)

        按stage1_score排序，选择Top N，过滤低于min_score的。

        Args:
            articles: 文章列表
            n: 候选数量，默认使用初始化时的candidate_n
            min_score: 最低分数，默认使用初始化时的min_score
            use_stage1: 是否使用stage1_score排序(True)或final_score(False)

        Returns:
            候选文章列表
        """
        n = n or self.candidate_n
        min_score = min_score or self.min_score

        if not articles:
            return []

        # 按指定分数排序
        score_key = "stage1_score" if use_stage1 else "final_score"

        sorted_articles = sorted(
            articles,
            key=lambda a: a.get(score_key, 0.0),
            reverse=True,
        )

        # 选择Top N
        candidates = sorted_articles[:n]

        # 过滤低于min_score的
        candidates = [
            a for a in candidates
            if a.get(score_key, 0.0) >= min_score
        ]

        logger.info(f"Selected {len(candidates)} candidates from {len(articles)} articles")

        return candidates

    def deduplicate_ranked(
        self,
        articles: list[dict],
        group_key: str = "duplicate_group_id",
        keep_strategy: str = "best",
    ) -> list[dict]:
        """
        去重后重新排序

        按duplicate_group_id分组，每组选择代表文章，然后重新排序。

        Args:
            articles: 文章列表
            group_key: 去重分组字段
            keep_strategy: 保留策略 ("best", "first", "newest")

        Returns:
            去重后的文章列表
        """
        if not articles:
            return []

        # 按去重组分组
        groups = defaultdict(list)
        ungrouped = []

        for article in articles:
            group_id = article.get(group_key)
            if group_id:
                groups[group_id].append(article)
            else:
                ungrouped.append(article)

        # 每组选择代表文章
        representatives = []

        for _group_id, group_articles in groups.items():
            if keep_strategy == "best":
                # 选择分数最高的
                rep = max(group_articles, key=lambda a: a.get("final_score", 0.0))
            elif keep_strategy == "newest":
                # 选择最新的
                rep = max(
                    group_articles,
                    key=lambda a: a.get("published_at") or "",
                )
            else:  # "first"
                rep = group_articles[0]

            # 标记为组的代表
            rep["is_group_representative"] = True
            rep["group_size"] = len(group_articles)
            representatives.append(rep)

        # 合并代表文章和未分组文章
        deduped = representatives + ungrouped

        # 重新排序
        deduped = sorted(
            deduped,
            key=lambda a: (
                a.get("final_score", 0.0),
                a.get("published_at"),
            ),
            reverse=True,
        )

        logger.info(f"Deduplicated: {len(articles)} -> {len(deduped)} articles "
                   f"({len(groups)} groups removed)")

        return deduped

    def rank_by_domain(
        self,
        articles: list[dict],
        domain_id: int,
        top_n: int | None = None,
    ) -> list[dict]:
        """
        按领域排序文章

        筛选特定领域的文章并排序。

        Args:
            articles: 文章列表
            domain_id: 领域ID
            top_n: 返回数量

        Returns:
            排序后的文章列表
        """
        # 筛选领域文章
        domain_articles = [
            a for a in articles
            if a.get("domain_id") == domain_id
        ]

        if not domain_articles:
            return []

        # 排序
        return self.select_top_n(domain_articles, n=top_n)

    def filter_by_score_range(
        self,
        articles: list[dict],
        min_score: float = 0.0,
        max_score: float = 1.0,
        score_key: str = "final_score",
    ) -> list[dict]:
        """
        按分数范围过滤文章

        Args:
            articles: 文章列表
            min_score: 最低分数
            max_score: 最高分数
            score_key: 分数字段名

        Returns:
            过滤后的文章列表
        """
        return [
            a for a in articles
            if min_score <= a.get(score_key, 0.0) <= max_score
        ]

    def filter_by_date(
        self,
        articles: list[dict],
        start_date=None,
        end_date=None,
    ) -> list[dict]:
        """
        按日期范围过滤文章

        Args:
            articles: 文章列表
            start_date: 开始日期
            end_date: 结束日期

        Returns:
            过滤后的文章列表
        """
        from datetime import datetime

        filtered = articles

        if start_date:
            if isinstance(start_date, str):
                start_date = datetime.fromisoformat(start_date)
            filtered = [
                a for a in filtered
                if a.get("published_at") and a.get("published_at") >= start_date
            ]

        if end_date:
            if isinstance(end_date, str):
                end_date = datetime.fromisoformat(end_date)
            filtered = [
                a for a in filtered
                if a.get("published_at") and a.get("published_at") <= end_date
            ]

        return filtered

    def calculate_percentiles(self, articles: list[dict]) -> dict[int, float]:
        """
        计算文章分数百分位数

        Args:
            articles: 文章列表

        Returns:
            文章ID到百分位数的映射
        """
        if not articles:
            return {}

        scores = [a.get("final_score", 0.0) for a in articles]
        scores_sorted = sorted(scores)

        percentiles = {}
        for article in articles:
            score = article.get("final_score", 0.0)
            # 计算该分数在排序列表中的位置
            rank = sum(1 for s in scores_sorted if s <= score)
            percentile = (rank / len(scores_sorted)) * 100
            percentiles[article.get("id")] = round(percentile, 2)

        return percentiles

    def select_diverse(
        self,
        articles: list[dict],
        n: int,
        diversity_field: str = "source_id",
    ) -> list[dict]:
        """
        选择多样化的文章集合

        确保来自不同来源的文章都有代表。

        Args:
            articles: 文章列表
            n: 返回数量
            diversity_field: 多样化字段

        Returns:
            多样化选择的文章列表
        """
        if not articles:
            return []

        # 按分数排序
        sorted_articles = sorted(
            articles,
            key=lambda a: a.get("final_score", 0.0),
            reverse=True,
        )

        selected = []
        seen_values = set()

        # 第一轮: 每个不同值选一个最高分
        for article in sorted_articles:
            value = article.get(diversity_field)
            if value not in seen_values:
                selected.append(article)
                seen_values.add(value)
                if len(selected) >= n:
                    break

        # 第二轮: 填充剩余位置
        if len(selected) < n:
            for article in sorted_articles:
                if article not in selected:
                    selected.append(article)
                    if len(selected) >= n:
                        break

        return selected

    def rank_with_tie_breaker(
        self,
        articles: list[dict],
        tie_breaker_fields: list[str] = None,
    ) -> list[dict]:
        """
        带并列打破规则的排序

        Args:
            articles: 文章列表
            tie_breaker_fields: 并列打破字段列表

        Returns:
            排序后的文章列表
        """
        if tie_breaker_fields is None:
            tie_breaker_fields = ["published_at", "id"]

        def sort_key(article: dict) -> tuple:
            primary = article.get("final_score", 0.0)
            tie_breakers = []
            for field in tie_breaker_fields:
                value = article.get(field)
                # 对于日期，较新的优先
                if field == "published_at" and value:
                    tie_breakers.append(value.timestamp() if hasattr(value, 'timestamp') else 0)
                else:
                    tie_breakers.append(value)
            return (primary, *tie_breakers)

        return sorted(articles, key=sort_key, reverse=True)
