"""存量英文正文批量翻译: content_zh IS NULL 的文章逐篇调 DeepSeek, 写回缓存。

- 并发 3 (DeepSeek 限流友好), 单篇失败重试 2 次
- 长文 >12000 字符截断 (与 translator.translate_content 同口径)
- 循环直到无候选; 幂等 (只处理 content_zh IS NULL)
"""
import asyncio
import os
import re
import sys

import httpx

DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"
MAX_CHARS = 12000
CONCURRENCY = 3
RETRY = 2

PROMPT = """你是专业新闻翻译。把下面的英文新闻正文翻译成流畅的简体中文。

要求：
1. 保留段落结构，每段独立一行
2. 只输出译文，不要任何解释、前言或 markdown 标记
3. 专有名词保留英文原名（首次出现时可附中文译名）

正文：
{content}
"""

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



def resolve_key() -> str:
    backend_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, backend_root)
    from dotenv import load_dotenv
    load_dotenv(os.path.join(backend_root, ".env"))
    from app.services.llm_scoring.factory import LLMProvider, _provider_api_key
    key = _provider_api_key(LLMProvider.DEEPSEEK)
    if not key:
        raise SystemExit("缺少 DEEPSEEK_API_KEY")
    return key


async def translate_one(client: httpx.AsyncClient, key: str, text: str) -> str:
    payload = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": PROMPT.format(content=text)}],
        "temperature": 0.2,
        "max_tokens": 8000,
    }
    for attempt in range(RETRY + 1):
        try:
            resp = await client.post(
                DEEPSEEK_URL,
                json=payload,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            )
            if resp.status_code == 429:
                await asyncio.sleep(10 * (attempt + 1))
                continue
            if resp.status_code != 200:
                await asyncio.sleep(3)
                continue
            content = resp.json()["choices"][0]["message"]["content"].strip()
            if content:
                return content
        except Exception:
            await asyncio.sleep(5)
    raise RuntimeError("translate failed after retries")


def strip_html(raw: str) -> str:
    text = re.sub(r"<script[\s\S]*?</script>", "", raw, flags=re.I)
    text = re.sub(r"<style[\s\S]*?</style>", "", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(p|div|li|h[1-6]|tr)>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    for a, b in [("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"')]:
        text = text.replace(a, b)
    text = re.sub(r"\n{2,}", "\n", text).strip()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n…(原文过长, 译文已截断)"
    return text


async def main():
    key = resolve_key()
    import asyncpg
    conn = await asyncpg.connect(_dsn(), ssl=True, timeout=30, statement_cache_size=0)
    sem = asyncio.Semaphore(CONCURRENCY)
    client = httpx.AsyncClient(timeout=180.0)
    ok = fail = 0

    while True:
        rows = await conn.fetch("""
            SELECT id, content FROM articles
            WHERE language != 'zh' AND content IS NOT NULL AND length(content) > 100
              AND content_zh IS NULL AND is_deleted IS NOT TRUE
            ORDER BY id LIMIT 30""")
        if not rows:
            break

        async def worker(row):
            nonlocal ok, fail
            # 独立连接: 共享 asyncpg 连接并发执行会抛 "another operation in progress"
            wconn = await asyncpg.connect(_dsn(), ssl=True, timeout=30, statement_cache_size=0)
            async with sem:
                try:
                    text = strip_html(row["content"])
                    if len(text) < 50:
                        await wconn.execute(
                            "UPDATE articles SET content_zh='', updated_at=now() WHERE id=$1",
                            row["id"])
                        return
                    zh = await translate_one(client, key, text)
                    await wconn.execute(
                        "UPDATE articles SET content_zh=$1, updated_at=now() WHERE id=$2",
                        zh, row["id"])
                    ok += 1
                except Exception as exc:
                    fail += 1
                    print(f"  FAIL id={row['id']}: {exc}", flush=True)
                finally:
                    await wconn.close()

        await asyncio.gather(*(worker(r) for r in rows))
        done = await conn.fetchval(
            "SELECT count(*) FROM articles WHERE language != 'zh' AND content_zh IS NOT NULL")
        print(f"progress: zh_done={done} ok={ok} fail={fail}", flush=True)

    await client.aclose()
    remaining = await conn.fetchval(
        "SELECT count(*) FROM articles WHERE language != 'zh' AND content_zh IS NULL "
        "AND content IS NOT NULL AND length(content) > 100 AND is_deleted IS NOT TRUE")
    print(f"ALL DONE ok={ok} fail={fail} remaining={remaining}", flush=True)
    await conn.close()


asyncio.run(main())
