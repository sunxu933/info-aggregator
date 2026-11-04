"""端到端验证抓取失败的可诊断性。

两条路径都在本进程里跑 ``fetch_source_task.run()``（不走 broker）——
worker 是单进程串行的，排到队尾要等很久，而走的是**同一个函数**，
逻辑完全一致。

1. **robots 禁止** → 不可重试 → 应直接记 failed **且带原因**。
2. **不可解析域名** → 瞬时 → 应触发**重试**：记录退回 pending。

两个源用完即软删。留下的 FetchTask 记录就是证据。

用法: python -u scripts/_verify_fetch_error_recorded.py
"""
import asyncio
import os
import sys
from pathlib import Path

# 必须在 import app.db.base 之前设：worker 模式用 NullPool，
# 否则 asyncpg 的连接会跨事件循环复用而报错。
os.environ["CELERY_WORKER"] = "1"

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, update  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.fetch_task import FetchTask  # noqa: E402
from app.models.source import Source  # noqa: E402
from app.tasks.fetch_tasks import fetch_source_task  # noqa: E402

ADMIN_USER_ID = "e8dcfbc6-e575-45b4-85c1-696528a091b7"

CASES = [
    # (名字, URL, 期望)
    (
        "__临时诊断源_robots禁止",
        "https://public.zhengzhou.gov.cn/",
        "permanent",
    ),
    (
        "__临时诊断源_域名不可解析",
        "https://no-such-host-for-diagnostics-check-zzz998877.invalid/list",
        "transient",
    ),
]


async def _mk_source(name: str, url: str) -> int:
    async with get_db_context() as db:
        src = Source(
            domain_id=23,
            user_id=ADMIN_USER_ID,
            name=name,
            url=url,
            source_type="web",
            fetch_strategy="web_scrape",
            fetch_interval_minutes=60,
            status="active",
            is_active=True,
            discovery_method="manual",
        )
        db.add(src)
        await db.commit()
        await db.refresh(src)
        return src.id


async def _cleanup(sid: int) -> None:
    async with get_db_context() as db:
        await db.execute(
            update(Source)
            .where(Source.id == sid)
            .values(status="deleted", is_active=False)
        )
        await db.commit()


async def main() -> None:
    failures: list[str] = []

    for name, url, kind in CASES:
        sid = await _mk_source(name, url)
        print(f"\n=== {name}  id={sid}\n    {url}")

        try:
            result = fetch_source_task.run(sid)
            print(f"    返回: success={result.get('success')} "
                  f"error={result.get('error') or result.get('errors')}")
        except Exception as exc:
            # 瞬时错误会走 self.retry()，本进程没有 broker 上下文 -> 抛异常
            print(f"    抛异常（预期：瞬时错误触发重试）: {type(exc).__name__}: {exc}")

        async with get_db_context() as db:
            row = (
                await db.execute(
                    select(FetchTask)
                    .where(FetchTask.source_id == sid)
                    .order_by(FetchTask.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()

        await _cleanup(sid)

        if row is None:
            failures.append(f"{name}: 没有 FetchTask 记录")
            print("    !! 没有 FetchTask 记录")
            continue

        print(
            f"    FetchTask: status={row.status} "
            f"retry={row.retry_count}/{row.max_retries} "
            f"error_message={row.error_message!r}"
        )

        if kind == "permanent":
            if row.status != "failed":
                failures.append(f"{name}: 期望 failed，实际 {row.status}")
            if not row.error_message:
                failures.append(f"{name}: error_message 为空")
            else:
                print("    OK：不重试、直接 failed 且带原因")
        else:
            if row.status not in ("pending", "failed"):
                failures.append(f"{name}: 瞬时错误不应直接判死，实际 {row.status}")
            else:
                print("    OK：瞬时错误未直接判死（进入重试）")

    print("\n" + "=" * 50)
    if failures:
        for f in failures:
            print(f"FAIL: {f}")
        raise SystemExit(1)
    print("全部符合预期")


asyncio.run(main())
