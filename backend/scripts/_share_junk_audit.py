"""One-off: did any of the social-share junk get promoted into sources?

The 7,218 validated-but-unpromoted discoveries in domain 1 are mostly
"share to Weibo / share to QQ group" widgets. If any of those reached the
sources table, they are junk that has to be removed.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

# Hosts / path fragments that mark a social-share widget rather than a source.
SHARE_HOST_MARKERS = (
    "weibo", "qzone.qq.com", "connect.qq.com", "qzone", "share.",
    "sharer.", "tieba.baidu.com", "douban", "renren", "weixin.qq.com",
)
SHARE_PATH_MARKERS = ("/share", "/widget/", "/qzshare", "/oneclick", "/plugin/")


def looks_like_share(url: str, name: str) -> bool:
    blob = f"{url} {name}".lower()
    if any(m in blob for m in SHARE_HOST_MARKERS):
        return True
    return any(m in blob for m in SHARE_PATH_MARKERS)


async def main() -> None:
    async with get_db_context() as db:
        print("=" * 76)
        print("  1. sources 表里的分享类垃圾")
        print("=" * 76)
        rows = (
            await db.execute(text("SELECT id, name, url, domain_id, is_active FROM sources"))
        ).all()
        hits = [r for r in rows if looks_like_share(r[2] or "", r[1] or "")]
        print(f"  源总数 {len(rows)}  其中分享类垃圾 {len(hits)}")
        for r in hits[:15]:
            print(f"    #{r[0]:<6} d{r[3]:<4} active={str(r[4]):<6}{str(r[1])[:34]:<36}{str(r[2])[:50]}")

        print()
        print("=" * 76)
        print("  2. source_discoveries 里的分享类垃圾")
        print("=" * 76)
        rows = (
            await db.execute(
                text(
                    "SELECT id, name, url, domain_id, is_promoted, discovery_method "
                    "FROM source_discoveries"
                )
            )
        ).all()
        hits = [r for r in rows if looks_like_share(r[2] or "", r[1] or "")]
        promoted = [r for r in hits if r[4]]
        print(f"  发现总数 {len(rows)}  其中分享类垃圾 {len(hits)}  (已提升 {len(promoted)})")
        from collections import Counter

        print(f"  按域: {dict(Counter(r[3] for r in hits))}")
        print(f"  按方式: {dict(Counter(r[5] for r in hits))}")

        print()
        print("=" * 76)
        print("  3. 清理后 candidate 池会剩多少 (非分享类的已验证未提升)")
        print("=" * 76)
        stuck = [r for r in rows if r[4] is not True and r[3] in (1, 12)]
        clean = [r for r in stuck if not looks_like_share(r[2] or "", r[1] or "")]
        print(f"  domain 1/12 已验证未提升: {len(stuck)}  其中非分享类 {len(clean)}")
        for r in clean[:12]:
            print(f"    d{r[3]:<4}{str(r[1])[:40]:<42}{str(r[2])[:48]}")


asyncio.run(main())
