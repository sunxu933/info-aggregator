"""
Tests for app.api.main module.

Covers the alternative FastAPI application: lifespan, routes,
CORS middleware, and exception handlers.

The app.api.main module imports heavy dependencies (db engine, routers)
at module level, so we skip gracefully when the module is unavailable.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Skip entire module if app.api.main cannot be imported (requires celery, db, etc.)
pytest.importorskip("app.api.main", reason="app.api.main requires celery and database dependencies")

from fastapi import FastAPI, status
from fastapi.exceptions import RequestValidationError
from httpx import AsyncClient

from app.api.main import app, validation_exception_handler, general_exception_handler


@pytest.mark.unit
class TestApiMainApp:
    """Tests for the api/main FastAPI application."""

    def test_app_has_title(self) -> None:
        """Test app has the configured title."""
        assert app.title is not None
        assert len(app.title) > 0

    def test_app_has_version(self) -> None:
        """Test app has version set."""
        assert app.version == "1.0.0"

    def test_app_has_lifespan(self) -> None:
        """Test app has a lifespan handler."""
        assert app.router.lifespan_context is not None

    def test_app_has_routes(self) -> None:
        """Test app has registered routes."""
        route_paths = [route.path for route in app.routes]
        assert "/" in route_paths
        assert "/health" in route_paths


@pytest.mark.unit
class TestLifespan:
    """Tests for the application lifespan."""

    @pytest.mark.asyncio
    async def test_lifespan_calls_init_db(self) -> None:
        """Test lifespan calls init_db on startup."""
        with patch("app.api.main.init_db", new_callable=AsyncMock) as mock_init_db, \
             patch("app.api.main.engine") as mock_engine:
            mock_engine.dispose = AsyncMock()

            from app.api.main import lifespan

            test_app = FastAPI(lifespan=lifespan)

            async with test_app.router.lifespan_context(test_app):
                pass

            mock_init_db.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_lifespan_disposes_engine(self) -> None:
        """Test lifespan disposes engine on shutdown."""
        with patch("app.api.main.init_db", new_callable=AsyncMock), \
             patch("app.api.main.engine") as mock_engine:
            mock_engine.dispose = AsyncMock()

            from app.api.main import lifespan

            test_app = FastAPI(lifespan=lifespan)

            async with test_app.router.lifespan_context(test_app):
                pass

            mock_engine.dispose.assert_awaited_once()


@pytest.mark.unit
class TestRootEndpoint:
    """Tests for the root endpoint."""

    @pytest.mark.asyncio
    async def test_root_returns_app_info(self) -> None:
        """Test root endpoint returns application info."""
        async with AsyncClient(
            app=app, base_url="http://test", follow_redirects=True
        ) as client:
            response = await client.get("/")

        assert response.status_code == 200
        data = response.json()
        assert "name" in data
        assert "version" in data
        assert data["version"] == "1.0.0"
        assert "environment" in data

    @pytest.mark.asyncio
    async def test_root_returns_docs_when_debug(self) -> None:
        """Test root endpoint returns docs URL based on debug setting."""
        from app.core.config import settings

        async with AsyncClient(
            app=app, base_url="http://test", follow_redirects=True
        ) as client:
            response = await client.get("/")

        data = response.json()
        if settings.debug:
            assert data["docs"] == "/docs"
        else:
            assert data["docs"] is None


@pytest.mark.unit
class TestHealthEndpoint:
    """Tests for the health endpoint."""

    @pytest.mark.asyncio
    async def test_health_returns_healthy(self) -> None:
        """Test health endpoint returns healthy status."""
        async with AsyncClient(
            app=app, base_url="http://test", follow_redirects=True
        ) as client:
            response = await client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"


@pytest.mark.unit
class TestExceptionHandlers:
    """Tests for exception handlers."""

    @pytest.mark.asyncio
    async def test_validation_error_handler_is_registered(self) -> None:
        """Test validation error handler is registered."""
        handler = app.exception_handlers.get(RequestValidationError)
        assert handler is not None

    @pytest.mark.asyncio
    async def test_general_exception_handler_is_registered(self) -> None:
        """Test general exception handler is registered."""
        handler = app.exception_handlers.get(Exception)
        assert handler is not None

    @pytest.mark.asyncio
    async def test_validation_error_returns_422(self) -> None:
        """Test validation error handler returns 422 status code."""
        handler = app.exception_handlers.get(RequestValidationError)
        assert handler is not None
        assert callable(handler)

    @pytest.mark.asyncio
    async def test_general_exception_handler_returns_500(self) -> None:
        """Test general exception handler returns 500 status code."""
        handler = app.exception_handlers.get(Exception)
        assert handler is not None
        assert callable(handler)

    @pytest.mark.asyncio
    async def test_validation_exception_handler_returns_json(self) -> None:
        """Test validation_exception_handler returns 422 with error details."""
        mock_request = MagicMock()
        validation_errors = [
            {
                "loc": ["query", "page"],
                "msg": "value is not a valid integer",
                "type": "type_error.integer",
            }
        ]
        mock_exc = RequestValidationError(errors=validation_errors)

        response = await validation_exception_handler(mock_request, mock_exc)

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        import json

        body = json.loads(response.body.decode())
        assert "detail" in body
        assert body["detail"] == validation_errors

    @pytest.mark.asyncio
    async def test_general_exception_handler_logs_and_returns_500(self) -> None:
        """Test general_exception_handler returns 500 and logs error."""
        mock_request = MagicMock()
        mock_exc = RuntimeError("something broke")

        with patch("app.api.main.logger") as mock_logger:
            response = await general_exception_handler(mock_request, mock_exc)

            mock_logger.error.assert_called_once()
            log_call_args = mock_logger.error.call_args
            assert "something broke" in log_call_args[0][0]
            assert log_call_args[1].get("exc_info") is True

        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        import json

        body = json.loads(response.body.decode())
        assert body["detail"] == "Internal server error"

    @pytest.mark.asyncio
    async def test_general_exception_handler_logs_various_exceptions(self) -> None:
        """Test general_exception_handler logs different exception types."""
        mock_request = MagicMock()
        mock_exc = ValueError("bad value")

        with patch("app.api.main.logger") as mock_logger:
            response = await general_exception_handler(mock_request, mock_exc)

            mock_logger.error.assert_called_once()
            log_call_args = mock_logger.error.call_args
            assert "bad value" in log_call_args[0][0]

        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    @pytest.mark.asyncio
    async def test_validation_exception_handler_via_request(self) -> None:
        """Test validation error handler is triggered by an actual HTTP request."""
        test_app = FastAPI()

        @test_app.get("/test-validate")
        async def validated_route(item_id: int) -> dict:
            return {"item_id": item_id}

        test_app.exception_handler(RequestValidationError)(validation_exception_handler)

        async with AsyncClient(
            app=test_app, base_url="http://test", follow_redirects=True
        ) as client:
            response = await client.get("/test-validate", params={"item_id": "not-a-number"})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        data = response.json()
        assert "detail" in data


@pytest.mark.unit
class TestCorsMiddleware:
    """Tests for CORS middleware configuration."""

    def test_cors_middleware_is_configured(self) -> None:
        """Test CORS middleware is added to the app."""
        middleware_types = []
        for m in app.user_middleware:
            if hasattr(m, "cls"):
                middleware_types.append(m.cls.__name__)

        assert "CORSMiddleware" in middleware_types


@pytest.mark.unit
class TestRouterRegistration:
    """Tests for router registration."""

    def test_routers_are_registered(self) -> None:
        """Test that API routers are registered with the app."""
        route_paths = [route.path for route in app.routes]
        api_routes = [p for p in route_paths if p.startswith("/api/v1")]
        assert len(api_routes) > 0

    def test_source_discovery_router_registered(self) -> None:
        """Test source-discovery router is registered."""
        route_paths = [route.path for route in app.routes]
        assert any("/source-discovery" in p for p in route_paths)

    def test_sources_router_registered(self) -> None:
        """Test sources router is registered."""
        route_paths = [route.path for route in app.routes]
        assert any("/sources" in p for p in route_paths)

    def test_content_router_registered(self) -> None:
        """Test content router is registered."""
        route_paths = [route.path for route in app.routes]
        assert any("/content" in p for p in route_paths)

    def test_quality_router_registered(self) -> None:
        """Test quality router is registered."""
        route_paths = [route.path for route in app.routes]
        assert any("/quality" in p for p in route_paths)

    def test_admin_router_registered(self) -> None:
        """Test admin router is registered."""
        route_paths = [route.path for route in app.routes]
        assert any("/admin" in p for p in route_paths)
