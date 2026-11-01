"""One-off: find a working Baidu entry point (or prove none is reachable).

``search_supplement`` currently scrapes https://www.baidu.com/s and gets a
"百度安全验证" page back, so it extracts zero results. This probes the
alternatives and reports the status + size of each response.
"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests  # noqa: E402

from app.services.source_discovery.strategies.search_supplement import (  # noqa: E402
    SearchSupplementStrategy,
)

strategy = SearchSupplementStrategy(session=None, daily_limit=10)

DESKTOP_UA = strategy.USER_AGENT
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

CASES = [
    ("www.baidu.com/s (桌面 UA)", "https://www.baidu.com/s", {"wd": "智慧建筑"}, DESKTOP_UA),
    ("www.baidu.com/s (移动 UA)", "https://www.baidu.com/s", {"wd": "智慧建筑"}, MOBILE_UA),
    ("m.baidu.com/s", "https://m.baidu.com/s", {"word": "智慧建筑"}, MOBILE_UA),
    ("m.baidu.com/s (桌面 UA)", "https://m.baidu.com/s", {"word": "智慧建筑"}, DESKTOP_UA),
    (
        "www.baidu.com/s (带 Referer)",
        "https://www.baidu.com/s",
        {"wd": "智慧建筑", "ie": "utf-8"},
        DESKTOP_UA,
    ),
]

for label, url, params, ua in CASES:
    headers = {
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": "https://www.baidu.com/",
    }
    try:
        r = requests.get(url, params=params, headers=headers, timeout=15)
    except Exception as e:  # noqa: BLE001
        print(f"{label:<34} ERROR {type(e).__name__}: {e}")
        continue

    text = r.text
    title = ""
    if "<title>" in text:
        title = text.split("<title>", 1)[1].split("</title>", 1)[0][:40]
    print(
        f"{label:<34} status={r.status_code} len={len(text):>7} "
        f"h3={text.count('<h3')} data-url={text.count('data-url')} "
        f"title={title!r}"
    )
