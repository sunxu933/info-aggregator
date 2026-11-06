"""Redis 5 兼容层：为 redis-py 8 强制 RESP2 协议。

redis-py 8.0 默认发送 ``HELLO 3``（RESP3），Redis 5.x 不支持该命令。
本环境使用 Windows 原生 Redis 5.0，因此把同步/异步 ConnectionPool 的默认
协议统一改为 2，使 kombu（broker）、celery（result backend）与应用内客户端
全部使用 RESP2。
"""

from __future__ import annotations

import redis


def _patch_pool(pool_cls: type) -> None:
    # type 是类对象, 但 .__init__ 的子类不变式 mypy 视为 unsound —— 运行时正是
    # 要替换类上的 __init__ 本体
    _orig_init = pool_cls.__init__  # type: ignore[misc]

    def _init(self: object, *args: object, **kwargs: object) -> None:
        # Redis.__init__ 显式传入 protocol=None；Redis 5 只支持 RESP2，
        # 因此把 None/缺省统一替换为 2。
        if kwargs.get("protocol") is None:
            kwargs["protocol"] = 2
        _orig_init(self, *args, **kwargs)

    pool_cls.__init__ = _init  # type: ignore[misc]


def apply_redis_resp2_compat() -> None:
    """Patch sync + async redis ConnectionPool defaults to RESP2."""
    _patch_pool(redis.ConnectionPool)
    try:
        from redis.asyncio import ConnectionPool as AsyncConnectionPool

        _patch_pool(AsyncConnectionPool)
    except ImportError:  # pragma: no cover - older redis-py without asyncio
        pass
