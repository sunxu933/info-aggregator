"""Dump the tiny redirect pages returned by Sogou/360 link endpoints."""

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

r = requests.get("https://www.sogou.com/web", params={"query": QUERY}, headers=H, timeout=30)
m = re.search(r'<h3[^>]*>\s*<a[^>]+href="(/link\?url=[^"]+)"', r.text)
if m:
    href = m.group(1).replace("&amp;", "&")
    rr = requests.get("https://www.sogou.com" + href, headers=H, timeout=15, allow_redirects=True)
    print("=== sogou link page ===")
    print(rr.text)

r = requests.get("https://www.so.com/s", params={"q": QUERY}, headers=H, timeout=30)
m = re.search(r'<h3[^>]*>\s*<a[^>]+href="(https://www\.so\.com/link\?m=[^"]+)"', r.text)
if m:
    href = m.group(1).replace("&amp;", "&")
    rr = requests.get(href, headers=H, timeout=15, allow_redirects=True)
    print("=== 360 link page ===")
    print(rr.text)
