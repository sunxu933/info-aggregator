"""One-off: per-domain active source counts (how long link_diffusion will run)."""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

URL = "postgresql+asyncpg://postgres:postgres@localhost:5433/info_aggregator"


async def main() -> None:
    engine = create_async_engine(URL)
    async with engine.connect() as c:
        r = await c.execute(
            text(
                """
                SELECT d.id, d.name, count(s.id) AS active_sources
                FROM domains d
                LEFT JOIN sources s
                       ON s.domain_id = d.id AND s.is_active AND s.status = 'active'
                GROUP BY d.id, d.name
                ORDER BY active_sources DESC
                """
            )
        )
        print("domain | name | active_sources")
        for row in r:
            print(" | ".join(str(x) for x in row))
    await engine.dispose()


asyncio.run(main())
