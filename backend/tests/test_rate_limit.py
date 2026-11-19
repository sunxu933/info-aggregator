"""
Rate-limit behavior tests.

The shared app disables rate limiting in tests (see conftest) so the rest of
the suite is not throttled. Here we build a small isolated app with an enabled
limiter and tiny limits to prove the middleware + decorator stack actually
enforces 429 responses and emits the standard headers.
"""

from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address


def _build_app(default_limit: str, sensitive_limit: str) -> FastAPI:
    limiter = Limiter(
        key_func=get_remote_address,
        default_limits=[default_limit],
        enabled=True,
        headers_enabled=True,
        config_filename=str(Path(__file__).resolve().parents[1] / "ratelimit.env"),
    )
    app = FastAPI()
    app.state.limiter = limiter
    app.add_middleware(SlowAPIMiddleware)
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    @app.get("/public")
    async def public_endpoint(request: Request, response: Response):
        return {"ok": True}

    @app.get("/sensitive")
    @limiter.limit(sensitive_limit)
    async def sensitive_endpoint(request: Request, response: Response):
        return {"ok": True}

    return app


def test_default_limits_enforced_by_middleware() -> None:
    """The default limit applies to routes without a decorator."""
    app = _build_app(default_limit="2/minute", sensitive_limit="10/minute")
    client = TestClient(app)

    assert client.get("/public").status_code == 200
    assert client.get("/public").status_code == 200
    # Third request exceeds 2/minute.
    third = client.get("/public")
    assert third.status_code == 429
    assert any(
        key.lower().startswith("x-ratelimit") for key in third.headers
    )


def test_sensitive_decorator_overrides_default() -> None:
    """A decorated route gets its own stricter limit."""
    app = _build_app(default_limit="100/minute", sensitive_limit="2/minute")
    client = TestClient(app)

    assert client.get("/sensitive").status_code == 200
    assert client.get("/sensitive").status_code == 200
    third = client.get("/sensitive")
    assert third.status_code == 429
