"""信源贡献评估任务：零贡献源自动停用（每周一次，可 dry-run）。

逻辑与门槛见 app/services/source_management/contribution.py 的模块注释。
默认 dry_run=False 真正停用；想先看名单时用参数 dry_run=True 手动触发
（`Suspend ineffective sources` 经 admin/tasks 或 celery inspect 触发）。
"""
from __future__ import annotations

import asyncio
from typing import Any

from app.db.base import get_db_context
from app.services.source_management.contribution import suspend_ineffective_sources
from app.tasks.celery_app import celery_app
from app.utils.logger import get_logger

logger = get_logger(__name__)


@celery_app.task(name="app.tasks.source_contribution_tasks.suspend_ineffective_sources_task")
def suspend_ineffective_sources_task(
    dry_run: bool = False,
    window_days: int = 30,
) -> dict[str, Any]:
    """评估 active 信源的 30 天产出, 停用持续零贡献的源。"""
    try:
        return asyncio.run(_suspend_async(dry_run=dry_run, window_days=window_days))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"suspend_ineffective_sources_task failed: {exc}", exc_info=True)
        return {"success": False, "error": str(exc)}


async def _suspend_async(*, dry_run: bool, window_days: int) -> dict[str, Any]:
    async with get_db_context() as db:
        report = await suspend_ineffective_sources(db, dry_run=dry_run, window_days=window_days)
        await db.commit()
    return {"success": True, **report.to_dict()}


__all__ = ["suspend_ineffective_sources_task"]
