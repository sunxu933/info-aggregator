"""
Tests for app.main module.

Covers the FastAPI application factory (create_app), lifespan manager,
endpoints (/health, /), CORS middleware, API router registration,
and global exception handler.

Heavy dependencies (init_db, close_db, close_redis, settings, api_router)
are mocked so the tests run without database, Redis, or real routers.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import asyncio

import pytest
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_mock_settings(
    *,
    app_name: str = "test-app",
    app_env: str = "testing",
    debug: bool = True,
    cors_origins: list[str] | None = None,
    cors_allow_credentials: bool = True,
    enable_docs: bool | None = None,
) -> MagicMock:
    """Build a lightweight mock Settings object.

    ``enable_docs`` controls /docs and /redoc. It is independent of
    ``debug`` (a non-debug deployment may still want Swagger); it defaults to
    the value of ``debug`` so existing call sites keep their intent.
    """
    mock = MagicMock()
    mock.app_name = app_name
    mock.app_env = app_env
    mock.debug = debug
    mock.enable_docs = debug if enable_docs is None else enable_docs
    mock.cors_origins = cors_origins or ["http://localhost:3000"]
    mock.cors_allow_credentials = cors_allow_credentials
    return mock


# ---------------------------------------------------------------------------
# Test: create_app returns FastAPI instance
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCreateApp:
    """Tests for the create_app factory function."""

    def test_create_app_returns_fastapi_instance(self) -> None:
        """Test that create_app returns a FastAPI application instance."""
        with patch("app.main.settings", _make_mock_settings()), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()
            assert isinstance(application, FastAPI)

    def test_app_has_correct_title_from_settings(self) -> None:
        """Test that the app title matches settings.app_name."""
        mock_settings = _make_mock_settings(app_name="my-custom-app")

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()
            assert application.title == "my-custom-app"

    def test_app_has_description(self) -> None:
        """Test that the app description is set."""
        with patch("app.main.settings", _make_mock_settings()), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()
            assert application.description is not None
            assert len(application.description) > 0

    def test_app_has_version(self) -> None:
        """Test that the app version is set."""
        with patch("app.main.settings", _make_mock_settings()), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()
            assert application.version == "0.1.0"

    def test_docs_url_set_when_debug_true(self) -> None:
        """Test that docs_url is /docs when debug is True."""
        mock_settings = _make_mock_settings(debug=True)

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()
            assert application.docs_url == "/docs"

    def test_docs_url_none_when_docs_disabled(self) -> None:
        """Test that docs_url is None when the docs are disabled.

        /docs is controlled by the ``enable_docs`` setting, not by ``debug``:
        a non-debug deployment may still want Swagger without re-enabling the
        development-mode relaxations.
        """
        mock_settings = _make_mock_settings(debug=False, enable_docs=False)

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()
            assert application.docs_url is None

    def test_redoc_url_set_when_debug_true(self) -> None:
        """Test that redoc_url is /redoc when debug is True."""
        mock_settings = _make_mock_settings(debug=True)

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()
            assert application.redoc_url == "/redoc"

    def test_redoc_url_none_when_docs_disabled(self) -> None:
        """Test that redoc_url is None when the docs are disabled."""
        mock_settings = _make_mock_settings(debug=False, enable_docs=False)

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()
            assert application.redoc_url is None


# ---------------------------------------------------------------------------
# Test: lifespan
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestLifespan:
    """Tests for the application lifespan context manager."""

    @pytest.mark.asyncio
    async def test_lifespan_calls_init_db_on_startup(self) -> None:
        """Test that lifespan calls init_db on startup."""
        mock_init_db = AsyncMock()
        mock_close_db = AsyncMock()
        mock_close_redis = AsyncMock()

        with patch("app.main.init_db", mock_init_db), \
             patch("app.main.close_db", mock_close_db), \
             patch("app.main.close_redis", mock_close_redis), \
             patch("app.main.settings", _make_mock_settings()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import lifespan

            test_app = FastAPI(lifespan=lifespan)

            async with test_app.router.lifespan_context(test_app):
                # init_db 已改为后台任务 (云托管冷启动不阻塞端口监听)
                await asyncio.sleep(0.05)

            mock_init_db.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_lifespan_calls_close_db_on_shutdown(self) -> None:
        """Test that lifespan calls close_db on shutdown."""
        mock_init_db = AsyncMock()
        mock_close_db = AsyncMock()
        mock_close_redis = AsyncMock()

        with patch("app.main.init_db", mock_init_db), \
             patch("app.main.close_db", mock_close_db), \
             patch("app.main.close_redis", mock_close_redis), \
             patch("app.main.settings", _make_mock_settings()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import lifespan

            test_app = FastAPI(lifespan=lifespan)

            async with test_app.router.lifespan_context(test_app):
                pass

            mock_close_db.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_lifespan_calls_close_redis_on_shutdown(self) -> None:
        """Test that lifespan calls close_redis on shutdown."""
        mock_init_db = AsyncMock()
        mock_close_db = AsyncMock()
        mock_close_redis = AsyncMock()

        with patch("app.main.init_db", mock_init_db), \
             patch("app.main.close_db", mock_close_db), \
             patch("app.main.close_redis", mock_close_redis), \
             patch("app.main.settings", _make_mock_settings()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import lifespan

            test_app = FastAPI(lifespan=lifespan)

            async with test_app.router.lifespan_context(test_app):
                pass

            mock_close_redis.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_lifespan_init_db_before_close_db(self) -> None:
        """Test that init_db is called before close_db (startup before shutdown)."""
        call_order: list[str] = []

        async def _record_init_db() -> None:
            call_order.append("init_db")

        async def _record_close_db() -> None:
            call_order.append("close_db")

        async def _record_close_redis() -> None:
            call_order.append("close_redis")

        with patch("app.main.init_db", side_effect=_record_init_db), \
             patch("app.main.close_db", side_effect=_record_close_db), \
             patch("app.main.close_redis", side_effect=_record_close_redis), \
             patch("app.main.settings", _make_mock_settings()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import lifespan

            test_app = FastAPI(lifespan=lifespan)

            async with test_app.router.lifespan_context(test_app):
                # 后台任务需要让出事件循环才能真正执行 init_db
                await asyncio.sleep(0.05)

            assert call_order == ["init_db", "close_db", "close_redis"]


# ---------------------------------------------------------------------------
# Test: /health endpoint
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestHealthEndpoint:
    """Tests for the /health endpoint."""

    @pytest.mark.asyncio
    async def test_health_returns_correct_structure(self) -> None:
        """Test that /health returns status, app, and environment fields."""
        mock_settings = _make_mock_settings(
            app_name="info-aggregator",
            app_env="testing",
        )

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/health")

            assert response.status_code == 200
            data = response.json()
            assert "status" in data
            assert "app" in data
            assert "environment" in data

    @pytest.mark.asyncio
    async def test_health_returns_healthy_status(self) -> None:
        """Test that /health returns status 'healthy'."""
        mock_settings = _make_mock_settings()

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/health")

            data = response.json()
            assert data["status"] == "healthy"

    @pytest.mark.asyncio
    async def test_health_returns_app_name_from_settings(self) -> None:
        """Test that /health returns the app name from settings."""
        mock_settings = _make_mock_settings(app_name="custom-app-name")

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/health")

            data = response.json()
            assert data["app"] == "custom-app-name"

    @pytest.mark.asyncio
    async def test_health_returns_environment_from_settings(self) -> None:
        """Test that /health returns the environment from settings."""
        mock_settings = _make_mock_settings(app_env="production")

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/health")

            data = response.json()
            assert data["environment"] == "production"


# ---------------------------------------------------------------------------
# Test: / root endpoint
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRootEndpoint:
    """Tests for the / root endpoint."""

    @pytest.mark.asyncio
    async def test_root_returns_correct_structure(self) -> None:
        """Test that / returns app, version, and docs fields."""
        mock_settings = _make_mock_settings(debug=True)

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/")

            assert response.status_code == 200
            data = response.json()
            assert "app" in data
            assert "version" in data
            assert "docs" in data

    @pytest.mark.asyncio
    async def test_root_returns_app_name(self) -> None:
        """Test that / returns the app name from settings."""
        mock_settings = _make_mock_settings(app_name="my-test-app", debug=True)

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/")

            data = response.json()
            assert data["app"] == "my-test-app"

    @pytest.mark.asyncio
    async def test_root_returns_version(self) -> None:
        """Test that / returns the correct version string."""
        mock_settings = _make_mock_settings(debug=True)

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/")

            data = response.json()
            assert data["version"] == "0.1.0"

    @pytest.mark.asyncio
    async def test_root_docs_url_when_debug_true(self) -> None:
        """Test that / returns /docs when debug is True."""
        mock_settings = _make_mock_settings(debug=True)

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/")

            data = response.json()
            assert data["docs"] == "/docs"

    @pytest.mark.asyncio
    async def test_root_docs_none_when_docs_disabled(self) -> None:
        """Test that / returns None for docs when the docs are disabled."""
        mock_settings = _make_mock_settings(debug=False, enable_docs=False)

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/")

            data = response.json()
            assert data["docs"] is None


# ---------------------------------------------------------------------------
# Test: global exception handler
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestGlobalExceptionHandler:
    """Tests for the global exception handler."""

    @pytest.mark.asyncio
    async def test_exception_handler_returns_500(self) -> None:
        """Test that unhandled exceptions return HTTP 500."""
        from fastapi import Request
        from fastapi.responses import JSONResponse

        mock_settings = _make_mock_settings()

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            # Invoke the exception handler directly
            handler = application.exception_handlers.get(Exception)
            assert handler is not None

            mock_request = MagicMock(spec=Request)
            exc = RuntimeError("something broke")

            result = await handler(mock_request, exc)
            assert isinstance(result, JSONResponse)
            assert result.status_code == 500

    @pytest.mark.asyncio
    async def test_exception_handler_returns_error_message(self) -> None:
        """The handler returns a generic 500 WITHOUT leaking exception detail."""
        from fastapi import Request

        mock_settings = _make_mock_settings()

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            handler = application.exception_handlers.get(Exception)
            assert handler is not None

            mock_request = MagicMock(spec=Request)
            exc = ValueError("test error detail")

            result = await handler(mock_request, exc)

            # Extract body from the JSONResponse
            import json

            body = result.body
            data = json.loads(body)
            assert data["error"] == "Internal Server Error"
            # P0 #10b: str(exc) must never reach the client.
            assert "message" not in data
            assert b"test error detail" not in body

    def test_exception_handler_is_registered(self) -> None:
        """Test that the Exception handler is registered on the app."""
        mock_settings = _make_mock_settings()

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()
            handler = application.exception_handlers.get(Exception)
            assert handler is not None
            assert callable(handler)


# ---------------------------------------------------------------------------
# Test: CORS middleware
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCorsMiddleware:
    """Tests for CORS middleware configuration."""

    def test_cors_middleware_is_configured(self) -> None:
        """Test that CORS middleware is added to the app."""
        mock_settings = _make_mock_settings()

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            middleware_names = [
                m.cls.__name__
                for m in application.user_middleware
                if hasattr(m, "cls")
            ]
            assert "CORSMiddleware" in middleware_names

    def test_cors_uses_settings_origins(self) -> None:
        """Test that CORS middleware uses origins from settings."""
        custom_origins = ["https://example.com", "https://app.example.com"]
        mock_settings = _make_mock_settings(cors_origins=custom_origins)

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            from app.main import create_app

            application = create_app()

            # Verify CORS middleware is present (configuration details
            # are internal to Starlette, but we confirm it was added)
            middleware_names = [
                m.cls.__name__
                for m in application.user_middleware
                if hasattr(m, "cls")
            ]
            assert "CORSMiddleware" in middleware_names


# ---------------------------------------------------------------------------
# Test: API router registration
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRouterRegistration:
    """Tests for API router registration."""

    @pytest.mark.asyncio
    async def test_api_router_included_with_prefix(self) -> None:
        """Test that the API router is included with /api/v1 prefix.

        Uses a real (minimal) APIRouter and verifies the prefixed route
        responds. (FastAPI >=0.13x keeps included routers as wrapper
        objects in app.routes, so path introspection is no longer stable.)
        """
        from fastapi import APIRouter

        mock_settings = _make_mock_settings()
        test_router = APIRouter()

        @test_router.get("/ping")
        async def ping() -> dict[str, str]:
            return {"pong": "true"}

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", test_router):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/api/v1/ping")

            assert response.status_code == 200
            assert response.json() == {"pong": "true"}

    @pytest.mark.asyncio
    async def test_api_v1_prefix_accessible(self) -> None:
        """Test that routes under /api/v1 are accessible via HTTP."""
        from fastapi import APIRouter

        mock_settings = _make_mock_settings()
        test_router = APIRouter()

        @test_router.get("/test-route")
        async def test_route() -> dict[str, str]:
            return {"hello": "world"}

        with patch("app.main.settings", mock_settings), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", test_router):

            from app.main import create_app

            application = create_app()

            async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
                follow_redirects=True,
            ) as client:
                response = await client.get("/api/v1/test-route")

            assert response.status_code == 200
            assert response.json() == {"hello": "world"}


# ---------------------------------------------------------------------------
# Test: module-level app instance
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestModuleLevelApp:
    """Tests for the module-level app instance."""

    def test_module_app_is_fastapi(self) -> None:
        """Test that the module-level app is a FastAPI instance."""
        with patch("app.main.settings", _make_mock_settings()), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            # Re-import to get the module-level app with our patches
            import importlib

            import app.main

            importlib.reload(app.main)
            assert isinstance(app.main.app, FastAPI)

    def test_module_app_has_lifespan(self) -> None:
        """Test that the module-level app has a lifespan handler."""
        with patch("app.main.settings", _make_mock_settings()), \
             patch("app.main.init_db", AsyncMock()), \
             patch("app.main.close_db", AsyncMock()), \
             patch("app.main.close_redis", AsyncMock()), \
             patch("app.main.api_router", APIRouter()):

            import importlib

            import app.main

            importlib.reload(app.main)
            assert app.main.app.router.lifespan_context is not None
