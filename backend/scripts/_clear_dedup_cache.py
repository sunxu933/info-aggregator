"""清理去重缓存（Redis `dedup:*` 键）。

为什么需要
----------
四层去重的 URL 层与内容哈希层走 Redis（键前缀 ``dedup:url:`` /
``dedup:content:``，TTL 7 天）。**删库不会删缓存** —— 于是"清空某个域的
文章再重抓"时，同一批 URL 会被缓存判成重复，新增数恒为 0。

实测：政策域 406 篇删干净后重抓，北京住建委 found=56 但 added=0
（56 篇全被 Redis 判重复），而住建部 added=6（首页列表滚动，新 URL）。

只删 ``dedup:*`` 前缀的键，不碰其他业务键（评分缓存 / 队列 / 限流等）。

用法::
    python -u scripts/_clear_dedup_cache.py            # 只看数量
    python -u scripts/_clear_dedup_cache.py --execute  # 真删
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings  # noqa: E402


async def main(execute: bool) -> None:
    from redis.asyncio import from_url

    redis = from_url(settings.redis_url, decode_responses=True, protocol=2)
    try:
        url_keys = [k async for k in redis.scan_iter(match="dedup:url:*", count=1000)]
        content_keys = [
            k async for k in redis.scan_iter(match="dedup:content:*", count=1000)
        ]
        title_keys = [
            k async for k in redis.scan_iter(match="dedup:title*", count=1000)
        ]
        total = len(url_keys) + len(content_keys) + len(title_keys)
        print(f"dedup:url:*     {len(url_keys)}")
        print(f"dedup:content:* {len(content_keys)}")
        print(f"dedup:title*    {len(title_keys)}")
        print(f"合计 {total} 个去重缓存键")

        if not execute:
            print("\n[dry-run] 未执行删除。加 --execute 真删。")
            return
        if total:
            deleted = await redis.delete(*(url_keys + content_keys + title_keys))
            print(f"已删除 {deleted} 个键")
        else:
            print("无需删除")
    finally:
        await redis.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.execute))
