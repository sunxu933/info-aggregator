"""One-off: detail the blocking session for the ALTER TABLE."""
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
                SELECT pid, application_name, client_addr, client_port,
                       backend_start, xact_start, query_start, state,
                       left(query, 400) AS q
                FROM pg_stat_activity
                WHERE datname = 'info_aggregator'
                  AND state <> 'idle'
                ORDER BY query_start
                """
            )
        )
        for row in r:
            print(f"pid={row[0]} app={row[1]!r} client={row[2]}:{row[3]}")
            print(f"  backend_start={row[4]} xact_start={row[5]} query_start={row[6]} state={row[7]}")
            print(f"  query={row[8]!r}")
            print()
    await engine.dispose()


asyncio.run(main())
