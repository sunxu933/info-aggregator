"""存量短正文回源补抓: content < 500 字符的文章回源抓原文, trafilatura 提取全文。

- 并发 3, 单条失败跳过
- 仅当提取结果显著更长时才覆盖 (避免倒退)
- 同步更新 word_count
"""
import asyncio
import os
import sys

import httpx

NEON_DSN = ("postgresql+asyncpg://neondb_owner:npg_QbN3CmUH6lVa@"
            "ep-gentle-morning-b3xn4xok-pooler.c-4.ap-southeast-1.aws.neon.tech/neondb"
            ).replace("postgresql+asyncpg://", "postgresql://", 1)
MIN_CONTENT = 500
CONCURRENCY = 3


async def main():
    backend_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, backend_root)
    from app.services.content_fetcher.parsers.article_parser import ArticleParser

    import asyncpg
    conn = await asyncpg.connect(NEON_DSN, ssl=True, timeout=30, statement_cache_size=0)
    rows = await conn.fetch("""
        SELECT id, url, length(content) AS clen FROM articles
        WHERE content IS NOT NULL AND length(content) < $1 AND is_deleted IS NOT TRUE
          AND url LIKE 'http%'
        ORDER BY id""", MIN_CONTENT)
    print(f"short-content articles: {len(rows)}", flush=True)

    parser = ArticleParser()
    sem = asyncio.Semaphore(CONCURRENCY)
    client = httpx.AsyncClient(timeout=30.0, follow_redirects=True)
    ok = fail = unchanged = 0

    async def worker(row):
        nonlocal ok, fail, unchanged
        async with sem:
            # 独立连接: 共享 asyncpg 连接并发执行会抛 "another operation in progress"
            wconn = await asyncpg.connect(NEON_DSN, ssl=True, timeout=30, statement_cache_size=0)
            try:
                resp = await client.get(
                    row["url"],
                    headers={"User-Agent": "Mozilla/5.0 (compatible; InfoAggregator/1.0)"},
                )
                if resp.status_code != 200 or len(resp.text) < 1000:
                    fail += 1
                    return
                parsed = await parser.parse(row["url"], resp.text)
                if parsed and parsed.content and len(parsed.content) > max(row["clen"], MIN_CONTENT):
                    wc = len(parsed.content.split())
                    await wconn.execute(
                        "UPDATE articles SET content=$1, word_count=$2, updated_at=now() WHERE id=$3",
                        parsed.content, wc, row["id"])
                    ok += 1
                else:
                    unchanged += 1
            except Exception as exc:
                fail += 1
                print(f"  FAIL id={row['id']}: {str(exc)[:80]}", flush=True)
            finally:
                await wconn.close()

    await asyncio.gather(*(worker(r) for r in rows))
    print(f"DONE ok={ok} unchanged={unchanged} fail={fail}", flush=True)
    await client.aclose()
    await conn.close()


asyncio.run(main())
