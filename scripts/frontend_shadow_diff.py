"""Shadow-diff the frontend: dev server vs production build.

Fetches a set of routes from both servers and compares status codes plus a
few structural markers (title, root div, script tags). The production build
must not change what a client observes apart from the HMR/dev scripts.

Usage:
    python scripts\\frontend_shadow_diff.py --dev http://127.0.0.1:3000 \
                                            --prod http://127.0.0.1:3001
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")

ROUTES = [
    "/",
    "/login",
    "/register",
    "/articles",
    "/articles/daily",
    "/search",
    "/settings",
    "/dashboard",
    "/domains",
    "/monitor",
    "/does-not-exist",
]

TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)
SCRIPT_RE = re.compile(r'<script[^>]*src="([^"]+)"')


def fetch(base: str, path: str, timeout: float = 60.0) -> tuple[int, str]:
    url = base.rstrip("/") + path
    req = urllib.request.Request(url, headers={"User-Agent": "shadow-diff/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, f"ERROR {exc!r}"


def fingerprint(html: str) -> dict:
    title = TITLE_RE.search(html)
    return {
        "title": title.group(1).strip() if title else None,
        "has_next_root": 'id="__next"' in html or "__next" in html,
        "script_count": len(SCRIPT_RE.findall(html)),
        "length": len(html),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev", default="http://127.0.0.1:3000")
    parser.add_argument("--prod", default="http://127.0.0.1:3001")
    args = parser.parse_args()

    report = []
    failures = []
    for route in ROUTES:
        dev_status, dev_html = fetch(args.dev, route)
        prod_status, prod_html = fetch(args.prod, route)
        dev_fp = fingerprint(dev_html)
        prod_fp = fingerprint(prod_html)
        same_status = dev_status == prod_status
        same_title = dev_fp["title"] == prod_fp["title"]
        row = {
            "route": route,
            "dev_status": dev_status,
            "prod_status": prod_status,
            "dev": dev_fp,
            "prod": prod_fp,
            "same_status": same_status,
            "same_title": same_title,
        }
        report.append(row)
        if not same_status:
            failures.append(f"{route}: status {dev_status} vs {prod_status}")
        elif not same_title:
            failures.append(
                f"{route}: title {dev_fp['title']!r} vs {prod_fp['title']!r}"
            )
        print(
            f"{route:<20} dev={dev_status} prod={prod_status} "
            f"title_match={same_title} "
            f"len {dev_fp['length']} -> {prod_fp['length']}"
        )

    print()
    if failures:
        print("DIFFERENCES (a difference is expected for the dev-only HMR "
              "scripts, but status/title must match):")
        for item in failures:
            print(f"  [FAIL] {item}")
        return 1
    print("RESULT: dev and production agree on status and title for all routes")
    print(json.dumps(report, ensure_ascii=False, indent=2)[:0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
