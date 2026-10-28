r"""
清空全部文章并重新采集。

把"清空重采"整套操作固化成一条命令，避免手工漏清 Redis 去重 hash
(那是上次踩坑的根因：清了 articles 表但 dedup:url:*/dedup:content:* 还在，
 导致全部文章被判重跳过)。

依次执行：
  1. 备份当前 articles 到 JSON (仅元数据，用于回查)
  2. TRUNCATE articles ... CASCADE  (级联清 scoring_feedback)
  3. 清空 Redis 去重 hash (dedup:url:* / dedup:content:*)
  4. 重置所有 active source 的 last_fetch_at + consecutive_failures = 0
  5. 触发 batch_fetch_task 全量重采

用法 (需用 backend venv 的 python，保证能 import app)：
  cd F:\学习\opensearch\info-aggregator\backend
  venv\Scripts\python.exe scripts\reset_articles.py          # 交互确认
  venv\Scripts\python.exe scripts\reset_articles.py --yes     # 跳过确认
  venv\Scripts\python.exe scripts\reset_articles.py --no-fetch # 只清空不触发采集

注意：
  - 会清空 scoring_feedback (CASCADE)，不会动 sources/domains 本身。
  - 不清 celery broker (db1)，已入队的 discovery 等长任务可能抢占 worker，
    导致 fetch 被排队等待。如遇此情况，参照 docs/ 重启 worker。
"""
import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

# 允许从 backend/ 目录直接运行
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# 中文 Windows 控制台默认代码页 936: 中文日志行会抛 UnicodeEncodeError
# 直接把脚本打断。这里统一把 stdout/stderr 切到 UTF-8。
try:
    from app.utils.console import setup_safe_console

    setup_safe_console()
except Exception:  # noqa: BLE001 - 控制台兜底失败不应中断脚本
    pass

from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.base import get_db_context  # noqa: E402
from app.db.redis import get_cache  # noqa: E402


BACKUP_DIR = BACKEND_DIR.parent  # info-aggregator/


async def _backup_articles(db) -> tuple[int, str]:
    """备份 articles 元数据到 JSON，返回 (行数, 路径)。"""
    result = await db.execute(
        text(
            """
            SELECT id, source_id, domain_id, title, url, processing_status,
                   is_duplicate, is_deleted, is_top20, daily_rank,
                   p1_raw_score, p2_raw_score, final_rank_score,
                   human_relevance_score, human_quality_score, hidden_by_feedback,
                   fetched_at
            FROM articles ORDER BY id
            """
        )
    )
    cols = result.keys()
    rows = []
    for row in result.fetchall():
        rec = dict(zip(cols, row))
        for k, v in list(rec.items()):
            if hasattr(v, "isoformat"):
                rec[k] = v.isoformat()
        rows.append(rec)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = BACKUP_DIR / f"_articles_backup_{ts}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"articles": rows}, f, ensure_ascii=False, indent=2)
    return len(rows), str(path)


async def _truncate_articles(db) -> None:
    """TRUNCATE articles，级联清依赖表 (scoring_feedback FK=ON DELETE CASCADE)。"""
    await db.execute(text("TRUNCATE TABLE articles RESTART IDENTITY CASCADE"))


async def _clear_dedup_redis() -> int:
    """清空 Redis 去重 hash (dedup:url:* / dedup:content:*)，返回删除条数。"""
    cache = await get_cache()
    n_url = await cache.clear_pattern("dedup:url:*")
    n_content = await cache.clear_pattern("dedup:content:*")
    return n_url + n_content


async def _reset_sources(db) -> int:
    """重置 active source 的采集状态，使 schedule_fetch 重新抓取。

    重置两项：
      - last_fetch_at = NULL        绕过"今天已抓过"的过滤
      - consecutive_failures = 0    绕过"连续失败 >= 5"的过滤 (schedule_fetch
                                    选源条件是 consecutive_failures < 5)
    """
    result = await db.execute(
        text(
            "UPDATE sources SET last_fetch_at = NULL, consecutive_failures = 0 "
            "WHERE is_active AND status = 'active'"
        )
    )
    return result.rowcount


async def _counts(db) -> dict[str, int]:
    """当前 articles / scoring_feedback 计数。"""
    a = (await db.execute(text("SELECT count(*) FROM articles"))).scalar()
    f = (await db.execute(text("SELECT count(*) FROM scoring_feedback"))).scalar()
    return {"articles": a, "scoring_feedback": f}


async def main(fetch: bool, yes: bool) -> None:
    print("=" * 60)
    print("  清空全部文章并重新采集")
    print("=" * 60)

    async with get_db_context() as db:
        before = await _counts(db)
        src_total = (
            await db.execute(
                text("SELECT count(*) FROM sources WHERE is_active AND status='active'")
            )
        ).scalar()
    print(f"  当前 articles={before['articles']}  scoring_feedback={before['scoring_feedback']}")
    print(f"  active sources={src_total}")
    print()

    if not yes:
        ans = input("  确认清空全部文章并重新采集? (yes/no): ").strip().lower()
        if ans not in ("yes", "y"):
            print("  已取消。")
            return

    print()
    # 1. 备份
    async with get_db_context() as db:
        n, path = await _backup_articles(db)
    print(f"  [1/5] 备份完成: {n} 篇 -> {path}")

    # 2. TRUNCATE
    async with get_db_context() as db:
        await _truncate_articles(db)
        await db.commit()
        after = await _counts(db)
    print(f"  [2/5] articles 已清空 (articles={after['articles']}, feedback={after['scoring_feedback']})")

    # 3. 清 Redis 去重 hash
    deleted = await _clear_dedup_redis()
    print(f"  [3/5] Redis 去重 hash 已清: {deleted} 个 key")

    # 4. 重置 sources
    async with get_db_context() as db:
        upd = await _reset_sources(db)
        await db.commit()
    print(f"  [4/5] sources 已重置 last_fetch_at + consecutive_failures: {upd} 个")

    # 5. 触发重采
    if fetch:
        # 延迟导入，避免无 worker 环境下加载 celery 失败
        from app.tasks.fetch_tasks import batch_fetch_task

        res = batch_fetch_task.delay(None)
        print(f"  [5/5] batch_fetch_task 已触发: task_id={res.id}")
        print()
        print("  采集在后台进行，查看 logs/celery-worker.log 跟进入库。")
    else:
        print("  [5/5] --no-fetch 已指定，跳过触发采集。")

    print()
    print("  完成。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清空全部文章并重新采集。")
    parser.add_argument(
        "--yes", action="store_true", help="跳过交互确认 (用于脚本/CI)"
    )
    parser.add_argument(
        "--no-fetch",
        action="store_true",
        help="只清空备份，不触发重新采集",
    )
    args = parser.parse_args()
    asyncio.run(main(fetch=not args.no_fetch, yes=args.yes))
