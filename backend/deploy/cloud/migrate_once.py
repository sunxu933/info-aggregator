"""容器启动时的一次性迁移: 等 DB -> CREATE EXTENSION vector -> alembic upgrade head。

独立于 uvicorn 运行: API 进程立即监听端口 (平台健康检查要求),
迁移并行完成; 使用 asyncpg (与主应用同一驱动, 镜像内已装)。
迁移失败仅写日志, 不阻断服务启动 (supervisord autorestart=false)。

2026-11-25 修复两个让迁移在生产从未成功过的问题:
1. ssl=True 硬编码 —— 生产 DATABASE_SSL=false, 客户端要 TLS 而服务器
   不提供, 连接必失败, 180 秒重试后放弃, alembic 从未执行。现在跟随
   DATABASE_SSL 环境变量 (与 app/core/config.py 同一来源)。
2. 失败太安静 —— 只有一行普通日志。现在失败打醒目标记
   "!!! MIGRATION FAILED", 且 exit 1 (supervisord exitcodes=0 会把
   非零退出记为异常退出, 运维日志里肉眼可见)。
"""

import os
import sys
import time


def _ssl_from_env() -> bool:
    """与 app.core.config.database_ssl 同源的开关 (默认 false)。"""
    return os.environ.get("DATABASE_SSL", "false").strip().lower() in (
        "true", "1", "on", "yes",
    )


def wait_and_extend() -> None:
    import asyncio

    import asyncpg

    url = os.environ.get("DATABASE_URL", "")
    if url.startswith("postgresql+asyncpg://"):
        url = url.replace("postgresql+asyncpg://", "postgresql://", 1)
    use_ssl = _ssl_from_env()

    async def _probe() -> None:
        # ssl 参数: True=强制 TLS, False=明文。跟随 DATABASE_SSL,
        # 不再硬编码 —— 硬编码 true 曾让迁移在生产 100% 失败。
        conn = await asyncpg.connect(url, ssl=use_ssl, timeout=8)
        await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await conn.close()

    deadline = time.time() + 180
    last_err = None
    while time.time() < deadline:
        try:
            asyncio.run(_probe())
            print(f"[migrate] database ready (ssl={use_ssl})", flush=True)
            return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            print(f"[migrate] db not ready: {exc}", flush=True)
            time.sleep(4)
    print(
        f"!!! MIGRATION FAILED — database unreachable after 180s: {last_err}",
        flush=True,
    )
    sys.exit(1)


def main() -> None:
    wait_and_extend()
    os.chdir("/app")
    from alembic import command
    from alembic.config import Config

    cfg = Config("/app/alembic.ini")
    try:
        command.upgrade(cfg, "head")
    except Exception as exc:  # noqa: BLE001
        print(
            f"!!! MIGRATION FAILED — alembic upgrade head: {exc}\n"
            "!!! schema 可能落后于代码, 相关功能会以不可预期的方式失败",
            flush=True,
        )
        sys.exit(1)
    print("[migrate] alembic upgrade head done", flush=True)


if __name__ == "__main__":
    main()
