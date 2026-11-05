"""
Authentication router: register, login, me.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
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
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """
    Authenticate with username (or email) + password and receive a JWT.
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
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
    )


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> User:
    """Return the profile of the currently authenticated user."""
    return current_user
