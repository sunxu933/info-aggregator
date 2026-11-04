"""临时：从河南省住建厅首页找"政策文件/通知公告"栏目的真实 URL。"""
import asyncio
import os
import re
import sys

os.environ["CELERY_WORKER"] = "1"
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx  # noqa: E402
from bs4 import BeautifulSoup  # noqa: E402

from app.core.http_headers import browser_headers  # noqa: E402
from app.services.content_fetcher.workers.web_worker import WebWorker  # noqa: E402

HINTS = ("政策", "通知", "文件", "公开", "公告", "规章", "政务")


async def main() -> None:
    headers = browser_headers({"User-Agent": WebWorker.DEFAULT_USER_AGENT})
    async with httpx.AsyncClient(
        timeout=25, headers=headers, follow_redirects=True
    ) as c:
        for base in ("https://hnjs.henan.gov.cn/", "https://jst.sc.gov.cn/"):
            try:
                r = await c.get(base)
            except Exception as exc:
                print(f"{base} ERR {exc}")
                continue
            print(f"=== {base} HTTP={r.status_code}")
            if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
                r.encoding = r.apparent_encoding
            soup = BeautifulSoup(r.text, "html.parser")
            seen = set()
            for a in soup.find_all("a", href=True):
                text = a.get_text(" ", strip=True)
                href = a["href"]
                if not any(h in text for h in HINTS):
                    continue
                if href.startswith("/"):
                    href = base.rstrip("/") + href
                key = (text, href)
                if key in seen:
                    continue
                seen.add(key)
                print(f"  {text[:22]:<24} {href[:96]}")
            print()


asyncio.run(main())
