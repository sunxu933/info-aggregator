"""
API Key authentication dependency for protecting admin/management endpoints.

Simple API-key based auth for the validation phase. Full JWT auth
can be added later when user management is implemented.
"""

from fastapi import Depends, HTTPException, Request, status

from app.core.config import settings


async def verify_api_key(request: Request) -> str:
    """
    Verify API key from request header or query parameter.

    Skips verification in development mode (app_env == "development")
    to ease local testing. In production, requires X-API-Key header
    matching settings.api_key.

    Args:
        request: FastAPI request object

    Returns:
        The verified API key

    Raises:
        HTTPException: 401 if key is missing or invalid in production
    """
    # In development mode, skip auth for convenience
    if settings.app_env == "development":
        return "dev-mode"

    # In production/staging, require valid API key
    api_key = request.headers.get("X-API-Key") or request.query_params.get("api_key")

    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key required. Pass via X-API-Key header or api_key query param.",
        )

    if api_key != settings.api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key.",
        )

    return api_key


# Optional dependency: skips auth in dev, enforces in production
require_api_key = Depends(verify_api_key)
