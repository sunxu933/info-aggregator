"""候选政策源探测：robots + 可达性 + 能解析出多少政策类链接。

用法: python -u scripts/_probe_policy_candidates.py
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from app.core.http_headers import browser_headers  # noqa: E402
from app.services.content_fetcher.workers.web_worker import WebWorker  # noqa: E402

# (显示名, 城市, URL)
CANDIDATES = [
    ("成都市住建局-行政规范性文件", "成都",
     "https://cdzj.chengdu.gov.cn/gkml/xzgfxwj/column-index-1.shtml"),
    ("成都市住建局-其他文件", "成都",
     "https://cdzj.chengdu.gov.cn/gkml/qtwj/column-index-1.shtml"),
    ("杭州市房管局-政策文件及解读", "杭州",
     "https://fgj.hangzhou.gov.cn/col/col1229243528/index.html"),
    ("杭州市城乡建设委员会-行政规范性文件", "杭州",
     "https://cxjw.hangzhou.gov.cn/col/col1229486199"),
    ("武汉市住房和城市更新局-规范性文件", "武汉",
     "https://zgj.wuhan.gov.cn/xxgk"),
    ("武汉市住房和城市更新局-城市更新政策", "武汉",
     "https://zgj.wuhan.gov.cn/ztzl/wgshcsgx/"),
    ("苏州市住建局-政策法规", "苏州",
     "https://zfcjj.suzhou.gov.cn/szszjj/zcfg1/nav_list_zcfgfl.shtml"),
    ("西安市住建局-法规文件", "西安",
     "https://zjj.xa.gov.cn/zw/zfxxgkml/fgwj/1.html"),
]

# 政策类文种（判定链接是否像政策文件）
POLICY_MARKERS = (
    "通知", "办法", "意见", "规定", "条例", "细则", "公告", "通告", "公示",
    "决定", "批复", "方案", "规划", "指引", "规则", "政策", "措施", "新政", "新规",
)


async def probe(name: str, city: str, url: str) -> dict:
    out = {"name": name, "city": city, "url": url}
    headers = browser_headers({"User-Agent": WebWorker.DEFAULT_USER_AGENT})
    try:
        async with httpx.AsyncClient(
            timeout=25, headers=headers, follow_redirects=True
        ) as client:
            # robots
            from urllib.parse import urlparse

            p = urlparse(url)
            robots_url = f"{p.scheme}://{p.netloc}/robots.txt"
            try:
                r = await client.get(robots_url)
                robots_ok = r.status_code == 200
                disallow = []
                if robots_ok:
                    for line in r.text.splitlines():
                        line = line.strip()
                        if line.startswith("Disallow:") and line.split(":", 1)[1].strip():
                            disallow.append(line.split(":", 1)[1].strip())
            except Exception as exc:
                robots_ok = None
                disallow = [f"robots 取不到: {exc}"]

            resp = await client.get(url)
            out["status"] = resp.status_code
            out["robots_ok"] = robots_ok
            out["disallow"] = disallow
            if resp.status_code >= 400:
                return out
            r = resp
            if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
                r.encoding = r.apparent_encoding

            worker = WebWorker(article_parser=None)
            links = worker._extract_links_from_html(r.text, url)
            # 取链接文本，统计政策类比例
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(r.text, "html.parser")
            texts: dict[str, str] = {}
            for a in soup.find_all("a", href=True):
                t = a.get_text(" ", strip=True)
                if t:
                    texts[a["href"]] = t
            policy_hits = []
            for href, text in texts.items():
                if any(m in text for m in POLICY_MARKERS):
                    policy_hits.append((href, text))
            out["total_links"] = len(links)
            out["policy_links"] = len(policy_hits)
            out["samples"] = [t for _h, t in policy_hits[:6]]
    except Exception as exc:
        out["status"] = f"ERR {type(exc).__name__}: {exc}"[:120]
    return out


async def main() -> None:
    print(f"探测 {len(CANDIDATES)} 个候选源\n")
    for name, city, url in CANDIDATES:
        r = await probe(name, city, url)
        print(f"=== {name}（{city}）")
        print(f"  {r['url']}")
        print(f"  HTTP={r.get('status')}  robots可取={r.get('robots_ok')}  "
              f"Disallow={r.get('disallow')}")
        if r.get("total_links") is not None:
            hits = r.get("policy_links", 0)
            total = r.get("total_links", 0)
            ratio = hits * 100 // max(total, 1)
            print(f"  解析出链接 {total}，其中像政策 {hits}（{ratio}%）")
            for s in r.get("samples", []):
                print(f"    · {s[:60]}")
        print()


asyncio.run(main())
