"""复现生产抓取链路（web_worker）对失败源的表现。

生产路径 = WebWorker._pick_main_container + _is_article_link + Playwright/HTTP，
与探针用的 HTMLFetcher._find_article_links **不是同一套逻辑**。

本脚本对每个源打印：
- 生产解析器抽到的链接数
- 选中的主容器（tag + class）
- 全页扫描能抽到的链接数（对照）
"""
import asyncio
import sys
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.http_headers import browser_headers  # noqa: E402
from app.services.content_fetcher.fetchers.html_fetcher import HTMLFetcher  # noqa: E402
from app.services.content_fetcher.parsers.article_parser import ArticleParser  # noqa: E402
from app.services.content_fetcher.workers.web_worker import WebWorker  # noqa: E402

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

TARGETS = [
    ("天津-房地产公示", "https://zfcxjs.tj.gov.cn/xxgk_70/fdcscglgsgg/"),
    ("南京-政务动态", "https://fcj.nanjing.gov.cn/dtxx/zwdt/"),
    ("天津-图片新闻", "https://zfcxjs.tj.gov.cn/xwzx_70/tpxw/"),
    ("住建部-首页", "https://www.mohurd.gov.cn/"),
    ("广州-政策法规", "http://zfcj.gz.gov.cn/zwgk/zcfg/index.html"),
    ("北京-政策文件", "https://zjw.beijing.gov.cn/bjjs/zwgk46/zcwj8/index.shtml"),
]


async def main() -> None:
    worker = WebWorker(ArticleParser())
    fetcher = HTMLFetcher(timeout=25)
    async with httpx.AsyncClient(
        timeout=25, headers=browser_headers({"User-Agent": UA}), follow_redirects=True
    ) as client:
        for name, url in TARGETS:
            print("=" * 100)
            print(f"[{name}] {url}")
            try:
                resp = await client.get(url)
            except Exception as exc:
                print(f"  请求失败: {type(exc).__name__}: {exc}"[:140])
                continue
            r = resp
            if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
                r.encoding = r.apparent_encoding
            html = r.text
            soup = BeautifulSoup(html, "html.parser")

            container = worker._pick_main_container(soup)
            cls = ".".join(container.get("class") or []) if container is not None else "?"
            prod_links = worker._extract_links_from_html(html, url)
            fallback_links = fetcher._find_article_links(soup, url)

            print(f"  主容器: <{container.name} class='{cls}'>")
            print(f"  生产解析(web_worker): {len(prod_links)} 条")
            print(f"  探针解析(HTMLFetcher): {len(fallback_links)} 条")
            for l in list(prod_links)[:3]:
                print(f"      [prod] {l}")

            # 全页扫描对照：绕过容器限制
            all_a = soup.find_all("a", href=True)
            from urllib.parse import urljoin

            full_hits = []
            for a in all_a:
                h = a["href"]
                if not h.startswith("http"):
                    h = urljoin(url, h)
                if worker._is_article_link(h, url):
                    full_hits.append(h)
            print(f"  全页扫描(不选容器): {len(full_hits)} 条")


if __name__ == "__main__":
    asyncio.run(main())
