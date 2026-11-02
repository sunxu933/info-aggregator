"""政策信源探针：验证候选 URL 的可达性 + 列表页可解析性。

用途
----
在把政府/媒体政策源写入 sources 表**之前**，先验证两件事：

1. HTTP 可达（不是反爬验证页 / 404 / 超时）
2. **用生产同款解析器**（``HTMLFetcher._find_article_links``）能抽出文章链接

第 2 点是关键：政府网站 CMS 各异，有的列表页用 table 排版、有的用 JS 渲染。
用生产解析器离线跑一遍（不逐篇抓正文），能提前筛掉"能打开但抓不到东西"的源。

用法::

    python -u scripts/_probe_policy_sources.py                # 跑全部候选
    python -u scripts/_probe_policy_sources.py --only mohurd    # 只跑名字含 mohurd 的
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.http_headers import browser_headers  # noqa: E402
from app.services.content_fetcher.fetchers.html_fetcher import HTMLFetcher  # noqa: E402

# 候选政策信源：部委级 + 重点城市住建局 + 权威媒体政策频道
CANDIDATES: list[dict[str, Any]] = [
    # ---- 部委级 ----
    {"name": "住建部-政策发布", "url": "https://www.mohurd.gov.cn/gongkai/zhengce/index.html", "tier": "ministry"},
    {"name": "住建部-首页", "url": "https://www.mohurd.gov.cn/", "tier": "ministry"},
    {"name": "中国政府网-政策", "url": "https://www.gov.cn/zhengce/", "tier": "ministry"},
    {"name": "中国政府网-部门文件", "url": "https://www.gov.cn/zhengce/bumenwenjian/", "tier": "ministry"},
    {"name": "央行-政策发布", "url": "http://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html", "tier": "ministry"},
    {"name": "自然资源部-政策", "url": "https://www.mnr.gov.cn/dt/ywbb/", "tier": "ministry"},
    # ---- 一线城市住建局 ----
    {"name": "北京住建委-政策", "url": "https://zjw.beijing.gov.cn/bjjs/gcjs/index.shtml", "tier": "city"},
    {"name": "上海房管局-政策", "url": "https://fgj.sh.gov.cn/zcjd/index.html", "tier": "city"},
    {"name": "广州住建局-通知公告", "url": "https://zfcj.gz.gov.cn/tzgg/", "tier": "city"},
    {"name": "深圳住建局-通知公告", "url": "https://zjj.sz.gov.cn/xxgk/tzgg/", "tier": "city"},
    # ---- 新一线/强二线 ----
    {"name": "成都住建局-政策", "url": "https://cdzj.chengdu.gov.cn/", "tier": "city"},
    {"name": "杭州住建局-通知", "url": "https://cxjw.hangzhou.gov.cn/", "tier": "city"},
    {"name": "南京住建局-通知公告", "url": "https://fcj.nanjing.gov.cn/", "tier": "city"},
    {"name": "武汉住建局-通知公告", "url": "https://zj.wuhan.gov.cn/", "tier": "city"},
    {"name": "苏州住建局-公告", "url": "https://zjj.suzhou.gov.cn/", "tier": "city"},
    {"name": "青岛住建局-通知公告", "url": "http://zjj.qingdao.gov.cn/", "tier": "city"},
    {"name": "天津住建委-通知公告", "url": "https://zfcxjs.tj.gov.cn/", "tier": "city"},
    {"name": "重庆住建委-通知公告", "url": "https://zfcxjw.cq.gov.cn/", "tier": "city"},
    {"name": "长沙住建局-通知公告", "url": "https://zj.changsha.gov.cn/", "tier": "city"},
    {"name": "郑州住建局-通知公告", "url": "https://zzjs.zhengzhou.gov.cn/", "tier": "city"},
    {"name": "合肥住建局-通知公告", "url": "https://zj.hefei.gov.cn/", "tier": "city"},
    # ---- 权威媒体政策频道 ----
    {"name": "中房网-政策", "url": "https://www.chinafang.com/", "tier": "media"},
    {"name": "中国房地产报-政策", "url": "https://www.cihnews.com/", "tier": "media"},
    {"name": "澎湃地产", "url": "https://www.thepaper.cn/channel_25950", "tier": "media"},
    {"name": "证券时报-地产", "url": "https://www.stcn.com/", "tier": "media"},
    {"name": "经济观察网-地产", "url": "http://www.eeo.com.cn/", "tier": "media"},
    {"name": "每日经济新闻-地产", "url": "https://www.nbd.com.cn/", "tier": "media"},
]

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


async def probe_one(client: httpx.AsyncClient, fetcher: HTMLFetcher, cand: dict[str, Any]) -> dict[str, Any]:
    """抓一次列表页，用生产解析器统计能抽出多少文章链接。"""
    name = cand["name"]
    url = cand["url"]
    out: dict[str, Any] = {
        "name": name,
        "url": url,
        "tier": cand["tier"],
        "status": None,
        "links": 0,
        "same_host": 0,
        "sample_links": [],
        "error": None,
    }
    try:
        resp = await client.get(url)
        out["status"] = resp.status_code
        if resp.status_code >= 400:
            out["error"] = f"HTTP {resp.status_code}"
            return out
        ctype = resp.headers.get("content-type", "")
        if "html" not in ctype.lower():
            out["error"] = f"非 HTML: {ctype[:40]}"
            return out

        soup = BeautifulSoup(resp.content, "html.parser")
        links = fetcher._find_article_links(soup, url)
        out["links"] = len(links)
        out["sample_links"] = links[:3]
        from urllib.parse import urlparse
        base_host = urlparse(url).netloc
        out["same_host"] = sum(1 for l in links if urlparse(l).netloc == base_host)
        # 反爬常见特征：页面里全是"请输入验证码/安全验证"
        text = soup.get_text(" ", strip=True)[:2000]
        for marker in ("验证码", "安全验证", "访问过于频繁", "人机验证"):
            if marker in text:
                out["error"] = f"疑似反爬: {marker}"
                break
    except Exception as exc:  # 网络层异常也要记录，源才不会被误入库
        out["error"] = f"{type(exc).__name__}: {exc}"[:120]
    return out


async def main(only: str | None) -> None:
    cands = CANDIDATES
    if only:
        cands = [c for c in CANDIDATES if only.lower() in c["name"].lower() or only.lower() in c["url"].lower()]

    fetcher = HTMLFetcher(timeout=25)
    results: list[dict[str, Any]] = []
    async with httpx.AsyncClient(
        timeout=25,
        headers=browser_headers({"User-Agent": UA}),
        follow_redirects=True,
    ) as client:
        for cand in cands:
            r = await probe_one(client, fetcher, cand)
            results.append(r)
            flag = "OK " if (r["status"] == 200 and r["links"] > 0 and not r["error"]) else "BAD"
            print(
                f"[{flag}] {r['name']:<26} status={r['status']} links={r['links']:>3} "
                f"same_host={r['same_host']:>3} err={r['error']}",
                flush=True,
            )

    good = [r for r in results if r["status"] == 200 and r["links"] > 0 and not r["error"]]
    print(f"\n=== 可用 {len(good)}/{len(results)} ===")
    for r in good:
        print(f"  {r['name']:<26} {r['url']}  links={r['links']}")
        for s in r["sample_links"]:
            print(f"      - {s}")

    out_path = Path(__file__).resolve().parent.parent.parent / "logs" / "_probe_policy_sources.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=2)
    print(f"\n明细已写入 {out_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default=None, help="只跑名字/URL 含该子串的候选")
    args = parser.parse_args()
    asyncio.run(main(args.only))
