"""端到端验证：登录 → 本地验签 → 调 API 取政策域 Top20。

不手工复制 token —— 之前从 PowerShell 复制 JWT 再验证，怀疑是复制过程
损坏（点号/换行）。这里全程在脚本里完成。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from app.core.security import verify_token  # noqa: E402

BASE = "http://localhost:8000/api/v1"
CREDS = {"username": "admin", "password": "Admin@123456"}


def main() -> None:
    with httpx.Client(timeout=30) as client:
        r = client.post(f"{BASE}/auth/login", json=CREDS)
        print("login status:", r.status_code)
        if r.status_code != 200:
            print(r.text[:300])
            return
        data = r.json()
        token = data["access_token"]
        print("token 长度:", len(token), "段数:", len(token.split(".")))
        print("本地 verify_token ->", verify_token(token))

        headers = {"Authorization": f"Bearer {token}"}
        for path in ("/domains", "/articles/top20/23"):
            resp = client.get(f"{BASE}{path}", headers=headers, follow_redirects=True)
            print(f"\nGET {path} -> {resp.status_code}")
            if resp.status_code == 200:
                body = resp.json()
                if path == "/domains":
                    items = body.get("items", body) if isinstance(body, dict) else body
                    print(f"  域 {len(items)} 个:")
                    for d in items:
                        print(f"    id={d.get('id')} {d.get('name')} status={d.get('status')}")
                else:
                    items = body.get("items", body) if isinstance(body, dict) else body
                    print(f"  文章 {len(items)} 篇:")
                    for a in items[:10]:
                        print(f"    {str(a.get('title'))[:60]}")
            else:
                print("  ", resp.text[:200])


if __name__ == "__main__":
    main()
