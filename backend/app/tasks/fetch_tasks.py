"""
Celery tasks for content fetching from sources.

These tasks handle:
- Fetching content from individual sources
- Batch fetching from multiple sources
- Scheduled fetching for all active sources
"""
import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

from redis.asyncio import from_url
from sqlalchemy import ColumnElement, CursorResult, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.base import get_db_context
from app.models.article import Article
from app.models.fetch_task import FetchTask
from app.models.source import Source
from app.services.content_fetcher import ContentFetcher
from app.services.content_fetcher.models import FetchStatus
from app.services.content_fetcher.workers.web_worker import WebWorker
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger
from app.utils.timeutils import utcnow_naive

if TYPE_CHECKING:
    from celery import Task

    from app.services.content_fetcher.fetchers.base import BaseFetcher

logger = get_logger(__name__)


async def _claim_fetch_task_row(
    db: AsyncSession,
    source_id: int,
    *,
    retry_count: int = 0,
    max_retries: int = 3,
) -> int:
    """占用一条 FetchTask 行并置为 running，返回行 id。

    优先复用调度器预建的 pending 锚点行（同一信源只留一条记录，
    pending -> running）；没有 pending 行时（例如 API 直接触发的抓取）
    才新建一条 running 行。

    重试也走这条路：重试前我们把记录退回 pending（``_mark_fetch_task_pending``），
    于是重试时接上的还是**同一条**记录 —— 一次抓取无论重试几次都只产生
    一条 FetchTask，成功率统计不被系统的自我修复稀释。
    """
    existing = (
        await db.execute(
            select(FetchTask)
            .where(
                FetchTask.source_id == source_id,
                FetchTask.status == "pending",
            )
            .order_by(FetchTask.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.retry_count = retry_count
        existing.max_retries = max_retries
        existing.record_start()
        await db.flush()
        return existing.id

    source = await db.get(Source, source_id)
    row = FetchTask(
        source_id=source_id,
        domain_id=source.domain_id if source else None,
        task_type="incremental",
        status="running",
        scheduled_at=datetime.now(UTC).replace(tzinfo=None),
        started_at=datetime.now(UTC).replace(tzinfo=None),
        retry_count=retry_count,
        max_retries=max_retries,
    )
    db.add(row)
    await db.flush()
    return row.id


def _create_fetch_task_record(
    source_id: int,
    retry_count: int = 0,
    max_retries: int = 3,
) -> int | None:
    """创建 FetchTask 记录（任务统计/管理页面的数据来源）。

    记录创建失败不影响抓取本身；只负责让 /tasks/stats、/admin/stats、
    /analytics 等任务统计功能有真实数据可读。
    """
    try:
        async def _create() -> int:
            async with get_db_context() as db:
                return await _claim_fetch_task_row(
                    db,
                    source_id,
                    retry_count=retry_count,
                    max_retries=max_retries,
                )

        return asyncio.run(_create())
    except Exception as exc:
        logger.warning(f"Failed to create FetchTask record for source {source_id}: {exc}")
        return None


def _finish_fetch_task_record(
    task_id: int | None,
    *,
    success: bool,
    articles_fetched: int = 0,
    articles_failed: int = 0,
    error_message: str | None = None,
    summary: dict[str, Any] | None = None,
) -> None:
    """将 FetchTask 记录更新为完成/失败状态。"""
    if task_id is None:
        return
    try:
        async def _update() -> None:
            async with get_db_context() as db:
                row = await db.get(FetchTask, task_id)
                if row is None:
                    return
                row.record_completion(
                    success=success,
                    articles_fetched=articles_fetched,
                    articles_failed=articles_failed,
                    error_message=error_message,
                )
                row.result_summary = summary
                await db.commit()

        asyncio.run(_update())
    except Exception as exc:
        logger.warning(f"Failed to update FetchTask record {task_id}: {exc}")


def _crawlable_filter() -> ColumnElement[bool]:
    """Construct crawlable-source filter, supporting suspended retry on cooldown expiry."""
    cooldown_cutoff = utcnow_naive() - timedelta(
        hours=Source.SUSPEND_COOLDOWN_HOURS
    )
    return or_(
        and_(
            Source.status == "active",
            Source.consecutive_failures < Source.SUSPEND_FAILURE_THRESHOLD,
        ),
        and_(
            Source.status == "suspended",
            or_(
                Source.last_fetch_at.is_(None),
                Source.last_fetch_at < cooldown_cutoff,
            ),
        ),
    )


# ---------------------------------------------------------------------------
# 入队去重
#
# 背景: ``Source.last_fetch_at`` 只在抓取任务 **结束** 时更新, 而调度器按
# "last_fetch_at 超期" 挑信源入队。任务还排在队列里时 last_fetch_at 仍是旧的,
# 于是每 15 分钟就被重新入队一次 —— 队列越堵, 信源越"超期", 入队越多,
# 自我放大到 43,484 个待处理任务 / 1,656 个信源 (平均每个信源 5.67 份副本)。
#
# 修法: 入队时预建一条 status='pending' 的 FetchTask 行作为 **去重锚点**。
#   - DB 是权威源: Redis 不可用时也不会重复入队;
#   - 顺带解决可观测性: 入队但尚未开始的任务此前在库里完全查不到。
#
# 僵尸兜底: 消息丢失/worker 被杀会让 pending 行永远停住, 该信源将被永久跳过。
# 因此超过 STALE_TASK_AFTER 仍未推进的行由调度器回收成 failed。
# ---------------------------------------------------------------------------

# 未完成任务的存活上限：pending/running 超过此时长仍未推进即视为僵尸行。
STALE_TASK_AFTER = timedelta(hours=2)

# 作废标记的存活时间：回收锚点后, 队列里那条旧消息可能还要等一会儿才被
# 消费, 标记必须活得比它久。10 分钟足够覆盖 worker 的取用延迟。
STALE_MARK_TTL = 600


def _stale_mark_key(source_id: int) -> str:
    return f"fetch:stale:{source_id}"


async def _mark_stale_fetches(source_ids: list[int]) -> None:
    """给被回收锚点的信源打作废标记, 让队列里的旧消息变成 no-op。"""
    if not source_ids:
        return
    try:
        from app.db.redis import get_redis

        redis = await get_redis()
        for source_id in source_ids:
            await redis.set(_stale_mark_key(source_id), "1", ex=STALE_MARK_TTL)
    except Exception as exc:  # noqa: BLE001 - 标记失败不应阻断回收
        logger.warning(f"Could not mark stale fetches in Redis: {exc}")


async def _is_stale_fetch(source_id: int) -> bool:
    """这条消息对应的锚点是否已被回收(是的话直接跳过)。"""
    try:
        from app.db.redis import get_redis

        redis = await get_redis()
        if await redis.exists(_stale_mark_key(source_id)):
            await redis.delete(_stale_mark_key(source_id))
            return True
    except Exception as exc:  # noqa: BLE001 - Redis 不可用时照常执行
        logger.debug(f"Could not read the stale-fetch marker: {exc}")
    return False


async def _reap_stale_fetch_tasks(db: AsyncSession) -> int:
    """把超时未推进的 pending/running 任务标记为 failed，返回回收条数。"""
    cutoff = datetime.now(UTC) - STALE_TASK_AFTER
    rows = (
        await db.execute(
            select(FetchTask).where(
                FetchTask.status.in_(["pending", "running"]),
                FetchTask.created_at < cutoff,
            )
        )
    ).scalars().all()
    for row in rows:
        row.record_completion(
            success=False,
            error_message=f"stale task reaped: no progress within {STALE_TASK_AFTER}",
        )
    if rows:
        await db.flush()
        # 队列里那条旧消息还在 —— 打上作废标记, 让它被消费时直接跳过,
        # 否则同一个信源会被抓两遍 (锚点已回收 -> 重新入队 -> 队列里两份)。
        await _mark_stale_fetches([r.source_id for r in rows if r.source_id])
    return len(rows)


async def _open_task_source_ids(db: AsyncSession) -> set[int]:
    """仍在进行中（有效期内）的任务所占用的 source_id 集合。"""
    cutoff = datetime.now(UTC) - STALE_TASK_AFTER
    ids = (
        await db.execute(
            select(FetchTask.source_id).where(
                FetchTask.status.in_(["pending", "running"]),
                FetchTask.created_at >= cutoff,
            )
        )
    ).scalars().all()
    return {i for i in ids if i is not None}


async def _create_pending_fetch_task(db: AsyncSession, source: Source) -> int:
    """为即将入队的信源预建一条 pending 任务行，返回该行 id。"""
    row = FetchTask(
        source_id=source.id,
        domain_id=source.domain_id,
        task_type="incremental",
        status="pending",
        scheduled_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(row)
    await db.flush()
    return row.id


async def _mark_fetch_task_failed(db: AsyncSession, task_id: int, reason: str) -> None:
    """把一条 pending 行标记为失败（入队失败时的回滚）。"""
    row = await db.get(FetchTask, task_id)
    if row is None:
        return
    row.record_completion(success=False, error_message=reason)
    await db.flush()



# 紧急回滚开关: 设 USE_LEGACY_FETCHER=true 可秒切回 task 内置 fallback 链路
# (经 settings 读取, 从任意 CWD 启动都能拿到 .env 里的值)
USE_LEGACY_FETCHER = settings.use_legacy_fetcher


def _to_naive_utc(dt: datetime | None) -> datetime | None:
    """Convert a timezone-aware datetime to naive UTC (remove tzinfo).

    Args:
        dt: Datetime object, possibly timezone-aware

    Returns:
        Naive datetime in UTC, or None if input was None
    """
    if dt is None:
        return None
    if dt.tzinfo is not None:
        # Convert to UTC first, then strip tzinfo
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def _mark_fetch_task_pending(task_id: int | None) -> None:
    """把 FetchTask 记录退回 pending（等待重试）。

    重试前**不能**把记录标成 failed —— 那是系统的自我修复，统计上不该
    算失败（监控的"采集成功率"被自己稀释：重试成功了，统计里却记了
    一次失败）。

    退回 pending 正好合适：重试时 ``_claim_fetch_task_row`` 会复用这条
    pending 行（同一信源只留一条记录），一次抓取无论重试几次都只产生
    一条记录。

    Args:
        task_id: FetchTask 行 id
    """
    if task_id is None:
        return
    try:
        async def _update() -> None:
            async with get_db_context() as db:
                row = await db.get(FetchTask, task_id)
                if row is None:
                    return
                row.status = "pending"
                row.completed_at = None
                await db.commit()

        asyncio.run(_update())
    except Exception as exc:
        logger.warning(f"Failed to reset FetchTask record {task_id} to pending: {exc}")


def _is_transient_fetch_error(reason: str | None) -> bool:
    """判断失败原因是不是**瞬时**的（值得重试）。

    瞬时 = 网络/服务端的短暂抖动，重试一次大概率就成功了：

    - DNS 解析失败（本机实测 24h 内 195 次失败全是这一类，来自一次凌晨断网）
    - 连接超时 / 读取超时
    - 连接被重置/拒绝 / 服务端断开

    不可重试的：404/403（robots 禁止）、内容解析不出链接、源被停用 ——
    重试多少次结果都一样，只会白白消耗 worker。
    """
    if not reason:
        return False
    low = reason.lower()
    markers = (
        "dns resolution failed",
        "name or service not known",
        "temporary failure in name resolution",
        "nodename nor servname",
        "timed out",
        "timeout",
        "connection reset",
        "connection refused",
        "connection aborted",
        "connection error",
        "remote end closed connection",
        "server disconnected",
        "eof occurred",
        "broken pipe",
    )
    return any(m in low for m in markers)


def _extract_fetch_error(result: dict[str, Any]) -> str | None:
    """从抓取结果里取出失败原因。

    抓取链路有两种返回形状：

    - ``_empty_result`` / 异常分支 → ``"error": "<单条消息>"``
    - service 链（``ContentFetcher.fetch_source``）→ ``"errors": ["...", ...]``

    之前 ``fetch_source_task`` 只把 ``success`` 写进 FetchTask，**没写
    error_message** —— 于是"抓取正常执行但结果失败"的任务全是空错误信息，
    监控告警只能看到一个数字，查不出任何原因。实测最近 24h 的 216 次失败
    里有 **211 次 error_message 为 NULL**。

    Args:
        result: 抓取结果字典

    Returns:
        失败原因文本；没有可用信息时返回 None
    """
    err = result.get("error")
    if isinstance(err, str) and err.strip():
        return err.strip()[:500]
    errs = result.get("errors")
    if isinstance(errs, list):
        msgs = [str(e).strip() for e in errs if str(e).strip()]
        if msgs:
            return "; ".join(msgs[:3])[:500]
    return None


@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=300,  # 5 minutes
    name="app.tasks.fetch_tasks.fetch_source_task",
)
def fetch_source_task(self: "Task", source_id: int) -> dict[str, Any]:
    """
    Fetch content from a single source.

    This task:
    1. Retrieves the source from database
    2. Selects appropriate fetcher based on source type
    3. Executes fetch operation
    4. Deduplicates content
    5. Stores articles
    6. Records success/failure

    Args:
        source_id: ID of the source to fetch

    Returns:
        Dictionary with fetch results:
            - success: bool indicating success
            - articles_found: number of articles found
            - articles_added: number of new articles added
            - articles_skipped: number of duplicates skipped
            - error: error message if failed
    """
    task_row_id = _create_fetch_task_record(
        source_id,
        retry_count=self.request.retries,
        max_retries=self.max_retries,
    )
    try:
        # Run async fetch in sync context
        result = asyncio.run(_fetch_source_async(source_id))
        ok = bool(result.get("success", True))
        reason = None if ok else _extract_fetch_error(result)

        if not ok and _is_transient_fetch_error(reason):
            # 瞬时错误（DNS 抖动/超时/连接中断）—— 重试一次。
            #
            # **重试前不把记录标成 failed**：这条记录留在 running，重试时
            # 由 ``_claim_fetch_task_row`` 复用（同一信源只留一条记录）。
            # 之前每次重试都留一条 failed，监控的"采集成功率"被系统的
            # 自我修复稀释 —— 重试成功了，统计上却算失败。
            if self.request.retries < self.max_retries:
                logger.warning(
                    f"Transient fetch failure for source {source_id} "
                    f"(attempt {self.request.retries + 1}/{self.max_retries}): "
                    f"{reason}"
                )
                # 记录退回 pending（而不是标成 failed）：重试时复用同一条，
                # 且系统的自我修复不会被统计成失败。
                _mark_fetch_task_pending(task_row_id)
                raise self.retry(
                    exc=RuntimeError(f"transient fetch failure: {reason}"),
                    countdown=300 * (2 ** self.request.retries),
                )

        _finish_fetch_task_record(
            task_row_id,
            success=ok,
            articles_fetched=result.get("articles_added", 0),
            articles_failed=result.get("articles_failed", 0) or 0,
            # 失败必须留下原因 —— 否则监控只看到一个失败数字，
            # 排查时无从下手（error_message 全 NULL 的实测见
            # _extract_fetch_error 的 docstring）。
            error_message=reason,
            summary=result,
        )
        return result
    except Exception as e:
        logger.error(f"Error in fetch_source_task for source {source_id}: {e}", exc_info=True)

        # Retry on transient errors
        if self.request.retries < self.max_retries:
            # 同上：重试前把记录退回 pending，重试时复用同一条
            _mark_fetch_task_pending(task_row_id)
            raise self.retry(exc=e, countdown=300 * (2 ** self.request.retries))

        _finish_fetch_task_record(
            task_row_id,
            success=False,
            error_message=str(e),
            summary={"error": str(e)},
        )

        return {
            "success": False,
            "source_id": source_id,
            "error": str(e),
            "articles_found": 0,
            "articles_added": 0,
            "articles_skipped": 0,
        }


async def _fetch_source_async(source_id: int) -> dict[str, Any]:
    """
    调度入口: 根据 USE_LEGACY_FETCHER 开关选择 service 链或 fallback 链.

    Args:
        source_id: ID of the source to fetch

    Returns:
        Dictionary with fetch results
    """
    # 作废检查 -----------------------------------------------------------
    # 锚点行超过 STALE_TASK_AFTER 会被调度器回收成 failed, 于是该信源重新
    # 变成候选并被再次入队 —— 但队列里那条旧消息还在。两次执行就会抓两遍。
    #
    # 回收时打上的标记让旧消息变成 no-op, 而新锚点/新消息照常执行。
    # (实测: 队列深度 1,978 而 active 信源只有 401 —— 约 80% 的队列是重复。)
    if await _is_stale_fetch(source_id):
        logger.info(
            f"Skipping stale fetch message for source {source_id} "
            "(its anchor row was reaped; a fresh message is already queued)"
        )
        return {
            "success": True,
            "source_id": source_id,
            "skipped": "stale_anchor",
            "articles_found": 0,
            "articles_added": 0,
            "articles_skipped": 0,
        }

    if USE_LEGACY_FETCHER:
        logger.warning(
            "USE_LEGACY_FETCHER=true, 回退到 task 内置 fallback 链路 "
            "(URL 唯一性 dedup, 无 4-layer dedup, 无 vector)"
        )
        return await _legacy_fetch_source_async(source_id)
    return await _service_fetch_source_async(source_id)


async def _service_fetch_source_async(source_id: int) -> dict[str, Any]:
    """
    Service 层实现: 委托 ContentFetcher 走完整链路 (4-layer dedup + vector + ArticleStorage).

    Args:
        source_id: ID of the source to fetch

    Returns:
        Dictionary with fetch results
    """
    redis_client = None
    try:
        redis_client = from_url(settings.redis_url, decode_responses=True, protocol=2)
        # Quick health check - if Redis is down, proceed without it
        await asyncio.wait_for(redis_client.ping(), timeout=2.0)
    except Exception as redis_err:
        logger.warning(f"Redis unavailable ({redis_err}), proceeding without Redis cache")
        redis_client = None
    try:
        async with get_db_context() as db:
            # 1. 加载 source
            result = await db.execute(
                select(Source).where(Source.id == source_id)
            )
            source = result.scalar_one_or_none()

            if not source:
                logger.warning(f"Source {source_id} not found")
                return _empty_result(source_id, "Source not found")

            if not source.is_healthy():
                logger.warning(f"Source {source_id} is not healthy for crawling")
                return _empty_result(source_id, "Source is not healthy")

            logger.info(
                f"Fetching via ContentFetcher service: {source.name} (ID: {source_id})"
            )

            # 2. 构造 fetcher + 初始化 Playwright (web worker)
            fetcher = ContentFetcher(db_session=db, redis_client=redis_client)
            await fetcher.init_workers()

            try:
                # 3. 调用 service.fetch_source (内部已 record_crawl_result)
                fetch_result = await fetcher.fetch_source(source)
                articles = fetch_result.articles

                # 4. 跨源 4-layer dedup
                unique_articles: list = []
                skipped_dedup = 0
                if articles:
                    unique_articles = await fetcher.deduplicator.deduplicate_articles(
                        articles
                    )
                    skipped_dedup = len(articles) - len(unique_articles)

                # 5. 落库 (ArticleStorage 内部会再 URL 唯一一次)
                added = 0
                store_errors: list[str] = []
                for article_data in unique_articles:
                    try:
                        stored = await fetcher.storage.store_article(article_data)
                        if stored is not None:
                            added += 1
                    except Exception as store_exc:
                        logger.warning(
                            f"store_article failed for "
                            f"{getattr(article_data, 'url', '<no-url>')}: {store_exc}"
                        )
                        store_errors.append(str(store_exc))

                await db.commit()
                await db.refresh(source)

                success = fetch_result.status in (
                    FetchStatus.SUCCESS,
                    FetchStatus.PARTIAL,
                )
                logger.info(
                    f"Service fetch complete for {source.name}: "
                    f"{len(articles)} found, {added} added, "
                    f"{skipped_dedup} dedup-skipped "
                    f"(status={fetch_result.status.value})"
                )

                return {
                    "success": success,
                    "source_id": source_id,
                    "source_name": source.name,
                    "articles_found": len(articles),
                    "articles_added": added,
                    "articles_skipped": skipped_dedup,
                    "fetch_status": fetch_result.status.value,
                    "errors": (fetch_result.errors + store_errors)[:5],
                }

            finally:
                # 6. 必走 shutdown_workers (释放 Playwright 资源)
                try:
                    await fetcher.shutdown_workers()
                except Exception as shutdown_exc:
                    logger.warning(
                        f"fetcher.shutdown_workers() raised: {shutdown_exc}"
                    )
    finally:
        # 7. 释放 redis 连接
        if redis_client is not None:
            try:
                await redis_client.close()
            except Exception as redis_close_exc:
                # Redis teardown is best-effort; never mask the fetch result.
                logger.debug("Redis client close failed: %s", redis_close_exc)


def _empty_result(source_id: int, error: str) -> dict[str, Any]:
    """构造一个标准空结果 (用于 early return)."""
    return {
        "success": False,
        "source_id": source_id,
        "error": error,
        "articles_found": 0,
        "articles_added": 0,
        "articles_skipped": 0,
    }


async def _legacy_fetch_source_async(source_id: int) -> dict[str, Any]:
    """
    Fallback 链路 (仅 USE_LEGACY_FETCHER=true 时启用).

    保留原 task 内置实现, 仅做 URL 唯一性 dedup, 不接入 service 层.
    主要用途: 当 service 层引入回归时快速回滚.
    """
    async with get_db_context() as db:
        # Get source
        result = await db.execute(
            select(Source).where(Source.id == source_id)
        )
        source = result.scalar_one_or_none()

        if not source:
            logger.warning(f"Source {source_id} not found")
            return _empty_result(source_id, "Source not found")

        if not source.is_healthy():
            logger.warning(f"Source {source_id} is not healthy for crawling")
            return _empty_result(source_id, "Source is not healthy")

        logger.info(
            f"[LEGACY] Fetching content from source: {source.name} (ID: {source_id})"
        )

        # Select worker based on source type
        fetcher = _legacy_get_fetcher_for_source(source)

        if not fetcher:
            logger.warning(
                f"No fetcher available for source type: {source.source_type}"
            )
            return _empty_result(
                source_id, f"No fetcher for source type: {source.source_type}"
            )

        # Execute fetch
        try:
            entries = await fetcher.fetch(source)

            # Deduplicate and store (URL-only)
            added, skipped = await _legacy_store_articles(db, source, entries)

            # Record success
            source.record_crawl_result(success=True)
            # Use naive datetime for TIMESTAMP WITHOUT TIME ZONE column
            source.last_fetch_at = utcnow_naive()

            await db.commit()
            await db.refresh(source)

            logger.info(
                f"[LEGACY] Fetch complete for {source.name}: "
                f"{len(entries)} found, {added} added, {skipped} skipped"
            )

            return {
                "success": True,
                "source_id": source_id,
                "source_name": source.name,
                "articles_found": len(entries),
                "articles_added": added,
                "articles_skipped": skipped,
            }

        except Exception as e:
            # Record failure
            source.record_crawl_result(success=False)
            # Use naive datetime to match database expectations
            source.last_fetch_at = utcnow_naive()

            await db.commit()

            logger.error(f"[LEGACY] Fetch failed for {source.name}: {e}", exc_info=True)
            raise


def _legacy_get_fetcher_for_source(source: Source) -> "BaseFetcher | None":
    """
    Legacy fetcher 选择 (仅 fallback 链路使用).
    """
    from app.services.content_fetcher.fetchers import HTMLFetcher, RSSFetcher

    # fetch_strategy takes priority
    if source.fetch_strategy == "rss" and source.rss_url:
        return RSSFetcher()
    elif source.fetch_strategy == "web_scrape":
        return HTMLFetcher()
    elif source.fetch_strategy == "api":
        return None

    # Legacy routing by source_type
    if source.source_type == "rss" and source.rss_url:
        return RSSFetcher()
    elif source.source_type in ("blog", "news", "web", "report"):
        return HTMLFetcher()

    return None


async def _legacy_store_articles(
    db: AsyncSession,
    source: Source,
    entries: list[dict[str, Any]],
) -> tuple[int, int]:
    """
    Legacy 存储 (URL 唯一性 dedup only).
    """
    added = 0
    skipped = 0

    for entry in entries:
        url = entry.get("link") or entry.get("url")

        if not url:
            skipped += 1
            continue

        # Check for duplicate
        existing = await db.execute(
            select(Article).where(Article.url == url)
        )
        if existing.scalar_one_or_none():
            skipped += 1
            continue

        # Create article
        article = Article(
            source_id=source.id,
            domain_id=source.domain_id,
            title=entry.get("title", "")[:500],
            url=url,
            content=entry.get("content", "") or entry.get("summary", ""),
            excerpt=entry.get("excerpt") or entry.get("summary", "")[:1000] if entry.get("summary") else None,
            author=entry.get("author", ""),
            published_at=_to_naive_utc(entry.get("published")),
            fetched_at=utcnow_naive(),
            extra_metadata={
                "entry_tags": entry.get("tags", []),
                "language": entry.get("language"),
                "word_count": entry.get("word_count"),
            },
            word_count=entry.get("word_count"),
            language=entry.get("language"),
            processing_status="pending",
        )

        # Calculate reading time
        if article.word_count:
            article.reading_time_minutes = article.calculate_reading_time()

        db.add(article)
        added += 1

    return added, skipped


@celery_app.task(name="app.tasks.fetch_tasks.batch_fetch_task")
def batch_fetch_task(domain_id: int | None = None, source_ids: list[int] | None = None) -> dict[str, Any]:
    """
    Batch fetch from multiple sources.

    Args:
        domain_id: Optional domain ID to filter sources
        source_ids: Optional list of specific source IDs to fetch

    Returns:
        Dictionary with batch fetch results
    """
    try:
        return asyncio.run(_batch_fetch_async(domain_id, source_ids))
    except Exception as e:
        logger.error(f"Error in batch_fetch_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "total_sources": 0,
            "successful_fetches": 0,
            "failed_fetches": 0,
            "total_articles": 0,
        }


async def _batch_fetch_async(
    domain_id: int | None = None,
    source_ids: list[int] | None = None,
) -> dict[str, Any]:
    """
    Async implementation of batch fetching.

    Args:
        domain_id: Optional domain ID to filter sources
        source_ids: Optional list of specific source IDs to fetch

    Returns:
        Dictionary with batch fetch results
    """
    async with get_db_context() as db:
        # 已在队列/执行中的信源不再重复入队
        busy = await _open_task_source_ids(db)

        # Build query
        query = select(Source).where(
            and_(
                Source.is_active,
                _crawlable_filter(),
            )
        )

        if domain_id:
            query = query.where(Source.domain_id == domain_id)

        if source_ids:
            query = query.where(Source.id.in_(source_ids))

        # Get sources ordered by last fetch time
        query = query.order_by(Source.last_fetch_at.asc().nullsfirst())

        result = await db.execute(query)
        candidates = result.scalars().all()
        sources = [s for s in candidates if s.id not in busy]

        if not sources:
            return {
                "success": True,
                "total_sources": 0,
                "successful_fetches": 0,
                "failed_fetches": 0,
                "total_articles": 0,
                "message": "No sources found for batch fetching",
            }

        logger.info(f"Starting batch fetch for {len(sources)} sources")

        # 先落 pending 锚点行，再入队（与 schedule_fetch_task 同一套去重机制）
        pending_row_ids = [
            await _create_pending_fetch_task(db, source) for source in sources
        ]

        # Dispatch individual fetch tasks
        from celery import group

        job = group(
            fetch_source_task.s(source.id)
            for source in sources
        )

        # Execute group — fire-and-forget pattern.
        # NOTE: Calling `result.get()` inside a Celery task deadlocks the worker
        # event loop ("Never call result.get() within a task!").
        # Strategy: dispatch all sub-tasks, then return immediately. The fetch
        # tasks update source/article records on success themselves. To get a
        # summary later, inspect the source rows' last_fetch_at / updated_at.
        try:
            async_result = job.apply_async()
        except Exception as exc:
            # 投递失败：锚点行必须回滚，否则这些信源会被误判为"已在队列"而跳过
            for row_id in pending_row_ids:
                await _mark_fetch_task_failed(db, row_id, f"batch enqueue failed: {exc}")
            logger.error(f"Batch fetch dispatch failed for {len(sources)} sources: {exc}")
            return {
                "success": False,
                "total_sources": len(sources),
                "successful_fetches": 0,
                "failed_fetches": len(sources),
                "total_articles": 0,
                "error": str(exc),
            }

        logger.info(
            f"Batch fetch dispatched: {len(sources)} sub-tasks, group_id={async_result.id}"
        )

        # Give sub-tasks a head start and let some finish for a quick summary.
        # join() polls without blocking the worker event loop (unlike get()).
        try:
            results = async_result.join(timeout=60, propagate=False)
        except Exception:
            results = None

        if results is None or not isinstance(results, list):
            # Either timed out (>60s) or sub-tasks still running. Return
            # immediately with a fire-and-forget acknowledgment.
            return {
                "success": True,
                "total_sources": len(sources),
                "successful_fetches": 0,
                "failed_fetches": 0,
                "total_articles": 0,
                "group_id": str(async_result.id),
                "message": (
                    f"Dispatched {len(sources)} fetch tasks "
                    f"(group_id={async_result.id}); will populate in background"
                ),
                "completed_inline": False,
            }

        # Aggregate inline results
        successful = sum(
            1 for r in results if isinstance(r, dict) and r.get("success")
        )
        failed = len(results) - successful
        total_articles = sum(
            r.get("articles_added", 0) for r in results if isinstance(r, dict)
        )

        return {
            "success": True,
            "total_sources": len(sources),
            "successful_fetches": successful,
            "failed_fetches": failed,
            "total_articles": total_articles,
            "group_id": str(async_result.id),
            "completed_inline": True,
            "message": f"Batch fetch complete: {successful}/{len(sources)} succeeded, {total_articles} new articles",
        }


@celery_app.task(name="app.tasks.fetch_tasks.schedule_fetch_task")
def schedule_fetch_task() -> dict[str, Any]:
    """
    Scheduled task to fetch content from all active sources.

    This task is designed to be run by Celery Beat on a schedule.
    It dispatches individual fetch tasks for all healthy sources.

    Returns:
        Dictionary with scheduling results
    """
    try:
        return asyncio.run(_schedule_fetch_async())
    except Exception as e:
        logger.error(f"Error in schedule_fetch_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "sources_queued": 0,
        }


def _as_naive_utc(value: datetime) -> datetime:
    """把 datetime 归一为 naive UTC。

    DB 列 ``sources.last_fetch_at`` 是 naive UTC（TIMESTAMP WITHOUT TIME
    ZONE），但调用方（测试、API 写入）可能传入 aware datetime。精筛在
    Python 侧做比较，必须先统一时区，否则 aware/naive 混比会 TypeError。
    """
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def _source_fetch_due(
    source: Source,
    *,
    now: datetime,
    one_hour_ago: datetime,
    today_start: datetime,
) -> bool:
    """逐源精确判定"按其生效采集节奏是否已到期"。

    SQL 候选集是各节奏条件的并集（粗超集），此处收口：

    - ``fetch_interval_minutes`` 非空（覆盖节奏）: last_fetch_at < now - 覆盖分钟
    - 否则走策略默认: rss 每小时 / 其他每天一次
    - suspended（冷却已过，由 _crawlable_filter 放行）与从未抓过的源恒到期
    """
    if source.status == "suspended":
        return True
    if source.last_fetch_at is None:
        return True
    last_fetch_at = _as_naive_utc(source.last_fetch_at)
    if source.fetch_interval_minutes is not None:
        return last_fetch_at < now - timedelta(
            minutes=source.fetch_interval_minutes
        )
    if source.fetch_strategy == "rss":
        return last_fetch_at < one_hour_ago
    return last_fetch_at < today_start


async def _schedule_fetch_async() -> dict[str, Any]:
    """
    Async implementation of scheduled fetch.

    Fetch frequency:
      - Per-source override: fetch_interval_minutes wins over everything
        (time-sensitive sources such as government policy pages)
      - RSS sources (default): checked every hour (last_fetch_at < 1h ago)
      - web_scrape sources (default): checked once per day (last_fetch_at < today_start)
      - Never-fetched sources: always included
      - Suspended sources: included for cooldown retry

    The SQL WHERE is a coarse superset of all cadence branches; the exact
    per-source decision is made in ``_source_fetch_due`` (interval
    arithmetic is not portable across PostgreSQL / SQLite).
    """
    async with get_db_context() as db:
        now = utcnow_naive()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        one_hour_ago = now - timedelta(hours=1)

        # 0) 回收僵尸任务行，并收集仍在进行中的信源（去重锚点）
        reaped = await _reap_stale_fetch_tasks(db)
        if reaped:
            logger.warning(f"Reaped {reaped} stale fetch task rows")
            # reap 立即落库：与后续锚点创建共享同一事务时，调度流程任何
            # 一步异常回滚都会连坐——实测僵尸行曾因此多挂 10+ 小时才被收。
            await db.commit()
        busy = await _open_task_source_ids(db)

        # 覆盖节奏的 SQL 粗筛下界：全库最小覆盖值（NULL 不参与，缺省 60）。
        # 逐源精确判定在 Python 侧 _source_fetch_due 完成。
        min_override = (
            await db.execute(select(func.min(Source.fetch_interval_minutes)))
        ).scalar()
        coarse_minutes = min_override if min_override is not None else 60

        query = select(Source).where(
            and_(
                Source.is_active,
                _crawlable_filter(),
                or_(
                    # Suspended sources retrying after cooldown
                    Source.status == "suspended",
                    # Never fetched yet
                    Source.last_fetch_at.is_(None),
                    # Default RSS: hourly check
                    and_(
                        Source.fetch_strategy == "rss",
                        Source.last_fetch_at < one_hour_ago,
                    ),
                    # Default web_scrape / others: daily check
                    and_(
                        Source.fetch_strategy != "rss",
                        Source.last_fetch_at < today_start,
                    ),
                    # Override cadence: coarse superset, refined per source below
                    and_(
                        Source.fetch_interval_minutes.isnot(None),
                        Source.last_fetch_at < now - timedelta(minutes=coarse_minutes),
                    ),
                ),
            )
        )

        result = await db.execute(query)
        candidates = result.scalars().all()

        # 已排队/执行中的信源不再重复入队 —— 这是队列自我放大的闸门
        due = [s for s in candidates if s.id not in busy]
        skipped_queued = len(candidates) - len(due)

        # 质量门槛：评估判为低质（quality_score < 阈值）的源不再消耗抓取/
        # 评分/翻译预算。NULL（未评估）不拦 —— 新源先给机会。
        # 背景：AI企业应用域 1315 个 active 源里 698 个评 0 分（聊天挂件
        # 页/充值页/搜索页），曾以每天 200+ 篇的速度产出无关内容。
        min_quality = settings.source_min_quality_score
        if min_quality > 0:
            before = len(due)
            due = [
                s
                for s in due
                if s.quality_score is None or s.quality_score >= min_quality
            ]
            skipped_low_quality = before - len(due)
            if skipped_low_quality:
                logger.info(
                    f"Skipped {skipped_low_quality} low-quality sources "
                    f"(quality_score < {min_quality})"
                )
        else:
            skipped_low_quality = 0

        sources = [
            s
            for s in due
            if _source_fetch_due(
                s, now=now, one_hour_ago=one_hour_ago, today_start=today_start
            )
        ]
        skipped_not_due = len(due) - len(sources)

        if not sources:
            return {
                "success": True,
                "sources_queued": 0,
                "skipped_already_queued": skipped_queued,
                "skipped_not_due": skipped_not_due,
                "skipped_low_quality": skipped_low_quality,
                "message": (
                    f"All {skipped_queued} due sources are already queued or running"
                    if skipped_queued
                    else "No sources ready for fetching"
                ),
            }

        rss_count = sum(1 for s in sources if s.fetch_strategy == "rss")
        scrape_count = len(sources) - rss_count
        override_count = sum(
            1 for s in sources if s.fetch_interval_minutes is not None
        )
        logger.info(
            f"Scheduling fetch for {len(sources)} sources "
            f"(rss={rss_count}, web_scrape={scrape_count}, "
            f"interval_override={override_count}, "
            f"skipped_already_queued={skipped_queued}, "
            f"skipped_not_due={skipped_not_due}, "
            f"skipped_low_quality={skipped_low_quality})"
        )

        # Dispatch fetch tasks —— 先落 pending 锚点行，再入队
        queued = 0
        for source in sources:
            task_row_id = await _create_pending_fetch_task(db, source)
            try:
                fetch_source_task.delay(source.id)
            except Exception as exc:
                # 入队失败：把锚点行标记为失败，否则该信源会被误判为"已在队列"
                await _mark_fetch_task_failed(db, task_row_id, f"enqueue failed: {exc}")
                logger.error(f"Failed to enqueue fetch for source {source.id}: {exc}")
                continue
            queued += 1

        return {
            "success": True,
            "sources_queued": queued,
            "skipped_already_queued": skipped_queued,
            "skipped_not_due": skipped_not_due,
            "skipped_low_quality": skipped_low_quality,
            "message": f"Queued {queued} sources for fetching",
        }


@celery_app.task(name="app.tasks.fetch_tasks.backfill_published_dates_task")
def backfill_published_dates_task(limit: int | None = None) -> dict[str, Any]:
    """给缺发布日期的存量文章补日期（重抓一次正文页，只取日期）。

    背景
    ----
    web_scrape 来源的文章有 **78%** 缺 ``published_at``（实测全库 7014 篇里
    5448 篇），RSS 来源几乎不缺。原因：网页正文页的日期元数据五花八门
    （pubdate / PubDate / DC.date / <time> / 标题下方文本），而旧版只认
    ``article:published_time`` 一个。

    提取逻辑已修好（``content_fetcher/parsers/article_parser.py``），但存量
    文章不会被重新抓取，所以要专门补。

    为什么不用重跑抓取
    ----------------
    重跑抓取会重新入库、重新评分、重新生成 embedding —— 代价远大于"补一个
    日期"。这个任务只抓一次正文页，把日期抽出来写回。

    「已尝试」标记
    -------------
    取不到日期的文章会让候选查询永远命中它们（``published_at IS NULL`` 且
    按 id 排序 → 同一批队头文章每小时被重抓一次，实测连续 9 小时 0/100，
    后面几千篇永远轮不到）。所以每篇文章**无论成功失败**都写
    ``published_at_checked_at``，并在 ``published_date_backfill_retry_days``
    天后才允许重试。

    Args:
        limit: 本轮最多处理多少篇（None = 用配置里的批量大小）

    Returns:
        {"success": bool, "filled": int, "still_missing": int, ...}
    """
    if limit is None:
        limit = settings.published_date_backfill_batch_size
    try:
        return asyncio.run(_backfill_published_dates_async(limit))
    except Exception as e:
        logger.error(f"Error in backfill_published_dates_task: {e}", exc_info=True)
        return {"success": False, "error": str(e), "filled": 0, "still_missing": 0}


async def _backfill_published_dates_async(limit: int) -> dict[str, Any]:
    """回填发布日期的异步实现。"""
    import httpx
    from sqlalchemy import text as sql_text

    from app.core.http_headers import browser_headers
    from app.services.content_fetcher.parsers.article_parser import ArticleParser

    if limit <= 0:
        return {
            "success": True,
            "processed": 0,
            "filled": 0,
            "still_missing": 0,
            "message": "Nothing to do (limit <= 0)",
        }

    retry_days = settings.published_date_backfill_retry_days
    max_seconds = settings.published_date_backfill_max_seconds
    timeout = settings.published_date_backfill_timeout
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=retry_days)

    # 候选 = 缺日期 且 (没试过 或 上次试过已超过重试窗口)。
    #
    # 排序把「没试过的」排在最前（PG 默认 NULLS LAST，必须显式反着排），
    # 其次是最久没试过的 —— 保证每轮都在往前推进，而不是在队头原地打转。
    pick_sql = """
        SELECT a.id, a.url
        FROM articles a
        JOIN sources s ON s.id = a.source_id
        WHERE a.published_at IS NULL
          AND a.is_deleted = false
          AND a.is_duplicate = false
          AND a.url IS NOT NULL
          AND s.fetch_strategy = 'web_scrape'
          AND (
                a.published_at_checked_at IS NULL
                OR a.published_at_checked_at < :cutoff
              )
        ORDER BY (a.published_at_checked_at IS NOT NULL) ASC,
                 a.published_at_checked_at ASC,
                 a.id ASC
        LIMIT :limit
    """
    remaining_sql = """
        SELECT count(*)
        FROM articles a
        JOIN sources s ON s.id = a.source_id
        WHERE a.published_at IS NULL
          AND a.is_deleted = false
          AND a.is_duplicate = false
          AND a.url IS NOT NULL
          AND s.fetch_strategy = 'web_scrape'
          AND (
                a.published_at_checked_at IS NULL
                OR a.published_at_checked_at < :cutoff
              )
    """

    async with get_db_context() as db:
        rows = (
            await db.execute(sql_text(pick_sql), {"limit": limit, "cutoff": cutoff})
        ).all()
        remaining = (await db.execute(sql_text(remaining_sql), {"cutoff": cutoff})).scalar()

    if not rows:
        return {
            "success": True,
            "processed": 0,
            "filled": 0,
            "still_missing": 0,
            "remaining": int(remaining or 0),
            "message": "No articles waiting for a published_at backfill",
        }

    parser = ArticleParser()
    headers = browser_headers({"User-Agent": WebWorker.DEFAULT_USER_AGENT})
    filled = 0
    still_missing = 0
    processed = 0
    budget_hit = False
    started = time.monotonic()
    checked_at = datetime.now(UTC).replace(tzinfo=None)

    async with httpx.AsyncClient(
        timeout=timeout, headers=headers, follow_redirects=True
    ) as client:
        for aid, url in rows:
            # 单轮有墙钟预算：这个任务和调度/清理任务共用 default 队列，
            # 不能因为一批死链把 worker 占满。
            if time.monotonic() - started >= max_seconds:
                budget_hit = True
                logger.info(
                    f"Backfill hit the {max_seconds}s budget after {processed} articles"
                )
                break

            published = None
            try:
                resp = await client.get(url)
                if resp.status_code < 400:
                    r = resp
                    if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
                        # 【真 bug 修复】httpx.Response 没有 requests 的
                        # apparent_encoding（chardet 探测），原写法运行时必抛
                        # AttributeError、被 except 吞掉，整篇文章被当成
                        # "抓取失败"跳过。等价回落：清空声明的字符集（设为
                        # 空串，httpx 的 .text 按 ``encoding or "utf-8"``
                        # 解码），可正确解码常见的"声明 latin-1 实为 utf-8"
                        # 页面。
                        r.encoding = ""
                    published = parser.extract_metadata(r.text, url).get("published_at")
            except Exception as exc:
                logger.debug(f"Backfill fetch failed for article {aid}: {exc}")

            # 成功失败都落「已尝试」标记 —— 这正是原来空转的根因。
            #
            # 时间戳在 Python 侧算好再传参（不用 now() / AT TIME ZONE）：一是
            # published_at_checked_at 要跟 published_at / fetched_at 一样是
            # naive UTC，直接写 now() 会按会话时区转换（Asia/Shanghai 实例
            # 上偏 8 小时）；二是这套 SQL 也要能在 SQLite 测试库里跑。
            async with get_db_context() as db:
                await db.execute(
                    sql_text(
                        "UPDATE articles "
                        "SET published_at = COALESCE(:p, published_at), "
                        "    published_at_checked_at = :checked_at, "
                        "    updated_at = :updated_at "
                        "WHERE id = :id"
                    ),
                    {
                        "p": published,
                        "checked_at": checked_at,
                        "updated_at": checked_at,
                        "id": aid,
                    },
                )
                await db.commit()

            processed += 1
            if published is None:
                still_missing += 1
            else:
                filled += 1

    logger.info(
        f"Backfilled published_at for {filled}/{processed} articles "
        f"({still_missing} without a date, budget_hit={budget_hit})"
    )
    return {
        "success": True,
        "processed": processed,
        "filled": filled,
        "still_missing": still_missing,
        "budget_hit": budget_hit,
        "remaining": max(int(remaining or 0) - processed, 0),
    }


@celery_app.task(name="app.tasks.fetch_tasks.cleanup_old_articles")
def cleanup_old_articles(days: int = 90) -> dict[str, Any]:
    """
    Clean up old articles to manage storage.

    Args:
        days: Age threshold in days for deletion

    Returns:
        Dictionary with cleanup results
    """
    try:
        from app.tasks.celery_app import mark_daily_task_started

        mark_daily_task_started("cleanup-old-articles")
        return asyncio.run(_cleanup_old_articles_async(days))
    except Exception as e:
        logger.error(f"Error in cleanup_old_articles: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "articles_deleted": 0,
        }


async def _cleanup_old_articles_async(days: int) -> dict[str, Any]:
    """
    Async implementation of old article cleanup.

    Args:
        days: Age threshold in days

    Returns:
        Dictionary with cleanup results
    """
    from datetime import timedelta

    from sqlalchemy import delete

    cutoff = utcnow_naive() - timedelta(days=days)

    # An article is reclaimable once it reached a terminal state of its
    # pipeline:
    #   completed       -- fully scored, kept for the retention window only;
    #   stage1_completed-- stage 1 ran but stage 2 never did. These used to be
    #                      unreachable by the cleanup (it only matched
    #                      'completed'), so they accumulated forever -- 5,335
    #                      rows sat there with a p1 score and no final score,
    #                      outside the reach of any retention policy;
    #   fetch_error     -- the fetch permanently failed.
    # Still preserved: 'pending' articles (the pipeline may still pick them
    # up) and duplicates (they are the duplicate_of target of other rows and
    # form the dedup audit trail).
    reclaimable_statuses = ("completed", "stage1_completed", "fetch_error")

    async with get_db_context() as db:
        # Delete old articles that are not duplicates
        stmt = delete(Article).where(
            and_(
                Article.fetched_at < cutoff,
                Article.is_duplicate.is_not(True),
                Article.processing_status.in_(reclaimable_statuses),
            )
        )

        result = await db.execute(stmt)
        # DELETE 语句的 execute 返回 CursorResult（Result 基类没有 rowcount），
        # cast 仅为类型收窄，运行时对象本来就是 CursorResult。
        deleted_count = cast("CursorResult[Any]", result).rowcount

        await db.commit()

        logger.info(f"Cleaned up {deleted_count} old articles older than {days} days")

        return {
            "success": True,
            "articles_deleted": deleted_count,
            "days_threshold": days,
            "reclaimable_statuses": list(reclaimable_statuses),
        }


@celery_app.task(name="app.tasks.fetch_tasks.recent_fetch_task")
def recent_fetch_task(hours: int = 24) -> dict[str, Any]:
    """
    Fetch from sources that were recently updated.

    Args:
        hours: Hours threshold for recent updates

    Returns:
        Dictionary with fetch results
    """
    try:
        return asyncio.run(_recent_fetch_async(hours))
    except Exception as e:
        logger.error(f"Error in recent_fetch_task: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "sources_queued": 0,
        }


async def _recent_fetch_async(hours: int) -> dict[str, Any]:
    """
    Async implementation of recent sources fetch.

    Args:
        hours: Hours threshold

    Returns:
        Dictionary with fetch results
    """
    from datetime import timedelta

    cutoff = utcnow_naive() - timedelta(hours=hours)

    async with get_db_context() as db:
        # 已在队列/执行中的信源不再重复入队
        busy = await _open_task_source_ids(db)

        # Get sources with recent successful crawls
        query = select(Source).where(
            and_(
                Source.is_active,
                Source.status == "active",
                Source.last_crawl_at >= cutoff,
                Source.consecutive_failures < 3,
            )
        ).order_by(Source.quality_score.desc())

        result = await db.execute(query)
        candidates = result.scalars().all()
        sources = [s for s in candidates if s.id not in busy]

        if not sources:
            return {
                "success": True,
                "sources_queued": 0,
                "message": f"No sources with recent activity in {hours} hours",
            }

        logger.info(f"Scheduling recent fetch for {len(sources)} sources")

        # Dispatch fetch tasks —— 先落 pending 锚点行，再入队
        selected = sources[:50]  # Limit to 50 most recent
        queued = 0
        for source in selected:
            task_row_id = await _create_pending_fetch_task(db, source)
            try:
                fetch_source_task.delay(source.id)
            except Exception as exc:
                await _mark_fetch_task_failed(db, task_row_id, f"enqueue failed: {exc}")
                logger.error(f"Failed to enqueue recent fetch for source {source.id}: {exc}")
                continue
            queued += 1

        return {
            "success": True,
            "sources_queued": queued,
            "message": f"Queued {queued} recent sources for fetching",
        }


__all__ = [
    "fetch_source_task",
    "batch_fetch_task",
    "schedule_fetch_task",
    "cleanup_old_articles",
    "recent_fetch_task",
]
