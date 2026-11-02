"""政策信源探针 v3：修复后的解析器 + 反查到的真实栏目 URL。

v2 的结论：
- 解析器扩词后 12/17 可用；
- 住建部栏目页是 JS 渲染（<a> 总数 0），只有首页能抽出政策文章；
- 天津通知公告同样是 JS 渲染（文章链接写在 script 里），要用图片新闻栏目；
- 深圳文章链接形态是 post_<数字>，且主选择器只命中导航 —— 已修；
- 北京/广州的真实政策栏目路径已从首页反查出来。

用法::  python -u scripts/_probe_policy_sources3.py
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
from app.services.content_fetcher.fetchers.html_fetcher import (  # noqa: E402
    ARTICLE_URL_PATTERNS,
    HTMLFetcher,
)

CANDIDATES: list[dict[str, str]] = [
    # ---- 部委级 ----
    {"name": "住建部-首页", "url": "https://www.mohurd.gov.cn/", "tier": "ministry"},
    {"name": "中国政府网-政策", "url": "https://www.gov.cn/zhengce/", "tier": "ministry"},
    {"name": "央行-沟通交流", "url": "http://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html", "tier": "ministry"},
    {"name": "自然资源部-要闻", "url": "https://www.mnr.gov.cn/dt/ywbb/", "tier": "ministry"},
    # ---- 一线 ----
    {"name": "北京住建委-政策文件", "url": "https://zjw.beijing.gov.cn/bjjs/zwgk46/zcwj8/index.shtml", "tier": "city"},
    {"name": "北京住建委-公租房", "url": "https://zjw.beijing.gov.cn/bjjs/zfbz/ggzlzf/index.shtml", "tier": "city"},
    {"name": "上海房管局-政策解读", "url": "https://fgj.sh.gov.cn/zcjd/index.html", "tier": "city"},
    {"name": "广州住建局-政策法规", "url": "http://zfcj.gz.gov.cn/zwgk/zcfg/index.html", "tier": "city"},
    {"name": "广州住建局-通知公告", "url": "http://zfcj.gz.gov.cn/zjyw/wygl/tzgg/index.html", "tier": "city"},
    {"name": "广州住建局-房屋征收补偿", "url": "http://zfcj.gz.gov.cn/zjyw/fwgl/zwxx/fwzscq/index.html", "tier": "city"},
    {"name": "深圳住建局-通知公告", "url": "https://zjj.sz.gov.cn/xxgk/tzgg/", "tier": "city"},
    # ---- 其他重点城市 ----
    {"name": "天津住建委-图片新闻", "url": "https://zfcxjs.tj.gov.cn/xwzx_70/tpxw/", "tier": "city"},
    {"name": "天津住建委-规范性文件", "url": "https://zfcxjs.tj.gov.cn/xxgk_70/zcwj/wfwj/zcxwj/", "tier": "city"},
    {"name": "天津住建委-政策解读", "url": "https://zfcxjs.tj.gov.cn/xxgk_70/zcjdx/", "tier": "city"},
    {"name": "天津住建委-房地产公示", "url": "https://zfcxjs.tj.gov.cn/xxgk_70/fdcscglgsgg/", "tier": "city"},
    {"name": "重庆住建委-政府公告", "url": "https://zfcxjw.cq.gov.cn/zwxx_166/gsgg/", "tier": "city"},
    {"name": "重庆住建委-住房保障", "url": "https://zfcxjw.cq.gov.cn/zwxx_166/bmdt/bmdt_23631/", "tier": "city"},
    {"name": "南京住建局-政务动态", "url": "https://fcj.nanjing.gov.cn/dtxx/zwdt/", "tier": "city"},
    # ---- 权威媒体 ----
    {"name": "证券时报", "url": "https://www.stcn.com/", "tier": "media"},
    {"name": "每日经济新闻", "url": "https://www.nbd.com.cn/", "tier": "media"},
]

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def looks_like_article(url: str) -> bool:
    low = url.lower()
    return any(re.search(p, low) for p in ARTICLE_URL_PATTERNS)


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
        out["article_like"] = sum(1 for l in links if looks_like_article(l))
        out["sample"] = links[:3]
        text = soup.get_text(" ", strip=True)[:2000]
        for marker in ("验证码", "安全验证", "访问过于频繁", "人机验证"):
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
            flag = "OK " if (r["status"] == 200 and r["article_like"] > 0 and not r["error"]) else "BAD"
            print(
                f"[{flag}] {r['name']:<24} status={r['status']} links={r['links']:>3} "
                f"正文型={r['article_like']:>3} err={r['error']}",
                flush=True,
            )

    good = [r for r in results if r["status"] == 200 and r["article_like"] > 0 and not r["error"]]
    print(f"\n=== 可用 {len(good)}/{len(results)} ===")
    for r in good:
        print(f"  {r['name']:<24} {r['url']}  links={r['links']} 正文型={r['article_like']}")
        for s in r["sample"]:
            print(f"      - {s}")

    out_path = Path(__file__).resolve().parent.parent.parent / "logs" / "_probe_policy_sources3.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n明细: {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
