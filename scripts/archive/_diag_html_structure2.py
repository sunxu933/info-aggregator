"""诊断 v2：三个仍不行的站点 + 反查北京/广州的政策栏目真实路径。

目标：
1. 住建部 /gongkai/zc/wjk/ —— 首页能抽出 art_xxx 链接，栏目页却 0 条，为什么？
2. 深圳 /xxgk/tzgg/ —— 抽到 15 条全是栏目导航（主选择器命中噪声，fallback 未触发）
3. 天津 /xxgk_70/tzgg/ —— 0 条
4. 反查北京住建委 / 广州住建局 的真实政策栏目 URL（v1 猜的路径 404）

输出每页前 25 个 <a> 的原始 href，以及 script 里疑似数据接口的片段。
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

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

TARGETS = [
    ("住建部-政策文件库", "https://www.mohurd.gov.cn/gongkai/zc/wjk/"),
    ("住建部-政策发布", "https://www.mohurd.gov.cn/zhengcefabu/"),
    ("深圳-通知公告", "https://zjj.sz.gov.cn/xxgk/tzgg/"),
    ("天津-通知公告", "https://zfcxjs.tj.gov.cn/xxgk_70/tzgg/"),
    ("北京住建委-首页", "https://zjw.beijing.gov.cn/bjjs/gcjs/index.shtml"),
    ("北京住建委-主站", "https://zjw.beijing.gov.cn/"),
    ("广州住建局-首页", "https://zfcj.gz.gov.cn/"),
    ("中国政府网-政策解读", "https://www.gov.cn/zhengce/jiedu/"),
]

# 政策栏目关键词（用于从首页反查栏目 URL）
COLUMN_HINT = re.compile(r"(zhengce|zc|tzgg|gg|xxgk|fggz|notice|policy|gongkai|zcjd|zcfg)", re.I)


async def dump(client: httpx.AsyncClient, name: str, url: str) -> None:
    print("=" * 100)
    print(f"[{name}] {url}")
    try:
        resp = await client.get(url)
    except Exception as exc:
        print(f"  请求失败: {type(exc).__name__}: {exc}"[:200])
        return
    print(f"  status={resp.status_code} len={len(resp.content)}")
    if resp.status_code >= 400:
        return
    r = resp
    if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
        r.encoding = r.apparent_encoding
    soup = BeautifulSoup(r.content, "html.parser")

    links = soup.find_all("a", href=True)
    print(f"  <a href> 总数={len(links)}")

    # 1) 疑似正文链接（URL 特征）
    body_like = [
        (a.get_text(" ", strip=True)[:36], urljoin(url, a["href"]))
        for a in links
        if re.search(r"(art_|t20\d{6}|content_\d+|/20\d{4,}/|detail|\.shtml|\.htm)", a["href"])
    ]
    print(f"  --- 疑似正文链接 {len(body_like)} 条，前 12 条 ---")
    for t, h in body_like[:12]:
        print(f"      {t!r} -> {h}")

    if not body_like:
        # 2) 前 20 个原始链接
        print("  --- 无正文特征链接，列前 20 条原始 href ---")
        for a in links[:20]:
            t = a.get_text(" ", strip=True)[:30]
            print(f"      {t!r} -> {urljoin(url, a['href'])}")

    # 3) 从首页反查政策栏目 URL
    if name.endswith("首页") or name.endswith("主站"):
        cols = []
        for a in links:
            href = urljoin(url, a["href"])
            text = a.get_text(" ", strip=True)[:20]
            if COLUMN_HINT.search(href) and urlparse(href).netloc == urlparse(url).netloc:
                if href not in [c[1] for c in cols]:
                    cols.append((text, href))
        print(f"  --- 疑似政策栏目链接 {len(cols)} 条（取前 25）---")
        for t, h in cols[:25]:
            print(f"      {t!r} -> {h}")

    # 4) JS 数据接口痕迹
    scripts = [s.get_text() for s in soup.find_all("script") if s.get_text()]
    api_hits = []
    for s in scripts:
        for m in re.finditer(r"""["']((?:https?://|/)[^"'\s]{6,120}?(?:json|api|list|getData|interface)[^"'\s]{0,60})["']""", s, re.I):
            api_hits.append(m.group(1))
        for m in re.finditer(r"""url\s*:\s*["']([^"']{6,140})["']""", s):
            api_hits.append(m.group(1))
    if api_hits:
        print(f"  --- script 里的数据接口线索（去重后前 12）---")
        for h in list(dict.fromkeys(api_hits))[:12]:
            print(f"      {h}")


async def main() -> None:
    async with httpx.AsyncClient(
        timeout=25, headers=browser_headers({"User-Agent": UA}), follow_redirects=True
    ) as client:
        for name, url in TARGETS:
            await dump(client, name, url)


if __name__ == "__main__":
    asyncio.run(main())
