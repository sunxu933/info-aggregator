"""
Celery application configuration and initialization.

Provides Celery app with async task support for:
- Content fetching from sources
- Source discovery and validation
- Quality scoring of articles
"""
import asyncio as _asyncio

import nest_asyncio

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


def _safe_asyncio_run(coro, *args, **kwargs):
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


_asyncio.run = _safe_asyncio_run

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
        # Source evaluation - daily at 2 AM
        "evaluate-sources-daily": {
            "task": "app.tasks.discovery_tasks.evaluate_sources_task",
            "schedule": crontab(hour=2, minute=0),
            "options": {"queue": "discovery"},
        },
        # Promote validated sources - every 4 hours
        "promote-sources": {
            "task": "app.tasks.discovery_tasks.promote_sources_task",
            "schedule": crontab(hour="*/4", minute=30),
            "options": {"queue": "discovery"},
        },
        # Cleanup old discoveries - weekly on Sunday at 3 AM
        "cleanup-discoveries": {
            "task": "app.tasks.discovery_tasks.cleanup_discoveries_task",
            "schedule": crontab(hour=3, minute=0, day_of_week=0),
            "options": {"queue": "discovery"},
        },
        # Cleanup old articles - weekly on Sunday at 4 AM
        # Same reason as fetch-content-hourly: a maintenance task must not
        # queue behind the work it maintains.
        "cleanup-old-articles": {
            "task": "app.tasks.fetch_tasks.cleanup_old_articles",
            "schedule": crontab(hour=4, minute=0, day_of_week=0),
            "options": {"queue": "default"},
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
        "generate-top20-daily": {
            "task": "app.tasks.scoring_tasks.generate_top20_task",
            "schedule": crontab(hour=1, minute=0),
            "options": {"queue": "scoring"},
        },
        # Batch daily workflow - daily at 3 AM
        "batch-daily-workflow": {
            "task": "app.tasks.scoring_tasks.batch_daily_workflow",
            "schedule": crontab(hour=3, minute=0),
            "options": {"queue": "scoring"},
        },
        # Cleanup old Top20 - weekly on Sunday at 5 AM
        "cleanup-old-top20": {
            "task": "app.tasks.scoring_tasks.cleanup_old_top20",
            "schedule": crontab(hour=5, minute=0, day_of_week=0),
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
        # Prune old monitoring snapshots daily at 03:30 (keep 7 days)
        "monitor-cleanup-daily": {
            "task": "app.tasks.monitor_tasks.cleanup_snapshots",
            "schedule": crontab(hour=3, minute=30),
            "options": {"queue": "default", "kwargs": {"keep_days": 7}},
        },
    }
