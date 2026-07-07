#!/usr/bin/env python
"""
RSS URL auto-discovery for 明源 (mydc.com) and 克而瑞 (cric.com).
Strategy:
  1. Fetch homepage HTML, parse <link rel="alternate" type="application/rss+xml">
  2. Probe common RSS paths: /feed /rss /atom.xml /rss.xml /feed.xml /feed/ /index.xml
  3. Return whatever is found
"""
import sys
import re
from pathlib import Path
from urllib.parse import urljoin
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

DOMAINS = {
    "明源-https": "https://www.mydc.com",
    "明源-http":  "http://www.mydc.com",
    "克而瑞-com": "https://www.cric.com",
    "克而瑞-cn":  "https://www.cric.cn",
    "克而瑞-ccn": "https://www.cric.com.cn",
}

COMMON_PATHS = [
    "/feed", "/rss", "/atom.xml", "/rss.xml", "/feed.xml",
    "/feed/", "/rss/", "/index.xml", "/index.rss",
    "/news/rss", "/news/feed", "/news/rss.xml",
    "/article/rss", "/article/feed",
    "/api/rss", "/api/feed",
    "/news/", "/research/", "/insights/",
]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"


def discover_via_homepage(base_url: str) -> list[str]:
    """Parse <link rel='alternate' type='application/rss+xml'> from homepage."""
    found = []
    try:
        resp = requests.get(
            base_url,
            headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"},
            timeout=15,
            allow_redirects=True,
        )
        resp.raise_for_status()
        html = resp.text
        # Match all RSS/Atom link tags
        for pattern in [
            r'<link[^>]*rel=["\']alternate["\'][^>]*type=["\']application/rss\+xml["\'][^>]*href=["\']([^"\']+)["\']',
            r'<link[^>]*type=["\']application/rss\+xml["\'][^>]*rel=["\']alternate["\'][^>]*href=["\']([^"\']+)["\']',
            r'<link[^>]*rel=["\']alternate["\'][^>]*type=["\']application/atom\+xml["\'][^>]*href=["\']([^"\']+)["\']',
        ]:
            for m in re.finditer(pattern, html, re.IGNORECASE):
                href = m.group(1).strip()
                if href:
                    found.append(urljoin(base_url, href))
    except Exception as e:
        print(f"  [homepage] ERROR: {e}")
    return found


def discover_via_probing(base_url: str) -> list[tuple[str, str, int]]:
    """Try common RSS paths in parallel."""
    found = []
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})

    def probe(path: str) -> tuple[str, str, int] | None:
        url = base_url.rstrip("/") + path
        try:
            resp = session.get(url, timeout=5, allow_redirects=True)
            ct = resp.headers.get("Content-Type", "").lower()
            if resp.status_code == 200 and ("xml" in ct or "rss" in ct or "atom" in ct):
                head = resp.text[:500].lower()
                if ("<rss" in head or "<feed" in head or "<?xml" in resp.text[:100]):
                    return (url, ct, len(resp.text))
        except Exception:
            return None
        return None

    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(probe, p): p for p in COMMON_PATHS}
        for fut in as_completed(futures, timeout=60):
            r = fut.result()
            if r:
                found.append(r)
                print(f"  ✓ HIT: {r[0]}  ({r[1]}, {r[2]} bytes)", flush=True)
    return found


def main():
    for name, base in DOMAINS.items():
        print(f"\n========== {name} ({base}) ==========")
        print("[1] Parse homepage link tags...")
        homepage_hits = discover_via_homepage(base)
        for u in homepage_hits:
            print(f"  ✓ <link>: {u}")
        if not homepage_hits:
            print("  (no <link rel='alternate' type='application/rss+xml'> found)")

        print("[2] Probe common paths...")
        probe_hits = discover_via_probing(base)
        if not probe_hits:
            print("  (no common RSS path returned valid XML)")

        print("\n--- Summary ---")
        if homepage_hits or probe_hits:
            print(f"  RSS URL(s) for {name}:")
            for u in homepage_hits:
                print(f"    homepage: {u}")
            for u, ct, size in probe_hits:
                print(f"    probe:    {u}  ({ct}, {size}B)")
        else:
            print(f"  ❌ NO RSS FOUND for {name}")
            print(f"  → 需要改成网页爬取模式")


if __name__ == "__main__":
    main()