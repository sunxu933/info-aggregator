"""验证：内容流/日报/搜索接口不再返回软删除的文章。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

BASE = "http://localhost:8000/api/v1"
CREDS = {"username": "admin", "password": "Admin@123456"}


def main() -> None:
    with httpx.Client(timeout=30) as client:
        r = client.post(f"{BASE}/auth/login", json=CREDS)
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        for path in ("/articles?domain_id=23&limit=50",
                     "/articles/daily/2026-11-02?domain_id=23&limit=50",
                     "/articles/top20/23",
                     "/articles/search?q=2026&domain_id=23&limit=50"):
            resp = client.get(f"{BASE}{path}", headers=headers, follow_redirects=True)
            if resp.status_code != 200:
                print(f"GET {path} -> {resp.status_code}")
                continue
            body = resp.json()
            items = body.get("items", body if isinstance(body, list) else [])
            titles = [str(i.get("title")) for i in items]
            bad = [t for t in titles if t.strip() in ("2026年", "2026", "法律声明",
                                                     "规范性文件", "法规规章")]
            print(f"GET {path} -> {len(items)} 条")
            if bad:
                print(f"  !! 仍有栏目页噪音: {bad}")
            else:
                print("  ✓ 无栏目页噪音")
            for t in titles[:6]:
                print(f"    {t[:56]}")


if __name__ == "__main__":
    main()
