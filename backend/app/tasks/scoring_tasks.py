"""
Celery tasks for multi-stage article scoring.

These tasks handle:
- Article embedding generation (Jina AI, 768 dimensions)
- Stage 1: Cosine similarity scoring (embedding-based relevance)
- Stage 2: LLM-based scoring for top candidates
- Score aggregation and final ranking
- Top 20 daily selection

⚠ Known tech debt — domain-specific rules baked into the generic scorer:
    This module is the **active production scoring path**. The parallel
    service-layer package (``app/services/scoring/``) was removed on
    2026-10-28: its pipeline / Ranker / cache / heuristic / relevance /
    stage2 implementations were never reachable from the production entry
    points, and the package barrel imported all of them, so every API and
    worker process loaded ~1,700 lines of dead code at boot.

    What the service layer used to have that this module does NOT:
      1. ``HeuristicScorer`` — the only implementation of a content-quality /
         readability signal (length bands, heading/list density, title quality).
         It never influenced a stored score. The production importance score
         below uses word count + author + source quality instead.
      2. ``RelevanceScorer`` — pure cosine similarity, without the
         per-domain semantic rules that ``_calculate_relevance`` below applies
         (semantic groups + off-topic penalty).

    Fixed on 2026-10-28 (S5): those semantic groups used to be hardcoded here
    as a PropTech vocabulary and were applied to EVERY domain (AI 企业应用,
    AI 热点资讯, 智能家居, ...). They now live in ``domains.semantic_config``
    (``tech_groups`` / ``news_groups`` / ``off_topic_groups``); the two
    real-estate domains carry exactly the vocabulary the code had, and a
    domain without a configuration scores on keywords and embeddings only.
"""
import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

from celery import chain
from sqlalchemy import ColumnElement, CursorResult, and_, delete, desc, func, or_, select, update

from app.core.authz import not_low_quality_articles
from app.core.config import settings
from app.db.base import get_db_context
from app.models.article import Article, ProcessingStatus
from app.models.domain import Domain
from app.models.domain_feedback_aggregation import DomainFeedbackAggregation
from app.models.scoring_feedback import ScoringFeedback
from app.models.top20_snapshot import Top20Snapshot
from app.services.llm_scoring.batch_scorer import BatchScorer
from app.services.llm_scoring.factory import create_llm_client
from app.services.llm_scoring.prompts import QUALITY_SCORING_PROMPT_VERSION
from app.services.policy.fields import (
    hits_off_topic_groups,
    hits_required_groups,
    hits_title_exclude_groups,
)
from app.services.scoring.aggregator import ScoreAggregator
from app.services.scoring.stage1.timeliness_scorer import TimelinessScorer
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger

if TYPE_CHECKING:
    from celery import Task

logger = get_logger(__name__)

# 模块级单例 - TimelinessScorer / ScoreAggregator 均无状态,可安全复用
_TIMELINESS_SCORER = TimelinessScorer()
_SCORE_AGGREGATOR = ScoreAggregator()

# 人工反馈对 final_score 的有界校准强度。
# 人工评分范围 1-5（3=中性），(score-3)/2 映射到 [-1,+1]，故最大偏移 = LAMBDA。
# 取 0.15 意味着满分/最低分最多把 final_score 拉 ±0.15，既可被感知又不至于
# 压倒相关性/时效性等模型分数。重复聚合时基于原始 p1/p2 重新计算，天然幂等。
FEEDBACK_CALIBRATION_LAMBDA = 0.15


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """
    Compute cosine similarity between two vectors.

    cosine(a, b) = dot(a, b) / (||a|| * ||b||)
    Returns a value in [-1, 1]; 1 means identical, 0 means orthogonal.
    """
    # pgvector may return numpy arrays; normalize to lists so truthiness
    # checks (not a) don't raise "ambiguous truth value" ValueError.
    # cast 仅为收窄 tolist() 的 Any 返回值，运行时是恒等操作。
    if hasattr(a, "tolist"):
        a = cast("list[float]", a.tolist())
    if hasattr(b, "tolist"):
        b = cast("list[float]", b.tolist())
    if not a or not b or len(a) != len(b):
        return 0.0
    # 显式 float 注解：typeshed 里 int ** float 的返回值是 Any，会让下面的
    # 除法变成 no-any-return。
    dot: float = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a: float = sum(x * x for x in a) ** 0.5
    norm_b: float = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=300,
    name="app.tasks.scoring_tasks.score_stage1_task",
)
def score_stage1_task(
    self: "Task",
    domain_id: int | None = None,
    date: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """
    阶段一评分任务 - 全量文章启发式评分.

    评分维度:
    - 相关性评分: 基于关键词匹配、领域相似度
    - 时效性评分: 基于发布时间、新鲜度
    - 重要性评分: 基于来源权威度、内容长度

    Args:
        domain_id: 领域ID,None 表示扫描所有 active domains（beat schedule 入口）
        date: 目标日期 (YYYY-MM-DD格式)，默认为今天

    Returns:
        评分结果字典
    """
    if domain_id is None:
        try:
            return asyncio.run(_score_stage1_all_domains(date))
        except Exception as e:
            logger.error(f"Error in score_stage1_task (all-domains): {e}", exc_info=True)
            return {
                "success": False,
                "date": date,
                "error": str(e),
                "domains_processed": 0,
            }
    try:
        return asyncio.run(_score_stage1_async(domain_id, date, force=force))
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


async def _score_stage1_all_domains(date: str | None) -> dict[str, Any]:
    """
    Stage1 all-domains dispatch (beat schedule 入口).

    扫描所有 status='active' 的领域，循环调用 _score_stage1_async。
    单个 domain 失败不影响其它 domain,最终聚合 per-domain 结果。
    """
    async with get_db_context() as db:
        domains_result = await db.execute(
            select(Domain).where(Domain.status == "active").order_by(Domain.id)
        )
        domains = domains_result.scalars().all()
        domain_meta = [(d.id, d.name) for d in domains]

    if not domain_meta:
        return {
            "success": True,
            "date": date,
            "domains_processed": 0,
            "message": "No active domains",
        }

    per_domain = []
    for did, name in domain_meta:
        try:
            r = await _score_stage1_async(did, date)
            per_domain.append({"domain_id": did, "domain_name": name, **r})
        except Exception as e:
            logger.error(
                f"score_stage1_all_domains failed for domain {did} ({name}): {e}",
                exc_info=True,
            )
            per_domain.append({
                "domain_id": did,
                "domain_name": name,
                "success": False,
                "error": str(e),
            })

    succeeded = sum(1 for r in per_domain if r.get("success"))
    return {
        "success": len(domain_meta) == succeeded,
        "date": date,
        "domains_processed": len(domain_meta),
        "domains_succeeded": succeeded,
        "domains_failed": len(domain_meta) - succeeded,
        "per_domain": per_domain,
    }


async def _score_stage1_async(
    domain_id: int, date: str | None = None, force: bool = False
) -> dict[str, Any]:
    """
    阶段一评分的异步实现.

    Args:
        domain_id: 领域ID
        date: 目标日期

    Returns:
        评分结果字典
    """

    # 定义日期范围

    # 解析目标日期 (used by timeliness scoring)
    if date:
        target_date = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=None)
    else:
        target_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)

    # Ensure articles have embeddings before cosine-similarity scoring.
    # Idempotent: only processes articles where embedding IS NULL.
    # On failure, falls back gracefully to keyword-based relevance.
    try:
        from app.tasks.embedding_tasks import EMBEDDING_BATCH_SIZE, _generate_embeddings_async
        await _generate_embeddings_async(domain_id, date, EMBEDDING_BATCH_SIZE)
    except Exception as emb_err:
        logger.warning(
            f"Embedding generation failed for domain {domain_id}, "
            f"falling back to keyword-based relevance: {emb_err}"
        )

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

        conditions = [
            Article.domain_id == domain_id,
            Article.is_duplicate == False,  # noqa: E712
            Article.is_deleted == False,  # noqa: E712
            Article.content.is_not(None),
            func.length(Article.content) >= 100,
        ]
        if not force:
            conditions.append(Article.p1_relevance_score.is_(None))
        articles_query = (
            select(Article)
            .where(and_(*conditions))
            .order_by(Article.fetched_at.desc())
            .limit(1000)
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

        # 提取领域关键词（带权重）和领域中心向量
        domain_keywords = _extract_domain_keywords(domain)
        domain_keywords_with_weights = _extract_domain_keywords_with_weights(domain)
        domain_name = domain.name
        domain_description = domain.description or ""
        domain_embedding: list[float] | None = domain.embedding  # 768维中心向量

        scored_count = 0
        embedding_used_count = 0
        for article in articles:
            # 计算各项分数（嵌入向量作为第一优先级相关性信号）
            relevance_score, relevance_confidence = _calculate_relevance(
                article,
                domain_keywords,
                domain_keywords_with_weights,
                domain_name,
                domain_description,
                domain_embedding,
                domain.semantic_config,
            )
            if article.embedding is not None and domain_embedding is not None:
                embedding_used_count += 1

            timeliness_score, timeliness_confidence = await _calculate_timeliness(
                article, target_date
            )
            importance_score, importance_confidence = _calculate_importance(article)

            # 方案设计权重（Section 6.2）：相关性40% + 时效性30% + 启发式30%
            # 域级覆盖：semantic_config.scoring_weights（时效敏感域需要
            # 相关性主导 —— 实测政策域里一篇"新且长"的时政新闻能靠
            # 时效性+重要性压过相关性 0.8 的真政策）。
            weights = _resolve_stage1_weights(domain.semantic_config)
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
            # The scoring day. "Daily Top20" is selected by this column, not
            # by fetched_at: fetched_at says when the crawler saw the page,
            # score_date says which day's ranking the article belongs to.
            article.score_date = target_date.date()
            if force:
                for field in (
                    "p2_reference_count", "p2_reference_quality",
                    "p2_citation_score", "p2_cross_link_score", "p2_depth_score",
                    "p2_uniqueness_score", "p2_relevance_score", "p2_raw_score",
                    "p2_raw_confidence", "final_rank_score", "final_rank_confidence",
                    "final_rank_percentile", "daily_rank",
                ):
                    setattr(article, field, None)
                article.is_top20 = False
                article.is_low_quality = False
                article.stage2_parse_retry_count = 0
                article.processing_status = ProcessingStatus.STAGE1_COMPLETED
                article.error_message = None
            else:
                article.transition_to(ProcessingStatus.STAGE1_COMPLETED)

            scored_count += 1

        await db.commit()

        logger.info(
            f"Stage 1 scoring completed: {scored_count} articles scored "
            f"(embedding used: {embedding_used_count}/{scored_count}) for domain {domain.name}"
        )

        return {
            "success": True,
            "domain_id": domain_id,
            "domain_name": domain.name,
            "date": date,
            "articles_scored": scored_count,
            "embedding_used_count": embedding_used_count,
        }


def _extract_domain_keywords(domain: Domain) -> list[str]:
    """
    从领域对象提取关键词列表.

    兼容三种 keywords 结构:
      - list[str]                         原样返回
      - dict[str, float]                  关键词→权重，返回 keys
      - dict[str, list[str]]              分组（如 {"primary": [...]}），
                                          按组权重展平（primary 1.5、secondary 1.0）

    Args:
        domain: 领域对象

    Returns:
        关键词列表
    """
    return list(_extract_domain_keywords_with_weights(domain).keys())


def _extract_domain_keywords_with_weights(domain: Domain) -> dict[str, float]:
    """
    从领域对象提取关键词及其权重.

    兼容三种 keywords 结构:
      - list[str]                         每个词权重 1.0
      - dict[str, float]                  原样返回（关键词→权重）
      - dict[str, list[str]]              分组结构（如 {"primary": [...]}），
                                          按分组重要度加权展平：primary 1.5、
                                          secondary 1.0，其余组默认 1.0。避免
                                          sum(.values()) 把 list 当数值相加导致
                                          TypeError。

    Args:
        domain: 领域对象

    Returns:
        关键词权重字典 {keyword: weight}
    """
    if not domain.keywords:
        return {}

    if isinstance(domain.keywords, list):
        return dict.fromkeys(domain.keywords, 1.0)

    # 分组名 -> 权重倍率（primary 比 secondary 更重要）。未列出的组默认 1.0。
    group_weight: dict[str, float] = {"primary": 1.5, "secondary": 1.0}

    if isinstance(domain.keywords, dict):
        weights: dict[str, float] = {}
        for key, val in domain.keywords.items():
            if isinstance(val, (int, float)):
                # 规范结构: keyword -> weight
                weights[str(key)] = float(val)
            elif isinstance(val, list):
                # 分组结构: group_name -> [keywords]，按组权重展平
                mult = group_weight.get(str(key), 1.0)
                for kw in val:
                    weights[str(kw)] = mult
            # 其它类型忽略，保证健壮
        return weights

    return {}


def _semantic_groups(config: dict | None, key: str) -> dict[str, list[str]]:
    """Return one semantic group mapping from a domain configuration.

    A domain without configuration (or without that group kind) simply has
    no groups -- the scorer then falls back to keyword-only relevance.
    """
    if not config:
        return {}
    raw = config.get(key) or {}
    if not isinstance(raw, dict):
        return {}
    groups: dict[str, list[str]] = {}
    for name, keywords in raw.items():
        if isinstance(keywords, list) and keywords:
            groups[str(name)] = [str(k) for k in keywords]
    return groups


def _count_matched_groups(
    groups: dict[str, list[str]], search_text: str
) -> tuple[int, list[str]]:
    """Count how many semantic groups are represented in the text."""
    matched: list[str] = []
    for group_name, group_keywords in groups.items():
        for kw in group_keywords:
            if kw.lower() in search_text:
                matched.append(group_name)
                break
    return len(matched), matched


# 阶段一默认权重（方案设计 Section 6.2）：相关性40% + 时效性30% + 启发式30%
DEFAULT_STAGE1_WEIGHTS = {"relevance": 0.40, "timeliness": 0.30, "importance": 0.30}

# 快车道 Top20 的滚动窗口（天）。
#
# 为什么需要滚动窗口：``score_date`` 记的是**首次评分那天**（阶段一只给
# 没评过分的文章打分，之后不再改），所以严格按"当天评分的"取 Top20 时，
# 时效敏感域的榜单会在建域第二天就空掉 —— 实测策展后只剩 3 篇，新政明明
# 还在却因为"不是今天评的分"全部出局。一周窗口 + 按时效性重算的排序，
# 既保留最近的新政，又让最新的自然排前面。
TOP20_ROLLING_WINDOW_DAYS = 7

# Top20 单源上限。设计目标是"20 件不同的事", 不是"20 篇同一站点的文章"。
TOP20_MAX_PER_SOURCE = 3


def _resolve_stage1_weights(semantic_config: dict | None) -> dict[str, float]:
    """阶段一的三维权重，允许域级覆盖。

    覆盖写在 ``domains.semantic_config.scoring_weights``，例如::

        {"scoring_weights": {"relevance": 0.6, "timeliness": 0.2, "importance": 0.2}}

    为什么需要：默认权重下"新 + 长"就能压过"对题"。
    实测政策域的 Top20 里，一篇相关性 0.335 的时政新闻（1800 字、今天发布）
    排到了第 2 名，而相关性 0.797 的真政策只排第 4 —— 时效性+重要性合计
    60% 权重，压过了相关性 40%。

    没有配置的域行为完全不变（返回默认值）。
    """
    weights = dict(DEFAULT_STAGE1_WEIGHTS)
    raw = (semantic_config or {}).get("scoring_weights")
    if not isinstance(raw, dict):
        return weights

    for key in weights:
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
            weights[key] = float(value)

    total = sum(weights.values())
    if total <= 0:
        return dict(DEFAULT_STAGE1_WEIGHTS)
    # 归一化，保证三项加起来仍是 1
    return {k: v / total for k, v in weights.items()}


def _off_topic_penalty(search_text: str, semantic_config: dict | None) -> float:
    """离题惩罚：命中任一 off_topic 组就扣 0.15，返回封顶 1.0。

    两条相关���路径（余弦路径与关键词回退路径）共用这一份判定，
    否则同一个域在"有没有 embedding"两种情形下会对"跑题"的判断不一致。
    """
    off_topic_groups = _semantic_groups(semantic_config, "off_topic_groups")
    penalty = 0.0
    for _category, keywords in off_topic_groups.items():
        for kw in keywords:
            if kw.lower() in search_text:
                penalty += 0.15
                break
    return min(1.0, penalty)


def _calculate_relevance(
    article: Article,
    domain_keywords: list[str],
    domain_keywords_with_weights: dict[str, float] | None = None,
    domain_name: str = "",
    domain_description: str = "",
    domain_embedding: list[float] | None = None,
    semantic_config: dict | None = None,
) -> tuple[float, float]:
    """
    计算相关性评分 - 嵌入向量版（方案设计 Section 6.2 规范）。

    第一优先级：cosine_similarity(article.embedding, domain.embedding)
    回退策略：无 embedding 时使用关键词+语义分组

    方案设计权重（Section 6.2）：
        嵌入相关性 = 40%  (cosine similarity, 归一化到 0-1)
        时效性     = 30%  (时间衰减，在调用方加权)
        启发式     = 30%  (长度/结构，在调用方加权)

    筛选阈值（Section 6.2）：
        cosine < 0.3 → 低相关性，大幅惩罚
        cosine 0.3-0.7 → 中等相关性
        cosine > 0.7 → 高相关性

    Args:
        article: 文章对象
        domain_keywords: 领域关键词列表
        domain_keywords_with_weights: 关键词权重字典
        domain_name: 领域名称
        domain_description: 领域描述
        domain_embedding: 领域中心向量（768维），来自 domains.embedding
        semantic_config: 领域语义分组配置 (domains.semantic_config)。为空时
            不用任何语义分组 —— 相关性只由关键词决定。

    Returns:
        (分数, 置信度) 元组
    """
    # ===== 核心：嵌入向量 cosine similarity =====
    if domain_embedding is not None and article.embedding is not None:
        cosine_sim = _cosine_similarity(article.embedding, domain_embedding)

        # cosine_similarity 返回 [-1, 1]，归一化到 [0, 1]
        # cosine=1  → relevance=1.0
        # cosine=0  → relevance=0.5  (正交向量给0.5分)
        # cosine<0  → relevance<0.5  (负相关惩罚)
        embedding_relevance = (cosine_sim + 1.0) / 2.0

        # 置信度：有 embedding 时置信度高（0.6-0.95）
        confidence = min(0.95, 0.6 + 0.3 * embedding_relevance)

        # 最低阈值过滤：cosine < 0.3 → relevance < 0.65，大幅惩罚
        if cosine_sim < 0.3:
            embedding_relevance = embedding_relevance * 0.6

        # ===== 语义分组信号 (2026-10-31) =====
        #
        # 此前语义分组只在"无 embedding"的回退路径里被读取, 而全部 6 个域与
        # 100% 的文章都有 embedding —— 于是 S5 迁移进来的
        # ``domains.semantic_config`` (tech_groups / news_groups /
        # off_topic_groups) **从来没有生效过**。domain 1 的 PropTech 词表
        # 形同虚设, domain 9 更是连词表都没有, 相关性只能靠余弦。
        #
        # 这里把语义信号合并进余弦路径, 并且刻意设计成**乘性**的:
        #   语义系数 = 0.7 + 0.3 * (命中组数 / 组总数), 命中越少系数越低,
        #   离题组额外再乘一个衰减。
        # 用乘法而不是加法/混合, 是因为"余弦高"与"命中词表"是**与**的关系:
        # 一篇内容既像域中心、又命中该域的语义组, 才算对题。
        # (早期版本写成 0.7*cosine + 0.3*ratio, 结果 cosine=1.0 时命中组
        #  反而比一个组都不命中更低 —— 语义变成了"惩罚没命中"。)
        title_lower = article.title.lower() if article.title else ""
        excerpt_lower = (article.excerpt or "").lower()
        search_text = title_lower + " " + excerpt_lower

        tech_groups = _semantic_groups(semantic_config, "tech_groups")
        tech_matches, _matched = _count_matched_groups(tech_groups, search_text)

        semantic_factor = 1.0
        if tech_groups:
            semantic_factor = 0.7 + 0.3 * (tech_matches / len(tech_groups))

        off_topic = _off_topic_penalty(search_text, semantic_config)
        if off_topic:
            semantic_factor *= max(0.0, 1.0 - off_topic * 0.25)

        embedding_relevance = embedding_relevance * semantic_factor

        return (max(0.0, min(1.0, embedding_relevance)), confidence)

    # ===== 回退策略：无 embedding 时使用关键词+语义分组 =====
    if domain_keywords_with_weights is None:
        domain_keywords_with_weights = dict.fromkeys(domain_keywords, 1.0)

    title_lower = article.title.lower() if article.title else ""
    excerpt_lower = (article.excerpt or "").lower()
    content_lower = (article.content or "")[:2000].lower()

    # 关键词加权匹配
    matched_score = 0.0
    for keyword, weight in domain_keywords_with_weights.items():
        keyword_lower = keyword.lower()
        if keyword_lower in title_lower:
            matched_score += weight * 0.5
        elif keyword_lower in excerpt_lower:
            matched_score += weight * 0.3
        elif keyword_lower in content_lower:
            matched_score += weight * 0.15

    max_possible_score = sum(domain_keywords_with_weights.values()) * 0.5
    keyword_score = min(1.0, matched_score / max_possible_score) if max_possible_score > 0 else 0.0

    # 语义分组 (per-domain data; 2026-10-28 前是硬编码的 PropTech 词表,
    # 并且被套用到所有领域 —— AI 新闻领域也被拿 "智慧建筑"/"BIM" 去打分)
    tech_groups = _semantic_groups(semantic_config, "tech_groups")
    news_groups = _semantic_groups(semantic_config, "news_groups")

    search_text = title_lower + " " + excerpt_lower

    tech_matches, matched_tech_groups = _count_matched_groups(tech_groups, search_text)
    news_matches, matched_news_groups = _count_matched_groups(news_groups, search_text)

    # 命中组数按"该领域配置的组总数"归一 —— PropTech 仍是 8 组,行为不变
    tech_score = (
        min(1.0, tech_matches / max(1, len(tech_groups))) * 0.6 if tech_groups else 0.0
    )

    if news_matches > 0 and tech_matches == 0:
        news_penalty = min(0.3, len(matched_news_groups) * 0.1)
        semantic_score = -news_penalty
    else:
        semantic_score = tech_score

    # 离题惩罚（与余弦路径共用同一份判定）
    off_topic_penalty = _off_topic_penalty(search_text, semantic_config)

    if semantic_score < 0:
        final_score = keyword_score * 0.3 + semantic_score + max(0, 1.0 - off_topic_penalty) * 0.1
    else:
        final_score = keyword_score * 0.4 + semantic_score + max(0, 1.0 - off_topic_penalty) * 0.1

    final_score = max(0.0, min(1.0, final_score))
    match_count = sum(1 for kw in domain_keywords if kw.lower() in search_text)
    confidence = min(1.0, 0.2 + match_count * 0.15 + len(matched_tech_groups) * 0.1)

    return final_score, confidence


async def _calculate_timeliness(article: Article, target_date: datetime) -> tuple[float, float]:
    """
    计算时效性评分 (委托给 service 层 TimelinessScorer).

    使用指数衰减模型: timeliness = exp(-λ * age_days),
    λ = ln(2) / half_life, news 类半衰期 5 天.

    Args:
        article: 文章对象
        target_date: 目标日期

    Returns:
        (分数, 置信度) 元组
    """
    if not article.published_at:
        return 0.5, 0.2

    # 统一到 naive datetime (DB 列 TIMESTAMP WITHOUT TIME ZONE)
    pub_naive = (
        article.published_at.replace(tzinfo=None)
        if article.published_at.tzinfo
        else article.published_at
    )
    target_naive = (
        target_date.replace(tzinfo=None) if target_date.tzinfo else target_date
    )

    timeliness_score = await _TIMELINESS_SCORER.calculate_timeliness(
        published_at=pub_naive,
        article_type="news",        # 默认 news 类型, 5 天半衰期
        reference_time=target_naive,
    )

    # 置信度: 有明确发布时间 = 0.8, 否则 0.2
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

    # 基于来源权威度/质量分（Article.source 为 selectin 预加载，无 N+1）。
    # 优先用聚合质量分（0-1，含权威/原创/影响/更新频率四维）；维度缺失时
    # calculate_quality_score() 返回 None（未评齐 ≠ 低质），此处回退到
    # authority_score（0-100 → 0-1），确保始终有可用信号。
    source = article.source
    if source is not None:
        src_quality = (
            source.quality_score if source.quality_score is not None else None
        )
        if src_quality is None and source.authority_score is not None:
            src_quality = source.authority_score / 100.0
        if src_quality is not None:
            # 以信源质量分对基准分 0.5 做有界牵引（±0.2）。
            score += (src_quality - 0.5) * 0.4
            # 置信度随信源权威置信度提升（authority_confidence 未算出时按 0.5 计）。
            confidence = min(1.0, confidence + (source.authority_confidence or 0.5) * 0.3)

    # 基于是否有作者
    if article.author:
        score += 0.1
        confidence += 0.1

    return min(1.0, max(0.0, score)), min(1.0, confidence)


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=600,
    name="app.tasks.scoring_tasks.score_stage2_task",
)
def score_stage2_task(
    self: "Task",
    domain_id: int | None = None,
    date: str | None = None,
    candidate_count: int = 100,
) -> dict[str, Any]:
    """
    阶段二评分任务 - 候选文章LLM评分.

    筛选阶段一Top N文章，使用LLM进行深度评分.

    评分维度:
    - 深度评分: 内容深度和分析质量
    - 独特性评分: 观点独特性和原创性
    - 相关性精排: 更精准的相关性判断

    Args:
        domain_id: 领域ID,None 表示扫描所有 active domains（beat schedule 入口）
        date: 目标日期
        candidate_count: 候选文章数量 (默认100)

    Returns:
        评分结果字典
    """
    if domain_id is None:
        try:
            return asyncio.run(_score_stage2_all_domains(date, candidate_count))
        except Exception as e:
            logger.error(f"Error in score_stage2_task (all-domains): {e}", exc_info=True)
            return {
                "success": False,
                "date": date,
                "error": str(e),
                "domains_processed": 0,
            }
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


def _stage2_candidate_filters(
    domain_id: int, score_date: date, window_days: int = TOP20_ROLLING_WINDOW_DAYS
) -> ColumnElement[bool]:
    """阶段二候选的筛选条件。

    选文与配额分配共用同一份条件, 避免两处口径漂移
    (漂移的后果是: 计数说这个域有 10 篇, 选文却挑出别的域的文章)。

    2026-11-25 刻度统一: 候选窗口从"score_date == 评分日"放宽到
    "score_date >= 评分日 - window_days" (与 Top20 的滚动窗口一致)。
    旧口径下, 当天 200 篇/天的配额没轮到的文章在 score_date 过日后
    **永远**失去精排资格 —— 它们拿不到 final, 在榜单上永久缺席。
    滚动窗口让"配额没轮到"变成"下一轮补上", 7 天后与榜单窗口一起
    自然过期 (过期文章反正进不了 Top20, 不值得花预算)。
    """
    window_start = score_date - timedelta(days=window_days)
    return and_(
        Article.domain_id == domain_id,
        Article.score_date >= window_start,
        Article.score_date <= score_date,
        Article.p1_raw_score.is_not(None),
        Article.processing_status.in_([
            ProcessingStatus.STAGE1_COMPLETED,
            ProcessingStatus.STAGE2_FAILED,
        ]),
        Article.is_duplicate == False,  # noqa: E712
        Article.is_deleted == False,  # noqa: E712
        Article.stage2_parse_retry_count < 2,
    )


def _resolve_score_date(date: str | None) -> date:
    """解析目标评分日 —— 与 stage1 写入、top20 读取用完全相同的口径。"""
    if date:
        target_date = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=None)
    else:
        target_date = datetime.now(UTC).replace(
            tzinfo=None, hour=0, minute=0, second=0, microsecond=0
        )
    return target_date.date()


async def _score_stage2_all_domains(
    date: str | None, candidate_count: int
) -> dict[str, Any]:
    """
    Stage2 all-domains dispatch (beat schedule 入口).

    配额公平性: ``scoring_daily_limit`` 是**全局**日预算(默认 200 篇/天),
    被所有域共享。如果按 domain id 顺序处理, 候选最多的域会先把预算吃光,
    后面的小域一 篇都精排不到 —— 它们的 Top20 也就永远出不来。
    因此先按"该域在目标日的候选数"升序处理: 小域先满足, 大域用剩余配额。
    """
    score_date = _resolve_score_date(date)

    async with get_db_context() as db:
        domains_result = await db.execute(
            select(Domain).where(Domain.status == "active").order_by(Domain.id)
        )
        domains = domains_result.scalars().all()
        domain_meta = [(d.id, d.name) for d in domains]

        if domain_meta:
            counts = (
                await db.execute(
                    select(
                        Article.domain_id,
                        func.count().label("n"),
                    )
                    .where(
                        and_(
                            # 与 _stage2_candidate_filters 同一窗口口径
                            Article.score_date >= score_date - timedelta(days=TOP20_ROLLING_WINDOW_DAYS),
                            Article.score_date <= score_date,
                            Article.p1_raw_score.is_not(None),
                            Article.processing_status.in_([
                                ProcessingStatus.STAGE1_COMPLETED,
                                ProcessingStatus.STAGE2_FAILED,
                            ]),
                            Article.is_duplicate == False,  # noqa: E712
                            Article.is_deleted == False,  # noqa: E712
                            Article.stage2_parse_retry_count < 2,
                        )
                    )
                    .group_by(Article.domain_id)
                )
            ).all()
            count_by_domain = {row[0]: row[1] for row in counts}
        else:
            count_by_domain = {}

    if not domain_meta:
        return {
            "success": True,
            "date": date,
            "score_date": str(score_date),
            "domains_processed": 0,
            "message": "No active domains",
        }

    # 候选少的域先处理 —— 见上方 docstring 的配额公平性说明
    domain_meta.sort(key=lambda item: (count_by_domain.get(item[0], 0), item[0]))

    per_domain = []
    for did, name in domain_meta:
        try:
            r = await _score_stage2_async(did, date, candidate_count)
            per_domain.append({"domain_id": did, "domain_name": name, **r})
        except Exception as e:
            logger.error(
                f"score_stage2_all_domains failed for domain {did} ({name}): {e}",
                exc_info=True,
            )
            per_domain.append({
                "domain_id": did,
                "domain_name": name,
                "success": False,
                "error": str(e),
            })

    succeeded = sum(1 for r in per_domain if r.get("success"))
    return {
        "success": True,
        "date": date,
        "score_date": str(score_date),
        "domains_processed": len(domain_meta),
        "domains_succeeded": succeeded,
        "domains_failed": len(domain_meta) - succeeded,
        "candidates_per_domain": {str(did): count_by_domain.get(did, 0) for did, _ in domain_meta},
        "per_domain": per_domain,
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

    # 解析目标日期 —— 必须与 stage1 (写入 score_date) 和
    # generate_top20 (读取 score_date) 用完全相同的口径, 否则三步对不上。
    score_date = _resolve_score_date(date)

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
        # 关键：processing_status 必须是 stage1_completed 或 stage2_failed
        # 否则 aggregate_scores_task 已经把文章推到 completed 状态后, 下一次 stage2 tick
        # 会再次选中, 触发 Illegal transition 'completed' → 'stage2_completed'
        #
        # 关键二：必须按 score_date 限定在目标日。
        #
        # 之前这一条是缺失的, 于是候选集 = 该域**全部** stage1_completed 文章按
        # p1 分数降序的前 N 篇 —— 与日期无关。后果是:
        #   - LLM 日预算 (scoring_daily_limit, 默认 200 篇/天) 全被"历史 p1
        #     高分"的老文章吃掉, 而当天抓的新文章永远排不进去
        #     (实测: 8 月的老文章精排覆盖率 100%, 10-31 当天 0%);
        #   - generate_top20 只取 score_date == 目标日 的文章, 于是当天内容
        #     永远拿不到 final_rank_score, "每日 Top20" 实际反映的是历史存量
        #     (实测 Top20 停在 score_date=10-29, 当天发布 0 篇);
        #   - 每天 200 篇预算对 6 个域每天 20 篇 Top20 的需求本来是够的
        #     (120 < 200), 是选文口径把预算花错了地方。
        candidates_query = (
            select(Article)
            .where(_stage2_candidate_filters(domain_id, score_date))
            .order_by(desc(Article.p1_raw_score))
            .limit(candidate_count)
        )

        candidates_result = await db.execute(candidates_query)
        candidates = candidates_result.scalars().all()

        if not candidates:
            logger.info(
                f"No candidates for Stage 2 scoring in domain {domain_id} on {score_date}"
            )
            # 该域的日期窗口内没有候选 —— 把"历史积压有多大"一并打出来,
            # 否则日期窗口生效后, 老文章不再被选中这件事在日志里是看不见的。
            backlog = (
                await db.execute(
                    select(func.count())
                    .select_from(Article)
                    .where(
                        and_(
                            Article.domain_id == domain_id,
                            Article.p1_raw_score.is_not(None),
                            Article.processing_status.in_([
                                ProcessingStatus.STAGE1_COMPLETED,
                                ProcessingStatus.STAGE2_FAILED,
                            ]),
                            Article.is_duplicate == False,  # noqa: E712
                            Article.is_deleted == False,  # noqa: E712
                            Article.stage2_parse_retry_count < 2,
                        )
                    )
                )
            ).scalar_one()
            if backlog:
                logger.warning(
                    "Domain %s has %s articles waiting for Stage 2 outside score_date=%s "
                    "(they will only be scored via an explicit date backfill)",
                    domain_id,
                    backlog,
                    score_date,
                )
            return {
                "success": True,
                "domain_id": domain_id,
                "domain_name": domain.name,
                "date": date,
                "score_date": str(score_date),
                "articles_scored": 0,
                "candidates": 0,
                "backlog_outside_date": int(backlog or 0),
                "message": "No candidates found for Stage 2 scoring",
            }

        logger.info(
            f"Starting Stage 2 LLM scoring for {len(candidates)} candidates "
            f"in domain {domain.name} (score_date={score_date})"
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
            "user_id": str(domain.user_id) if domain.user_id else None,
            "name": domain.name,
            "description": domain.description or "",
            "keywords": domain.keywords or {},
            "semantic_config": domain.semantic_config or {},
        }

        batch_scorer = None
        try:
            # TODO: 从配置或领域设置获取LLM提供商
            llm_client = create_llm_client(settings.scoring_provider)
            # 必须传入 Redis 客户端：否则 BatchScorer 的分数缓存与
            # scoring_daily_limit 全部退化为空操作（每日 LLM 调用上限从未生效，
            # 同一批文章每轮被重复计费）。
            redis_client = None
            try:
                from app.db.redis import get_redis

                redis_client = await get_redis()
                await redis_client.ping()
            except Exception as redis_exc:
                logger.warning(f"Redis unavailable for scoring cache/limit: {redis_exc}")
                redis_client = None

            batch_scorer = BatchScorer(llm_client, redis_client=redis_client)

            # 执行批量评分
            scores = await batch_scorer.batch_score(
                articles_data,
                domain_data,
                batch_size=10,
                use_cache=True,
            )

            # 更新文章分数
            scored_count = 0
            parse_failed_count = 0
            error_count = 0
            gate_rejected_count = 0
            for article, score_result in zip(candidates, scores, strict=False):
                if score_result.get("error"):
                    # 降级项(LLM 调用失败 / 日配额耗尽)不能静默丢弃。
                    #
                    # 以前这里是裸 continue: 文章既不写分、也不改
                    # processing_status、也不留 error_message —— 从监控看
                    # 就是「stage2 跑了但 0 篇 scored」,完全看不出是配额
                    # 耗尽(实测 2026-11-05: 日配额 200 用满后,64 篇文章
                    # 全部降级为带 error 的默认分,又被这一行全部跳过)。
                    # 现在留下原因 + 计数,运维能直接看到被跳过的量与原因。
                    reason = score_result.get("reasoning") or "Unknown error"
                    error_count += 1
                    article.error_message = f"LLM scoring skipped: {reason}"[:500]
                    logger.warning(
                        f"LLM scoring skipped for article {article.id}: {reason}"
                    )
                    continue
                if score_result.get("parse_failed"):
                    parse_failed_count += 1
                    article.stage2_parse_retry_count += 1
                    article.processing_status = ProcessingStatus.STAGE2_FAILED
                    article.error_message = "LLM response was not valid JSON; no score was produced"
                    for field in (
                        "p2_citation_score", "p2_cross_link_score", "p2_depth_score",
                        "p2_uniqueness_score", "p2_relevance_score", "p2_raw_score",
                        "p2_raw_confidence", "p2_reasoning", "final_rank_score",
                        "final_rank_confidence", "final_rank_percentile", "daily_rank",
                    ):
                        setattr(article, field, None)
                    article.is_top20 = False
                    continue

                # 映射LLM评分到数据库字段 (真语义列: depth / uniqueness)
                depth = score_result.get("depth_score")
                uniqueness = score_result.get("uniqueness_score")
                relevance_s2 = score_result.get("relevance_score")
                article.p2_depth_score = depth if depth is not None else 0.5
                article.p2_uniqueness_score = uniqueness if uniqueness is not None else 0.5
                # The LLM relevance carries 25% of the stage-2 aggregate but
                # was never persisted, so that quarter of the signal could not
                # be audited after the fact.
                article.p2_relevance_score = (
                    relevance_s2 if relevance_s2 is not None else 0.5
                )
                # 旧列保留 (观察期 1 周) 以保证既有查询/前端展示不崩
                article.p2_citation_score = article.p2_depth_score
                article.p2_cross_link_score = article.p2_uniqueness_score

                # AI 收录质量门槛 (2026-11-30): depth 低于阈值 → 读者侧全部
                # 隐藏。栏目导航页/词典页 p1 相关性可到 0.85, 只按相关性
                # 拦不住; LLM 的质量分才是判定。分数保留可审计。
                article.is_low_quality = (
                    settings.quality_gate_enabled
                    and article.p2_depth_score < settings.quality_gate_depth_min
                )
                if article.is_low_quality:
                    gate_rejected_count += 1

                # 阶段二原始分数: 委托 ScoreAggregator (设计 6.3: 5 维加和)
                article.p2_raw_score = _SCORE_AGGREGATOR.aggregate_stage2({
                    "depth_score": article.p2_depth_score,
                    "uniqueness_score": article.p2_uniqueness_score,
                    "p2_relevance_score": relevance_s2,
                    "p1_timeliness_score": article.p1_timeliness_score,
                    "p1_importance_score": article.p1_importance_score,
                })
                article.p2_raw_confidence = 0.7  # LLM评分置信度
                # 推荐理由落库: LLM 返回的唯一可解释文本, 此前被解析后丢弃
                # —— 卡片展示它, 裸分数退居次要 (2026-11-25 评审)
                reasoning = (score_result.get("reasoning") or "").strip()
                article.p2_reasoning = reasoning[:300] or None
                article.stage2_parse_retry_count = 0
                article.error_message = None
                metadata = dict(article.extra_metadata or {})
                metadata["stage2_scoring"] = {
                    "provider": score_result.get("provider"),
                    "model": score_result.get("model"),
                    "prompt_version": QUALITY_SCORING_PROMPT_VERSION,
                    "content_char_count": score_result.get("content_char_count"),
                    "content_preview_char_count": score_result.get("content_preview_char_count"),
                }
                article.extra_metadata = metadata
                article.transition_to("stage2_completed")

                scored_count += 1

            await db.commit()

            logger.info(
                f"Stage 2 LLM scoring completed: {scored_count} articles scored"
                + (f" ({parse_failed_count} unparsable responses rejected without scores)"
                   if parse_failed_count else "")
                + (f" ({error_count} skipped: LLM error / daily quota exhausted)"
                   if error_count else "")
            )

            return {
                "success": parse_failed_count == 0 and error_count == 0,
                "partial": 0 < scored_count < len(candidates),
                "domain_id": domain_id,
                "domain_name": domain.name,
                "date": date,
                "score_date": str(score_date),
                "articles_scored": scored_count,
                "candidate_count": len(candidates),
                "parse_failed": parse_failed_count,
                "skipped": error_count,
                "gate_rejected": gate_rejected_count,
            }

        except Exception as e:
            logger.error(f"LLM scoring failed: {e}", exc_info=True)
            # 更新处理状态为失败 (skip already-successful articles)
            for article in candidates:
                if article.processing_status == "stage1_completed":
                    article.transition_to("stage2_failed")
                    article.error_message = str(e)[:500]

            await db.commit()
            raise
        finally:
            if batch_scorer is not None:
                await batch_scorer.close()


@celery_app.task(name="app.tasks.scoring_tasks.aggregate_scores_task")
def aggregate_scores_task(
    domain_id: int | None = None, date: str | None = None
) -> dict[str, Any]:
    """
    分数聚合任务 - 计算最终排名分数.

    聚合阶段一和阶段二分数，计算最终排名分数和百分位.

    Args:
        domain_id: 领域ID,None 表示扫描所有 active domains（beat schedule 入口）
        date: 目标日期

    Returns:
        聚合结果字典
    """
    if domain_id is None:
        try:
            return asyncio.run(_aggregate_scores_all_domains(date))
        except Exception as e:
            logger.error(f"Error in aggregate_scores_task (all-domains): {e}", exc_info=True)
            return {
                "success": False,
                "date": date,
                "error": str(e),
                "domains_processed": 0,
            }
    try:
        # 与 all-domains/fast-track 同配方: 聚合(含 stage1-only + 时效重算)
        # 与滚动窗口重排一体完成, 保证榜单紧跟抓取进度。
        result = asyncio.run(_refresh_top20_for_domain(domain_id, date))
        logger.info(
            f"Aggregated+ranked domain {domain_id}: "
            f"{result.get('aggregated', 0)} articles, "
            f"{result.get('top20_count', 0)} in Top20"
        )
        return result
    except Exception as e:
        logger.error(f"Error in aggregate_scores_task for domain {domain_id}: {e}", exc_info=True)
        return {
            "success": False,
            "domain_id": domain_id,
            "date": date,
            "error": str(e),
            "articles_updated": 0,
        }


async def _aggregate_scores_all_domains(date: str | None) -> dict[str, Any]:
    """
    Aggregate all-domains dispatch (beat schedule 入口).
    """
    async with get_db_context() as db:
        domains_result = await db.execute(
            select(Domain).where(Domain.status == "active").order_by(Domain.id)
        )
        domains = domains_result.scalars().all()
        domain_meta = [(d.id, d.name) for d in domains]

    if not domain_meta:
        return {
            "success": True,
            "date": date,
            "domains_processed": 0,
            "message": "No active domains",
        }

    per_domain = []
    for did, name in domain_meta:
        try:
            # 统一走 refresh 配方 (与 fast-track 相同): 聚合(只认精排) +
            # 时效重算与滚动窗口重排一体完成, 保证榜单紧跟抓取进度。
            r = await _refresh_top20_for_domain(did, date)
            per_domain.append({"domain_id": did, "domain_name": name, **r})
        except Exception as e:
            logger.error(
                f"aggregate_scores_all_domains failed for domain {did} ({name}): {e}",
                exc_info=True,
            )
            per_domain.append({
                "domain_id": did,
                "domain_name": name,
                "success": False,
                "error": str(e),
            })

    succeeded = sum(1 for r in per_domain if r.get("success"))
    return {
        "success": len(domain_meta) == succeeded,
        "date": date,
        "domains_processed": len(domain_meta),
        "domains_succeeded": succeeded,
        "domains_failed": len(domain_meta) - succeeded,
        "per_domain": per_domain,
    }


def _apply_feedback_calibration(
    base_score: float, article: Article
) -> tuple[float, bool]:
    """
    将人工反馈作为有界偏移叠加到最终分数上。

    人工评分范围 1-5（3=中性）。取相关性与质量两维的均值，映射到 [-1, +1]，
    乘以 FEEDBACK_CALIBRATION_LAMBDA 后叠加。负反馈（≤2）已被 submit_feedback
    直接置 hidden_by_feedback 并从 Top20 过滤，此处仅处理非隐藏的纠偏信号。

    基于 base（由原始 p1/p2 重算得到）叠加，每次聚合结果一致，天然幂等。

    Args:
        base_score: 未经校准的最终分数（p1*0.3 + p2*0.7）。
        article: 文章对象，读取 human_relevance_score / human_quality_score。

    Returns:
        (校准后分数 [0,1], 是否应用了反馈)
    """
    rel = article.human_relevance_score
    qual = article.human_quality_score
    if rel is None and qual is None:
        return base_score, False

    scores = [s for s in (rel, qual) if s is not None]
    human_avg = sum(scores) / len(scores)  # 1-5
    delta = (human_avg - 3.0) / 2.0  # 映射到 [-1, +1]，3 分=无偏移
    calibrated = base_score + delta * FEEDBACK_CALIBRATION_LAMBDA
    return max(0.0, min(1.0, calibrated)), True


def _hits_required_groups(
    title: str, required_groups: dict[str, list[str]]
) -> bool:
    """必需语义组（白名单）：命中任意一组即算通过。

    实现在 ``app/services/policy/fields.py`` —— 政策语义判定属于那一层，
    榜单接口（/policy/documents）也要用同一套口径。
    """
    return hits_required_groups(title, required_groups)


def _hits_title_exclude_groups(
    title: str, exclude_groups: dict[str, list[str]]
) -> bool:
    """标题层排除组：命中任意一组即剔除。

    实现在 ``app/services/policy/fields.py`` —— 与白名单同源，
    榜单接口（/policy/documents）也要用同一套口径。
    """
    return hits_title_exclude_groups(title, exclude_groups)


async def _recompute_p1_raw_score(
    article: Article,
    target_date: datetime,
    weights: dict[str, float],
) -> float:
    """按目标日期重算时效性，返回重建后的阶段一总分。

    相关性与重要性沿用库里已算好的值 —— 只有时效性随时间变化，需要重算。
    阶段一原本的三项是 ``relevance/timeliness/importance`` 加权，
    这里用同样的权重重建 p1_raw_score。
    """
    relevance = article.p1_relevance_score
    importance = article.p1_importance_score
    if relevance is None and importance is None:
        return article.p1_raw_score or 0.5

    timeliness, _ = await _calculate_timeliness(article, target_date)

    parts = (
        (relevance if relevance is not None else 0.5),
        timeliness,
        (importance if importance is not None else 0.5),
    )
    raw = (
        parts[0] * weights["relevance"]
        + parts[1] * weights["timeliness"]
        + parts[2] * weights["importance"]
    )
    return max(0.0, min(1.0, raw))


async def _aggregate_scores_async(
    domain_id: int,
    date: str | None,
    recompute_timeliness: bool = False,
) -> dict[str, Any]:
    """
    分数聚合的异步实现 (2026-11-25 刻度统一后的口径).

    一把尺子: ``final_rank_score`` 只存在于被 LLM 精排过的文章上,
    ``final = 0.3*p1 + 0.7*p2``。只有阶段一分数的文章不再用 ``final = p1``
    兜底 —— 两套刻度混在一张榜上曾让"被 LLM 看过"比"内容更好"更管用
    (实测: 未精排组 final 中位 0.237 vs 精排组 0.399, 而前者的阶段一均分
    反而更高)。旧刻度的存量分在聚合时被主动清掉。

    Args:
        domain_id: 领域ID
        date: 目标日期
        recompute_timeliness: 是否按目标日期**重算时效性**再算阶段一总分.

            默认 False：直接用库里存的 p1_raw_score。
            True 时只用重算后的时效性重建 p1_raw_score（相关性与重要性
            沿用原值），并只影响 final_rank_score，不回写 p1_*。

            为什么需要：p1_raw_score 是**首次评分那天**算的，存的是当时的
            时效性。几天后重排时，昨天"今天发布"的文章仍带着 0.99 的
            时效性，而今天新抓的只有 0.87 —— 新政反而排在旧政后面。

    Returns:
        聚合结果字典
    """
    # 目标日期（重算时效性时用它当参照点）。口径与阶段一完全一致。
    if date:
        target_date = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=None)
    else:
        target_date = datetime.now(UTC).replace(
            tzinfo=None, hour=0, minute=0, second=0, microsecond=0
        )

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

        # 旧刻度清理: 只有阶段一分数的文章不再持有 final —— 它们的旧
        # ``final = p1`` 会继续通过 0.5 门槛和 Top20 候选查询渗进榜单。
        # 每轮聚合都执行 (幂等), 存量迁移不依赖一次性脚本。
        stale_result = await db.execute(
            update(Article)
            .where(
                and_(
                    Article.domain_id == domain_id,
                    Article.is_duplicate == False,  # noqa: E712
                    Article.is_deleted == False,  # noqa: E712
                    Article.p2_raw_score.is_(None),
                    Article.final_rank_score.is_not(None),
                )
            )
            .values(
                final_rank_score=None,
                final_rank_percentile=None,
                final_rank_confidence=None,
            )
        )
        stale_cleared = getattr(stale_result, "rowcount", 0) or 0

        # 精排候选: p2 非空 + 状态为 stage2_completed / completed。
        # 注意: 这里**不能**把 Python 的 bool 混进 and_()/or_() —— SQLAlchemy
        # 会把 and_(False, ...) 渲染成 "0 = 1"，而它在 SQLite 里与 OR 组合时
        # 整个条件求值为真(实测: p2 IS NULL 的行仍然命中)。改成显式分支。
        eligible = and_(
            Article.p2_raw_score.is_not(None),
            or_(
                Article.processing_status == ProcessingStatus.STAGE2_COMPLETED,
                Article.processing_status == ProcessingStatus.COMPLETED,
            ),
        )

        articles_query = (
            select(Article)
            .where(
                and_(
                    Article.domain_id == domain_id,
                    Article.is_duplicate == False,  # noqa: E712
                    Article.is_deleted == False,  # noqa: E712
                    eligible,
                )
            )
            .order_by(desc(Article.p2_raw_score))
        )

        articles_result = await db.execute(articles_query)
        articles = list(articles_result.scalars().all())

        semantic_config = domain.semantic_config or {}

        # 命中"跑题组"的文章直接不参与聚合（所有聚合路径生效）。
        #
        # 相关性里的 off_topic 惩罚是**乘性的、很轻**的（每组 ×0.25 折算，
        # 命中两组也只 ×0.925），所以一篇"今天发布 + 1800 字的时政新闻"
        # 仍能靠时效性和重要性挤进榜单（实测政策域 Top20 里出现过
        # "中共中央关于…全面从严治党的决定"）。
        #
        # off_topic_groups 是域自己声明的**跑题清单** —— 命中即不该上榜，
        # 比"相关性低于某个阈值"可靠得多（后者会误杀词表没覆盖到的
        # 真政策，比如"行业标准征求意见"只有 0.267 相关性）。
        #
        # 刻度统一后只有一条聚合路径（它就是榜单路径），跑题硬排除随之
        # 对全路径生效 —— 旧注释里"只在快车道"的顾虑（会改变其他域榜单）
        # 已经不存在: 现在所有域的榜单都出自这一条路径。
        off_topic_groups = _semantic_groups(semantic_config, "off_topic_groups")
        if off_topic_groups:
            kept = []
            skipped_off_topic = 0
            for article in articles:
                # **只看标题**，不看摘要。
                #
                # 这里是**硬排除**（把 final_rank_score 置 NULL = 永久出局），
                # 而 off_topic_groups 的词表里有"党中央""全会""名单""注册"
                # 这类词 —— 政策文件的摘要里引用中央表述是**常态**
                # （"贯彻党中央决策部署""全国两会"），拿摘要判跑题必然
                # 误杀真政策。
                #
                # 实测（政策域 2026-11-04）：《住房城乡建设部 自然资源部
                # 金融监管总局 关于完善商品住房销售制度的通知》《天津市出台
                # 新房购置新规》《上海出台商品住房销售制度改革地方实施意见》
                # 《推进老旧街区厂区改造提升的指导意见》—— 标题全部干净，
                # 只因摘要里出现"党中央"就被硬排除，final_rank_score 置
                # NULL，从此**永远进不了榜单**。
                #
                # 相关性打分里的**软惩罚**仍然用 标题+摘要（那里最多折
                # 0.25 系数，不会让文章消失），但硬排除必须精确。
                if hits_off_topic_groups(article.title or "", off_topic_groups):
                    skipped_off_topic += 1
                    # 必须清掉旧的 final_rank_score —— 否则它还带着上一轮
                    # 的分数继续留在 Top20 里（Top20 的入选条件就是
                    # final_rank_score IS NOT NULL）。
                    article.final_rank_score = None
                    article.final_rank_confidence = None
                    article.final_rank_percentile = None
                    continue
                kept.append(article)
            articles = kept
            if skipped_off_topic:
                logger.info(
                    f"Skipped {skipped_off_topic} off-topic articles in domain "
                    f"{domain_id}"
                )

        # ------------------------------------------------------------------
        # 必需语义组（白名单）：命中**任意一组**才算该域要的东西。
        #
        # 为什么需要白名单：政策域的噪声里有一大类是"评论/宣传/综述"稿
        # ——"存量时代：房地产高质量发展的新起点"、"城市更新要速度更要
        # 温度"、"浙江实施房屋建筑赋码应用"。它们既不命中任何负向词，
        # 又因为满是"房地产""城市更新"这类域内词而相关性很高，靠负向
        # 词表根本过滤不掉。
        #
        # 而"真新政"有稳定的外部特征：**公文文种**（通知/办法/意见/
        # 规定/条例/细则/公告/通告/指引…）。白名单比逐个列负向词可靠 ——
        # 负向词永远列不全，白名单只需说清"要什么"。
        required_groups = _semantic_groups(semantic_config, "required_groups")
        if required_groups:
            kept = []
            skipped_missing = 0
            for article in articles:
                if not _hits_required_groups(
                    article.title or "", required_groups
                ):
                    skipped_missing += 1
                    article.final_rank_score = None
                    article.final_rank_confidence = None
                    article.final_rank_percentile = None
                    continue
                kept.append(article)
            articles = kept
            if skipped_missing:
                logger.info(
                    f"Skipped {skipped_missing} articles missing required "
                    f"semantic groups in domain {domain_id}"
                )

        # 标题层排除组：白名单放行、但**明确不要**的东西。
        #
        # 白名单只认公文文种，挡不住两类文件：
        # - **征求意见稿**：还没生效的草案，标题带"公开征求""意见征集"。
        #   对"及时了解各地新政"没有价值 —— 新政是已发布的文件。
        # - **住建系统的非房产领域**：施工安全、管廊、燃气、计价定额、
        #   档案…… 这些确实是公文，但和"房地产政策"无关。
        #
        # 为什么不用 off_topic_groups：那个组参与阶段一相关性的乘性
        # 惩罚、且判定含摘要 —— 摘要里顺带一句"公开征求意见"就误杀，
        # 排除词还会把相关性压低、挤掉真正的边缘政策。这里只在标题里
        # 判，且只在聚合期硬过滤，不回写任何分数。
        title_exclude_groups = _semantic_groups(
            semantic_config, "title_exclude_groups"
        )
        if title_exclude_groups:
            kept = []
            skipped_excluded = 0
            for article in articles:
                if _hits_title_exclude_groups(
                    article.title or "", title_exclude_groups
                ):
                    skipped_excluded += 1
                    # 同样要清掉旧分 —— 否则它还带着上一轮的分数
                    # 继续留在 Top20 里。
                    article.final_rank_score = None
                    article.final_rank_confidence = None
                    article.final_rank_percentile = None
                    continue
                kept.append(article)
            articles = kept
            if skipped_excluded:
                logger.info(
                    f"Skipped {skipped_excluded} title-excluded articles in "
                    f"domain {domain_id}"
                )

        if not articles:
            # 没有精排候选也要把旧刻度清理落库 (上面的 UPDATE 在本会话里)
            await db.commit()
            logger.info(f"No articles to aggregate for domain {domain_id} on {date}")
            return {
                "success": True,
                "domain_id": domain_id,
                "domain_name": domain.name,
                "date": date,
                "articles_updated": 0,
                "stale_stage1_only_cleared": stale_cleared,
                "message": "No articles found for aggregation",
            }

        logger.info(f"Aggregating scores for {len(articles)} articles in domain {domain.name}")

        # 计算最终分数和百分位
        total_count = len(articles)

        # 快车道重排时效性（见 recompute_timeliness 参数说明）
        stage1_weights = _resolve_stage1_weights(domain.semantic_config)

        for article in articles:
            p1_score = (
                article.p1_raw_score if article.p1_raw_score is not None else 0.5
            )
            p2_score = (
                article.p2_raw_score if article.p2_raw_score is not None else 0.5
            )

            if recompute_timeliness:
                # 用"今天"重新计算时效性：文章的阶段一分数是**首次评分那天**
                # 算的, 存的是当时的时效性。几天后重排时, 昨天的"今天发布"
                # 还带着 0.99 的时效性, 而今天新抓的文章只有 0.87 —— 新政
                # 反而排在旧政后面。重新按当天算一次, 时间衰减才真正起作用。
                # 只影响 final_rank_score, 不回写 p1_* (日榜仍用阶段一原值)。
                p1_score = await _recompute_p1_raw_score(
                    article, target_date, stage1_weights
                )

            # 刻度统一: final 只有一种算法 0.3*p1 + 0.7*p2, 且只有精排过的
            # 文章(eligible 已保证 p2 非空)才有 final。不再给"只有阶段一"
            # 的文章用 final=p1 兜底 —— 两套刻度曾让榜单前排=被 LLM 看过的
            # 而非更好的文章。
            final_score = p1_score * 0.3 + p2_score * 0.7

            # 叠加人工反馈的有界校准（负反馈已在上游隐藏，此处为非隐藏纠偏）。
            final_score, _ = _apply_feedback_calibration(final_score, article)

            article.final_rank_score = final_score
            article.final_rank_confidence = 0.8
            if article.processing_status == ProcessingStatus.STAGE2_COMPLETED:
                article.transition_to(ProcessingStatus.COMPLETED)

        articles.sort(
            key=lambda article: (
                article.final_rank_score
                if article.final_rank_score is not None
                else float("-inf")
            ),
            reverse=True,
        )
        for idx, article in enumerate(articles):
            article.final_rank_percentile = (
                ((total_count - idx) / total_count) * 100 if total_count > 0 else 0
            )

        await db.commit()

        if stale_cleared:
            logger.info(
                f"Cleared {stale_cleared} legacy stage1-only final scores in domain {domain_id}"
            )
        logger.info(f"Score aggregation completed for {len(articles)} articles")

        return {
            "success": True,
            "domain_id": domain_id,
            "domain_name": domain.name,
            "date": date,
            "articles_updated": len(articles),
            "stale_stage1_only_cleared": stale_cleared,
        }


def _parse_fast_track_domain_ids() -> list[int]:
    """解析配置里的高频 Top20 域 ID 列表（逗号分隔）。

    非法项跳过而不是抛错 —— 配置写错不该让整个 beat 任务失败。
    """
    raw = (settings.top20_fast_track_domain_ids or "").strip()
    if not raw:
        return []
    ids: list[int] = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.append(int(part))
        except ValueError:
            logger.warning(f"Ignoring invalid fast-track domain id: {part!r}")
    return ids


async def _refresh_top20_for_domain(domain_id: int, date: str | None) -> dict[str, Any]:
    """重算某域的最终分并重排 Top20（顺序执行，保证聚合先于排序）。

    聚合与排序放在同一个协程里而不是各自 ``.delay()``：两个独立消息
    落到多 worker 上时可能乱序，导致"用旧分数重排 Top20"。

    ``recompute_timeliness=True``：按当天重算时效性再排序，否则昨天
    "今天发布"的老文章会一直压着今天新抓的政策。

    ``rolling_days``：榜单取最近 N 天评分的文章，而不是只取当天评分的
    （score_date 记的是首次评分那天，严格按当天取会让榜单隔天就空掉）。
    """
    agg = await _aggregate_scores_async(
        domain_id,
        date,
        recompute_timeliness=True,
    )
    top = await _generate_top20_async(
        domain_id, date, rolling_days=TOP20_ROLLING_WINDOW_DAYS
    )
    return {
        "domain_id": domain_id,
        "aggregated": agg.get("articles_updated", 0),
        "top20_count": top.get("top20_count", 0),
        "success": bool(top.get("success")),
    }


@celery_app.task(name="app.tasks.scoring_tasks.refresh_fast_track_top20_task")
def refresh_fast_track_top20_task(date: str | None = None) -> dict[str, Any]:
    """为时效敏感域高频刷新 Top20（默认每 30 分钟）。

    背景：beat 的 Top20 生成只有每天一次（01:00）。对"及时了解各地房地产
    新政"这类需求，新政即使当天抓进来了，榜单也要等到第二天才重排。

    启用方式：在 .env 里设 ``TOP20_FAST_TRACK_DOMAIN_IDS=21``（逗号分隔）。
    未配置时本任务直接空转，其余领域行为完全不变。
    """
    domain_ids = _parse_fast_track_domain_ids()
    if not domain_ids:
        return {
            "success": True,
            "domains_processed": 0,
            "message": "No fast-track domains configured",
        }

    try:
        return asyncio.run(_refresh_fast_track_top20_async(domain_ids, date))
    except Exception as e:
        logger.error(f"Error in refresh_fast_track_top20_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "domains_processed": 0,
        }


async def _refresh_fast_track_top20_async(
    domain_ids: list[int], date: str | None
) -> dict[str, Any]:
    per_domain = []
    for domain_id in domain_ids:
        try:
            result = await _refresh_top20_for_domain(domain_id, date)
            per_domain.append(result)
            logger.info(
                f"Fast-track Top20 for domain {domain_id}: "
                f"{result['aggregated']} aggregated, {result['top20_count']} in Top20"
            )
        except Exception as e:
            logger.error(f"Fast-track Top20 failed for domain {domain_id}: {e}", exc_info=True)
            per_domain.append(
                {"domain_id": domain_id, "success": False, "error": str(e)}
            )

    return {
        "success": True,
        "domains_processed": len(domain_ids),
        "domains_succeeded": sum(1 for r in per_domain if r.get("success")),
        "per_domain": per_domain,
    }


@celery_app.task(name="app.tasks.scoring_tasks.generate_top20_task")
def generate_top20_task(
    domain_id: int | None = None, date: str | None = None
) -> dict[str, Any]:
    """
    生成Top20任务 - 选择并标记当日Top20文章.

    筛选合格文章，按最终分数排序，标记is_top20并设置daily_rank.

    Args:
        domain_id: 领域ID,None 表示扫描所有 active domains（beat schedule 入口）
        date: 目标日期

    Returns:
        Top20生成结果字典
    """
    if domain_id is None:
        try:
            return asyncio.run(_generate_top20_all_domains(date))
        except Exception as e:
            logger.error(f"Error in generate_top20_task (all-domains): {e}", exc_info=True)
            return {
                "success": False,
                "date": date,
                "error": str(e),
                "domains_processed": 0,
            }
    try:
        # 滚动窗口: score_date 记首次评分日, 严格取当天会让榜单隔天空掉
        return asyncio.run(
            _generate_top20_async(domain_id, date, rolling_days=TOP20_ROLLING_WINDOW_DAYS)
        )
    except Exception as e:
        logger.error(f"Error in generate_top20_task for domain {domain_id}: {e}", exc_info=True)
        return {
            "success": False,
            "domain_id": domain_id,
            "date": date,
            "error": str(e),
            "top20_count": 0,
        }


async def _generate_top20_all_domains(date: str | None) -> dict[str, Any]:
    """
    Generate Top20 all-domains dispatch (beat schedule 入口).
    """
    async with get_db_context() as db:
        domains_result = await db.execute(
            select(Domain).where(Domain.status == "active").order_by(Domain.id)
        )
        domains = domains_result.scalars().all()
        domain_meta = [(d.id, d.name) for d in domains]

    if not domain_meta:
        return {
            "success": True,
            "date": date,
            "domains_processed": 0,
            "message": "No active domains",
        }

    per_domain = []
    for did, name in domain_meta:
        try:
            r = await _generate_top20_async(did, date, rolling_days=TOP20_ROLLING_WINDOW_DAYS)
            per_domain.append({"domain_id": did, "domain_name": name, **r})
        except Exception as e:
            logger.error(
                f"generate_top20_all_domains failed for domain {did} ({name}): {e}",
                exc_info=True,
            )
            per_domain.append({
                "domain_id": did,
                "domain_name": name,
                "success": False,
                "error": str(e),
            })

    succeeded = sum(1 for r in per_domain if r.get("success"))
    return {
        "success": len(domain_meta) == succeeded,
        "date": date,
        "domains_processed": len(domain_meta),
        "domains_succeeded": succeeded,
        "domains_failed": len(domain_meta) - succeeded,
        "per_domain": per_domain,
    }


async def _generate_top20_async(
    domain_id: int,
    date: str | None,
    rolling_days: int = 0,
) -> dict[str, Any]:
    """
    Top20生成的异步实现.

    Args:
        domain_id: 领域ID
        date: 目标日期
        rolling_days: 滚动窗口天数（0 = 严格取目标日期当天评分的文章）

            大于 0 时，入选范围放宽到「目标日期往前 rolling_days 天内评分的
            文章」。

            为什么需要：``score_date`` 记的是**首次评分那天**，阶段一只给
            没评过分的文章打分，所以老文章的 score_date 会一直停在那天。
            严格按当天取时，时效敏感域（房地产政策）的榜单会在建域第二天
            就只剩两三篇 —— 新政明明还在，却因为"不是今天评的分"全部
            出局（实测策展后只剩 3 篇）。滚动窗口让榜单保留最近一周的
            新政，配合按时效性重算的排序，最新的政策自然排前面。

    Returns:
        Top20生成结果字典
    """
    # 解析日期 (use naive datetime to match DB column storage)
    if date:
        target_date = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=None)
    else:
        target_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)

    async with get_db_context() as db:
        # 获取领域
        domain_result = await db.execute(
            select(Domain).where(Domain.id == domain_id).with_for_update()
        )
        domain = domain_result.scalar_one_or_none()

        if not domain:
            return {
                "success": False,
                "domain_id": domain_id,
                "error": "Domain not found",
                "top20_count": 0,
            }

        await db.execute(
            update(Article)
            .where(
                and_(
                    Article.domain_id == domain_id,
                    Article.is_top20 == True,  # noqa: E712
                )
            )
            .values(is_top20=False, daily_rank=None)
        )
        await db.execute(
            delete(Top20Snapshot).where(
                Top20Snapshot.domain_id == domain_id,
                Top20Snapshot.score_date == target_date.date(),
            )
        )

        # 合格文章（已完成评分，非重复，未删除，且属于目标评分日）
        score_date_condition = (
            Article.score_date
            >= (target_date - timedelta(days=rolling_days)).date()
            if rolling_days > 0
            else Article.score_date == target_date.date()
        )

        # 时效闸门：只看最近 N 天发布的文章（域级配置 top20_max_age_days）。
        #
        # 为什么需要：政策域的存量里混着建站时一次性抓来的**一年前**的旧文
        # （政策解读、征求意见稿），它们的相关性高、篇幅长，照样能挤进榜单，
        # 而用户要的是"各地**新政**"。没有发布日期的（published_at 为空）
        # 不排除 —— 它们大多是刚抓到的。
        semantic_config = domain.semantic_config or {}
        raw_max_age = semantic_config.get("top20_max_age_days")
        max_age_days = int(raw_max_age) if isinstance(raw_max_age, (int, float)) else 0
        age_condition = None
        if max_age_days > 0:
            age_cutoff = target_date - timedelta(days=max_age_days)
            age_condition = or_(
                Article.published_at.is_(None),
                Article.published_at >= age_cutoff,
            )

        qualified_query = (
            select(Article)
            .where(
                and_(
                    Article.domain_id == domain_id,
                    score_date_condition,
                    Article.final_rank_score.is_not(None),
                    Article.hidden_by_feedback.is_not(True),
                    not_low_quality_articles(),
                    Article.is_duplicate == False,  # noqa: E712
                    Article.is_deleted == False,  # noqa: E712
                    *([age_condition] if age_condition is not None else []),
                )
            )
            .order_by(desc(Article.final_rank_score))
            .limit(60)  # 20 × TOP20_MAX_PER_SOURCE 余量: 供多样性约束挤掉头部后仍有得选
        )

        qualified_result = await db.execute(qualified_query)
        # 多取一些候选再施加多样性约束 —— 单源上限/同题去重会把头部挤掉,
        # 只取 20 的话榜单会莫名缺额。
        candidates = list(qualified_result.scalars().all())

        # 多样性约束 (实测: 全局 Top20 一度 11/20 来自同一个英文博客,
        # AI 热点域 20/20 单源, 低空经济 20 篇里 NASA 16 篇):
        # 1) 单源最多 TOP20_MAX_PER_SOURCE 篇;
        # 2) 标题前 30 字相同视为同一事件, 只留分最高的一篇。
        # 宁可榜单不满 20 也不让一源刷屏。
        selected: list[Article] = []
        per_source_counts: dict[int, int] = {}
        seen_titles: set[str] = set()
        for article in candidates:
            if len(selected) >= 20:
                break
            title_key = (article.title or "").strip().lower()[:30]
            if title_key and title_key in seen_titles:
                continue
            count = per_source_counts.get(article.source_id, 0)
            if count >= TOP20_MAX_PER_SOURCE:
                continue
            per_source_counts[article.source_id] = count + 1
            if title_key:
                seen_titles.add(title_key)
            selected.append(article)
        top_articles = selected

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

        generated_at = datetime.now(UTC)
        for rank, article in enumerate(top_articles, start=1):
            article.is_top20 = True
            article.daily_rank = rank
            db.add(
                Top20Snapshot(
                    domain_id=domain_id,
                    article_id=article.id,
                    score_date=target_date.date(),
                    daily_rank=rank,
                    final_score=article.final_rank_score,
                    generated_at=generated_at,
                )
            )

        await db.commit()

        logger.info(f"Generated Top20 for domain {domain.name}: {len(top_articles)} articles")

        return {
            "success": True,
            "domain_id": domain_id,
            "domain_name": domain.name,
            "date": date,
            "top20_count": len(top_articles),
        }


@celery_app.task(name="app.tasks.scoring_tasks.daily_scoring_workflow")
def daily_scoring_workflow(
    domain_id: int, date: str | None = None, force: bool = False
) -> dict[str, Any]:
    """
    每日评分工作流 - 按顺序执行完整评分流程。

    工作流（方案设计 Section 3.2）：
    1. 生成领域中心向量（如尚未生成）
    2. 生成文章 embedding（如尚未生成）
    3. 阶段一评分 (cosine similarity + 时效性 + 启发式)
    4. 阶段二评分 (Top N LLM评分)
    5. 分数聚合 (计算最终分数)
    6. Top20生成 (标记当日最优文章)

    Args:
        domain_id: 领域ID
        date: 目标日期 (YYYY-MM-DD格式)，默认为今天

    Returns:
        工作流执行结果字典
    """
    try:
        # 动态导入避免循环依赖
        from app.tasks.embedding_tasks import (
            generate_article_embeddings,
            generate_domain_center_embedding,
        )

        # 使用 chain 确保严格顺序执行
        # si() = signature immutable，防止 chain 将前一步结果作为参数注入
        # 每个任务独立接收 domain_id 和 date
        workflow = chain(
            # Step 1: 确保领域中心向量存在（幂等，已有则跳过）
            generate_domain_center_embedding.si(domain_id),
            # Step 2: 为文章生成 embedding（幂等，已有则跳过）
            generate_article_embeddings.si(domain_id, date),
            # Step 3: Stage1 cosine similarity 评分
            score_stage1_task.si(domain_id, date, force),
            # Step 4: Stage2 LLM 评分
            score_stage2_task.si(domain_id, date),
            # Step 5: 分数聚合
            aggregate_scores_task.si(domain_id, date),
            # Step 6: Top20 生成
            generate_top20_task.si(domain_id, date),
        )

        result = workflow()

        logger.info(f"Daily scoring workflow completed for domain {domain_id} on {date}")

        return {
            "success": True,
            "domain_id": domain_id,
            "date": date,
            "workflow_id": result.id,
            "message": "Daily scoring workflow completed",
        }

    except Exception as e:
        logger.error(f"Error initiating daily scoring workflow for domain {domain_id}: {e}", exc_info=True)
        return {
            "success": False,
            "domain_id": domain_id,
            "date": date,
            "error": str(e),
        }


def _mark_daily_workflow_started() -> None:
    """记录"今天的每日流水线已经启动" (供 beat 重启后判断是否需要补跑)。"""
    try:
        import time

        from app.db.redis import get_redis
        from app.tasks.celery_app import (
            DAILY_WORKFLOW_IDS_KEY,
            DAILY_WORKFLOW_MARKER_KEY,
            DAILY_WORKFLOW_STARTED_AT_KEY,
        )

        async def _set() -> None:
            redis = await get_redis()
            await redis.set(
                DAILY_WORKFLOW_MARKER_KEY,
                datetime.now(UTC).strftime("%Y-%m-%d"),
                ex=72 * 3600,
            )
            await redis.set(DAILY_WORKFLOW_STARTED_AT_KEY, str(time.time()), ex=72 * 3600)
            await redis.delete(DAILY_WORKFLOW_IDS_KEY)

        asyncio.run(_set())
    except Exception as exc:  # noqa: BLE001 - 标记失败不应阻断工作流
        logger.warning(f"Could not mark the daily workflow as started: {exc}")


@celery_app.task(name="app.tasks.scoring_tasks.batch_daily_workflow")
def batch_daily_workflow(
    date: str | None = None,
    domain_ids: list[int] | None = None,
) -> dict[str, Any]:
    """
    批量执行活跃领域的每日评分工作流.

    Args:
        date: 目标日期
        domain_ids: 限定处理的领域 ID 列表; None 表示扫描所有 active domains
            （beat schedule 入口）。API 触发路径必须传入调用者自己的域,
            否则任意注册用户都能触发对全平台域的 LLM 评分(跨租户成本)。

    Returns:
        批量执行结果字典
    """
    try:
        # 记下"今天的每日流水线已经启动", 供 beat 重启后的补跑逻辑判断
        # (见 celery_app.py 的 _catch_up_missed_daily_workflow)。
        _mark_daily_workflow_started()
        # 处理 eager 模式（task_always_eager=True）下已有事件循环的情况
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop and loop.is_running():
            # Eager 模式：已在事件循环中，使用 ensure_future
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                result = pool.submit(
                    asyncio.run, _batch_daily_workflow_async(date, domain_ids)
                )
                return result.result()
        else:
            return asyncio.run(_batch_daily_workflow_async(date, domain_ids))
    except Exception as e:
        logger.error(f"Error in batch_daily_workflow: {e}", exc_info=True)
        return {
            "success": False,
            "date": date,
            "error": str(e),
            "workflows_initiated": 0,
        }


async def _batch_daily_workflow_async(
    date: str | None,
    domain_ids: list[int] | None = None,
) -> dict[str, Any]:
    """
    批量工作流的异步实现.

    Args:
        date: 目标日期
        domain_ids: 限定处理的领域 ID 列表; None 表示所有 active domains

    Returns:
        批量执行结果字典
    """
    async with get_db_context() as db:
        # 获取活跃领域 (API 触发路径按 domain_ids 收窄, beat 入口为 None 全量)
        query = select(Domain).where(Domain.status == "active")
        if domain_ids is not None:
            if not domain_ids:
                return {
                    "success": True,
                    "date": date,
                    "workflows_initiated": 0,
                    "total_domains": 0,
                    "message": "No domains selected",
                }
            query = query.where(Domain.id.in_(domain_ids))
        domains_result = await db.execute(query)
        domains = domains_result.scalars().all()

        if not domains:
            return {
                "success": True,
                "date": date,
                "workflows_initiated": 0,
                "message": "No active domains found",
            }

        # 为每个领域启动工作流
        import json

        from app.db.redis import get_redis
        from app.tasks.celery_app import DAILY_WORKFLOW_IDS_KEY

        workflow_task_ids: list[str] = []
        for domain in domains:
            try:
                task = daily_scoring_workflow.delay(domain.id, date)
                workflow_task_ids.append(str(task.id))
                logger.info(f"Initiated daily scoring workflow for domain {domain.name}")
            except Exception as e:
                logger.error(f"Failed to initiate workflow for domain {domain.id}: {e}")

        redis = await get_redis()
        await redis.set(DAILY_WORKFLOW_IDS_KEY, json.dumps(workflow_task_ids), ex=72 * 3600)
        return {
            "success": len(workflow_task_ids) == len(domains),
            "date": date,
            "workflows_initiated": len(workflow_task_ids),
            "total_domains": len(domains),
            "workflow_task_ids": workflow_task_ids,
        }


@celery_app.task(name="app.tasks.scoring_tasks.cleanup_old_top20")
def cleanup_old_top20(days: int = 30) -> dict[str, Any]:
    """
    清理旧的Top20标记.

    Args:
        days: 保留天数

    Returns:
        清理结果字典
    """
    try:
        from app.tasks.celery_app import mark_daily_task_completed

        result = asyncio.run(_cleanup_old_top20_async(days))
        if result.get("success"):
            mark_daily_task_completed("cleanup-old-top20")
        return result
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
        # 清除旧文章的Top20标记 (by scoring day, not by fetch time)
        stmt = (
            update(Article)
            .where(
                and_(
                    Article.score_date < cutoff.date(),
                    Article.is_top20,
                )
            )
            .values(is_top20=False, daily_rank=None)
        )

        result = await db.execute(stmt)
        # UPDATE 语句的 execute 返回 CursorResult（Result 基类没有 rowcount），
        # cast 仅为类型收窄，运行时对象本来就是 CursorResult。
        updated_count = cast("CursorResult[Any]", result).rowcount

        await db.commit()

        logger.info(f"Cleaned up Top20 marks for {updated_count} articles older than {days} days")

        return {
            "success": True,
            "articles_updated": updated_count,
            "days_threshold": days,
        }


# ---------------------------------------------------------------------------
# P0 #9b (2026-06-30): 领域级反馈聚合任务
# 从 ScoringFeedback (article-level) 聚合成 DomainFeedbackAggregation (domain-level).
# 每 6 小时由 Celery Beat 触发, 或在评分完成后手动调用.
# ---------------------------------------------------------------------------


@celery_app.task(
    name="app.tasks.scoring_tasks.aggregate_feedback_task",
)
def aggregate_feedback_task(
    domain_id: int | None = None,
    date_str: str | None = None,
) -> dict[str, Any]:
    """
    Aggregate per-article feedback into domain-level daily stats.

    查询 ScoringFeedback 表, 按 (article → domain_id, score_date) 分组,
    计算 avg_quality / avg_relevance / top20_quality_avg / model_accuracy,
    然后 UPSERT 到 DomainFeedbackAggregation 表.

    Args:
        domain_id: 可选, 只聚合特定领域 (None = 全领域)
        date_str: 可选, 只聚合特定日期 YYYY-MM-DD (None = 今天)

    Returns:
        Dict with aggregation results
    """
    try:
        return asyncio.run(_aggregate_feedback_async(domain_id, date_str))
    except Exception as e:
        logger.error(f"aggregate_feedback_task failed: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "domains_processed": 0,
        }


async def _aggregate_feedback_async(
    domain_id: int | None = None,
    date_str: str | None = None,
) -> dict[str, Any]:
    """
    Async implementation of feedback aggregation.

    Args:
        domain_id: Optional domain filter
        date_str: Optional date YYYY-MM-DD

    Returns:
        Aggregation results
    """
    target_date = (
        datetime.strptime(date_str, "%Y-%m-%d").date()
        if date_str
        else datetime.now(UTC).date()
    )

    async with get_db_context() as db:
        # Build base query: ScoringFeedback joined to Article for domain_id
        query = (
            select(
                Article.domain_id,
                func.count(ScoringFeedback.id).label("total_feedback"),
                func.avg(ScoringFeedback.corrected_final_score).label("avg_quality"),
                func.avg(ScoringFeedback.corrected_relevance_score).label("avg_relevance"),
                func.avg(
                    func.abs(
                        ScoringFeedback.auto_final_score
                        - ScoringFeedback.corrected_final_score
                    )
                ).label("avg_error"),
            )
            .select_from(ScoringFeedback)
            .join(Article, ScoringFeedback.article_id == Article.id)
            .where(
                func.date(ScoringFeedback.created_at) == target_date,
            )
            .group_by(Article.domain_id)
        )

        if domain_id is not None:
            query = query.where(Article.domain_id == domain_id)

        result = await db.execute(query)
        rows = result.fetchall()

        if not rows:
            return {
                "success": True,
                "domains_processed": 0,
                "date": str(target_date),
                "message": "No feedback found for aggregation",
            }

        # For each domain, also compute top20 quality avg
        processed = 0
        for row in rows:
            d_id = row.domain_id
            if d_id is None:
                continue

            # Compute model_accuracy: 1 - avg_error (0=worst, 1=perfect)
            avg_quality = row.avg_quality or 0.0
            avg_relevance = row.avg_relevance or 0.0
            avg_error = row.avg_error or 0.0
            model_accuracy = max(0.0, 1.0 - avg_error)

            # Compute top20 quality avg for this domain+date
            top20_subq = (
                select(Article.final_rank_score)
                .where(
                    Article.domain_id == d_id,
                    func.date(Article.fetched_at) == target_date,
                    Article.final_rank_score.is_not(None),
                )
                .order_by(Article.final_rank_score.desc())
                .limit(20)
                .subquery()
            )
            top20_avg = await db.execute(
                select(func.avg(top20_subq.c.final_rank_score))
            )
            top20_quality_avg = top20_avg.scalar()

            top20_count_result = await db.execute(
                select(func.count()).select_from(top20_subq)
            )
            total_top20 = top20_count_result.scalar() or 0

            # UPSERT: insert or update
            upsert_query = (
                select(DomainFeedbackAggregation)
                .where(
                    DomainFeedbackAggregation.domain_id == d_id,
                    DomainFeedbackAggregation.score_date == target_date,
                )
            )
            existing = await db.execute(upsert_query)
            agg = existing.scalar_one_or_none()

            if agg:
                agg.total_feedback = row.total_feedback
                agg.avg_quality_score = avg_quality
                agg.avg_relevance_score = avg_relevance
                agg.top20_quality_avg = top20_quality_avg
                agg.model_accuracy = model_accuracy
                agg.total_top20 = total_top20
                agg.updated_at = datetime.now(UTC)
            else:
                agg = DomainFeedbackAggregation(
                    domain_id=d_id,
                    score_date=target_date,
                    total_feedback=row.total_feedback,
                    avg_quality_score=avg_quality,
                    avg_relevance_score=avg_relevance,
                    top20_quality_avg=top20_quality_avg,
                    model_accuracy=model_accuracy,
                    total_top20=total_top20,
                )
                db.add(agg)

            processed += 1

        await db.commit()

        logger.info(
            f"Feedback aggregation complete: {processed} domains "
            f"on {target_date}"
        )

        return {
            "success": True,
            "domains_processed": processed,
            "date": str(target_date),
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
    "aggregate_feedback_task",
    "score_domain_articles",
    "generate_daily_top20",
    "daily_scoring_workflow",
    "batch_daily_workflow",
    "cleanup_old_top20",
    "refresh_fast_track_top20_task",
]
