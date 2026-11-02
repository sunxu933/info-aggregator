"""诊断：为什么 HTMLFetcher 在这些中文政府站上 links=0。

抓几个"200 但抽不到链接"的页面，把真实 HTML 结构打印出来：
- 所有 <a> 链接的前 40 条（文本 + href）
- 承载这些链接的祖先标签/class 特征

目的：找出 HTMLFetcher._find_article_links 的选择器集合漏掉了哪类结构。
"""
import asyncio
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.http_headers import browser_headers  # noqa: E402
from app.services.content_fetcher.fetchers.html_fetcher import HTMLFetcher  # noqa: E402

TARGETS = [
    "https://www.mohurd.gov.cn/",
    "https://fgj.sh.gov.cn/zcjd/index.html",
    "https://zfcxjs.tj.gov.cn/",
    "https://zfcxjw.cq.gov.cn/",
    "http://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html",
    "https://www.mnr.gov.cn/dt/ywbb/",
    "https://cxjw.hangzhou.gov.cn/",
    "https://www.thepaper.cn/channel_25950",
    "http://www.eeo.com.cn/",
]

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


async def dump(client: httpx.AsyncClient, url: str) -> None:
    print("=" * 100)
    print(f"URL: {url}")
    try:
        resp = await client.get(url)
    except Exception as exc:
        print(f"  请求失败: {type(exc).__name__}: {exc}"[:200])
        return
    print(f"  status={resp.status_code} len={len(resp.content)}")
    if resp.status_code >= 400:
        return

    # 编码嗅探：中文政府站常见 GB2312/GBK
    r = resp
    if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
        r.encoding = r.apparent_encoding
    soup = BeautifulSoup(r.content, "html.parser")

    base = url
    all_links = soup.find_all("a", href=True)
    print(f"  <a href> 总数 = {len(all_links)}")

    # 看链接都挂在什么结构里
    parents: dict[str, int] = {}
    for a in all_links[:200]:
        p = a.parent
        key = f"{p.name}.{'.'.join(p.get('class') or [])}"
        parents[key] = parents.get(key, 0) + 1
    top = sorted(parents.items(), key=lambda kv: -kv[1])[:8]
    print(f"  链接父节点 top: {top}")

    # 抽前 25 个"看起来像文章"的链接（文本带日期或含详情的 href）
    dated = re.compile(r"(20\d{2})[-/年.]?(\d{1,2})[-/月.]?(\d{1,2})|t20\d{6}|_\d{6,}")
    print("  --- 疑似文章链接（前 25）---")
    n = 0
    for a in all_links:
        href = a["href"].strip()
        text = a.get_text(" ", strip=True)[:40]
        if not text:
            continue
        if dated.search(href) or dated.search(text) or "content" in href or "detail" in href:
            print(f"    [{a.parent.name}.{'.'.join(a.parent.get('class') or [])}] {text!r} -> {urljoin(base, href)}")
            n += 1
            if n >= 25:
                break
    if n == 0:
        print("    (无日期型链接，抽样前 20 条普通链接)")
        for a in all_links[:20]:
            text = a.get_text(" ", strip=True)[:40]
            if text:
                print(f"    [{a.parent.name}.{'.'.join(a.parent.get('class') or [])}] {text!r} -> {urljoin(base, a['href'])}")


async def main() -> None:
    fetcher = HTMLFetcher(timeout=25)
    async with httpx.AsyncClient(
        timeout=25,
        headers=browser_headers({"User-Agent": UA}),
        follow_redirects=True,
    ) as client:
        for url in TARGETS:
            await dump(client, url)


if __name__ == "__main__":
    asyncio.run(main())
