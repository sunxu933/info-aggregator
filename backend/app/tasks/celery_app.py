"""
Celery application configuration and initialization.

Provides Celery app with async task support for:
- Content fetching from sources
- Source discovery and validation
- Quality scoring of articles
"""
from celery import Celery
from celery.schedules import crontab

from app.core.config import settings

# Create Celery application
celery_app = Celery(
    "info_aggregator",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "app.tasks.fetch_tasks",
        "app.tasks.discovery_tasks",
        "app.tasks.source_discovery",
        "app.tasks.content_fetcher",
        "app.tasks.quality_scorer",
        "app.tasks.scoring_tasks",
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
        "app.tasks.quality_scorer.*": {"queue": "scoring"},
        "app.tasks.scoring.*": {"queue": "scoring"},
    },
    # Rate limiting
    task_annotations={
        "app.tasks.fetch_tasks.fetch_source_task": {
            "rate_limit": "10/m",  # Max 10 fetches per minute
        },
    },
)

# Configure Celery Beat schedule
if settings.celery_beat_schedule_enabled:
    from celery.schedules import crontab

    celery_app.conf.beat_schedule = {
        # Source discovery - every 6 hours
        "discover-sources-daily": {
            "task": "app.tasks.discovery_tasks.discover_sources_task",
            "schedule": crontab(hour="*/6", minute=0),
            "options": {"queue": "discovery"},
        },
        # Validate discoveries - every 2 hours
        "validate-discoveries": {
            "task": "app.tasks.discovery_tasks.validate_sources_task",
            "schedule": crontab(hour="*/2", minute=15),
            "options": {"queue": "discovery"},
        },
        # Content fetching - every 15 minutes
        "fetch-content-hourly": {
            "task": "app.tasks.fetch_tasks.schedule_fetch_task",
            "schedule": crontab(minute="*/15"),
            "options": {"queue": "fetch"},
        },
        # Quality scoring - every 30 minutes
        "score-quality-items": {
            "task": "app.tasks.quality_scorer.score_unprocessed_items",
            "schedule": crontab(minute="*/30"),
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
        "cleanup-old-articles": {
            "task": "app.tasks.fetch_tasks.cleanup_old_articles",
            "schedule": crontab(hour=4, minute=0, day_of_week=0),
            "options": {"queue": "fetch"},
        },
        # Stage 1 scoring - hourly
        "score-stage1-hourly": {
            "task": "app.tasks.scoring.score_stage1_task",
            "schedule": crontab(minute=0),
            "options": {"queue": "scoring"},
        },
        # Stage 2 scoring - every 2 hours
        "score-stage2-hourly": {
            "task": "app.tasks.scoring.score_stage2_task",
            "schedule": crontab(minute=30, hour="*/2"),
            "options": {"queue": "scoring"},
        },
        # Score aggregation - every 2 hours
        "aggregate-scores-hourly": {
            "task": "app.tasks.scoring.aggregate_scores_task",
            "schedule": crontab(minute=45, hour="*/2"),
            "options": {"queue": "scoring"},
        },
        # Generate Top20 - daily at 1 AM
        "generate-top20-daily": {
            "task": "app.tasks.scoring.generate_top20_task",
            "schedule": crontab(hour=1, minute=0),
            "options": {"queue": "scoring"},
        },
        # Batch daily workflow - daily at 3 AM
        "batch-daily-workflow": {
            "task": "app.tasks.scoring.batch_daily_workflow",
            "schedule": crontab(hour=3, minute=0),
            "options": {"queue": "scoring"},
        },
        # Cleanup old Top20 - weekly on Sunday at 5 AM
        "cleanup-old-top20": {
            "task": "app.tasks.scoring.cleanup_old_top20",
            "schedule": crontab(hour=5, minute=0, day_of_week=0),
            "options": {"queue": "scoring"},
        },
    }
