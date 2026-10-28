"""创建隔离影子库(给差分实验用)。

  python ia_setup_shadow.py [repo_root]

做三件事:
  1. 建库 info_aggregator_shadow(若不存在)
  2. 装 pgvector 扩展
  3. 用 Alembic 迁移到 head —— schema 唯一真源是 Alembic,不是手写 SQL

不会碰主库 info_aggregator。
"""
import asyncio
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else
            Path(__file__).resolve().parents[2]).resolve()
BACKEND = ROOT / "backend"

shadow_db = os.environ.get("PROBE_SHADOW_DB", "info_aggregator_shadow")
pg_host = os.environ.get("PROBE_PG_HOST", "localhost")
pg_port = os.environ.get("PROBE_PG_PORT", "5433")
pg_user = os.environ.get("PROBE_PG_USER", "postgres")
pg_password = os.environ.get("PROBE_PG_PASSWORD", "postgres")

ADMIN_DSN = f"postgresql://{pg_user}:{pg_password}@{pg_host}:{pg_port}/postgres"
SHADOW_DSN = f"postgresql://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{shadow_db}"
ASYNC_DSN = (
    f"postgresql+asyncpg://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{shadow_db}"
)


async def setup() -> None:
    import asyncpg
    c = await asyncpg.connect(ADMIN_DSN, timeout=10)
    try:
        exists = await c.fetchval(
            "select 1 from pg_database where datname=$1", shadow_db
        )
        if not exists:
            await c.execute(f'CREATE DATABASE "{shadow_db}"')
            print(f"created {shadow_db}")
        else:
            print(f"{shadow_db} already exists")
    finally:
        await c.close()

    c = await asyncpg.connect(SHADOW_DSN, timeout=10)
    try:
        await c.execute("CREATE EXTENSION IF NOT EXISTS vector")
        v = await c.fetchval(
            "select extversion from pg_extension where extname='vector'"
        )
        print("pgvector version:", v)
    finally:
        await c.close()


asyncio.run(setup())

env = os.environ.copy()
env.update({"DATABASE_URL": ASYNC_DSN, "PYTHONUTF8": "1"})
res = subprocess.run(
    [sys.executable, "-m", "alembic", "upgrade", "head"],
    cwd=BACKEND, env=env, capture_output=True, text=True,
)
print(res.stdout[-2000:])
if res.returncode != 0:
    print("STDERR:\n", res.stderr[-3000:])
    sys.exit(res.returncode)
print("alembic upgrade head: OK")
