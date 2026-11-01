"""One-off: check DB state of the real + shadow databases for the migration.

Usage:
    python scripts/_db_migration_check.py shadow|real
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

BASE = "postgresql+asyncpg://postgres:postgres@localhost:5433"
TARGETS = {
    "real": f"{BASE}/info_aggregator",
    "shadow": f"{BASE}/info_aggregator_shadow",
}


async def inspect(label: str, url: str) -> None:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as c:
            r = await c.execute(
                text(
                    "SELECT datname, pg_size_pretty(pg_database_size(datname)) "
                    "FROM pg_database WHERE datname = :db"
                ),
                {"db": url.rsplit("/", 1)[-1]},
            )
            row = r.first()
            print(f"[{label}] {row[0]} size={row[1] if row else '?'}")

            r = await c.execute(text("SELECT version_num FROM alembic_version"))
            print(f"[{label}] alembic = {r.scalar()}")

            r = await c.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns "
                    "WHERE table_name = 'source_discoveries' "
                    "AND column_name = 'domain_relevance'"
                )
            )
            print(f"[{label}] domain_relevance column present = {r.scalar()}")

            r = await c.execute(
                text(
                    "SELECT count(*), count(domain_relevance) "
                    "FROM source_discoveries"
                )
            )
            row = r.first()
            print(f"[{label}] discoveries={row[0]} with_relevance={row[1]}")
    except Exception as e:  # noqa: BLE001
        print(f"[{label}] ERROR: {type(e).__name__}: {e}")
    finally:
        await engine.dispose()


async def main() -> None:
    which = sys.argv[1] if len(sys.argv) > 1 else "shadow"
    for label, url in TARGETS.items():
        if which not in ("all", label):
            continue
        await inspect(label, url)


asyncio.run(main())
