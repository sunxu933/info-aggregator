"""
Celery tasks for generating article embeddings via Jina AI.

This task runs AFTER articles are fetched and BEFORE Stage 1 scoring.
It generates 768-dimensional embeddings for articles using the configured
embedding provider (Jina AI by default).

Workflow integration:
    Fetch articles → [generate_article_embeddings] → Stage1 scoring
"""
import asyncio
import concurrent.futures
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import and_, select, update

from app.db.base import get_db_context
from app.models.article import Article
from app.models.domain import Domain
from app.services.embedding.factory import get_embedding_service
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger

logger = get_logger(__name__)

if TYPE_CHECKING:
    from collections.abc import Coroutine
    from typing import TypeVar

    from celery import Task

    _T = TypeVar("_T")


def _run_async(coro: "Coroutine[Any, Any, _T]") -> "_T":
    """
    在 celery eager 模式下安全运行 async 代码。

    当 nest_asyncio 已 apply 时，asyncio.run() 可能会与已运行的循环冲突，
    此时改用 ThreadPoolExecutor 规避。
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop is not None and loop.is_running():
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(asyncio.run, coro).result()
    else:
        return asyncio.run(coro)

# Batch size for embedding API calls (Jina supports up to 16 per request)
EMBEDDING_BATCH_SIZE = 8


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name="app.tasks.embedding.generate_article_embeddings",
)
def generate_article_embeddings(
    self: "Task",
    domain_id: int | None = None,
    date: str | None = None,
    batch_size: int = EMBEDDING_BATCH_SIZE,
) -> dict[str, Any]:
    """
    为文章生成 768维 embedding 向量。

    对每篇文章的标题+摘要+正文片段生成向量，存入 articles.embedding 字段。

    Args:
        domain_id: 领域ID，None 表示所有领域
        date: 目标日期 (YYYY-MM-DD)，默认为今天
        batch_size: 每次 API 调用的文章数量（默认8，避免超时）

    Returns:
        生成结果字典
    """
    try:
        return _run_async(_generate_embeddings_async(domain_id, date, batch_size))
    except Exception as e:
        logger.error(
            f"Error generating embeddings for domain={domain_id}, date={date}: {e}",
            exc_info=True,
        )
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e, countdown=60 * (2 ** self.request.retries))
        return {
            "success": False,
            "domain_id": domain_id,
            "date": date,
            "error": str(e),
            "articles_embedded": 0,
        }


async def _generate_embeddings_async(
    domain_id: int | None,
    date: str | None,
    batch_size: int,
) -> dict[str, Any]:
    """
    异步实现文章 embedding 生成。

    策略：将标题+摘要拼接为一个文本进行向量化。
    避免过长文本，只取正文前1000字符。
    """
    # 解析日期
    if date:
        target_date = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=None)
    else:
        target_date = datetime.now(UTC).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)

    date_start = target_date
    date_end = target_date + timedelta(days=1)

    async with get_db_context() as db:
        # 查询需要生成 embedding 的文章（embedding 字段为空）
        query = select(Article).where(
            and_(
                Article.embedding.is_(None),
                Article.is_duplicate == False,  # noqa: E712
                Article.is_deleted == False,  # noqa: E712
            )
        )
        if domain_id is not None:
            query = query.where(Article.domain_id == domain_id)
        if date:
            query = query.where(
                and_(
                    Article.fetched_at >= date_start,
                    Article.fetched_at < date_end,
                )
            )

        result = await db.execute(query.limit(1000))
        articles = result.scalars().all()

        if not articles:
            logger.info(f"No articles need embedding (domain={domain_id}, date={date})")
            return {
                "success": True,
                "domain_id": domain_id,
                "date": date,
                "articles_embedded": 0,
                "message": "No articles need embedding",
            }

        logger.info(f"Generating embeddings for {len(articles)} articles")

    # 在 DB session 外调用 embedding API（避免长时间持有连接）
    embedding_service = get_embedding_service()

    texts_to_embed: list[str] = []
    article_ids: list[int] = []

    for article in articles:
        # 构造输入文本：标题 + 摘要 + 正文片段
        text_parts = []
        if article.title:
            text_parts.append(article.title)
        if article.excerpt:
            text_parts.append(article.excerpt)
        if article.content:
            text_parts.append(article.content[:1000])

        combined_text = " ".join(text_parts).strip()
        if not combined_text:
            combined_text = article.title or ""

        texts_to_embed.append(combined_text)
        article_ids.append(article.id)

    # 批量调用 embedding API
    all_embeddings: list[tuple[int, list[float]]] = []
    total_tokens = 0

    for i in range(0, len(texts_to_embed), batch_size):
        batch_texts = texts_to_embed[i : i + batch_size]
        batch_ids = article_ids[i : i + batch_size]

        try:
            results = await embedding_service.embed(batch_texts)
            # 循环变量改名为 emb_result：与上方 db.execute 的 `result`
            # 同名会让 mypy 把它的类型钉死在 Result[tuple[Article]]。
            for article_id, emb_result in zip(batch_ids, results, strict=False):
                all_embeddings.append((article_id, emb_result.embedding))
                total_tokens += emb_result.usage
        except Exception as e:
            logger.error(f"Embedding API batch failed (offset={i}): {e}", exc_info=True)
            # 继续处理剩余批次
            raise

    # 更新数据库
    async with get_db_context() as db:
        updated_count = 0
        for article_id, embedding_vector in all_embeddings:
            await db.execute(
                update(Article)
                .where(Article.id == article_id)
                .values(embedding=embedding_vector)
            )
            updated_count += 1

        await db.commit()

    logger.info(
        f"Embedding generation completed: {updated_count} articles, "
        f"~{total_tokens} tokens used"
    )

    return {
        "success": True,
        "domain_id": domain_id,
        "date": date,
        "articles_embedded": updated_count,
        "tokens_used": total_tokens,
    }


@celery_app.task(
    name="app.tasks.embedding.generate_domain_center_embedding",
)
def generate_domain_center_embedding(domain_id: int) -> dict[str, Any]:
    """
    为领域生成中心向量。

    使用领域描述 + 关键词，通过 Jina AI 生成一个代表该领域中心的向量，
    存入 domains.embedding 字段。

    该向量用于 Stage 1 的 cosine similarity 计算。

    Args:
        domain_id: 领域ID

    Returns:
        生成结果字典
    """
    try:
        return _run_async(_generate_domain_center_async(domain_id))
    except Exception as e:
        logger.error(
            f"Error generating domain center embedding for domain={domain_id}: {e}",
            exc_info=True,
        )
        return {
            "success": False,
            "domain_id": domain_id,
            "error": str(e),
        }


async def _generate_domain_center_async(domain_id: int) -> dict[str, Any]:
    """异步实现领域中心向量生成。"""
    async with get_db_context() as db:
        domain_result = await db.execute(
            select(Domain).where(Domain.id == domain_id)
        )
        domain = domain_result.scalar_one_or_none()

        if not domain:
            return {
                "success": False,
                "domain_id": domain_id,
                "error": "Domain not found",
            }

        # 检查是否已有 embedding
        if domain.embedding is not None:
            logger.info(f"Domain {domain.name} already has embedding, skipping")
            return {
                "success": True,
                "domain_id": domain_id,
                "message": "Domain already has embedding",
            }

    # 构造领域描述文本
    text_parts = []
    if domain.name:
        text_parts.append(domain.name)
    if domain.description:
        text_parts.append(domain.description)
    if domain.keywords:
        if isinstance(domain.keywords, dict):
            kw_text = ", ".join(domain.keywords.keys())
        elif isinstance(domain.keywords, list):
            kw_text = ", ".join(domain.keywords)
        else:
            kw_text = ""
        if kw_text:
            text_parts.append(f"Keywords: {kw_text}")

    combined_text = " ".join(text_parts)
    if not combined_text:
        combined_text = domain.name or ""

    # 调用 embedding API
    embedding_service = get_embedding_service()
    results = await embedding_service.embed([combined_text])
    result = results[0]

    # 存入数据库
    async with get_db_context() as db:
        domain_result = await db.execute(
            select(Domain).where(Domain.id == domain_id)
        )
        domain = domain_result.scalar_one()
        domain.embedding = result.embedding
        await db.commit()

    logger.info(
        f"Domain center embedding generated for '{domain.name}' "
        f"(domain_id={domain_id}), {result.usage} tokens"
    )

    return {
        "success": True,
        "domain_id": domain_id,
        "domain_name": domain.name,
        "tokens_used": result.usage,
    }
