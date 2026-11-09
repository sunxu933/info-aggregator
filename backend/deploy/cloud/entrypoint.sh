#!/usr/bin/env bash
# 容器入口: 等 DB 就绪 -> 建 pgvector 扩展 -> alembic 迁移 -> 启动多进程
set -euo pipefail

python - <<'PY'
import os, time, sys
import psycopg

url = os.environ.get("DATABASE_URL", "")
if url.startswith("postgresql+asyncpg://"):
    url = url.replace("postgresql+asyncpg://", "postgresql://", 1)

kwargs = {"connect_timeout": 8}
if os.environ.get("DATABASE_SSL", "").lower() in ("1", "true", "yes"):
    kwargs["sslmode"] = "require"

deadline = time.time() + 120
last_err = None
while time.time() < deadline:
    try:
        with psycopg.connect(url, **kwargs) as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
                cur.execute("SELECT 1")
        print("[entrypoint] database ready", flush=True)
        sys.exit(0)
    except Exception as exc:  # noqa: BLE001
        last_err = exc
        print(f"[entrypoint] db not ready: {exc}", flush=True)
        time.sleep(4)
print(f"[entrypoint] database unreachable after 120s: {last_err}", flush=True)
sys.exit(1)
PY

# alembic 迁移 (DATABASE_URL 由 alembic/env.py 读取 settings)
( cd /app && alembic upgrade head )

# PORT 传给 supervisord 的 %(ENV_PORT)s
export PORT="${PORT:-9000}"
exec "$@"
