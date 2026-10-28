"""生成/校验**冻结样本**。

  python ia_dump_sample.py [out.json] [repo_root]

为什么需要冻结样本:
  探针默认从主库取"最新 10 篇已评分文章"。主库是活的 —— celery 一直在抓取、
  一直在评分,主库"最新 10 篇"会随时间变。输入一变,任何两轮实验就不可比。
  所以先把样本落成一份 JSON,之后所有轮次都用同一份输入。

样本文件可以入库 —— 它只是 10 篇文章的正文与元数据,不含任何凭据。
"""
import asyncio
import contextlib
import json
import os
import sys
from pathlib import Path

with contextlib.suppress(Exception):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(sys.argv[2] if len(sys.argv) > 2 else
            Path(__file__).resolve().parents[2]).resolve()
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else
           Path(__file__).resolve().parent / "sample.json").resolve()

MAIN_DSN = os.environ.get(
    "PROBE_MAIN_DSN",
    "postgresql://postgres:postgres@localhost:5433/info_aggregator",
)
N = int(os.environ.get("PROBE_SAMPLE_SIZE", "10"))


async def main():
    import asyncpg
    c = await asyncpg.connect(MAIN_DSN, timeout=15)
    try:
        rows = await c.fetch(
            """
            SELECT title, url, content, excerpt, word_count, language, published_at,
                   author
            FROM articles
            WHERE p2_raw_score IS NOT NULL AND content IS NOT NULL
                  AND length(content) > 300
            ORDER BY id DESC
            LIMIT $1
            """,
            N,
        )
        out = [dict(r) for r in rows]
    finally:
        await c.close()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    print(f"dumped {len(out)} articles -> {OUT}")
    for i, r in enumerate(out):
        print(f"  {i+1:>3}. {str(r['title'])[:70]}  ({len(r['content'] or '')} chars)")


asyncio.run(main())
