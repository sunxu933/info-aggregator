"""Probe whether Sogou / 360 engine-redirect endpoints can be resolved to real URLs.

Companion to _probe_search_backends.py. Evidence only — writes nothing.
"""

import re
import sys

import requests

sys.stdout.reconfigure(encoding="utf-8")

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)
H = {"User-Agent": UA, "Accept": "text/html", "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
QUERY = "智慧建筑 行业资讯"


def probe_sogou() -> None:
    r = requests.get("https://www.sogou.com/web", params={"query": QUERY}, headers=H, timeout=30)
    hrefs = [
        m.group(1).replace("&amp;", "&")
        for m in re.finditer(r'<h3[^>]*>\s*<a[^>]+href="(/link\?url=[^"]+)"', r.text)
    ][:3]
    print(f"sogou: SERP {r.status_code}, {len(hrefs)} /link?url= samples")
    for h in hrefs:
        try:
            rr = requests.get("https://www.sogou.com" + h, headers=H, timeout=15, allow_redirects=True)
            print(f"  {rr.status_code}  final={rr.url[:110]}  bytes={len(rr.text)}")
        except requests.RequestException as e:
            print(f"  RESOLVE-FAIL {type(e).__name__}: {str(e)[:80]}")


def probe_so360() -> None:
    r = requests.get("https://www.so.com/s", params={"q": QUERY}, headers=H, timeout=30)
    hrefs = [
        m.group(1).replace("&amp;", "&")
        for m in re.finditer(r'<h3[^>]*>\s*<a[^>]+href="(https://www\.so\.com/link\?m=[^"]+)"', r.text)
    ][:3]
    print(f"360: SERP {r.status_code}, {len(hrefs)} /link?m= samples")
    for h in hrefs:
        try:
            rr = requests.get(h, headers=H, timeout=15, allow_redirects=True)
            print(f"  {rr.status_code}  final={rr.url[:110]}  bytes={len(rr.text)}")
        except requests.RequestException as e:
            print(f"  RESOLVE-FAIL {type(e).__name__}: {str(e)[:80]}")


if __name__ == "__main__":
    probe_sogou()
    probe_so360()
