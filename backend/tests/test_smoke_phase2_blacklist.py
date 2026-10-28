"""
Phase 2 (2026-07-01) e2e smoke test: Verify discovery-time blacklist actually
filters real Baidu HTML responses, before any URL gets persisted to DB.

Simulates 6 realistic URLs returned from Baidu HTML result containers:
  1. baijiahao.baidu.com            -> BLOCKED  (top quarantine offender, 37 sources)
  2. blog.csdn.net                  -> BLOCKED  (24 sources)
  3. www.php.cn                     -> BLOCKED  (8 sources, also has /article/ path)
  4. www.iot-cas.com/article/123    -> ALLOWED  (whitelisted brand)
  5. mohurd.gov.cn                  -> ALLOWED  (whitelisted brand)
  6. example.com/p/12345            -> BLOCKED  (path pattern /p/)

Expected: 4 blocked, 2 allowed.

NOTE: We mimic Baidu's actual result structure (2026):
  <div class="result c-container" data-url="REAL_URL">
    <h3 class="t ..."><a href="...">TITLE</a></h3>
  </div>
The strategy's _search_baidu() uses re.finditer on data-url= attributes,
NOT <a href> tags, so the fake HTML must use the data-url container format.
"""

from unittest.mock import MagicMock, patch

from app.services.source_discovery.strategies.search_supplement import (
    URL_BLACKLIST_HOSTS,
    URL_BLACKLIST_PATTERNS,
    URL_WHITELIST_HOSTS,
    SearchSupplementStrategy,
)

# Fake Baidu HTML response — uses real result container structure (data-url attr).
FAKE_BAIDU_HTML = """
<html><body>
<div class="result c-container xpath-log new-pmd" data-url="https://baijiahao.baidu.com/s?id=123">
  <h3 class="t _sc-title_a"><a href="//www.baidu.com/link?url=enc1" data-module="title">百度百家号文章标题</a></h3>
</div>
<div class="result c-container xpath-log new-pmd" data-url="https://blog.csdn.net/u/123/article/details/456">
  <h3 class="t _sc-title_b"><a href="//www.baidu.com/link?url=enc2" data-module="title">CSDN博客文章</a></h3>
</div>
<div class="result c-container xpath-log new-pmd" data-url="https://www.php.cn/php-tutorials-789.html">
  <h3 class="t _sc-title_c"><a href="//www.baidu.com/link?url=enc3" data-module="title">PHP教程</a></h3>
</div>
<div class="result c-container xpath-log new-pmd" data-url="https://www.iot-cas.com/article/123">
  <h3 class="t _sc-title_d"><a href="//www.baidu.com/link?url=enc4" data-module="title">智能家居新品</a></h3>
</div>
<div class="result c-container xpath-log new-pmd" data-url="https://mohurd.gov.cn/gongkai/zhengce/zhengcefilelib/202601">
  <h3 class="t _sc-title_e"><a href="//www.baidu.com/link?url=enc5" data-module="title">住建部文件</a></h3>
</div>
<div class="result c-container xpath-log new-pmd" data-url="https://example.com/p/12345">
  <h3 class="t _sc-title_f"><a href="//www.baidu.com/link?url=enc6" data-module="title">某个第三方文章</a></h3>
</div>
</body></html>
"""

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
    """Verify Baidu HTML responses are filtered before reaching the database."""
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

    # Stub the network: patch requests.get used inside _search_baidu
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.text = FAKE_BAIDU_HTML
    fake_resp.content = FAKE_BAIDU_HTML.encode("utf-8")

    with patch("requests.get", return_value=fake_resp) as mock_get:
        results = s._search_baidu(query="智慧建筑 行业", num_results=10)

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

    # Whitelisted brands must pass
    for url, reason in EXPECTED_ALLOWED.items():
        assert url in got_urls, f"Expected ALLOW but blocked: {url} ({reason})"

    # Quarantined sources must NOT pass
    for url, reason in EXPECTED_BLOCKED.items():
        assert url not in got_urls, f"Expected BLOCK but allowed: {url} ({reason})"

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
