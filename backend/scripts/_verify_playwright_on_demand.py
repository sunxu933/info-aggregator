"""验证：需要 JS 渲染的源仍走 playwright，纯 HTTP 源不启动浏览器。

直接进程内调用，不排队。
"""
import asyncio
import os
import sys
from pathlib import Path

os.environ["CELERY_WORKER"] = "1"
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.source import Source  # noqa: E402
from app.services.content_fetcher.workers.web_worker import WebWorker  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(Source.id, Source.name, Source.url, Source.discovery_metadata)
                .where(Source.id.in_([3559, 3578]))
            )
        ).all()

    for sid, name, url, dm in rows:
        worker = WebWorker(article_parser=None)
        src = type("S", (), {"discovery_metadata": dm or {}, "url": url})()
        needs = worker._use_playwright(src)
        print(f"\n源 {sid} {name}")
        print(f"   discovery_metadata={dm}")
        print(f"   _use_playwright -> {needs}")

        links = await worker.extract_article_links(url, use_playwright=needs)
        print(f"   抓到链接 {len(links)} 条")
        print(f"   浏览器已启动? {worker._browser_context is not None}")
        if worker._browser_context is not None:
            await worker.shutdown()
            print("   （已关闭浏览器）")


asyncio.run(main())
