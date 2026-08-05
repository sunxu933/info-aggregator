"""
Auth enforcement matrix for endpoints that previously had no authentication.

Uses the ``auth_client`` fixture (real JWT chain, no override) so these tests
prove the endpoints return 401 without a token.
"""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
class TestUnauthenticatedEndpointsRejected:
    """Endpoints that must require a logged-in user."""

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/v1/content/items"),
            ("GET", "/api/v1/content/items/1"),
            ("GET", "/api/v1/content/feed/1"),
            ("GET", "/api/v1/content/trending"),
            ("GET", "/api/v1/content/search?q=test"),
            ("GET", "/api/v1/content/stats/overview"),
            ("POST", "/api/v1/quality/score/trigger"),
            ("POST", "/api/v1/quality/score/batch-trigger"),
            ("GET", "/api/v1/quality/scores/1"),
            ("GET", "/api/v1/quality/scores/article/1"),
            ("GET", "/api/v1/quality/stats/1"),
            ("GET", "/api/v1/quality/unscored/1"),
            ("GET", "/api/v1/quality/feedback/1"),
            ("GET", "/api/v1/monitor/history"),
            ("GET", "/api/v1/monitor/alerts"),
            ("POST", "/api/v1/domains/suggest-keywords"),
        ],
    )
    async def test_returns_401_without_token(
        self, auth_client: AsyncClient, method: str, path: str
    ) -> None:
        """Every protected endpoint must reject anonymous requests."""
        response = await auth_client.request(method, path, json={} if method == "POST" else None)
        assert response.status_code == 401


@pytest.mark.asyncio
class TestPublicEndpointsRemainOpen:
    """Endpoints intentionally public (health, monitor banner)."""

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/health"),
            ("GET", "/api/v1/monitor/status"),
        ],
    )
    async def test_returns_200_without_token(
        self, auth_client: AsyncClient, method: str, path: str
    ) -> None:
        response = await auth_client.request(method, path)
        assert response.status_code == 200
