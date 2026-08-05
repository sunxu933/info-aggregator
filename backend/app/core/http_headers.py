"""Common HTTP constants for content fetching.

Full browser-like headers to avoid anti-bot blocks (CSDN 521, Zhihu 403, etc.).
Plain httpx requests with only a User-Agent are fingerprintable as bots;
real browsers send Accept / Accept-Language / Sec-Fetch-* etc.
"""

# Browser-like User-Agent (Chrome 126 on Windows)
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Full browser-like headers for GET requests (HTML pages, article links, RSS)
BROWSER_HEADERS = {
    "User-Agent": BROWSER_USER_AGENT,
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

# Minimal browser-like headers (for API-ish / JSON endpoints)
BROWSER_JSON_HEADERS = {
    "User-Agent": BROWSER_USER_AGENT,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
}


def browser_headers(extra: dict | None = None) -> dict:
    """Return a copy of BROWSER_HEADERS, optionally merged with extra headers."""
    h = dict(BROWSER_HEADERS)
    if extra:
        h.update(extra)
    return h
