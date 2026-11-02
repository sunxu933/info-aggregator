"""查政策域两个特殊源的状态（避开 psql 的中文编码问题）。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402


async def main() -> None:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT id, name, status, is_active, discovery_metadata::text, url
                    FROM sources
                    WHERE domain_id = 23
                      AND (url LIKE '%fdcscglgsgg%' OR url LIKE '%pbc.gov.cn%')
                    """
                )
            )
        ).all()
        for r in rows:
            print(f"id={r[0]}  {r[1]}")
            print(f"   status={r[2]} is_active={r[3]}")
            print(f"   metadata={r[4]}")
            print(f"   url={r[5]}")


if __name__ == "__main__":
    asyncio.run(main())
