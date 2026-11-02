"""验证 JS 反爬源走 Playwright 能否拿到真实列表。"""
import asyncio
import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.content_fetcher.parsers.article_parser import ArticleParser  # noqa: E402
from app.services.content_fetcher.workers.web_worker import WebWorker  # noqa: E402

TARGETS = [
    ("天津-房地产公示", "https://zfcxjs.tj.gov.cn/xxgk_70/fdcscglgsgg/"),
]


async def main() -> None:
    worker = WebWorker(ArticleParser())
    await worker.init()
    for name, url in TARGETS:
        print("=" * 90)
        print(f"[{name}] {url}")
        html = await worker.fetch_page(url)
        if html is None:
            print("  Playwright fetch_page -> None")
            continue
        print(f"  Playwright html 长度: {len(html)}")
        links = worker._extract_links_from_html(html, url)
        print(f"  _extract_links_from_html -> {len(links)} 条")
        for l in list(links)[:5]:
            print(f"      {l}")
    await worker.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
