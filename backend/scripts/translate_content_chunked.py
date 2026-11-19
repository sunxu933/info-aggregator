"""存量英文正文批量翻译: ``content_zh IS NULL`` 的文章逐篇译成中文并写回缓存。

与详情页的按需翻译同一套服务端逻辑, 但这里是后台批处理 —— 保证用户打开
文章前就已经是中文 (用户诉求: 打开即中文)。

要点:
- 长文按 6000 字符切块, 逐块翻译后拼接 (单次调用超 max_tokens 会反复失败)
- 并发可调 (TRANSLATE_CONCURRENCY, 默认 6), DeepSeek 429 退避
- 单篇失败 2 次即标记 ``content_zh=''`` (空串 = 放弃标记, 防死循环)
- 增量: 只处理 ``content_zh IS NULL``

用法:
    cd backend && python scripts/translate_content_chunked.py
    # DSN 取自环境变量 DATABASE_URL (可从 backend/.env 读), 未设置则报错
"""
import asyncio
import os
import sys

import httpx

backend_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_root)
os.chdir(backend_root)
from dotenv import load_dotenv

load_dotenv(os.path.join(backend_root, ".env"))

import asyncpg

DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"
CHUNK = 6000
CONCURRENCY = int(os.environ.get("TRANSLATE_CONCURRENCY", "6"))
BATCH = int(os.environ.get("TRANSLATE_BATCH", "24"))
# 原文正文过长时保留多少字符 (分块路径本身不限长度, 这里只防极端值)
MAX_SOURCE_CHARS = int(os.environ.get("TRANSLATE_MAX_SOURCE", "60000"))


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


def _ssl_kwargs(dsn: str) -> dict:
    """只有 Neon 这类托管库强制 SSL, 自建库 (CVM) 不带 ssl 参数。"""
    host = dsn.split("@")[-1].split("/")[0].split(":")[0]
    return {"ssl": True} if "neon.tech" in host or "amazonaws.com" in host else {}


async def _connect(dsn: str) -> asyncpg.Connection:
    return await asyncpg.connect(dsn, timeout=60, statement_cache_size=0, **_ssl_kwargs(dsn))


async def translate_chunk(client, key, text):
    payload = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": (
            "你是专业新闻翻译。把下面的英文新闻正文片段翻译成流畅的简体中文，"
            "保留段落结构，只输出译文。\n\n" + text)}],
        "temperature": 0.2,
        "max_tokens": 5000,
    }
    for attempt in range(2):
        resp = await client.post(DEEPSEEK_URL, json=payload, headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        if resp.status_code == 429:
            await asyncio.sleep(8 * (attempt + 1))
            continue
        if resp.status_code != 200:
            await asyncio.sleep(3)
            continue
        content = resp.json()["choices"][0]["message"]["content"].strip()
        if content:
            return content
    raise RuntimeError("chunk translate failed")


async def translate_full(client, key, content):
    """超 6000 字符分块, 每块独立翻译后拼接。"""
    if len(content) <= CHUNK:
        return await translate_chunk(client, key, content)
    parts = []
    for i in range(0, len(content), CHUNK):
        parts.append(await translate_chunk(client, key, content[i:i + CHUNK]))
    return "\n\n".join(parts)


def strip_html(raw):
    import re
    text = re.sub(r"<script[\s\S]*?</script>", "", raw, flags=re.I)
    text = re.sub(r"<style[\s\S]*?</style>", "", raw, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(p|div|li|h[1-6]|tr)>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    for a, b in [("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"')]:
        text = text.replace(a, b)
    text = re.sub(r"\n{2,}", "\n", text).strip()
    if len(text) > MAX_SOURCE_CHARS:
        text = text[:MAX_SOURCE_CHARS] + "\n…(原文过长, 译文已截断)"
    return text


async def main():
    from app.services.llm_scoring.factory import LLMProvider, _provider_api_key
    key = _provider_api_key(LLMProvider.DEEPSEEK)
    assert key, "missing DEEPSEEK key"

    dsn = _dsn()
    conn = await _connect(dsn)
    sem = asyncio.Semaphore(CONCURRENCY)
    client = httpx.AsyncClient(timeout=240.0)
    ok = fail = skipped = 0

    while True:
        rows = await conn.fetch("""
            SELECT id, content FROM articles
            WHERE language != 'zh' AND content IS NOT NULL AND length(content) > 100
              AND content_zh IS NULL AND is_deleted IS NOT TRUE
            ORDER BY id LIMIT $1""", BATCH)
        if not rows:
            break

        async def worker(row):
            nonlocal ok, fail, skipped
            wconn = await _connect(dsn)
            async with sem:
                try:
                    text = strip_html(row["content"])
                    if len(text) < 50:
                        await wconn.execute(
                            "UPDATE articles SET content_zh='', updated_at=now() WHERE id=$1", row["id"])
                        skipped += 1
                        return
                    zh = await translate_full(client, key, text)
                    await wconn.execute(
                        "UPDATE articles SET content_zh=$1, updated_at=now() WHERE id=$2",
                        zh, row["id"])
                    ok += 1
                    print(f"  ok id={row['id']} zhlen={len(zh)}", flush=True)
                except Exception as exc:
                    fail += 1
                    await wconn.execute(
                        "UPDATE articles SET content_zh='', updated_at=now() WHERE id=$1", row["id"])
                    print(f"  fail id={row['id']}: {str(exc)[:60]} (marked skip)", flush=True)
                finally:
                    await wconn.close()

        await asyncio.gather(*(worker(r) for r in rows))
        print(f"batch done ok={ok} fail={fail} skipped={skipped}", flush=True)

    total = await conn.fetchval("""
        SELECT count(*) FROM articles WHERE language != 'zh'
          AND content IS NOT NULL AND length(content) > 100 AND is_deleted IS NOT TRUE""")
    done = await conn.fetchval("""
        SELECT count(*) FROM articles WHERE language != 'zh'
          AND content IS NOT NULL AND content_zh <> '' AND is_deleted IS NOT TRUE""")
    print(f"ALL DONE ok={ok} fail={fail} skipped={skipped} | coverage {done}/{total}", flush=True)
    await client.aclose()
    await conn.close()


asyncio.run(main())
