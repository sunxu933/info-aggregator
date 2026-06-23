"""
Celery tasks for multi-stage article scoring.

These tasks handle:
- Stage 1: Heuristic scoring (relevance, timeliness, importance)
- Stage 2: LLM-based scoring for top candidates
- Score aggregation and final ranking
- Top 20 daily selection
"""
import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from celery import chain
from sqlalchemy import and_, desc, select, update

from app.db.base import get_db_context
from app.models.article import Article
from app.models.domain import Domain
from app.services.llm_scoring.batch_scorer import BatchScorer
from app.services.llm_scoring.factory import create_llm_client
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger

logger = get_logger(__name__)


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=300,
    name="app.tasks.scoring.score_stage1_task",
)
def score_stage1_task(self, domain_id: int, date: str | None = None) -> dict[str, Any]:
    """
    阶段一评分任务 - 全量文章启发式评分.

    评分维度:
    - 相关性评分: 基于关键词匹配、领域相似度
    - 时效性评分: 基于发布时间、新鲜度
    - 重要性评分: 基于来源权威度、内容长度

    Args:
        domain_id: 领域ID
        date: 目标日期 (YYYY-MM-DD格式)，默认为今天

    Returns:
        评分结果字典
    """
    try:
        return asyncio.run(_score_stage1_async(domain_id, date))
    except Exception as e:
        logger.error(f"Error in score_stage1_task for domain {domain_id}: {e}", exc_info=True)

        # 重试逻辑
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e, countdown=300 * (2 ** self.request.retries))

        return {
            "success": False,
            "domain_id": domain_id,
            "date": date,
            "error": str(e),
            "articles_scored": 0,
        }


async def _score_stage1_async(domain_id: int, date: str | None = None) -> dict[str, Any]:
    """
    阶段一评分的异步实现.

    Args:
        domain_id: 领域ID
        date: 目标日期

    Returns:
        评分结果字典
    """
    # 解析日期 (use naive datetime to match DB column storage)
    if date:
        target_date = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=None)
    else:
        target_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)

    # 定义日期范围
    date_start = target_date
    date_end = target_date + timedelta(days=1)

    async with get_db_context() as db:
        # 获取领域
        domain_result = await db.execute(
            select(Domain).where(Domain.id == domain_id)
        )
        domain = domain_result.scalar_one_or_none()

        if not domain:
            return {
                "success": False,
                "domain_id": domain_id,
                "error": "Domain not found",
                "articles_scored": 0,
            }

        # 获取当天未进行阶段一评分的文章
        articles_query = (
            select(Article)
            .where(
                and_(
                    Article.domain_id == domain_id,
                    Article.fetched_at >= date_start,
                    Article.fetched_at < date_end,
                    Article.p1_relevance_score.is_(None),
                    Article.is_duplicate == False,  # noqa: E712
                    Article.is_deleted == False,  # noqa: E712
                )
            )
            .order_by(Article.fetched_at.desc())
        )

        articles_result = await db.execute(articles_query)
        articles = articles_result.scalars().all()

        if not articles:
            logger.info(f"No articles to score for domain {domain_id} on {date}")
            return {
                "success": True,
                "domain_id": domain_id,
                "domain_name": domain.name,
                "date": date,
                "articles_scored": 0,
                "message": "No articles found for scoring",
            }

        logger.info(f"Starting Stage 1 scoring for {len(articles)} articles in domain {domain.name}")

        # 提取领域关键词
        domain_keywords = _extract_domain_keywords(domain)

        scored_count = 0
        for article in articles:
            # 计算各项分数
            relevance_score, relevance_confidence = _calculate_relevance(
                article, domain_keywords
            )
            timeliness_score, timeliness_confidence = _calculate_timeliness(
                article, target_date
            )
            importance_score, importance_confidence = _calculate_importance(article)

            # 聚合阶段一原始分数
            weights = {"relevance": 0.5, "timeliness": 0.3, "importance": 0.2}
            raw_score = (
                relevance_score * weights["relevance"]
                + timeliness_score * weights["timeliness"]
                + importance_score * weights["importance"]
            )
            raw_confidence = (
                relevance_confidence * weights["relevance"]
                + timeliness_confidence * weights["timeliness"]
                + importance_confidence * weights["importance"]
            )

            # 更新文章
            article.p1_relevance_score = relevance_score
            article.p1_relevance_confidence = relevance_confidence
            article.p1_timeliness_score = timeliness_score
            article.p1_timeliness_confidence = timeliness_confidence
            article.p1_importance_score = importance_score
            article.p1_importance_confidence = importance_confidence
            article.p1_raw_score = raw_score
            article.p1_raw_confidence = raw_confidence
            article.processing_status = "stage1_completed"

            scored_count += 1

        await db.commit()

        logger.info(
            f"Stage 1 scoring completed: {scored_count} articles scored for domain {domain.name}"
        )

        return {
            "success": True,
            "domain_id": domain_id,
            "domain_name": domain.name,
            "date": date,
            "articles_scored": scored_count,
        }


def _extract_domain_keywords(domain: Domain) -> list[str]:
    """
    从领域对象提取关键词列表.

    Args:
        domain: 领域对象

    Returns:
        关键词列表
    """
    if domain.keywords:
        if isinstance(domain.keywords, dict):
            return list(domain.keywords.keys())
        elif isinstance(domain.keywords, list):
            return domain.keywords
    return []


def _calculate_relevance(
    article: Article, domain_keywords: list[str]
) -> tuple[float, float]:
    """
    计算相关性评分.

    基于标题和摘要与领域关键词的匹配度.

    Args:
        article: 文章对象
        domain_keywords: 领域关键词列表

    Returns:
        (分数, 置信度) 元组
    """
    if not domain_keywords:
        return 0.5, 0.3

    title_lower = article.title.lower() if article.title else ""
    excerpt_lower = article.excerpt.lower() if article.excerpt else ""

    # 计算关键词匹配数
    matched_keywords = 0
    for keyword in domain_keywords:
        keyword_lower = keyword.lower()
        if keyword_lower in title_lower or keyword_lower in excerpt_lower:
            matched_keywords += 1

    # 计算相关性分数
    match_ratio = matched_keywords / len(domain_keywords) if domain_keywords else 0

    # 标题匹配权重更高
    title_match_bonus = 0.2 if any(
        kw.lower() in title_lower for kw in domain_keywords
    ) else 0

    relevance_score = min(1.0, match_ratio + title_match_bonus)

    # 置信度基于匹配数量
    confidence = min(1.0, 0.3 + matched_keywords * 0.1)

    return relevance_score, confidence


def _calculate_timeliness(article: Article, target_date: datetime) -> tuple[float, float]:
    """
    计算时效性评分.

    基于文章发布时间与目标日期的差距.

    Args:
        article: 文章对象
        target_date: 目标日期

    Returns:
        (分数, 置信度) 元组
    """
    if not article.published_at:
        return 0.5, 0.2

    # 计算时间差（小时）- use naive UTC for comparison
    pub_naive = article.published_at.replace(tzinfo=None) if article.published_at.tzinfo else article.published_at
    time_diff = (target_date - pub_naive).total_seconds() / 3600

    # 时效性衰减模型
    if time_diff <= 6:
        timeliness_score = 1.0
    elif time_diff <= 24:
        timeliness_score = 0.9
    elif time_diff <= 48:
        timeliness_score = 0.7
    elif time_diff <= 72:
        timeliness_score = 0.5
    elif time_diff <= 168:  # 一周
        timeliness_score = 0.3
    else:
        timeliness_score = 0.1

    # 置信度基于是否有明确的发布时间
    confidence = 0.8 if article.published_at else 0.2

    return timeliness_score, confidence


def _calculate_importance(article: Article) -> tuple[float, float]:
    """
    计算重要性评分.

    基于来源质量、内容长度等指标.

    Args:
        article: 文章对象

    Returns:
        (分数, 置信度) 元组
    """
    score = 0.5
    confidence = 0.3

    # 基于内容长度
    if article.word_count:
        if article.word_count >= 2000:
            score += 0.2
            confidence += 0.1
        elif article.word_count >= 1000:
            score += 0.1
        elif article.word_count < 300:
            score -= 0.2

    # 基于来源（如果有source relationship可用）
    # 这里简化处理，实际可以结合source的authority_score

    # 基于是否有作者
    if article.author:
        score += 0.1
        confidence += 0.1

    return min(1.0, max(0.0, score)), min(1.0, confidence)


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=600,
    name="app.tasks.scoring.score_stage2_task",
)
def score_stage2_task(
    self, domain_id: int, date: str | None = None, candidate_count: int = 100
) -> dict[str, Any]:
    """
    阶段二评分任务 - 候选文章LLM评分.

    筛选阶段一Top N文章，使用LLM进行深度评分.

    评分维度:
    - 深度评分: 内容深度和分析质量
    - 独特性评分: 观点独特性和原创性
    - 相关性精排: 更精准的相关性判断

    Args:
        domain_id: 领域ID
        date: 目标日期
        candidate_count: 候选文章数量 (默认100)

    Returns:
        评分结果字典
    """
    try:
        return asyncio.run(_score_stage2_async(domain_id, date, candidate_count))
    except Exception as e:
        logger.error(f"Error in score_stage2_task for domain {domain_id}: {e}", exc_info=True)

        if self.request.retries < self.max_retries:
            raise self.retry(exc=e, countdown=600 * (2 ** self.request.retries))

        return {
            "success": False,
            "domain_id": domain_id,
            "date": date,
            "error": str(e),
            "articles_scored": 0,
        }


async def _score_stage2_async(
    domain_id: int, date: str | None, candidate_count: int
) -> dict[str, Any]:
    """
    阶段二评分的异步实现.

    Args:
        domain_id: 领域ID
        date: 目标日期
        candidate_count: 候选文章数量

    Returns:
        评分结果字典
    """
    # 解析日期 (use naive datetime to match DB column storage)
    if date:
        target_date = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=None)
    else:
        target_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)

    date_start = target_date
    date_end = target_date + timedelta(days=1)

    async with get_db_context() as db:
        # 获取领域
        domain_result = await db.execute(
            select(Domain).where(Domain.id == domain_id)
        )
        domain = domain_result.scalar_one_or_none()

        if not domain:
            return {
                "success": False,
                "domain_id": domain_id,
                "error": "Domain not found",
                "articles_scored": 0,
            }

        # 获取阶段一Top N文章
        candidates_query = (
            select(Article)
            .where(
                and_(
                    Article.domain_id == domain_id,
                    Article.fetched_at >= date_start,
                    Article.fetched_at < date_end,
                    Article.p1_raw_score.is_not(None),
                    Article.is_duplicate == False,  # noqa: E712
                    Article.is_deleted == False,  # noqa: E712
                )
            )
            .order_by(desc(Article.p1_raw_score))
            .limit(candidate_count)
        )

        candidates_result = await db.execute(candidates_query)
        candidates = candidates_result.scalars().all()

        if not candidates:
            logger.info(f"No candidates for Stage 2 scoring in domain {domain_id} on {date}")
            return {
                "success": True,
                "domain_id": domain_id,
                "domain_name": domain.name,
                "date": date,
                "articles_scored": 0,
                "message": "No candidates found for Stage 2 scoring",
            }

        logger.info(
            f"Starting Stage 2 LLM scoring for {len(candidates)} candidates in domain {domain.name}"
        )

        # 准备批量评分数据
        articles_data = []
        for article in candidates:
            articles_data.append({
                "id": article.id,
                "title": article.title,
                "content_summary": article.excerpt or article.content[:500] if article.content else "",
                "full_content": article.content or "",
                "published_at": article.published_at.isoformat() if article.published_at else None,
            })

        domain_data = {
            "id": domain.id,
            "name": domain.name,
            "description": domain.description or "",
            "keywords": domain.keywords or {},
        }

        # 创建LLM客户端和批量评分器
        try:
            # TODO: 从配置或领域设置获取LLM提供商
            llm_client = create_llm_client("deepseek")
            batch_scorer = BatchScorer(llm_client)

            # 执行批量评分
            scores = await batch_scorer.batch_score(
                articles_data,
                domain_data,
                batch_size=10,
                use_cache=True,
            )

            # 更新文章分数
            scored_count = 0
            for article, score_result in zip(candidates, scores, strict=False):
                if score_result.get("error"):
                    logger.warning(f"LLM scoring failed for article {article.id}: {score_result.get('reasoning', 'Unknown error')}")
                    continue

                # 映射LLM评分到数据库字段
                article.p2_citation_score = score_result.get("depth_score", 0.5)
                article.p2_cross_link_score = score_result.get("uniqueness_score", 0.5)

                # 阶段二原始分数聚合
                article.p2_raw_score = (
                    score_result.get("depth_score", 0.5) * 0.4
                    + score_result.get("uniqueness_score", 0.5) * 0.3
                    + score_result.get("relevance_score", 0.5) * 0.3
                )
                article.p2_raw_confidence = 0.7  # LLM评分置信度
                article.processing_status = "stage2_completed"

                scored_count += 1

            await db.commit()

            logger.info(f"Stage 2 LLM scoring completed: {scored_count} articles scored")

            return {
                "success": True,
                "domain_id": domain_id,
                "domain_name": domain.name,
                "date": date,
                "articles_scored": scored_count,
                "candidate_count": len(candidates),
            }

        except Exception as e:
            logger.error(f"LLM scoring failed: {e}", exc_info=True)
            # 更新处理状态为失败
            for article in candidates:
                article.processing_status = "stage2_failed"
                article.error_message = str(e)[:500]

            await db.commit()
            raise


@celery_app.task(name="app.tasks.scoring.aggregate_scores_task")
def aggregate_scores_task(domain_id: int, date: str | None = None) -> dict[str, Any]:
    """
    分数聚合任务 - 计算最终排名分数.

    聚合阶段一和阶段二分数，计算最终排名分数和百分位.

    Args:
        domain_id: 领域ID
        date: 目标日期

    Returns:
        聚合结果字典
    """
    try:
        return asyncio.run(_aggregate_scores_async(domain_id, date))
    except Exception as e:
        logger.error(f"Error in aggregate_scores_task for domain {domain_id}: {e}", exc_info=True)
        return {
            "success": False,
            "domain_id": domain_id,
            "date": date,
            "error": str(e),
            "articles_updated": 0,
        }


async def _aggregate_scores_async(domain_id: int, date: str | None) -> dict[str, Any]:
    """
    分数聚合的异步实现.

    Args:
        domain_id: 领域ID
        date: 目标日期

    Returns:
        聚合结果字典
    """
    # 解析日期 (use naive datetime to match DB column storage)
    if date:
        target_date = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=None)
    else:
        target_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)

    date_start = target_date
    date_end = target_date + timedelta(days=1)

    async with get_db_context() as db:
        # 获取领域
        domain_result = await db.execute(
            select(Domain).where(Domain.id == domain_id)
        )
        domain = domain_result.scalar_one_or_none()

        if not domain:
            return {
                "success": False,
                "domain_id": domain_id,
                "error": "Domain not found",
                "articles_updated": 0,
            }

        # 获取已完成阶段二评分的文章
        articles_query = (
            select(Article)
            .where(
                and_(
                    Article.domain_id == domain_id,
                    Article.fetched_at >= date_start,
                    Article.fetched_at < date_end,
                    Article.p2_raw_score.is_not(None),
                    Article.is_duplicate == False,  # noqa: E712
                    Article.is_deleted == False,  # noqa: E712
                )
            )
            .order_by(desc(Article.p2_raw_score))
        )

        articles_result = await db.execute(articles_query)
        articles = articles_result.scalars().all()

        if not articles:
            logger.info(f"No articles to aggregate for domain {domain_id} on {date}")
            return {
                "success": True,
                "domain_id": domain_id,
                "domain_name": domain.name,
                "date": date,
                "articles_updated": 0,
                "message": "No articles found for aggregation",
            }

        logger.info(f"Aggregating scores for {len(articles)} articles in domain {domain.name}")

        # 计算最终分数和百分位
        total_count = len(articles)

        for idx, article in enumerate(articles):
            # 最终分数 = 阶段一 * 0.3 + 阶段二 * 0.7
            p1_score = article.p1_raw_score or 0.5
            p2_score = article.p2_raw_score or 0.5

            final_score = p1_score * 0.3 + p2_score * 0.7

            # 百分位排名 (0-100)
            percentile = ((total_count - idx) / total_count) * 100 if total_count > 0 else 0

            article.final_rank_score = final_score
            article.final_rank_confidence = 0.8  # 综合置信度
            article.final_rank_percentile = percentile
            article.processing_status = "completed"

        await db.commit()

        logger.info(f"Score aggregation completed for {len(articles)} articles")

        return {
            "success": True,
            "domain_id": domain_id,
            "domain_name": domain.name,
            "date": date,
            "articles_updated": len(articles),
        }


@celery_app.task(name="app.tasks.scoring.generate_top20_task")
def generate_top20_task(domain_id: int, date: str | None = None) -> dict[str, Any]:
    """
    生成Top20任务 - 选择并标记当日Top20文章.

    筛选合格文章，按最终分数排序，标记is_top20并设置daily_rank.

    Args:
        domain_id: 领域ID
        date: 目标日期

    Returns:
        Top20生成结果字典
    """
    try:
        return asyncio.run(_generate_top20_async(domain_id, date))
    except Exception as e:
        logger.error(f"Error in generate_top20_task for domain {domain_id}: {e}", exc_info=True)
        return {
            "success": False,
            "domain_id": domain_id,
            "date": date,
            "error": str(e),
            "top20_count": 0,
        }


async def _generate_top20_async(domain_id: int, date: str | None) -> dict[str, Any]:
    """
    Top20生成的异步实现.

    Args:
        domain_id: 领域ID
        date: 目标日期

    Returns:
        Top20生成结果字典
    """
    # 解析日期 (use naive datetime to match DB column storage)
    if date:
        target_date = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=None)
    else:
        target_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)

    date_start = target_date
    date_end = target_date + timedelta(days=1)

    async with get_db_context() as db:
        # 获取领域
        domain_result = await db.execute(
            select(Domain).where(Domain.id == domain_id)
        )
        domain = domain_result.scalar_one_or_none()

        if not domain:
            return {
                "success": False,
                "domain_id": domain_id,
                "error": "Domain not found",
                "top20_count": 0,
            }

        # 先清除当日的旧Top20标记
        await db.execute(
            update(Article)
            .where(
                and_(
                    Article.domain_id == domain_id,
                    Article.fetched_at >= date_start,
                    Article.fetched_at < date_end,
                )
            )
            .values(is_top20=False, daily_rank=None)
        )

        # 获取合格文章（已完成评分，非重复，未删除）
        qualified_query = (
            select(Article)
            .where(
                and_(
                    Article.domain_id == domain_id,
                    Article.fetched_at >= date_start,
                    Article.fetched_at < date_end,
                    Article.final_rank_score.is_not(None),
                    Article.is_duplicate == False,  # noqa: E712
                    Article.is_deleted == False,  # noqa: E712
                )
            )
            .order_by(desc(Article.final_rank_score))
            .limit(20)
        )

        qualified_result = await db.execute(qualified_query)
        top_articles = qualified_result.scalars().all()

        if not top_articles:
            logger.info(f"No qualified articles for Top20 in domain {domain_id} on {date}")
            return {
                "success": True,
                "domain_id": domain_id,
                "domain_name": domain.name,
                "date": date,
                "top20_count": 0,
                "message": "No qualified articles for Top20",
            }

        # 标记Top20并设置排名
        for rank, article in enumerate(top_articles, start=1):
            article.is_top20 = True
            article.daily_rank = rank

        await db.commit()

        logger.info(f"Generated Top20 for domain {domain.name}: {len(top_articles)} articles")

        return {
            "success": True,
            "domain_id": domain_id,
            "domain_name": domain.name,
            "date": date,
            "top20_count": len(top_articles),
        }


@celery_app.task(name="app.tasks.scoring.daily_scoring_workflow")
def daily_scoring_workflow(domain_id: int, date: str | None = None) -> dict[str, Any]:
    """
    每日评分工作流 - 按顺序执行完整评分流程.

    工作流:
    1. 阶段一评分 (全量启发式评分)
    2. 阶段二评分 (Top N LLM评分)
    3. 分数聚合 (计算最终分数)
    4. Top20生成 (标记当日最优文章)

    Args:
        domain_id: 领域ID
        date: 目标日期 (YYYY-MM-DD格式)，默认为今天

    Returns:
        工作流执行结果字典
    """
    try:
        # 构建工作流链
        workflow = chain(
            score_stage1_task.s(domain_id, date),
            score_stage2_task.s(domain_id, date),
            aggregate_scores_task.s(domain_id, date),
            generate_top20_task.s(domain_id, date),
        )

        # 执行工作流
        result = workflow()

        logger.info(f"Daily scoring workflow initiated for domain {domain_id} on {date}")

        return {
            "success": True,
            "domain_id": domain_id,
            "date": date,
            "workflow_id": result.id,
            "message": "Daily scoring workflow initiated",
        }

    except Exception as e:
        logger.error(f"Error initiating daily scoring workflow for domain {domain_id}: {e}", exc_info=True)
        return {
            "success": False,
            "domain_id": domain_id,
            "date": date,
            "error": str(e),
        }


@celery_app.task(name="app.tasks.scoring.batch_daily_workflow")
def batch_daily_workflow(date: str | None = None) -> dict[str, Any]:
    """
    批量执行所有活跃领域的每日评分工作流.

    Args:
        date: 目标日期

    Returns:
        批量执行结果字典
    """
    try:
        return asyncio.run(_batch_daily_workflow_async(date))
    except Exception as e:
        logger.error(f"Error in batch_daily_workflow: {e}", exc_info=True)
        return {
            "success": False,
            "date": date,
            "error": str(e),
            "workflows_initiated": 0,
        }


async def _batch_daily_workflow_async(date: str | None) -> dict[str, Any]:
    """
    批量工作流的异步实现.

    Args:
        date: 目标日期

    Returns:
        批量执行结果字典
    """
    async with get_db_context() as db:
        # 获取所有活跃领域
        domains_result = await db.execute(
            select(Domain).where(Domain.status == "active")
        )
        domains = domains_result.scalars().all()

        if not domains:
            return {
                "success": True,
                "date": date,
                "workflows_initiated": 0,
                "message": "No active domains found",
            }

        # 为每个领域启动工作流
        workflows_initiated = 0
        for domain in domains:
            try:
                daily_scoring_workflow.delay(domain.id, date)
                workflows_initiated += 1
                logger.info(f"Initiated daily scoring workflow for domain {domain.name}")
            except Exception as e:
                logger.error(f"Failed to initiate workflow for domain {domain.id}: {e}")

        return {
            "success": True,
            "date": date,
            "workflows_initiated": workflows_initiated,
            "total_domains": len(domains),
        }


@celery_app.task(name="app.tasks.scoring.cleanup_old_top20")
def cleanup_old_top20(days: int = 30) -> dict[str, Any]:
    """
    清理旧的Top20标记.

    Args:
        days: 保留天数

    Returns:
        清理结果字典
    """
    try:
        return asyncio.run(_cleanup_old_top20_async(days))
    except Exception as e:
        logger.error(f"Error in cleanup_old_top20: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "articles_updated": 0,
        }


async def _cleanup_old_top20_async(days: int) -> dict[str, Any]:
    """
    清理旧Top20的异步实现.

    Args:
        days: 保留天数

    Returns:
        清理结果字典
    """
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)

    async with get_db_context() as db:
        # 清除旧文章的Top20标记
        stmt = (
            update(Article)
            .where(
                and_(
                    Article.fetched_at < cutoff,
                    Article.is_top20,
                )
            )
            .values(is_top20=False, daily_rank=None)
        )

        result = await db.execute(stmt)
        updated_count = result.rowcount

        await db.commit()

        logger.info(f"Cleaned up Top20 marks for {updated_count} articles older than {days} days")

        return {
            "success": True,
            "articles_updated": updated_count,
            "days_threshold": days,
        }


# ---------------------------------------------------------------------------
# Public aliases used by the mounted routers (app/api/routers/quality.py).
#
# ``quality.py`` imports ``score_domain_articles`` and ``generate_daily_top20``
# from this module. Historically those names did not exist (the real Celery
# tasks are ``score_stage1_task`` and ``generate_top20_task``), which broke
# the router import. We expose straight aliases: Celery ``Task`` objects carry
# their own ``.delay(...)`` method, so aliasing is sufficient for the trigger
# endpoints to enqueue work.
# ---------------------------------------------------------------------------
score_domain_articles = score_stage1_task
generate_daily_top20 = generate_top20_task


__all__ = [
    "score_stage1_task",
    "score_stage2_task",
    "aggregate_scores_task",
    "generate_top20_task",
    "score_domain_articles",
    "generate_daily_top20",
    "daily_scoring_workflow",
    "batch_daily_workflow",
    "cleanup_old_top20",
]
