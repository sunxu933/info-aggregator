"""
Celery application configuration and initialization.

Provides Celery app with async task support for:
- Content fetching from sources
- Source discovery and validation
- Quality scoring of articles
"""
import asyncio as _asyncio
import logging
from typing import TYPE_CHECKING, cast

import nest_asyncio

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from datetime import datetime
    from typing import Any, TypeVar

    from redis.asyncio import Redis

    _T = TypeVar("_T")

from app.core.redis_compat import apply_redis_resp2_compat

# Redis 5 兼容：redis-py 8 默认 RESP3 会向 Redis 5 发送 HELLO 3 被拒，
# 统一强制 RESP2（同步 + 异步连接池）。
apply_redis_resp2_compat()

# Allow nested event loops so celery tasks (which use asyncio.run())
# can run inside FastAPI's existing event loop when task_always_eager=True.
nest_asyncio.apply()

from celery import Celery
from celery.schedules import crontab

from app.core.config import settings
from app.db.base import engine as _db_engine
from app.tasks.celery_beat_patch import apply_beat_patch

# Replace Celery beat's shelve/dbm dependency with an in-memory shim.
# Required on Windows Python 3.13+ (no bundled dbm backend).  See
# celery_beat_patch.py for the full rationale.
apply_beat_patch()

# ---------------------------------------------------------------------------
# Monkey-patch asyncio.run() to dispose the SQLAlchemy async engine afterwards.
#
# Why: On Windows the default event loop is ProactorEventLoop, which nulls
# out its internal _proactor when the loop shuts down. SQLAlchemy's async
# engine is a module-level singleton whose connection pool keeps asyncpg
# connections bound to the dead loop. The NEXT asyncio.run() then triggers
# `self._loop._proactor.send(...)` where `self._loop` is NoneType → crash
# ('NoneType' object has no attribute 'send').
#
# Disposing the engine after every task forces the pool to rebuild
# connections bound to the new event loop. Safe because the worker runs
# --pool=solo (single-threaded serial execution), so no concurrent tasks
# share connections.
# ---------------------------------------------------------------------------
_orig_asyncio_run = _asyncio.run


def _safe_asyncio_run(
    coro: "Coroutine[Any, Any, _T]", *args: "Any", **kwargs: "Any"
) -> "_T":
    """asyncio.run 的包装：任务结束后释放 async engine（Windows 循环重建）。

    泛型签名与 asyncio.run 一致（多出的 *args/**kwargs 用于透传 debug 等
    参数），因此可以直接替换 ``asyncio.run``。
    """
    try:
        return _orig_asyncio_run(coro, *args, **kwargs)
    finally:
        try:
            _dispose_loop = _asyncio.new_event_loop()
            try:
                _dispose_loop.run_until_complete(_db_engine.dispose())
            finally:
                _dispose_loop.close()
        except Exception:
            pass  # Best-effort dispose; never mask the original error


# cast 仅为通过 mypy 对 ``asyncio.run`` 签名的检查：包装函数保留
# (*args, **kwargs) 转发（等价于 asyncio.run 的动态签名），运行时行为不变。
_asyncio.run = cast("Callable[..., Any]", _safe_asyncio_run)

# Redis key holding the UTC date on which the daily scoring workflow was
# started. Celery beat does NOT replay tasks it missed, so after a machine
# sleep or a crash every scheduled task in that window is lost for good.
# The beat reads this marker on startup and re-issues the daily workflow once
# if today has not run yet.
DAILY_WORKFLOW_MARKER_KEY = "scoring:daily_workflow:last_date"
DAILY_WORKFLOW_IDS_KEY = "scoring:daily_workflow:task_ids"
DAILY_WORKFLOW_STARTED_AT_KEY = "scoring:daily_workflow:started_at"
DAILY_WORKFLOW_ACTIVE_GRACE_SECONDS = 2 * 3600

# ---------------------------------------------------------------------------
# 维护任务的错峰补跑注册表
#
# 机器夜里关机（用户下班关机 8h+），排在凌晨的每日任务整段丢失且
# beat 不补跑。对策有两层：
#   1) 调度时刻全部挪到工作日白天（09:00-09:50 维护窗口，用户 08:40
#      左右开机后由 BootTrigger 看门狗拉起全栈）；
#   2) beat 启动时按 Redis 标记补跑错过的任务 —— 标记由任务成功完成后
#      写入（mark_daily_task_completed），入队或启动本身不代表完成。
#
# weekly 任务用 ISO 周做周期标识：周一错过 → 周二及以后开机补跑一次。
# ---------------------------------------------------------------------------
DAILY_TASK_MARKER_PREFIX = "beat:maintenance:"

# (调度名, 任务路径, 时, 分, 周期)；cadence: "daily" | "weekly"
MAINTENANCE_CATCHUP_TASKS: list[tuple[str, str, int, int, str]] = [
    (
        "evaluate-sources-daily",
        "app.tasks.discovery_tasks.evaluate_sources_task",
        9,
        10,
        "daily",
    ),
    (
        "cleanup-discoveries",
        "app.tasks.discovery_tasks.cleanup_discoveries_task",
        9,
        20,
        "weekly",
    ),
    (
        "cleanup-old-articles",
        "app.tasks.fetch_tasks.cleanup_old_articles",
        9,
        30,
        "weekly",
    ),
    (
        "monitor-cleanup-daily",
        "app.tasks.monitor_tasks.cleanup_snapshots",
        9,
        40,
        "daily",
    ),
    (
        "cleanup-old-top20",
        "app.tasks.scoring_tasks.cleanup_old_top20",
        9,
        50,
        "weekly",
    ),
]

_MARKER_TTL_SECONDS = 14 * 24 * 3600  # 覆盖一周以上，weekly 标记也不会提前过期


def daily_task_marker_key(schedule_name: str) -> str:
    """维护任务周期标记的 Redis key。"""
    return f"{DAILY_TASK_MARKER_PREFIX}{schedule_name}:last_period"


def _now_beat_tz() -> "datetime":
    """beat 的调度时区（Asia/Shanghai）下的当前时刻。"""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("Asia/Shanghai"))


def _maintenance_period_id(now: "datetime", cadence: str) -> str:
    """周期标识：daily 用日期，weekly 用 ISO 年-周。"""
    iso = now.isocalendar()
    if cadence == "weekly":
        return f"{iso[0]}-W{iso[1]:02d}"
    return now.strftime("%Y-%m-%d")


def _scheduled_time_passed(now: "datetime", hour: int, minute: int, cadence: str) -> bool:
    """当前时刻是否已过本周期的调度时刻（补跑只补「已错过」的）。

    weekly 任务调度在周一：周一调度时刻之前开机不补（等正常调度），
    之后任何时刻（含周二以后）开机都补。
    """
    from datetime import timedelta

    if cadence == "weekly":
        monday = now - timedelta(days=now.weekday())
        scheduled = monday.replace(hour=hour, minute=minute, second=0, microsecond=0)
    else:
        scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return now >= scheduled


def mark_daily_task_completed(schedule_name: str) -> None:
    """维护任务成功后写完成标记；排队或启动本身不算完成。"""
    try:
        import asyncio as _asyncio_local

        async def _set() -> None:
            from app.db.redis import get_redis

            redis = await get_redis()
            for name, _path, _h, _m, cadence in MAINTENANCE_CATCHUP_TASKS:
                if name == schedule_name:
                    await redis.set(
                        daily_task_marker_key(schedule_name),
                        _maintenance_period_id(_now_beat_tz(), cadence),
                        ex=_MARKER_TTL_SECONDS,
                    )
                    return

        _asyncio_local.run(_set())
    except Exception as exc:  # noqa: BLE001 - 标记失败不应阻断任务
        logger.warning(f"Could not mark '{schedule_name}' as started: {exc}")


async def _catch_up_missed_maintenance_tasks(app: Celery, redis: "Redis") -> list[str]:
    """补发本周期错过的维护任务，返回补发的调度名列表。"""
    reissued: list[str] = []
    now = _now_beat_tz()
    for schedule_name, task_path, hour, minute, cadence in MAINTENANCE_CATCHUP_TASKS:
        marker = await redis.get(daily_task_marker_key(schedule_name))
        if marker == _maintenance_period_id(now, cadence):
            continue  # 本周期已跑过（正常调度或补跑）
        if not _scheduled_time_passed(now, hour, minute, cadence):
            continue  # 调度时刻未到，等正常调度
        app.send_task(task_path)
        # 完成标记只能由任务成功后写入；broker 入队不代表执行完成。
        reissued.append(schedule_name)
    return reissued


# Create Celery application
celery_app = Celery(
    "info_aggregator",
    broker=settings.celery_broker_url,
    backend=None if settings.celery_always_eager else settings.celery_result_backend,
    include=[
        "app.tasks.fetch_tasks",
        "app.tasks.discovery_tasks",
        "app.tasks.scoring_tasks",
        "app.tasks.embedding_tasks",
        "app.tasks.monitor_tasks",
        "app.tasks.translation_tasks",
        "app.tasks.policy_tasks",
    ],
)

# Configure Celery
celery_app.conf.update(
    # Serialization
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    # Time settings
    timezone="Asia/Shanghai",
    enable_utc=True,
    # Broker reconnect: WSL2 localhost forwarding to redis drops
    # momentarily when the distro idles; celery's default 20-retry limit
    # exhausts during the blip and beat raises SchedulingError. Unlimited
    # retries let beat/worker survive transient connection loss.
    broker_connection_retry_on_startup=True,
    broker_connection_max_retries=None,
    # Publish failures must surface quickly (triggers return 503 fast).
    # With retry enabled, kombu retries the connect for minutes against an
    # unreachable broker, hanging API trigger endpoints.
    task_publish_retry=False,
    # Fail broker connections fast so task-trigger endpoints return 503
    # quickly instead of blocking on long OS-level connect timeouts.
    broker_transport_options={
        "socket_connect_timeout": 2,
        "socket_timeout": 10,
        # WSL2 localhost forwarding can stall a read for a few seconds;
        # retry timed-out transport ops instead of failing the channel.
        "retry_on_timeout": True,
    },
    # Task tracking
    task_track_started=True,
    task_time_limit=30 * 60,  # 30 minutes
    task_soft_time_limit=25 * 60,  # 25 minutes
    # Worker settings
    worker_prefetch_multiplier=4,
    worker_max_tasks_per_child=1000,
    worker_concurrency=4,
    # Result settings
    result_expires=3600,  # 1 hour
    result_compression="gzip",
    # Task routing (optional)
    task_routes={
        "app.tasks.fetch_tasks.*": {"queue": "fetch"},
        "app.tasks.discovery_tasks.*": {"queue": "discovery"},
        "app.tasks.scoring_tasks.*": {"queue": "scoring"},
    },
    # Rate limiting
    task_annotations={
        "app.tasks.fetch_tasks.fetch_source_task": {
            "rate_limit": "10/m",  # Max 10 fetches per minute
        },
    },
    # Execution mode (configurable via CELERY_ALWAYS_EAGER env var)
    # - eager=True  → tasks run in the calling process (dev mode, no worker needed)
    # - eager=False → tasks go through Redis broker and are consumed by worker
    #                 (required for Celery beat scheduled tasks to actually execute)
    task_always_eager=settings.celery_always_eager,
    eager_propagates=settings.celery_eager_propagates,
)

# Configure Celery Beat schedule
if settings.celery_beat_schedule_enabled:
    from celery.schedules import crontab

    celery_app.conf.beat_schedule = {
        # Source discovery - every N hours (settings.source_discovery_interval_hours)
        "discover-sources-daily": {
            "task": "app.tasks.discovery_tasks.discover_sources_task",
            "schedule": crontab(
                hour=f"*/{settings.source_discovery_interval_hours}", minute=0
            ),
            "options": {"queue": "discovery"},
        },
        # Validate discoveries - every 2 hours
        "validate-discoveries": {
            "task": "app.tasks.discovery_tasks.validate_sources_task",
            "schedule": crontab(hour="*/2", minute=15),
            "options": {"queue": "discovery"},
        },
        # Content fetching - every N minutes (settings.content_fetch_interval_minutes)
        # NOTE: this runs on the "default" queue, NOT "fetch".
        # The scheduler used to share the queue with the work it creates, so
        # every tick landed *behind* thousands of pending fetch tasks and the
        # scheduler was starved (it only ran once the backlog drained). The
        # "default" queue is served round-robin by the same worker, so the
        # scheduler stays responsive regardless of the fetch backlog depth.
        "fetch-content-hourly": {
            "task": "app.tasks.fetch_tasks.schedule_fetch_task",
            "schedule": crontab(minute=f"*/{settings.content_fetch_interval_minutes}"),
            "options": {"queue": "default"},
        },
        # Quality scoring - every N minutes (settings.quality_score_interval_minutes)
        "score-quality-items": {
            "task": "app.tasks.scoring_tasks.score_stage1_task",
            "schedule": crontab(minute=f"*/{settings.quality_score_interval_minutes}"),
            "options": {"queue": "scoring"},
        },
        # Source evaluation - daily at 9:10 AM
        #
        # 时刻必须在白天（09:00-09:50 维护窗口）：机器夜里关机 8h+，
        # 凌晨调度的任务整段丢失且 beat 不补跑。错过由 beat_init 的
        # 补跑机制兜底（见 MAINTENANCE_CATCHUP_TASKS）。
        "evaluate-sources-daily": {
            "task": "app.tasks.discovery_tasks.evaluate_sources_task",
            "schedule": crontab(hour=9, minute=10),
            "options": {"queue": "discovery"},
        },
        # Promote validated sources - every 4 hours
        "promote-sources": {
            "task": "app.tasks.discovery_tasks.promote_sources_task",
            "schedule": crontab(hour="*/4", minute=30),
            "options": {"queue": "discovery"},
        },
        # Cleanup old discoveries - weekly on Monday at 9:20 AM
        # （周一工作日开机，比周日命中率高；夜里 3 点的旧时刻从未执行过）
        "cleanup-discoveries": {
            "task": "app.tasks.discovery_tasks.cleanup_discoveries_task",
            "schedule": crontab(hour=9, minute=20, day_of_week=1),
            "options": {"queue": "discovery"},
        },
        # Cleanup old articles - weekly on Monday at 9:30 AM
        # Same reason as fetch-content-hourly: a maintenance task must not
        # queue behind the work it maintains.
        "cleanup-old-articles": {
            "task": "app.tasks.fetch_tasks.cleanup_old_articles",
            "schedule": crontab(hour=9, minute=30, day_of_week=1),
            "options": {"queue": "default"},
        },
        # 信源贡献评估 - 每周一 9:40。信源池只进不出曾让 COINOTAG 这类
        # 30 天 331 篇/0 篇对题/0 次上榜的源持续白抓; 停用条件含"上过榜豁免",
        # 不会误杀对题率低但有用的一手政府源 (见 contribution.py 模块注释)。
        "suspend-ineffective-sources": {
            "task": "app.tasks.source_contribution_tasks.suspend_ineffective_sources_task",
            "schedule": crontab(hour=9, minute=40, day_of_week=1),
            "options": {"queue": "default"},
        },
        # Backfill published_at for stored articles.
        # 78% of web_scrape articles were stored without a publication date
        # (the old extractor only knew article:published_time). The extractor
        # is fixed now, but stored articles are never re-fetched, so they keep
        # their empty date. This task re-fetches only the article page and
        # writes the date back — no re-ingest, no re-scoring.
        "backfill-published-dates": {
            "task": "app.tasks.fetch_tasks.backfill_published_dates_task",
            "schedule": crontab(minute=20),
            # 任务参数放**顶层 kwargs** —— 放进 options 里会报
            # "Task.apply_async() got multiple values for argument 'kwargs'"，
            # 任务根本不会被派发。
            "kwargs": {"limit": settings.published_date_backfill_batch_size},
            "options": {"queue": "default"},
        },
        # Extract structured policy fields (issuer / region / document number /
        # document type / effective date) for the policy domain.
        #
        # Rule-based, so it costs no LLM quota — but it reads the article body,
        # which is why it runs on its own schedule instead of inline.
        "extract-policy-fields": {
            "task": "app.tasks.policy_tasks.extract_policy_fields_task",
            "schedule": crontab(minute=50),
            # kwargs 必须在顶层（见 backfill-published-dates 的说明）
            "kwargs": {"domain_id": 23, "limit": 200},
            "options": {"queue": "default"},
        },
        # Auto-translate non-Chinese articles into Chinese.
        # 18.7% of the corpus is English-source (1514 articles with
        # language='en'); Chinese readers should not have to read English
        # titles. Translation has its own daily budget so it cannot starve
        # the scoring quota.
        "translate-pending-articles": {
            "task": "app.tasks.translation_tasks.translate_pending_articles_task",
            "schedule": crontab(minute=40),
            # kwargs 必须在顶层（见 backfill-published-dates 的说明）
            "kwargs": {"limit": settings.translation_batch_size},
            "options": {"queue": "scoring"},
        },
        # Batch-translate article CONTENT (full body) into Chinese.
        # Runs right after the title/excerpt pass so freshly fetched English
        # articles get their body translated before readers open them; the
        # on-demand per-article endpoint (POST /mp/article/{id}/translate)
        # remains as the instant fallback.
        "translate-content-batch": {
            "task": "app.tasks.translation_tasks.translate_content_batch_task",
            "schedule": crontab(minute=55, hour="*/3"),
            "kwargs": {"limit": 60},
            "options": {"queue": "scoring"},
        },
        # Stage 2 scoring - every 2 hours
        "score-stage2-hourly": {
            "task": "app.tasks.scoring_tasks.score_stage2_task",
            "schedule": crontab(minute=30, hour="*/2"),
            "options": {"queue": "scoring"},
        },
        # Score aggregation - every 2 hours
        "aggregate-scores-hourly": {
            "task": "app.tasks.scoring_tasks.aggregate_scores_task",
            "schedule": crontab(minute=45, hour="*/2"),
            "options": {"queue": "scoring"},
        },
        # Generate Top20 - daily at 1 AM
        #
        # 刻意保留在凌晨：该时刻落在夜间关机窗口内、经常不跑，但功能已被
        # batch-daily-workflow 的 chain 第 6 步（09:00 + beat_init 补跑）覆盖；
        # 挪到白天反而会与它重复生成。深夜开机时它作为当日最早的基线刷新。
        "generate-top20-daily": {
            "task": "app.tasks.scoring_tasks.generate_top20_task",
            "schedule": crontab(hour=1, minute=0),
            "options": {"queue": "scoring"},
        },
        # Fast-track Top20 refresh for time-sensitive domains
        # (e.g. the real-estate policy domain). The daily Top20 job above
        # would leave a freshly crawled policy out of the ranking until the
        # next 01:00 run. Domains listed in TOP20_FAST_TRACK_DOMAIN_IDS get
        # their final scores re-aggregated and Top20 re-ranked on this
        # faster cadence. No-op when the setting is empty.
        "generate-top20-fast-track": {
            "task": "app.tasks.scoring_tasks.refresh_fast_track_top20_task",
            "schedule": crontab(minute=f"*/{settings.top20_fast_track_interval_minutes}"),
            "options": {"queue": "scoring"},
        },
        # Batch daily workflow - daily at 9:00 AM
        # （凌晨 3 点的旧时刻在夜间关机窗口内；beat_init 的
        # _catch_up_missed_daily_workflow 仍作为错过兜底）
        "batch-daily-workflow": {
            "task": "app.tasks.scoring_tasks.batch_daily_workflow",
            "schedule": crontab(hour=9, minute=0),
            "options": {"queue": "scoring"},
        },
        # Cleanup old Top20 - weekly on Monday at 9:50 AM
        "cleanup-old-top20": {
            "task": "app.tasks.scoring_tasks.cleanup_old_top20",
            "schedule": crontab(hour=9, minute=50, day_of_week=1),
            "options": {"queue": "scoring"},
        },
        # Aggregate feedback - every 6 hours (after scoring rounds)
        "aggregate-feedback-daily": {
            "task": "app.tasks.scoring_tasks.aggregate_feedback_task",
            "schedule": crontab(minute=45, hour="*/6"),
            "options": {"queue": "scoring"},
        },
        # Platform monitoring - every 5 minutes (infra + freshness + external)
        "platform-monitor-5min": {
            "task": "app.tasks.monitor_tasks.run_monitoring",
            "schedule": crontab(minute="*/5"),
            "options": {"queue": "default"},
        },
        # Prune old monitoring snapshots daily at 09:40 (keep 7 days)
        #
        # kwargs 必须在顶层——放进 options 里 beat 每次派发都抛
        # "got multiple values for argument 'kwargs'"，任务从未跑过
        # （该坑与 monitor-cleanup 的凌晨时刻叠加，使快照清理长期缺席）。
        "monitor-cleanup-daily": {
            "task": "app.tasks.monitor_tasks.cleanup_snapshots",
            "schedule": crontab(hour=9, minute=40),
            "kwargs": {"keep_days": 7},
            "options": {"queue": "default"},
        },
    }


async def _daily_workflow_succeeded(app: Celery, redis: "Redis") -> bool:
    """Check every dispatched parent and its final chain result."""
    import json

    from celery.result import AsyncResult

    raw = await redis.get(DAILY_WORKFLOW_IDS_KEY)
    if not raw:
        return False
    try:
        task_ids = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return False
    if not task_ids:
        return False

    for task_id in task_ids:
        parent = AsyncResult(task_id, app=app)
        if parent.status != "SUCCESS" or not isinstance(parent.result, dict):
            return False
        if not parent.result.get("success") or not parent.result.get("workflow_id"):
            return False
        final = AsyncResult(parent.result["workflow_id"], app=app)
        if final.status != "SUCCESS":
            return False
        if not isinstance(final.result, dict) or not final.result.get("success"):
            return False
    return True


async def _daily_workflow_has_active_tasks(app: Celery, redis: "Redis") -> bool:
    """Return whether any parent or final chain is still waiting/running/retrying."""
    import json

    from celery.result import AsyncResult

    raw = await redis.get(DAILY_WORKFLOW_IDS_KEY)
    if not raw:
        return False
    try:
        task_ids = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return False
    active_states = {"PENDING", "RECEIVED", "STARTED", "RETRY"}
    for task_id in task_ids:
        parent = AsyncResult(task_id, app=app)
        if parent.status in active_states:
            return True
        if isinstance(parent.result, dict) and parent.result.get("workflow_id"):
            final = AsyncResult(parent.result["workflow_id"], app=app)
            if final.status in active_states:
                return True
    return False


async def _catch_up_if_needed(app: Celery, redis: "Redis") -> bool:
    """Reissue only when today's workflow has not verifiably succeeded."""
    import time
    from datetime import UTC, datetime

    today = datetime.now(UTC).strftime("%Y-%m-%d")
    last = await redis.get(DAILY_WORKFLOW_MARKER_KEY)
    if last == today and await _daily_workflow_succeeded(app, redis):
        return False

    if last == today:
        started_at = float(await redis.get(DAILY_WORKFLOW_STARTED_AT_KEY) or 0)
        if (
            await _daily_workflow_has_active_tasks(app, redis)
            and time.time() - started_at < DAILY_WORKFLOW_ACTIVE_GRACE_SECONDS
        ):
            return False

    app.send_task("app.tasks.scoring_tasks.batch_daily_workflow")
    await redis.set(DAILY_WORKFLOW_STARTED_AT_KEY, str(time.time()), ex=72 * 3600)
    await redis.delete(DAILY_WORKFLOW_IDS_KEY)
    return True


def _catch_up_missed_daily_workflow() -> None:
    """beat 启动后补跑当日的每日评分流水线。

    Celery beat **不补跑**它错过的任务。实测 2026-10-31 22:05 → 11-01 09:09
    这 11 小时里 beat 停了(机器睡眠), 期间丢掉了 5 次 stage2、1 次 Top20
    生成、1 次每日工作流 —— Top20 因此停在 10-31, 当天的 LLM 配额一次都
    没被用掉。

    补跑一次每日工作流就够: stage1/stage2/aggregate 都是按当前状态幂等的
    ("取目标日还没精排的前 N 篇"), 不需要把错过的每一次 tick 都重放。
    LLM 日预算也会兜住重复触发, 不会超支。

    用 Redis 里的日期标记去重: 今天已经跑过就不再补跑(否则一天内多次
    重启 beat 会反复触发)。

    同一线程顺带补跑错过的维护任务(evaluate/cleanup 等, 见
    MAINTENANCE_CATCHUP_TASKS)——它们全部幂等, 补跑一次无副作用。
    """
    import asyncio
    import threading
    import time

    app = celery_app

    def _worker() -> None:
        # 等 worker 就绪再发, 避免 beat 先于 worker 起来时消息落空
        time.sleep(120)
        try:
            async def _run() -> tuple[bool, list[str]]:
                from app.db.redis import get_redis

                redis = await get_redis()
                sent = await _catch_up_if_needed(app, redis)
                reissued = await _catch_up_missed_maintenance_tasks(app, redis)
                return sent, reissued

            sent, reissued = asyncio.run(_run())
            if sent:
                logger.info(
                    "beat restarted and today's daily scoring workflow had not run — "
                    "re-issued it to cover the missed window"
                )
            if reissued:
                logger.info(f"beat re-issued missed maintenance tasks: {reissued}")
        except Exception as exc:  # noqa: BLE001 - never block beat startup
            logger.warning(f"Could not catch up the missed daily workflow: {exc}")

    threading.Thread(
        target=_worker, daemon=True, name="daily-workflow-catchup"
    ).start()


try:
    from celery.signals import beat_init

    @beat_init.connect
    def _on_beat_init(sender: "Any" = None, **kwargs: "Any") -> None:  # pragma: no cover - signal handler
        _catch_up_missed_daily_workflow()
except ImportError:  # pragma: no cover - celery always provides it
    pass
