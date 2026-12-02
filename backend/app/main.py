"""
FastAPI application factory and main entry point.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

# 允许在已运行的事件循环中嵌套 asyncio.run() (用于 eager 模式 Celery 任务)
try:
    import nest_asyncio
    nest_asyncio.apply()
except ImportError:
    pass  # nest_asyncio 未安装则跳过，Celery 需正常 Redis 连接

# 加载 .env 文件中的环境变量（让 os.getenv() 能读取 SCORING_API_KEY 等）
from dotenv import load_dotenv

load_dotenv()

from app.core.redis_compat import apply_redis_resp2_compat

# Redis 5 兼容：redis-py 8 默认 RESP3 会向 Redis 5 发送 HELLO 3 被拒，
# 统一强制 RESP2（同步 + 异步连接池）。
apply_redis_resp2_compat()

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import text

from app.api.routers import api_router
from app.core.config import settings
from app.core.rate_limit import limiter
from app.db.base import close_db, init_db
from app.db.redis import close_redis

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Application lifespan manager.

    Handles startup and shutdown events for database connections
    and other resources.

    init_db 在后台任务中执行: 托管 PG (Neon) 冷启动可能延迟数十秒,
    若阻塞 lifespan 则端口无法监听, 云平台健康检查会杀掉容器。
    """
    _warn_eager_mode_in_production()
    # Startup
    task = asyncio.create_task(_init_db_quiet())
    yield
    # Shutdown
    task.cancel()
    await close_db()
    await close_redis()


def _warn_eager_mode_in_production() -> None:
    """生产环境必须关掉 Celery eager 模式。

    eager 模式下 ``task.delay()`` 会在调用进程里同步执行, 而 Celery 把任务
    异常收进 EagerResult 而不是抛出 —— 于是接口照常返回 200, 任务却已经
    失败且没人知道 (实测 2026-11-19: 云托管容器因此"派发成功却没有记录")。
    生产环境必须由 worker 消费队列。
    """
    if settings.app_env != "production":
        return
    if not settings.celery_always_eager:
        return
    logger.critical(
        "CELERY_ALWAYS_EAGER=true in production: tasks will run inline in the API "
        "process and their failures are swallowed (no worker consumes the queue). "
        "Set CELERY_ALWAYS_EAGER=false."
    )


async def _init_db_quiet() -> None:
    try:
        await init_db()
    except Exception:  # noqa: BLE001
        logger.exception("init_db failed (startup continues; endpoints will retry)")


def create_app() -> FastAPI:
    """
    Create and configure FastAPI application.

    Returns:
        Configured FastAPI application instance
    """
    app = FastAPI(
        title=settings.app_name,
        description="AI-powered information aggregation platform with LLM quality scoring",
        version="0.1.0",
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url="/redoc" if settings.enable_docs else None,
        lifespan=lifespan,
    )

    # Configure CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Rate limiting via slowapi. The shared limiter carries the default limits
    # and per-route decorators on sensitive endpoints; the middleware is what
    # actually enforces the default limits on every un-decorated route.
    app.state.limiter = limiter
    app.add_middleware(SlowAPIMiddleware)
    # slowapi 的处理器签名 (Request, RateLimitExceeded) 与 Starlette 泛型
    # (Request, Exception) 不变式一致但窄化, mypy 无法自动接受 —— 运行时正确
    app.add_exception_handler(
        RateLimitExceeded,
        _rate_limit_exceeded_handler,  # type: ignore[arg-type]
    )

    # Include API router
    app.include_router(api_router, prefix="/api/v1")

    # Health check endpoint
    @app.get("/health")
    async def health_check() -> JSONResponse:
        """Health check endpoint."""
        return JSONResponse(
            content={
                "status": "healthy",
                "app": settings.app_name,
                "environment": settings.app_env,
            }
        )

    @app.get("/ready")
    async def readiness_check() -> JSONResponse:
        """Readiness: database, Redis and a recent worker monitoring snapshot."""
        from datetime import UTC, datetime, timedelta

        from app.db.base import engine
        from app.db.redis import get_redis

        checks: dict[str, str] = {}
        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            checks["database"] = "ready"
        except Exception:
            checks["database"] = "unavailable"

        try:
            redis = await get_redis()
            await redis.ping()
            checks["redis"] = "ready"
        except Exception:
            checks["redis"] = "unavailable"

        if settings.app_env == "production":
            try:
                async with engine.connect() as connection:
                    checked_at = await connection.scalar(
                        text("SELECT checked_at FROM monitoring_snapshots "
                             "ORDER BY checked_at DESC LIMIT 1")
                    )
                cutoff = datetime.now(UTC) - timedelta(minutes=15)
                checks["workers"] = (
                    "ready" if checked_at and checked_at >= cutoff else "stale"
                )
            except Exception:
                checks["workers"] = "unavailable"
        else:
            checks["workers"] = "not_required"

        ready = all(value in {"ready", "not_required"} for value in checks.values())
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"status": "ready" if ready else "not_ready", "checks": checks},
        )

    # Root endpoint
    @app.get("/")
    async def root() -> JSONResponse:
        """Root endpoint with API information."""
        return JSONResponse(
            content={
                "app": settings.app_name,
                "version": "0.1.0",
                "docs": "/docs" if settings.enable_docs else None,
            }
        )

    # Exception handlers
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        """Global exception handler for uncaught exceptions.

        P0 #10b: 只返回通用 500 消息, 不泄漏 str(exc) 到客户端.
        原始异常详情通过 logger.exception() 记录到服务端日志.
        """
        logger.exception(f"Unhandled exception on {request.method} {request.url}")
        return JSONResponse(
            status_code=500,
            content={"error": "Internal Server Error"},
        )

    return app


# Create application instance
app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.debug,
    )
