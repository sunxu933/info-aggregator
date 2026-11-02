"""诊断 v3：北京住建委政策栏目 + 每日经济新闻（加横杠日期模式后复验）。"""
import asyncio
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.http_headers import browser_headers  # noqa: E402
from app.services.content_fetcher.fetchers.html_fetcher import (  # noqa: E402
    ARTICLE_URL_PATTERNS,
    HTMLFetcher,
)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

TARGETS = [
    ("北京-政策文件栏目", "https://zjw.beijing.gov.cn/bjjs/zwgk46/zcwj8/index.shtml"),
    ("北京-住建委主站", "https://zjw.beijing.gov.cn/"),
    ("北京-政务公开", "https://zjw.beijing.gov.cn/bjjs/zwgk46/index.shtml"),
    ("每日经济新闻", "https://www.nbd.com.cn/"),
]


def looks_like(url: str) -> bool:
    low = url.lower()
    return any(re.search(p, low) for p in ARTICLE_URL_PATTERNS)


async def dump(client: httpx.AsyncClient, fetcher: HTMLFetcher, name: str, url: str) -> None:
    print("=" * 100)
    print(f"[{name}] {url}")
    resp = await client.get(url)
    print(f"  status={resp.status_code} len={len(resp.content)}")
    if resp.status_code >= 400:
        return
    r = resp
    if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
        r.encoding = r.apparent_encoding
    soup = BeautifulSoup(r.content, "html.parser")
    links = fetcher._find_article_links(soup, url)
    print(f"  解析器产出 links={len(links)} 其中正文型={sum(1 for l in links if looks_like(l))}")
    for l in links[:12]:
        mark = "A" if looks_like(l) else "n"
        print(f"    [{mark}] {l}")

    # 北京站的文章 URL 多为 .shtml 带数字编号，单独统计
    shtml = [urljoin(url, a["href"]) for a in soup.find_all("a", href=True)
             if a["href"].lower().endswith((".shtml", ".html"))
             and re.search(r"\d{6,}", a["href"])]
    print(f"  带长数字编号的 html 链接: {len(shtml)}（前 8 条）")
    for l in shtml[:8]:
        print(f"      {l}")


async def main() -> None:
    fetcher = HTMLFetcher(timeout=25)
    async with httpx.AsyncClient(
        timeout=25, headers=browser_headers({"User-Agent": UA}), follow_redirects=True
    ) as client:
        for name, url in TARGETS:
            try:
                await dump(client, fetcher, name, url)
            except Exception as exc:
                print(f"  失败: {type(exc).__name__}: {exc}"[:160])


if __name__ == "__main__":
    asyncio.run(main())
