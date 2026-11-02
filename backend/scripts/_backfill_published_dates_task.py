"""回填存量文章的发布日期（published_at）。

背景
----
web_scrape 来源的文章有 **78%** 缺 ``published_at``（实测全库 7014 篇里
5448 篇），RSS 来源几乎不缺（1401 篇只有 1 篇）。原因：网页正文页的日期
元数据五花八门，而旧版只认 ``article:published_time`` 一个 meta。

提取逻辑已修好（见 ``content_fetcher/parsers/article_parser.py``：扩充
meta 名字、放宽 JSON-LD、加 ``<time>`` 元素、加"标题就近"兜底），但
**存量文章不会被重新抓取**，所以要专门补。

为什么是独立任务、而不是重跑抓取
------------------------------
重跑抓取会重新入库、重新评分、重新生成 embedding —— 代价远大于"补一个
日期"。这个任务只做一件事：抓一次正文页，把日期抽出来写回。

用法::

    python -u scripts/_backfill_published_dates_task.py --limit 50   # 手动跑一批
    python -u scripts/_backfill_published_dates_task.py --dry-run
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.http_headers import browser_headers  # noqa: E402
from app.db.base import engine  # noqa: E402
from app.services.content_fetcher.parsers.article_parser import ArticleParser  # noqa: E402

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

PICK_SQL = """
SELECT a.id, a.url
FROM articles a
JOIN sources s ON s.id = a.source_id
WHERE a.published_at IS NULL
  AND a.is_deleted = false
  AND a.is_duplicate = false
  AND a.url IS NOT NULL
  AND s.fetch_strategy = 'web_scrape'
ORDER BY a.id
LIMIT :limit
"""


async def run(limit: int, dry_run: bool) -> None:
    async with engine.connect() as conn:
        rows = (await conn.execute(text(PICK_SQL), {"limit": limit})).all()

    if not rows:
        print("没有待回填的文章")
        return

    parser = ArticleParser()
    headers = browser_headers({"User-Agent": UA})
    filled = 0
    still_missing = 0

    async with httpx.AsyncClient(
        timeout=25, headers=headers, follow_redirects=True
    ) as client:
        for aid, url in rows:
            try:
                resp = await client.get(url)
                if resp.status_code >= 400:
                    still_missing += 1
                    continue
                r = resp
                if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
                    r.encoding = r.apparent_encoding
                meta = parser.extract_metadata(r.text, url)
                published = meta.get("published_at")
            except Exception as exc:
                print(f"  [{aid}] 抓取失败: {type(exc).__name__}")
                still_missing += 1
                continue

            if published is None:
                still_missing += 1
                continue

            if not dry_run:
                async with engine.begin() as conn:
                    await conn.execute(
                        text(
                            """
                            UPDATE articles
                            SET published_at = :p, updated_at = now()
                            WHERE id = :id
                            """
                        ),
                        {"p": published, "id": aid},
                    )
            filled += 1
            print(f"  [{aid}] {published.date()}  {url[:70]}")

    print(
        f"\n回填 {filled} 篇，仍缺日期 {still_missing} 篇"
        + ("（dry-run，未写库）" if dry_run else "")
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.limit, args.dry_run))
