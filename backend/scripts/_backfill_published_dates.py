"""回填历史文章的发布日期（published_at）。

问题
----
web_scrape 来源的文章有 78% 缺 published_at（实测全库 7014 篇里 5448 篇），
RSS 来源几乎不缺（1401 篇只有 1 篇）。原因：网页正文页的日期元数据五花八门，
旧版只认 article:published_time 一个。

为什么不重新抓正文
------------------
7000+ 篇逐篇重抓 = 7000+ 次正文请求，慢且会给站点添乱。

为什么抓列表页就够
------------------
列表页本来就列出了"标题 + 日期 + 链接"，而且**链接 URL 就是文章的 URL**
—— URL 是主键，匹配零歧义。一个源抓一次列表页，就能回填它所有文章的日期。

用法::

    python -u scripts/_backfill_published_dates.py --limit 20      # 试跑 20 个源
    python -u scripts/_backfill_published_dates.py --dry-run        # 只统计不写库
    python -u scripts/_backfill_published_dates.py --source-id 3555 # 只处理某个源
"""
import argparse
import asyncio
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
from bs4 import BeautifulSoup  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.http_headers import browser_headers  # noqa: E402
from app.db.base import engine  # noqa: E402
from app.services.content_fetcher.date_hints import collect_listing_dates  # noqa: E402

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


async def collect_listing_dates_for_url(
    client: httpx.AsyncClient, url: str
) -> dict[str, object]:
    """抓列表页，返回 {文章URL: 日期}。"""
    try:
        resp = await client.get(url)
        if resp.status_code >= 400:
            return {}
        r = resp
        if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
            r.encoding = r.apparent_encoding
        soup = BeautifulSoup(r.content, "html.parser")
    except Exception:
        return {}
    return collect_listing_dates(soup, url)


async def main(limit: int | None, dry_run: bool, source_id: int | None) -> None:
    async with engine.connect() as conn:
        q = """
            SELECT s.id, s.name, s.url,
                   count(a.id) AS missing
            FROM sources s
            JOIN articles a ON a.source_id = s.id
            WHERE a.published_at IS NULL
              AND a.is_deleted = false
              AND a.is_duplicate = false
              AND s.fetch_strategy = 'web_scrape'
              AND s.is_active = true
              AND s.status = 'active'
        """
        params: dict[str, object] = {}
        if source_id is not None:
            q += " AND s.id = :sid"
            params["sid"] = source_id
        q += " GROUP BY s.id, s.name, s.url ORDER BY missing DESC"
        sources = (await conn.execute(text(q), params)).all()

    total_missing = sum(r[3] for r in sources)
    print(f"缺日期的 web_scrape 源: {len(sources)} 个，共 {total_missing} 篇文章待回填")
    if not sources:
        return

    targets = sources[:limit] if limit else sources
    headers = browser_headers({"User-Agent": UA})
    filled_total = 0
    matched_total = 0

    async with httpx.AsyncClient(
        timeout=25, headers=headers, follow_redirects=True
    ) as client:
        for sid, name, url, missing in targets:
            listing = await collect_listing_dates_for_url(client, url)
            if not listing:
                print(f"  [{sid}] {name[:26]:<28} 列表页无日期，0/{missing}")
                continue

            async with engine.begin() as conn:
                rows = (
                    await conn.execute(
                        text(
                            """
                            SELECT id, url FROM articles
                            WHERE source_id = :sid AND published_at IS NULL
                              AND is_deleted = false AND is_duplicate = false
                            """
                        ),
                        {"sid": sid},
                    )
                ).all()

                updates = []
                for aid, aurl in rows:
                    d = listing.get(aurl)
                    if d is None:
                        # URL 规范化后再试一次（去 fragment / 尾斜杠）
                        norm = aurl.rstrip("/")
                        for lu, ld in listing.items():
                            if lu.rstrip("/") == norm:
                                d = ld
                                break
                    if d is not None:
                        updates.append((d, aid))

                if updates and not dry_run:
                    await conn.execute(
                        text(
                            """
                            UPDATE articles
                            SET published_at = :d, updated_at = now()
                            WHERE id = :id
                            """
                        ),
                        [{"d": d, "id": aid} for d, aid in updates],
                    )

            filled_total += len(updates)
            matched_total += min(len(updates), missing)
            flag = "" if not dry_run else " (dry-run)"
            print(
                f"  [{sid}] {name[:26]:<28} 回填 {len(updates)}/{missing}{flag}"
            )

    print(
        f"\n合计回填 {filled_total} 篇"
        + ("（dry-run，未写库）" if dry_run else "")
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="只处理前 N 个源")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--source-id", type=int, default=None)
    args = parser.parse_args()
    asyncio.run(main(args.limit, args.dry_run, args.source_id))
