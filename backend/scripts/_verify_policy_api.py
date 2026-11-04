"""端到端验证：登录 → 本地验签 → 调政策查询接口与榜单。

不手工复制 token —— 之前从 PowerShell 复制 JWT 再验证，怀疑是复制过程
损坏（点号/换行）。这里全程在脚本里完成。

用途：
- 验证后端确实加载了新代码（改了 policy 路由后忘了重启是最常见的坑）
- 验证速览口径与榜单一致（total 会随白名单/排除组变化）
"""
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
        token = r.json()["access_token"]
        print("token 长度:", len(token), "段数:", len(token.split(".")))
        print("本地 verify_token ->", bool(verify_token(token)))

        headers = {"Authorization": f"Bearer {token}"}

        resp = client.get(f"{BASE}/policy/documents?limit=5", headers=headers)
        print(f"\nGET /policy/documents -> {resp.status_code}")
        if resp.status_code == 200:
            body = resp.json()
            print(
                f"  total={body.get('total')} pages={body.get('pages')} "
                f"返回={len(body.get('items', []))}"
            )
            for it in body.get("items", []):
                pub = it.get("published_at")
                pub = pub[:10] if pub else "无日期"
                print(
                    f"   [{pub}] {str(it.get('title'))[:56]} "
                    f"| {it.get('doc_region') or '-'} | {it.get('doc_type') or '-'}"
                )
        else:
            print("  ", resp.text[:300])

        resp = client.get(f"{BASE}/policy/facets", headers=headers)
        print(f"\nGET /policy/facets -> {resp.status_code}")
        if resp.status_code == 200:
            body = resp.json()
            print("  regions:", body.get("regions"))
            print("  doc_types:", body.get("doc_types"))
            print("  authorities:", (body.get("authorities") or [])[:8])

        resp = client.get(f"{BASE}/articles/top20/23", headers=headers)
        print(f"\nGET /articles/top20/23 -> {resp.status_code}")
        if resp.status_code == 200:
            body = resp.json()
            items = body.get("items", body) if isinstance(body, dict) else body
            print(f"  榜单 {len(items)} 篇:")
            for a in items[:20]:
                print(f"    {str(a.get('title'))[:60]}")


if __name__ == "__main__":
    main()
