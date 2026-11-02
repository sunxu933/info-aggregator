"""诊断：中文政府站正文页的发布日期藏在哪。

抓几个已入库政策文章的正文页，打印:
- 所有 meta 标签（name/property -> content）
- 正文前 400 字
- 文本里含日期的节点及其祖先标签/class
"""
import asyncio
import re
import sys
from pathlib import Path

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
    ("广州-房屋征收补偿办法", "https://zfcj.gz.gov.cn/zwgk/zcfg/index.html"),
    ("住建部-政策文件", "https://www.mohurd.gov.cn/"),
    ("上海-政策解读", "https://fgj.sh.gov.cn/zcjd/index.html"),
]

DATE_TEXT = re.compile(r"(20\d{2})\s*[-年/.]\s*(\d{1,2})\s*[-月/.]\s*(\d{1,2})")


async def dump(client: httpx.AsyncClient, name: str, url: str) -> None:
    print("=" * 100)
    print(f"[{name}] {url}")
    resp = await client.get(url)
    r = resp
    if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
        r.encoding = r.apparent_encoding
    soup = BeautifulSoup(r.content, "html.parser")

    print("  --- meta 标签 ---")
    for m in soup.find_all("meta"):
        name = m.get("name") or m.get("property") or ""
        content = (m.get("content") or "")[:70]
        if name and content and name.lower() not in ("viewport", "keywords", "description"):
            print(f"    {name:<28} = {content}")

    print("  --- 含日期的文本节点（前 8）---")
    n = 0
    for text_node in soup.find_all(string=True):
        raw = str(text_node).strip()
        if not raw or len(raw) > 120:
            continue
        if DATE_TEXT.search(raw):
            p = text_node.parent
            chain = []
            cur = p
            for _ in range(3):
                if cur is None:
                    break
                chain.append(f"{cur.name}.{'.'.join(cur.get('class') or [])}".rstrip("."))
                cur = cur.parent
            print(f"    {' > '.join(chain)}  ::  {raw[:60]}")
            n += 1
            if n >= 8:
                break
    if n == 0:
        print("    (未找到日期文本节点)")


async def main() -> None:
    async with httpx.AsyncClient(
        timeout=25, headers=browser_headers({"User-Agent": UA}), follow_redirects=True
    ) as client:
        for name, url in TARGETS:
            try:
                await dump(client, name, url)
            except Exception as exc:
                print(f"  失败: {type(exc).__name__}: {exc}"[:150])


if __name__ == "__main__":
    asyncio.run(main())
