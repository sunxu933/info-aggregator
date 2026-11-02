"""用生产方法本身（web_worker.extract_article_links）复现 found=0。"""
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
    ("央行-沟通交流", "http://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html"),
]


async def main() -> None:
    worker = WebWorker(ArticleParser())
    await worker.init()
    for name, url in TARGETS:
        print("=" * 90)
        print(f"[{name}] {url}")
        can = await worker.robots_checker.can_fetch(url)
        print(f"  robots can_fetch: {can}")
        html = await worker.fetch_page_http(url)
        if html is None:
            print("  fetch_page_http -> None")
            continue
        print(f"  html 长度: {len(html)}")
        print(f"  html 前 200 字: {html[:200]!r}")
        links = worker._extract_links_from_html(html, url)
        print(f"  _extract_links_from_html -> {len(links)} 条")
        for l in list(links)[:3]:
            print(f"      {l}")
        # 直接看这一页里有多少 <a>
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "html.parser")
        print(f"  <a href> 总数: {len(soup.find_all('a', href=True))}")
    await worker.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
