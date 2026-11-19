"""存量短正文回源补抓: content < 500 字符的文章回源抓原文, trafilatura 提取全文。

v2 增强:
- rich_html 模式 (快照保留图片/格式)
- 聚合源二级跳转: 页面 content 含外链"阅读原文" → 继续抓外链真原文 (取最长)
- 抓到英文全文的文章: content_zh 置 NULL 标记待重翻

并发 3 / 独立连接 (防 asyncpg 并发冲突) / 仅当提取结果显著更长时覆盖。
"""
import asyncio
import os
import re
import sys
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv

_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(_BACKEND_DIR, ".env"))

MIN_CONTENT = 500
CONCURRENCY = int(os.environ.get("BACKFILL_CONCURRENCY", "6"))

SIGNAL_WORDS = ("阅读原文", "原文链接", "read more", "via", "出处", "来源")

def _dsn() -> str:
    """数据库 DSN —— 优先读环境变量 DATABASE_URL, 避免把口令写进代码。

    历史脚本曾把 Neon DSN 硬编码在源码里; Neon 已弃用(配额耗尽), 现在统一
    走环境变量, 本地脚本用 backend/.env 的值。
    """
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        return url.replace("postgresql+asyncpg://", "postgresql://", 1)
    raise SystemExit(
        "缺少 DATABASE_URL —— 先执行: set DATABASE_URL=<你的库 DSN> "
        "(可从 backend/.env 里取)"
    )



def find_outbound(content_html: str, source_url: str) -> str | None:
    """从聚合源正文里解析"真正的原文"外链 (域名不同 + 锚文本信号优先)。"""
    if not content_html or "<a" not in content_html:
        return None
    anchors = re.findall(
        r'<a[^>]+href=["\'](https?://[^"\']+)["\'][^>]*>([\s\S]{0,120}?)</a>',
        content_html, re.I)
    own = urlparse(source_url).hostname or ""
    candidates = []
    for href, anchor in anchors:
        try:
            host = urlparse(href).hostname or ""
        except Exception:
            continue
        if host and own and host != own:
            signal = any(w in anchor.lower() for w in SIGNAL_WORDS) or "阅读原文" in anchor
            candidates.append((signal, href))
    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]
    return None


async def create_pool(max_attempts=5):
    """建连接池 (冷启动/网络抖动重试)。

    之前是"每篇文章新建一条连接" —— 1600 多篇 × 并发 6 = 疯狂的连接churn,
    跑一会儿就被网络层打断 (connection aborted / rejected SSL upgrade)。
    改成连接池后连接复用, 只在池里借还。
    """
    import asyncpg
    dsn = _dsn()
    # 只有 Neon 这类托管库强制 SSL, 自建库 (CVM) 不带 ssl 参数
    ssl = {"ssl": True} if "neon.tech" in dsn or "amazonaws.com" in dsn else {}
    for attempt in range(1, max_attempts + 1):
        try:
            return await asyncpg.create_pool(
                dsn, min_size=1, max_size=CONCURRENCY + 2,
                timeout=60, statement_cache_size=0, **ssl,
            )
        except Exception as exc:
            wait = min(10 * attempt, 30)
            print(f"pool attempt {attempt}/{max_attempts} failed ({str(exc)[:60]}), retry in {wait}s",
                  flush=True)
            await asyncio.sleep(wait)
    raise SystemExit("数据库连接池创建失败（重试耗尽）")


async def main():
    backend_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, backend_root)

    from app.services.content_fetcher.parsers.article_parser import ArticleParser
    pool = await create_pool()
    conn = await pool.acquire()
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
    retranslate_ids: list[int] = []

    async def worker(row):
        nonlocal ok, fail, unchanged
        async with sem, pool.acquire() as wconn:
            try:
                resp = await client.get(
                    row["url"],
                    headers={"User-Agent": "Mozilla/5.0 (compatible; InfoAggregator/1.0)"},
                )
                if resp.status_code != 200 or len(resp.text) < 1000:
                    fail += 1
                    return
                # 第一级: 回源条目页 (rich_html 保留图片/格式)
                parsed = await parser.parse(row["url"], resp.text, rich_html=True)
                best_content = parsed.content if parsed else None
                best_title = parsed.title if parsed else None
                best_is_en = bool(best_content and not re.search(r"[\u4e00-\u9fff]", best_content[:3000]))

                # 第二级: 聚合源跳转 (内容仍短时追溯外链真原文)
                if best_content and len(best_content) < 2000:
                    outbound = find_outbound(best_content, row["url"])
                    if outbound:
                        try:
                            r2 = await client.get(outbound, headers={
                                "User-Agent": "Mozilla/5.0 (compatible; InfoAggregator/1.0)"})
                            if r2.status_code == 200 and len(r2.text) >= 1000:
                                p2 = await parser.parse(outbound, r2.text, rich_html=True)
                                if p2 and p2.content and len(p2.content) > len(best_content):
                                    best_content = p2.content
                                    best_title = p2.title or best_title
                                    best_is_en = not bool(
                                        re.search(r"[\u4e00-\u9fff]", best_content[:3000]))
                        except Exception:
                            pass

                if best_content and len(best_content) > max(row["clen"], MIN_CONTENT):
                    wc = len(best_content.split())
                    await wconn.execute(
                        "UPDATE articles SET content=$1, word_count=$2, updated_at=now() WHERE id=$3",
                        best_content, wc, row["id"])
                    if best_title:
                        await wconn.execute(
                            "UPDATE articles SET title=$1, updated_at=now() WHERE id=$2",
                            best_title, row["id"])
                    # 换成英文全文后旧译文作废 → 标记待重翻
                    if best_is_en:
                        await wconn.execute(
                            "UPDATE articles SET content_zh=NULL, updated_at=now() WHERE id=$1",
                            row["id"])
                        retranslate_ids.append(row["id"])
                    ok += 1
                else:
                    unchanged += 1
            except Exception as exc:
                fail += 1
                print(f"  FAIL id={row['id']}: {str(exc)[:80]}", flush=True)

    await asyncio.gather(*(worker(r) for r in rows))
    print(f"DONE ok={ok} unchanged={unchanged} fail={fail} retranslate={len(retranslate_ids)}",
          flush=True)
    if retranslate_ids:
        ids_str = ",".join(str(i) for i in retranslate_ids)
        print(f"RETRANSLATE IDS: {ids_str}", flush=True)
    await client.aclose()
    await pool.release(conn)
    await pool.close()


asyncio.run(main())
