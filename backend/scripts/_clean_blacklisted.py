"""One-off: deactivate the sources/discoveries that the new share-widget
blacklist now catches.

Uses the very same rules as the discovery blacklist, so what is cleaned up
here is exactly what would be blocked from now on.
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.services.source_discovery.strategies.search_supplement import (  # noqa: E402
    URL_BLACKLIST_HOSTS,
    URL_BLACKLIST_PATTERNS,
)


def blocked(url: str | None) -> bool:
    if not url:
        return False
    low = url.lower()
    host = low.split("//", 1)[-1].split("/", 1)[0].split("?", 1)[0].split(":", 1)[0]
    if host in URL_BLACKLIST_HOSTS or host.endswith(
        tuple(f".{h}" for h in URL_BLACKLIST_HOSTS)
    ):
        return True
    path = "/" + low.split("//", 1)[-1].split("/", 1)[1] if "/" in low.split("//", 1)[-1] else "/"
    return any(p in path for p in URL_BLACKLIST_PATTERNS)


async def main() -> None:
    apply = "--apply" in sys.argv
    print(f"黑名单: {len(URL_BLACKLIST_HOSTS)} 主机名 / {len(URL_BLACKLIST_PATTERNS)} 路径模式")

    async with get_db_context() as db:
        src_rows = (
            await db.execute(
                text("SELECT id, name, url, domain_id, is_active FROM sources")
            )
        ).all()
        src_hits = [r for r in src_rows if blocked(r[2])]
        active_hits = [r for r in src_hits if r[4]]

        disc_rows = (
            await db.execute(
                text(
                    "SELECT id, name, url, domain_id, is_promoted FROM source_discoveries"
                )
            )
        ).all()
        disc_hits = [r for r in disc_rows if blocked(r[2])]

        print()
        print(f"sources 命中黑名单        : {len(src_hits)} (其中仍 active {len(active_hits)})")
        print(f"source_discoveries 命中   : {len(disc_hits)}")

        print()
        print("  仍 active 的命中源:")
        for r in active_hits:
            print(f"    #{r[0]:<6} d{r[3]:<4}{str(r[1])[:36]:<38}{str(r[2])[:48]}")

        if not apply:
            print("\n(加 --apply 才执行)")
            return

        if active_hits:
            ids = ",".join(str(r[0]) for r in active_hits)
            await db.execute(
                text(f"UPDATE sources SET is_active=false WHERE id IN ({ids})")
            )
            await db.commit()
            print(f"\n已停用 {len(active_hits)} 个源")

        if disc_hits:
            ids = ",".join(str(r[0]) for r in disc_hits)
            await db.execute(
                text(f"DELETE FROM source_discoveries WHERE id IN ({ids})")
            )
            await db.commit()
            print(f"已删除 {len(disc_hits)} 条黑名单候选发现")

        r = (
            await db.execute(
                text("SELECT count(*) FROM source_discoveries")
            )
        ).scalar()
        print(f"source_discoveries 现存 {r} 条")
        r = (
            await db.execute(
                text("SELECT count(*) FILTER (WHERE is_active), count(*) FROM sources")
            )
        ).one()
        print(f"sources: active {r[0]} / 总 {r[1]}")


asyncio.run(main())
