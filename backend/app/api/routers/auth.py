"""
Authentication router: register, login, me.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.config import settings
from app.core.rate_limit import limiter
from app.core.security import create_access_token, get_password_hash, verify_password
from app.db.session import get_db
from app.models.user import User
from app.schemas.user import TokenResponse, UserCreate, UserLogin, UserResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/minute")
async def register(
    request: Request,
    payload: UserCreate,
    session: AsyncSession = Depends(get_db),
) -> User:
    """
    Register a new user account.

    Anyone may register (open registration). Username and email must be unique.
    The first registered user is promoted to ``admin`` role automatically.
    """
    # Check username / email uniqueness in two separate single-column queries.
    # 曾经的实现是 OR 查询 + scalar_one_or_none(): 当 username 命中用户 A、
    # email 命中用户 B(两行)时抛 MultipleResultsFound -> 500。拆成两条查询
    # 既修复 500, 也能给调用方一个明确的冲突字段。
    username_taken = (
        await session.execute(
            select(User.id).where(User.username == payload.username)
        )
    ).first() is not None
    email_taken = (
        await session.execute(
            select(User.id).where(User.email == payload.email)
        )
    ).first() is not None
    if username_taken or email_taken:
        if username_taken and email_taken:
            detail = "Username and email already registered."
        elif username_taken:
            detail = "Username already registered."
        else:
            detail = "Email already registered."
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail,
        )

    # First user becomes admin; subsequent users get the default "user" role
    user_count = (
        await session.execute(select(func.count(User.id)))
    ).scalar_one()
    is_first = user_count == 0

    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=get_password_hash(payload.password),
        role="admin" if is_first else "user",
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as exc:
        # 并发注册踩唯一约束: 预检查询与插入之间可能有别人抢先。
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or email already registered.",
        ) from exc
    await session.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
@limiter.limit("10/minute")
async def login(
    request: Request,
    payload: UserLogin,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """
    Authenticate with username (or email) + password and receive a JWT.

    2026-11-06 cookie 会话迁移: token 同时以 HttpOnly cookie 下发 —— 浏览器
    端不再持有可被 JS 读取的 token (localStorage 方案的 XSS 爆炸半径问题)。
    响应体仍返回 access_token 以兼容 API 客户端与既有测试。
    """
    # 先按 username 精确命中, 再退到 email —— 两条单列唯一查询不会出现
    # 多行, 避免 OR + scalar_one_or_none() 在双行命中时抛 MultipleResultsFound。
    user = (
        await session.execute(
            select(User).where(User.username == payload.username)
        )
    ).scalar_one_or_none()
    if user is None:
        user = (
            await session.execute(
                select(User).where(User.email == payload.username)
            )
        ).scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(subject=str(user.id))
    _set_session_cookie(response, access_token)
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
    )


def _set_session_cookie(response: Response, token: str) -> None:
    """HttpOnly 会话 cookie: JS 不可读, SameSite=Lax 防 CSRF 跨站携带。"""
    response.set_cookie(
        key="access_token",
        value=token,
        max_age=settings.access_token_expire_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=False,  # 本机 http 部署; 反代/TLS 环境应在网关层改写为 Secure
        path="/",
    )


@router.post("/logout")
@limiter.limit("30/minute")
async def logout(
    request: Request,
    response: Response,
) -> dict[str, bool]:
    """Clear the session cookie (idempotent — 幂等, 无 cookie 也返回成功)."""
    response.delete_cookie(key="access_token", path="/")
    return {"success": True}


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> User:
    """Return the profile of the currently authenticated user."""
    return current_user

class WechatLoginPayload(BaseModel):
    code: str = Field(..., min_length=1, max_length=128)


class WechatBindPayload(BaseModel):
    """绑定请求里的 code 可以省略: 走云托管 callContainer 通道时网关已注入 openid。"""

    code: str | None = Field(None, min_length=1, max_length=128)


def _auth_response(user: User) -> dict:
    access_token = create_access_token(subject=str(user.id))
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {"id": str(user.id), "username": user.username, "role": user.role},
    }


@router.post("/wechat")
@limiter.limit("20/minute")
async def wechat_login(
    request: Request,
    payload: WechatLoginPayload,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    微信小程序静默登录（小程序端专用，无 cookie 语义）。

    code -> openid -> 查/建用户 -> 签发平台 JWT。实现复用
    app/api/routers/mp.py 的 wx_login（同一套 openid 建号/查重逻辑）。
    """
    from app.api.routers.mp import wx_login_alias

    result: dict = await wx_login_alias(request, payload, db)
    return result


@router.post("/wechat/bind")
@limiter.limit("10/minute")
async def wechat_bind(
    request: Request,
    payload: WechatBindPayload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """把微信身份绑到当前已登录的账号（先密码登录，再绑定）。

    绑定后这台手机上的静默微信登录会落回当前账号，手机端与 PC 端看到
    同一批领域/信源/文章。同一个微信只能绑一个账号。
    """
    from app.api.routers.mp import bind_gateway_identity

    user = await bind_gateway_identity(request, payload.code, db, current_user)
    return _auth_response(user)
