"""容器启动时的一次性迁移: 等 DB -> CREATE EXTENSION vector -> alembic upgrade head。

独立于 uvicorn 运行: API 进程立即监听端口 (平台健康检查要求),
迁移并行完成; 使用 asyncpg (与主应用同一驱动, 镜像内已装)。
迁移失败仅写日志, 不阻断服务启动 (supervisord autorestart=false)。
"""

import os
import sys
import time


def wait_and_extend() -> None:
    import asyncio

    import asyncpg

    url = os.environ.get("DATABASE_URL", "")
    if url.startswith("postgresql+asyncpg://"):
        url = url.replace("postgresql+asyncpg://", "postgresql://", 1)

    async def _probe() -> None:
        conn = await asyncpg.connect(url, ssl=True, timeout=8)
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await conn.close()

    deadline = time.time() + 180
    last_err = None
    while time.time() < deadline:
        try:
            asyncio.run(_probe())
            print("[migrate] database ready", flush=True)
            return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            print(f"[migrate] db not ready: {exc}", flush=True)
            time.sleep(4)
    print(f"[migrate] database unreachable after 180s: {last_err}", flush=True)
    sys.exit(1)


def main() -> None:
    wait_and_extend()
    os.chdir("/app")
    from alembic import command
    from alembic.config import Config

    cfg = Config("/app/alembic.ini")
    command.upgrade(cfg, "head")
    print("[migrate] alembic upgrade head done", flush=True)


if __name__ == "__main__":
    main()
