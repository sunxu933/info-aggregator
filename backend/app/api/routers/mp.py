"""微信小程序 mp 端轻量接口。

为 Taro 小程序提供精简响应（去重字段、截断正文）：
- POST /mp/wx-login   微信静默登录（code -> openid -> JWT）
- GET  /mp/feed       内容流（领域/分页）
- GET  /mp/top20      每日榜单
- GET  /mp/article/{id} 文章详情（含正文）
"""

import logging
import secrets
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.authz import require_article_access, user_source_ids
from app.core.config import settings
from app.core.rate_limit import limiter
from app.core.security import create_access_token
from app.db.session import get_db
from app.models.article import Article
from app.models.domain import Domain
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/mp", tags=["mini-program"])

WX_LOGIN_URL = "https://api.weixin.qq.com/sns/jscode2session"
CODE2SESSION_TIMEOUT = 10.0

# 微信云托管 callContainer 通道: 网关为可信来源，自动剥离外部传入的 X-WX-* 头
# 后注入真实值。实测注入头名为 x-wx-openid (无 -s- 段); 保留 x-wx-s-openid
# 兼容其他网关代次, headers 读取大小写不敏感。
WX_OPENID_HEADERS = ("x-wx-openid", "x-wx-s-openid")


def openid_from_cloud_headers(request: Request) -> str:
    """从云托管网关注入的头中提取可信 openid（非 callContainer 通道为空）。"""
    for name in WX_OPENID_HEADERS:
        value = (request.headers.get(name) or "").strip()
        if value:
            return value
    return ""


async def _owner_account(db: AsyncSession) -> User | None:
    """取"平台所有者"账号 —— 小程序首次登录要绑定的目标。

    所有者账号必须还没绑定过 openid（已绑定的说明这台手机已经用过了，
    不该被后来的陌生 openid 顶掉）。MP_OWNER_USERNAME 为空时不做绑定。
    """
    username = (settings.mp_owner_username or "").strip()
    if not username:
        return None
    owner = (
        await db.execute(select(User).where(User.username == username))
    ).scalar_one_or_none()
    if owner is None:
        logger.warning("mp login: 所有者账号 %s 不存在, 改为新建独立账号", username)
        return None
    if owner.openid:
        return None
    return owner


class WxLoginPayload(BaseModel):
    code: str = Field(..., min_length=1, max_length=128)


async def _code2session(code: str) -> dict[str, Any]:
    """小程序 code 换 openid。未配置 appid 时走开发降级（稳定伪 openid）。

    生产环境（app_env=production）未配置 WECHAT_APPID 时直接拒绝登录：
    开发降级会把任意 code 映射到主账号，绝不允许在生产开放。
    """
    if not settings.wechat_appid or not settings.wechat_secret:
        if settings.app_env == "production":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="微信登录未配置（缺少 WECHAT_APPID/WECHAT_SECRET）",
            )
        logger.warning("WECHAT_APPID 未配置, wx-login 走开发降级 openid")
        return {"openid": f"dev_{code}", "session_key": None}
    try:
        async with httpx.AsyncClient(timeout=CODE2SESSION_TIMEOUT) as client:
            resp = await client.get(
                WX_LOGIN_URL,
                params={
                    "appid": settings.wechat_appid,
                    "secret": settings.wechat_secret,
                    "js_code": code,
                    "grant_type": "authorization_code",
                },
            )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
    except httpx.RequestError as exc:
        logger.exception("jscode2session 网络请求失败")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="微信服务不可达，请稍后重试",
        ) from exc
    except httpx.HTTPStatusError as exc:
        logger.error(
            "jscode2session HTTP %s: %s",
            exc.response.status_code,
            exc.response.text[:200],
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"微信服务异常（HTTP {exc.response.status_code}）",
        ) from exc
    if data.get("errcode") not in (None, 0):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"微信登录失败: {data.get('errmsg', 'unknown')}",
        )
    return data


@router.post("/wx-login", deprecated=True, include_in_schema=False)
@limiter.limit("20/minute")
async def wx_login_alias(
    request: Request,
    payload: WxLoginPayload,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    微信静默登录：code -> openid -> 查/建用户 -> 签发平台 JWT。

    首次登录自动创建用户（username=wx_<openid前12位>_<随机>，role=user），
    与 Web 注册用户共享同一套权限与数据隔离。openid 唯一索引防并发重复建号，
    IntegrityError 时回读既有用户。
    """
    from typing import cast

    # 云托管 callContainer 通道: 网关注入的可信 openid 直用, 免外网 code2session
    # (容器出口调 api.weixin.qq.com 可能被限; 官方推荐姿势即直读注入头)
    header_openid = openid_from_cloud_headers(request)
    if header_openid:
        openid = header_openid
    else:
        openid = cast(str, (await _code2session(payload.code))["openid"])

    # 开发降级模式（未配置 WECHAT_APPID）: 所有 dev code 统一映射到平台
    # 主账号（最早创建的 admin），让开发者在工具模拟器里看到与 Web 端
    # 一致的真实数据。生产配置 appid 后不会进入此分支（openid 真实隔离）。
    if not settings.wechat_appid and openid.startswith("dev_"):
        admin = (await db.execute(
            select(User).where(User.role == "admin").order_by(User.created_at).limit(1)
        )).scalar_one_or_none()
        if admin is not None:
            access_token = create_access_token(subject=str(admin.id))
            return {
                "access_token": access_token,
                "token_type": "bearer",
                "user": {"id": str(admin.id), "username": admin.username, "role": admin.role},
            }

    user = (
        await db.execute(select(User).where(User.openid == openid))
    ).scalar_one_or_none()
    if user is None:
        # 首次微信登录: 绑定到平台所有者账号。
        #
        # 本平台是单人多终端的自用系统 —— 手机端与 PC 端应看到同一批领域/信源/
        # 文章。若给微信另建一个空账号, 它拥有 0 个信源, 信息流/领域列表会是空的
        # (内容按 Source.user_id 归属隔离)。所以这里把 openid 挂到所有者账号上,
        # 手机登录后与 PC 端 admin 看到完全一致的数据。
        #
        # 所有者账号由 MP_OWNER_USERNAME 指定 (默认 admin); 只有在它尚未绑定
        # 任何 openid 时才绑定, 避免覆盖已绑定的账号。
        owner = await _owner_account(db)
        if owner is not None:
            owner.openid = openid
            try:
                await db.commit()
            except Exception:
                await db.rollback()
            else:
                await db.refresh(owner)
                logger.info("mp login: 微信 openid 已绑定到账号 %s", owner.username)
                access_token = create_access_token(subject=str(owner.id))
                return {
                    "access_token": access_token,
                    "token_type": "bearer",
                    "user": {
                        "id": str(owner.id),
                        "username": owner.username,
                        "role": owner.role,
                    },
                }

        user = User(
            username=f"wx_{openid[:12]}_{secrets.token_hex(4)}",
            email=f"wx_{openid[:16]}@mp.local",
            password_hash=secrets.token_hex(24),  # 不可逆向登录，仅 openid 通道
            role="user",
            openid=openid,
        )
        db.add(user)
        try:
            await db.commit()
        except Exception:
            await db.rollback()
            user = (
                await db.execute(select(User).where(User.openid == openid))
            ).scalar_one_or_none()
            if user is None:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="用户创建失败",
                )
        else:
            await db.refresh(user)

    access_token = create_access_token(subject=str(user.id))
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {"id": str(user.id), "username": user.username, "role": user.role},
    }


@router.post("/article/{article_id}/translate")
@limiter.limit("10/minute")
async def translate_article_content(
    request: Request,
    article_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """按需正文翻译: 英文正文 → 中文 (LLM), 结果缓存 content_zh。

    首次调用付费翻译, 再次打开直接命中缓存零成本。仅对非中文正文提供。
    """
    article = await require_article_access(article_id, db, current_user)
    if article.content_zh:
        return {"content_zh": article.content_zh, "cached": True}

    content = article.content or ""
    # 正文是 HTML: 剥标签成纯文本再送译
    import re as _re

    plain = _re.sub(r"<[^>]+>", "\n", content)
    plain = _re.sub(r"\n{2,}", "\n", plain).strip()
    if not plain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="该文章没有可翻译的正文",
        )

    from app.services.translation.translator import translate_content

    try:
        translated = await translate_content(plain)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"翻译服务暂不可用: {exc}",
        ) from exc

    article.content_zh = translated
    await db.commit()
    return {"content_zh": translated, "cached": False}


def _fresh_tier(ref: datetime) -> str:
    """新鲜度档位（前端着色用）: fresh/fresh3/fresh7/old。"""
    age_h = (datetime.now(UTC).replace(tzinfo=None) - ref).total_seconds() / 3600
    if age_h <= 24:
        return "fresh"
    if age_h <= 72:
        return "fresh3"
    if age_h <= 168:
        return "fresh7"
    return "old"


@router.get("/feed")
async def mp_feed(
    domain_id: int | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """内容流轻量响应。与 Web /content/items 同一隔离口径，字段裁剪。"""
    base: list[ColumnElement[bool]] = [
        Article.source_id.in_(user_source_ids(current_user.id)),
        Article.hidden_by_feedback.is_not(True),
        Article.is_duplicate.is_not(True),
        Article.is_deleted.is_not(True),
        Article.final_rank_score.is_not(None),
    ]
    if domain_id:
        base.append(Article.domain_id == domain_id)

    total = (
        await db.execute(select(func.count(Article.id)).where(and_(*base)))
    ).scalar() or 0

    # 时间倒排: 最新资讯在最上面 (published_at 为空时用 fetched_at 兜底)。
    # 质量仍作为入场门槛 (min_score / is_deleted 等过滤), 但不再主导排序。
    rows = (await db.execute(
        select(
            Article.id,
            Article.title,
            Article.excerpt,
            Article.published_at,
            Article.fetched_at,
            Article.final_rank_score,
            Article.is_top20,
            Article.domain_id,
            Domain.name.label("domain_name"),
        )
        .join(Domain, Domain.id == Article.domain_id)
        .where(and_(*base))
        .order_by(desc(func.coalesce(Article.published_at, Article.fetched_at)))
        .offset(skip)
        .limit(limit)
    )).fetchall()

    items = [{
        "id": r.id,
        "title": r.title,
        "excerpt": (r.excerpt or "")[:200],
        "published_at": r.published_at.isoformat() if r.published_at else None,
        "fetched_at": r.fetched_at.isoformat() if r.fetched_at else None,
        "score": r.final_rank_score,
        "is_top20": r.is_top20,
        "domain_id": r.domain_id,
        "domain_name": r.domain_name,
        "fresh_tier": _fresh_tier(r.published_at or r.fetched_at),
    } for r in rows]
    return {"total": total, "skip": skip, "limit": limit, "items": items}


@router.get("/top20")
async def mp_top20(
    domain_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """当前 Top20 榜单轻量响应。"""
    base: list[ColumnElement[bool]] = [
        Article.is_top20.is_(True),
        Article.hidden_by_feedback.is_not(True),
        Article.is_duplicate.is_not(True),
        Article.final_rank_score.is_not(None),
        Article.source_id.in_(user_source_ids(current_user.id)),
    ]
    if domain_id:
        base.append(Article.domain_id == domain_id)
    rows = (await db.execute(
        select(
            Article.id, Article.title, Article.published_at,
            Article.fetched_at, Article.final_rank_score, Article.domain_id,
            Domain.name.label("domain_name"),
        )
        .join(Domain, Domain.id == Article.domain_id)
        .where(and_(*base))
        .order_by(desc(Article.final_rank_score))
        .limit(20)
    )).fetchall()
    items = [{
        "id": r.id,
        "title": r.title,
        "published_at": r.published_at.isoformat() if r.published_at else None,
        "score": r.final_rank_score,
        "domain_id": r.domain_id,
        "domain_name": r.domain_name,
        "fresh_tier": _fresh_tier(r.published_at or r.fetched_at),
    } for r in rows]
    return {"items": items, "count": len(items)}


@router.get("/article/{article_id}")
async def mp_article(
    article_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """文章详情（含正文与评分维度）。"""
    row = (await db.execute(
        select(Article).where(
            Article.id == article_id,
            Article.source_id.in_(user_source_ids(current_user.id)),
            Article.is_deleted.is_not(True),
        )
    )).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="文章不存在")
    return {
        "id": row.id,
        "title": row.title,
        "title_zh": row.title_zh,
        "content": (row.content or "")[:20000],
        "content_zh": row.content_zh,
        "excerpt": row.excerpt,
        "url": row.url,
        "published_at": row.published_at.isoformat() if row.published_at else None,
        "fetched_at": row.fetched_at.isoformat() if row.fetched_at else None,
        "score": row.final_rank_score,
        "p1_timeliness_score": row.p1_timeliness_score,
        "p1_relevance_score": row.p1_relevance_score,
        "p1_importance_score": row.p1_importance_score,
        "p2_depth_score": row.p2_depth_score,
        "domain_id": row.domain_id,
    }
