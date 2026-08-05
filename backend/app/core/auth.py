"""
Authentication & authorization dependencies.

Two auth mechanisms coexist:
- ``verify_api_key``: global shared API key for admin/system endpoints (legacy).
- ``get_current_user``: per-user JWT auth for business endpoints (user isolation).
"""

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import verify_token
from app.db.session import get_db
from app.models.user import User

# Bearer token extractor — auto_populate=False so missing token → 401, not 500
_bearer_scheme = HTTPBearer(auto_error=False)


async def verify_api_key(request: Request) -> str:
    """
    Verify API key from request header or query parameter.

    Skips verification in development mode (app_env == "development")
    to ease local testing. In production, requires X-API-Key header
    matching settings.api_key.
    """
    if settings.app_env == "development":
        return "dev-mode"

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


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_db),
) -> User:
    """
    Resolve the authenticated user from a JWT Bearer token.

    Args:
        creds: Bearer credentials extracted from Authorization header.
        session: Database session.

    Returns:
        The authenticated User object.

    Raises:
        HTTPException 401: If token is missing, malformed, invalid, or user not found.
    """
    creds_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated. Provide a valid Bearer token.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if creds is None or creds.scheme.lower() != "bearer":
        raise creds_error

    user_id = verify_token(creds.credentials)
    if user_id is None:
        raise creds_error

    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if user is None:
        raise creds_error

    return user


# Convenient dependency aliases
require_user = Depends(get_current_user)
