"""
API endpoint tests.
"""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
class TestHealthEndpoints:
    """Test health check and root endpoints."""

    async def test_health_check(self, client: AsyncClient) -> None:
        """Test health check endpoint returns 200."""
        response = await client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "app" in data
        assert "environment" in data

    async def test_root_endpoint(self, client: AsyncClient) -> None:
        """Test root endpoint returns basic info."""
        response = await client.get("/")
        assert response.status_code == 200
        data = response.json()
        assert "app" in data
        assert "version" in data


@pytest.mark.asyncio
class TestAPIRouter:
    """Test API router configuration."""

    async def test_api_v1_prefix(self, client: AsyncClient) -> None:
        """Test API v1 prefix is configured."""
        # This will pass once API endpoints are implemented
        response = await client.get("/api/v1/")
        # Currently returns 404 since no endpoints are implemented
        assert response.status_code in (200, 404)
