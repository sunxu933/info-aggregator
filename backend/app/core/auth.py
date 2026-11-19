"""
Authentication & authorization dependencies.

Two auth mechanisms coexist:
- ``verify_api_key`` / ``require_admin``: shared API key *or* an admin-role
  JWT for admin/system endpoints.
- ``get_current_user``: per-user JWT auth for business endpoints (user isolation).
"""

import secrets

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


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def verify_api_key(request: Request) -> str:
    """
    Verify the shared API key from the ``X-API-Key`` request header.

    Query-string support was removed deliberately: a shared secret in the URL
    leaks into access logs, proxy logs and browser history. There is
    deliberately **no** development-mode bypass either: a bypass here leaves
    every admin endpoint open on any machine that happens to run with
    ``APP_ENV=development``.
    """
    api_key = request.headers.get("X-API-Key")

    if not api_key:
        raise _unauthorized("API key required. Pass via the X-API-Key header.")

    if not secrets.compare_digest(api_key, settings.api_key):
        raise _unauthorized("Invalid API key.")

    return api_key


async def require_admin(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_db),
) -> str:
    """
    Authorise admin-class endpoints.

    Accepts either:
    * a JWT belonging to a user whose role is ``admin`` — this is what the web
      console uses, so the shared API key never has to be shipped in the
      browser bundle; or
    * the shared API key (``X-API-Key`` request header only — the query-string
      branch was removed because URLs leak into access/proxy logs),
      for service-to-service calls.

    The admin JWT is checked first so a stale or wrong key header cannot
    shadow a valid interactive session.
    """
    token = (
        creds.credentials
        if creds is not None and creds.scheme.lower() == "bearer"
        else request.cookies.get("access_token")
    )
    if token:
        user_id = verify_token(token)
        if user_id is not None:
            result = await session.execute(select(User).where(User.id == user_id))
            user = result.scalar_one_or_none()
            if user is not None and user.role == "admin":
                return str(user.id)
            if user is not None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Administrator role required.",
                )

    api_key = request.headers.get("X-API-Key")
    if api_key:
        if not secrets.compare_digest(api_key, settings.api_key):
            raise _unauthorized("Invalid API key.")
        return api_key

    raise _unauthorized(
        "Administrator credentials required. Provide an admin Bearer token or X-API-Key."
    )


async def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_db),
) -> User:
    """
    Resolve the authenticated user from a JWT.

    Two token carriers are accepted (2026-11-06 cookie-session migration):
    * ``Authorization: Bearer <token>`` header — API clients / tests; and
    * the ``access_token`` HttpOnly cookie set by /auth/login — the web
      console. HttpOnly keeps the token out of reach of any injected script
      (localStorage 方案的 XSS 爆炸半径问题, 见诊断 A1)。

    Args:
        request: Incoming request (cookie access).
        creds: Bearer credentials extracted from Authorization header.
        session: Database session.

    Returns:
        The authenticated User object.

    Raises:
        HTTPException 401: If token is missing, malformed, invalid, or user not found.
    """
    creds_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated. Provide a valid Bearer token or session cookie.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    token: str | None
    if creds is not None and creds.scheme.lower() == "bearer":
        token = creds.credentials
    else:
        # Cookie 兜底: 无 Authorization 头时读 HttpOnly 会话 cookie
        token = request.cookies.get("access_token")
    if not token:
        raise creds_error

    user_id = verify_token(token)
    if user_id is None:
        raise creds_error

    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if user is None:
        raise creds_error

    return user


# Convenient dependency aliases
require_user = Depends(get_current_user)
require_api_key = Depends(require_admin)
