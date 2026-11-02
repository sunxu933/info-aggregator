"""政策信源探针 v2：用修复后的解析器 + 正确的栏目页 URL 复验。

与 v1 的区别：
1. 候选 URL 换成**实测存在**的栏目页路径（v1 大量 404 是路径猜错，不是站点不可用）；
2. 解析器已扩了中文政府站 URL 模式（见 html_fetcher._find_links_by_pattern）；
3. 额外统计"日期型文章链接"占比 —— 政策栏目页应大部分是正文页。

用法::  python -u scripts/_probe_policy_sources2.py
"""
import asyncio
import json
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

# 部委级 + 城市住建局 + 权威媒体（URL 均来自实际页面的链接结构，非猜测）
CANDIDATES: list[dict[str, str]] = [
    # ---- 部委级 ----
    {"name": "住建部-政策文件", "url": "https://www.mohurd.gov.cn/gongkai/zc/wjk/", "tier": "ministry"},
    {"name": "住建部-政策发布", "url": "https://www.mohurd.gov.cn/zhengcefabu/", "tier": "ministry"},
    {"name": "住建部-政策解读", "url": "https://www.mohurd.gov.cn/xinwen/jsyw/", "tier": "ministry"},
    {"name": "中国政府网-政策", "url": "https://www.gov.cn/zhengce/", "tier": "ministry"},
    {"name": "中国政府网-政策解读", "url": "https://www.gov.cn/zhengce/jiedu/", "tier": "ministry"},
    {"name": "央行-沟通交流", "url": "http://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html", "tier": "ministry"},
    {"name": "自然资源部-要闻", "url": "https://www.mnr.gov.cn/dt/ywbb/", "tier": "ministry"},
    # ---- 城市住建局 ----
    {"name": "上海房管局-政策解读", "url": "https://fgj.sh.gov.cn/zcjd/index.html", "tier": "city"},
    {"name": "天津住建委-通知公告", "url": "https://zfcxjs.tj.gov.cn/xxgk_70/tzgg/", "tier": "city"},
    {"name": "天津住建委-图片新闻", "url": "https://zfcxjs.tj.gov.cn/xwzx_70/tpxw/", "tier": "city"},
    {"name": "重庆住建委-政府公告", "url": "https://zfcxjw.cq.gov.cn/zwxx_166/gsgg/", "tier": "city"},
    {"name": "重庆住建委-住房保障", "url": "https://zfcxjw.cq.gov.cn/zwxx_166/bmdt/bmdt_23631/", "tier": "city"},
    {"name": "深圳住建局-通知公告", "url": "https://zjj.sz.gov.cn/xxgk/tzgg/", "tier": "city"},
    {"name": "深圳住建局-规划计划", "url": "https://zjj.sz.gov.cn/xxgk/ghjh/", "tier": "city"},
    {"name": "南京住建局-政务动态", "url": "https://fcj.nanjing.gov.cn/dtxx/zwdt/", "tier": "city"},
    # ---- 权威媒体 ----
    {"name": "证券时报", "url": "https://www.stcn.com/", "tier": "media"},
    {"name": "每日经济新闻", "url": "https://www.nbd.com.cn/", "tier": "media"},
]

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# 正文页特征：URL 含日期段/长编号，或含常见正文路径段
ARTICLE_HINT = re.compile(
    r"/20\d{4,}/|t20\d{6}|content_\d+|/art(?:/|_)|/detail/|/article/"
)


async def probe_one(client: httpx.AsyncClient, fetcher: HTMLFetcher, cand: dict[str, str]) -> dict:
    name, url = cand["name"], cand["url"]
    out = {"name": name, "url": url, "tier": cand["tier"], "status": None,
           "links": 0, "article_like": 0, "sample": [], "error": None}
    try:
        resp = await client.get(url)
        out["status"] = resp.status_code
        if resp.status_code >= 400:
            out["error"] = f"HTTP {resp.status_code}"
            return out
        r = resp
        if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
            r.encoding = r.apparent_encoding
        soup = BeautifulSoup(r.content, "html.parser")
        links = fetcher._find_article_links(soup, url)
        out["links"] = len(links)
        out["article_like"] = sum(1 for l in links if ARTICLE_HINT.search(l))
        out["sample"] = links[:3]
        text = soup.get_text(" ", strip=True)[:2000]
        for marker in ("验证码", "安全验证", "访问过于频繁", "人机验证", "请输入验证码"):
            if marker in text:
                out["error"] = f"疑似反爬: {marker}"
                break
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"[:120]
    return out


async def main() -> None:
    fetcher = HTMLFetcher(timeout=25)
    results = []
    async with httpx.AsyncClient(
        timeout=25, headers=browser_headers({"User-Agent": UA}), follow_redirects=True
    ) as client:
        for cand in CANDIDATES:
            r = await probe_one(client, fetcher, cand)
            results.append(r)
            flag = "OK " if (r["status"] == 200 and r["links"] > 0 and not r["error"]) else "BAD"
            print(
                f"[{flag}] {r['name']:<22} status={r['status']} links={r['links']:>3} "
                f"正文型={r['article_like']:>3} err={r['error']}",
                flush=True,
            )

    good = [r for r in results if r["status"] == 200 and r["links"] > 0 and not r["error"]]
    print(f"\n=== 可用 {len(good)}/{len(results)} ===")
    for r in good:
        print(f"  {r['name']:<22} {r['url']}  links={r['links']} 正文型={r['article_like']}")
        for s in r["sample"]:
            print(f"      - {s}")

    out_path = Path(__file__).resolve().parent.parent.parent / "logs" / "_probe_policy_sources2.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n明细: {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
