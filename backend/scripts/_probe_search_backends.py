"""Probe candidate keyless search backends from this machine.

Context: www.baidu.com/s consistently returns the 1,488-byte anti-bot
verification page (see scripts/_probe_baidu_endpoints.py), so the
search_supplement strategy produces ~0 candidates. This probe tests whether
Bing / Sogou / 360 / DuckDuckGo HTML endpoints are reachable AND parseable
from the same network stack the production code uses (requests, no proxy).

Evidence only — writes nothing to DB. Usage:
    python scripts/_probe_search_backends.py [query]
"""

import base64
import re
import sys
from urllib.parse import parse_qs, unquote, urlparse

import requests

sys.stdout.reconfigure(encoding="utf-8")

QUERY = sys.argv[1] if len(sys.argv) > 1 else "智慧建筑 行业资讯"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# Hosts we never want as "discoveries" (search-engine internal pages)
ENGINE_HOSTS = re.compile(
    r"(^|\.)(bing\.com|microsoft\.com|sogou\.com|so\.com|360\.cn|baidu\.com|duckduckgo\.com)$",
    re.I,
)


def decode_bing_ck(url: str) -> str:
    """Resolve a bing.com/ck/a tracking URL to the real target (u=a1<base64url>)."""
    try:
        parsed = urlparse(url)
        if "bing.com" not in (parsed.hostname or ""):
            return url
        u = parse_qs(parsed.query).get("u", [""])[0]
        if not u.startswith("a1"):
            return url
        payload = u[2:]
        payload += "=" * (-len(payload) % 4)
        return base64.urlsafe_b64decode(payload).decode("utf-8", "replace")
    except Exception:
        return url


def parse_bing(html: str, limit: int = 10) -> list[tuple[str, str, str]]:
    """Extract (title, real_url, snippet) from Bing SERP <li class="b_algo"> blocks."""
    out = []
    for block in re.finditer(r'<li class="b_algo".*?</li>', html, re.DOTALL):
        if len(out) >= limit:
            break
        b = block.group(0)
        m = re.search(r'<h2[^>]*><a[^>]+href="([^"]+)"[^>]*>(.*?)</a></h2>', b, re.DOTALL)
        if not m:
            continue
        raw_url, title_html = m.group(1), m.group(2)
        real = decode_bing_ck(raw_url.replace("&amp;", "&"))
        title = re.sub(r"<[^>]+>", "", title_html).strip()
        if ENGINE_HOSTS.match(urlparse(real).hostname or ""):
            continue
        sm = re.search(r"<p[^>]*>(.*?)</p>", b, re.DOTALL)
        snippet = re.sub(r"<[^>]+>", "", sm.group(1)).strip()[:120] if sm else ""
        out.append((title[:60], real, snippet))
    return out


def parse_sogou(html: str, limit: int = 10) -> list[tuple[str, str, str]]:
    """Extract candidates from Sogou SERP. Real URLs hidden behind /link?url=."""
    out = []
    for block in re.finditer(r'<div class="vrwrap">.*?(?=<div class="vrwrap">|$)', html, re.DOTALL):
        if len(out) >= limit:
            break
        b = block.group(0)
        m = re.search(r'<h3[^>]*>\s*<a[^>]+href="(/link\?url=[^"]+|https?://[^"]+)"[^>]*>(.*?)</a>', b, re.DOTALL)
        if not m:
            continue
        href, title_html = m.group(1), m.group(2)
        title = re.sub(r"<[^>]+>", "", title_html).strip()
        url = ("https://www.sogou.com" + href.replace("&amp;", "&")) if href.startswith("/link") else href
        if ENGINE_HOSTS.match(urlparse(url).hostname or ""):
            continue
        out.append((title[:60], url, "[sogou-link]" if href.startswith("/link") else ""))
    return out


def parse_so360(html: str, limit: int = 10) -> list[tuple[str, str, str]]:
    """Extract candidates from 360 (so.com) SERP <li class="res-list"> blocks."""
    out = []
    for block in re.finditer(r'<li class="res-list[^"]*".*?</li>', html, re.DOTALL):
        if len(out) >= limit:
            break
        b = block.group(0)
        m = re.search(r'<h3[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', b, re.DOTALL)
        if not m:
            continue
        href, title_html = m.group(1), m.group(2)
        title = re.sub(r"<[^>]+>", "", title_html).strip()
        url = href.replace("&amp;", "&")
        if ENGINE_HOSTS.match(urlparse(url).hostname or ""):
            continue
        out.append((title[:60], url, ""))
    return out


def parse_ddg(html: str, limit: int = 10) -> list[tuple[str, str, str]]:
    """Extract candidates from DuckDuckGo html endpoint (uddg= redirect param)."""
    out = []
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.DOTALL):
        if len(out) >= limit:
            break
        href, title_html = m.group(1), m.group(2)
        title = re.sub(r"<[^>]+>", "", title_html).strip()
        q = parse_qs(urlparse(href.replace("&amp;", "&")).query).get("uddg", [None])[0]
        url = unquote(q) if q else href
        if ENGINE_HOSTS.match(urlparse(url).hostname or ""):
            continue
        out.append((title[:60], url, ""))
    return out


def probe(name: str, url: str, params: dict, parser, markers: list[str]) -> None:
    print(f"\n=== {name} ===")
    print(f"GET {url} params={params}")
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=30, allow_redirects=True)
    except requests.RequestException as e:
        print(f"NETWORK-FAIL: {type(e).__name__}: {e}")
        return
    html = resp.text
    print(f"HTTP {resp.status_code}  bytes={len(html)}  final_url={resp.url}")
    hits = [m for m in markers if m.lower() in html.lower()]
    if hits:
        print(f"ANTI-BOT markers: {hits}")
    results = parser(html)
    print(f"parsed results: {len(results)}")
    for t, u, extra in results[:3]:
        print(f"  [{extra or 'ok'}] {t}  ->  {u[:110]}")


def probe_redirect_resolution(name: str, serp_url: str, params: dict, href_re: str) -> None:
    """Fetch a SERP, take the first engine-redirect links, and try to resolve them."""
    print(f"\n=== redirect resolution: {name} ===")
    try:
        resp = requests.get(serp_url, params=params, headers=HEADERS, timeout=30)
    except requests.RequestException as e:
        print(f"NETWORK-FAIL on SERP: {e}")
        return
    hrefs = [m.group(1).replace("&amp;", "&") for m in re.finditer(href_re, resp.text)][:3]
    if not hrefs:
        print("no redirect links found on SERP")
        return
    for href in hrefs:
        full = href if href.startswith("http") else urlparse(serp_url).scheme + "://" + urlparse(serp_url).netloc + href
        try:
            r = requests.get(full, headers=HEADERS, timeout=15, allow_redirects=True)
            print(f"  {r.status_code}  final={r.url[:110]}  bytes={len(r.text)}")
        except requests.RequestException as e:
            print(f"  RESOLVE-FAIL: {type(e).__name__}: {str(e)[:80]}")


def main() -> None:
    print(f"query = {QUERY!r}")
    probe(
        "Bing cn (cn.bing.com/search)",
        "https://cn.bing.com/search",
        {"q": QUERY, "count": "10"},
        parse_bing,
        ["captcha", "异常流量", "验证"],
    )
    probe(
        "Bing www (www.bing.com/search, mkt=zh-CN)",
        "https://www.bing.com/search",
        {"q": QUERY, "setmkt": "zh-CN"},
        parse_bing,
        ["captcha", "异常流量", "验证"],
    )
    probe(
        "Sogou (www.sogou.com/web)",
        "https://www.sogou.com/web",
        {"query": QUERY},
        parse_sogou,
        ["antispider", "验证码", "异常访问"],
    )
    probe(
        "360 (www.so.com/s)",
        "https://www.so.com/s",
        {"q": QUERY},
        parse_so360,
        ["验证", "antispider", "异常"],
    )
    probe(
        "DuckDuckGo html (html.duckduckgo.com/html)",
        "https://html.duckduckgo.com/html/",
        {"q": QUERY},
        parse_ddg,
        ["anomaly", "captcha"],
    )
    probe(
        "Baidu baseline (www.baidu.com/s)",
        "https://www.baidu.com/s",
        {"wd": QUERY},
        lambda _html: [],
        ["百度安全验证"],
    )


if __name__ == "__main__":
    main()
