"""
Phase 2 (2026-07-01) e2e smoke test: Verify discovery-time blacklist actually
filters real search-engine HTML responses, before any URL gets persisted to DB.

2026-11-01: the backend chain moved off Baidu (dead: wappass captcha page, see
scripts/_probe_baidu_endpoints.py) to Bing primary (scripts/
_probe_search_backends.py). The fixtures below mimic Bing's real SERP
structure:

  <li class="b_algo">
    <h2><a href="REAL_OR_TRACKING_URL">TITLE</a></h2>
    <p>snippet</p>
  </li>

Simulates 6 realistic URLs returned from Bing result blocks:
  1. baijiahao.baidu.com            -> BLOCKED  (top quarantine offender, 37 sources)
  2. blog.csdn.net                  -> BLOCKED  (24 sources)
  3. www.php.cn                     -> BLOCKED  (8 sources, also has /article/ path)
  4. www.iot-cas.com/article/123    -> ALLOWED  (whitelisted brand, via bing.com/ck
                                                tracking URL — exercises u=a1 decode)
  5. mohurd.gov.cn                  -> ALLOWED  (whitelisted brand)
  6. example.com/p/12345            -> BLOCKED  (path pattern /p/)

Expected: 4 blocked, 2 allowed.
"""

import base64
from unittest.mock import MagicMock, patch

from app.services.source_discovery.strategies.search_supplement import (
    URL_BLACKLIST_HOSTS,
    URL_BLACKLIST_PATTERNS,
    URL_WHITELIST_HOSTS,
    SearchSupplementStrategy,
)


def _bing_block(url: str, title: str) -> str:
    """One Bing result block (b_algo)."""
    return (
        '<li class="b_algo"><div class="b_title"><h2>'
        f'<a href="{url}">{title}</a></h2></div>'
        '<div class="b_caption"><p class="b_lineclamp4">Snippet text</p></div></li>'
    )


def _bing_tracking_href(target: str) -> str:
    """bing.com/ck/a tracking wrapper encoding `target` in u=a1<base64url>."""
    encoded = base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    return f"https://www.bing.com/ck/a?!&&p=99&u=a1{encoded}&ntb=1"


# Fake Bing SERP — uses the real result block structure (b_algo + h2>a).
FAKE_BING_HTML = "<html><body><ol id=\"b_results\">" + "".join([
    _bing_block("https://baijiahao.baidu.com/s?id=123", "百度百家号文章标题"),
    _bing_block("https://blog.csdn.net/u/123/article/details/456", "CSDN博客文章"),
    _bing_block("https://www.php.cn/php-tutorials-789.html", "PHP教程"),
    _bing_block(_bing_tracking_href("https://www.iot-cas.com/article/123"), "智能家居新品"),
    _bing_block("https://mohurd.gov.cn/gongkai/zhengce/zhengcefilelib/202601", "住建部文件"),
    _bing_block("https://example.com/p/12345", "某个第三方文章"),
]) + "</ol></body></html>"

EXPECTED_BLOCKED = {
    "https://baijiahao.baidu.com/s?id=123": "hostname:baijiahao.baidu.com",
    "https://blog.csdn.net/u/123/article/details/456": "hostname:blog.csdn.net",
    "https://www.php.cn/php-tutorials-789.html": "hostname:www.php.cn",
    "https://example.com/p/12345": "pattern:/p/",
}
EXPECTED_ALLOWED = {
    "https://www.iot-cas.com/article/123": "whitelist:iot-cas.com",
    "https://mohurd.gov.cn/gongkai/zhengce/zhengcefilelib/202601": "whitelist:mohurd.gov.cn",
}


def test_phase2_blacklist_filters_quarantined_urls():
    """Verify Bing HTML responses are filtered before reaching the database."""
    # Sanity check the blacklist is loaded with expected entries.
    assert "baijiahao.baidu.com" in URL_BLACKLIST_HOSTS
    assert "blog.csdn.net" in URL_BLACKLIST_HOSTS
    assert "www.php.cn" in URL_BLACKLIST_HOSTS
    assert "/p/" in URL_BLACKLIST_PATTERNS
    assert "iot-cas.com" in URL_WHITELIST_HOSTS
    assert "mohurd.gov.cn" in URL_WHITELIST_HOSTS

    # Build strategy (session is mocked - we never call DB)
    mock_session = MagicMock()
    s = SearchSupplementStrategy(
        session=mock_session,
        daily_limit=100,
        results_per_query=20,
    )
    s.clear_cache()

    # Stub the network: patch requests.get used inside _search_web → _search_bing
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.text = FAKE_BING_HTML
    fake_resp.url = "https://cn.bing.com/search?q=x"
    fake_resp.content = FAKE_BING_HTML.encode("utf-8")

    with patch("requests.get", return_value=fake_resp) as mock_get:
        results = s._search_web(query="智慧建筑 行业", num_results=10)

    got_urls = {r.url for r in results}

    # Print for debugging visibility when running with -s
    print(f"\n  Blacklist: {len(URL_BLACKLIST_HOSTS)} hosts, "
          f"{len(URL_BLACKLIST_PATTERNS)} patterns")
    print(f"  Whitelist: {len(URL_WHITELIST_HOSTS)} brands/roots")
    print(f"  Returned: {len(results)} URLs (expected: 2 allowed)")
    for r in results:
        print(f"    ALLOWED  {r.url}")
    print(f"  Blacklist hits counter: {s.blacklist_hits()}")
    print(f"  requests.get called: {mock_get.call_count} time(s)")

    # Whitelisted brands must pass (iot-cas via the bing.com/ck tracking URL)
    for url, reason in EXPECTED_ALLOWED.items():
        assert url in got_urls, f"Expected ALLOW but blocked: {url} ({reason})"

    # Quarantined sources must NOT pass
    for url, reason in EXPECTED_BLOCKED.items():
        assert url not in got_urls, f"Expected BLOCK but allowed: {url} ({reason})"

    # Backend metadata must be tagged with the serving backend
    assert all(r.metadata["backend"] == "bing" for r in results)

    # Hit counter must record each quarantine reason exactly once
    hits = s.blacklist_hits()
    for url, reason in EXPECTED_BLOCKED.items():
        assert hits.get(reason, 0) >= 1, (
            f"Expected hit counter for {reason} but got 0"
        )

    # Total hits should equal number of quarantined URLs
    assert sum(hits.values()) == 4, (
        f"Expected 4 total blacklist hits, got {sum(hits.values())}: {hits}"
    )
