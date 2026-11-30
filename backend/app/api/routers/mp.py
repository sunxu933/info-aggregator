"""微信小程序 mp 端轻量接口。

为 Taro 小程序提供精简响应（去重字段、截断正文）：
- POST /mp/wx-login   微信静默登录（code -> openid -> JWT）
- GET  /mp/feed       内容流（领域/分页）
- GET  /mp/top20      每日榜单
- GET  /mp/article/{id} 文章详情（含正文）
"""

import logging
import re
import secrets
from datetime import UTC, datetime
from typing import Any, cast

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routers._display import (
    display_excerpt,
    display_title,
    policy_fields,
    translation_fields,
)
from app.core.auth import get_current_user
from app.core.authz import not_low_quality_articles, require_article_access, user_source_ids
from app.core.config import settings
from app.core.rate_limit import limiter
from app.core.security import create_access_token
from app.db.session import get_db
from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.models.user import User
from app.utils.textutils import looks_chinese

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/mp", tags=["mini-program"])

WX_LOGIN_URL = "https://api.weixin.qq.com/sns/jscode2session"
CODE2SESSION_TIMEOUT = 10.0

# 模型账户层面的故障: 余额耗尽 (402)、密钥失效 (401/403)。它们不是某篇文章
# 的问题, 提示语要让用户知道该去充值或换密钥, 而不是"稍后重试"。
_LLM_ACCOUNT_ERROR_STATUSES = frozenset({401, 402, 403})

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


async def _wx_signup_allowed() -> bool:
    """今天还能不能再自动新建微信登录账号。

    未知 openid 一律新建独立账号 —— 不会再挂到任何既有账号上。公网访问
    没关的时候 openid 头可以伪造, 所以给"凭空建号"设一个日上限; Redis
    不可用时放行 (宁可多建几个空账号, 也不把真实用户的登录挡在门外)。
    """
    cap = settings.mp_wx_signup_daily_cap
    if cap <= 0:
        return True
    try:
        from app.db.redis import get_redis

        redis = await get_redis()
        key = f"mp:wx_signup:{datetime.now(UTC).strftime('%Y-%m-%d')}"
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, 48 * 3600)
    except Exception as exc:  # noqa: BLE001 - 限流是护栏, 不是登录的前置条件
        logger.warning("wx signup cap check failed (fail-open): %s", exc)
        return True
    return count <= cap


async def bind_gateway_identity(
    request: Request,
    code: str | None,
    db: AsyncSession,
    current_user: User,
) -> User:
    """把微信身份绑到**当前已登录**的账号上。

    这是 openid 与既有账号关联的唯一途径: 用户先用密码登录, 再主动绑定,
    之后这台手机上的静默微信登录才会落回同一个账号。绝不根据一个未经
    认证的请求去占用别的账号 —— 那等于谁先带个头过来谁就是管理员。
    """
    openid = openid_from_cloud_headers(request)
    if not openid:
        if not code:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="缺少微信登录凭证",
            )
        openid = cast(str, (await _code2session(code))["openid"])

    existing = (
        await db.execute(select(User).where(User.openid == openid))
    ).scalar_one_or_none()
    if existing is not None and existing.id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该微信已绑定其他账号",
        )

    current_user.openid = openid
    await db.commit()
    await db.refresh(current_user)
    logger.info("wechat openid bound to account %s by its logged-in user", current_user.username)
    return current_user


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
    IntegrityError 时回读既有用户。要把微信身份关联到已有账号（例如让手机端
    与 PC 端看到同一批内容），必须由该账号登录后显式调用绑定接口。
    """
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
        # 未知 openid 一律新建独立账号。以前这里会把第一个到来的未知 openid
        # 挂到"平台所有者"账号上并直接签发它的令牌 —— 而公网访问没关时
        # openid 头谁都能带, 等于管理员账号先到先得。账号关联现在只能由
        # 已登录用户本人通过 bind_gateway_identity 显式完成。
        if not await _wx_signup_allowed():
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="今日新建账号数量已达上限, 请稍后再试",
            )

        user = User(
            username=f"wx_{openid[:12]}_{secrets.token_hex(4)}",
            email=f"wx_{openid[:16]}@mp.local",
            password_hash=secrets.token_hex(24),  # 不可逆向登录，仅 openid 通道
            # demo 只读观摩: 新微信账号可见全部聚合内容的**只读**视图
            # (公开网页聚合, 不含个人数据)。写端点仍按所有权隔离。
            # 2026-11-27 提审需要: 审核员打开小程序必须有内容可看。
            role="demo",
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


_TAG_RE = re.compile(r"<[^>]+>")
_MULTILINE_RE = re.compile(r"\n{2,}")

# 内容风控拦截的判别特征: 智谱 1301 / contentFilter (HTTP 400 或 200+错误体),
# MiniMax 走 base_resp.status_msg。命中后文章标记 translation_blocked,
# 后续调用直接返回 skipped="moderated", 不再重复打 LLM。
_MODERATION_RE = re.compile(r"1301|contentfilter|敏感内容|sensitive|moderation", re.I)


def _is_moderation_detail(text: str) -> bool:
    return bool(_MODERATION_RE.search(text or ""))


@router.post("/article/{article_id}/translate")
@limiter.limit("10/minute")
async def translate_article_content(
    request: Request,
    article_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """按需正文翻译: 非中文正文 → 中文 (LLM), 结果缓存 content_zh。

    首次调用付费翻译, 再次打开直接命中缓存零成本。中文正文直接返回
    ``skipped="zh"``: 翻译它既花钱, 又会把原文换成模型改写过的版本。
    上游 LLM 的任何故障 (余额不足、密钥失效、网络) 都以 503 返回, 不再
    以 500 的形式抛给客户端。
    两家提供商都拒绝的内容 (内容风控) 返回 ``skipped="moderated"`` 并把
    文章标进 extra_metadata.translation_blocked —— 后续调用快速短路,
    不再重复打 LLM。
    """
    article = await require_article_access(article_id, db, current_user)
    if article.content_zh:
        return {"content_zh": article.content_zh, "cached": True}

    blocked = (article.extra_metadata or {}).get("translation_blocked") or {}
    if blocked:
        return {
            "content_zh": None,
            "cached": False,
            "skipped": "moderated",
            "detail": f"正文曾触发翻译服务内容风控，暂不支持翻译（{str(blocked.get('reason'))[:80]}）",
        }

    # 正文是 HTML: 剥标签成纯文本再送译
    plain = _MULTILINE_RE.sub("\n", _TAG_RE.sub("\n", article.content or "")).strip()
    if not plain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="该文章没有可翻译的正文",
        )
    if article.language == "zh" or looks_chinese(plain):
        return {"content_zh": None, "cached": False, "skipped": "zh"}

    from app.services.translation.translator import translate_content

    moderated_reason = ""
    try:
        translated = await translate_content(plain)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        try:
            body = exc.response.json()
        except Exception:  # noqa: BLE001 - 响应体解析失败按非风控处理
            body = {}
        err = body.get("error") if isinstance(body, dict) else None
        reason = f"HTTP {code}"
        if isinstance(err, dict) and (err.get("code") or err.get("message")):
            reason += f" code={err.get('code')} {err.get('message')}"
        if _is_moderation_detail(reason):
            moderated_reason = reason
        elif code in _LLM_ACCOUNT_ERROR_STATUSES:
            detail = f"翻译服务不可用: 模型账户余额不足或密钥失效 (HTTP {code})"
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail) from exc
        else:
            detail = f"翻译服务异常 (HTTP {code})"
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="翻译服务暂不可用, 请稍后重试",
        ) from exc
    except (ValueError, RuntimeError) as exc:
        # 内容风控的 200+错误体路径会以 ValueError 冒出 (base.chat 带上
        # 厂商错误详情), 命中特征则标记后返回; 其余才是配置/解析类故障
        if _is_moderation_detail(str(exc)):
            moderated_reason = str(exc)
        else:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"翻译服务调用失败: {exc}",
            ) from exc

    if moderated_reason:
        meta = dict(article.extra_metadata or {})
        meta["translation_blocked"] = {
            "reason": moderated_reason[:200],
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        article.extra_metadata = meta
        await db.commit()
        return {
            "content_zh": None,
            "cached": False,
            "skipped": "moderated",
            "detail": "正文触发翻译服务内容风控，暂不支持翻译",
        }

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
        Article.source_id.in_(user_source_ids(current_user)),
        Article.hidden_by_feedback.is_not(True),
            not_low_quality_articles(),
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
            Article.title_zh,
            Article.excerpt,
            Article.excerpt_zh,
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
        # 与 PC 同一展示口径: 有中文译文显示译文, 原文放 title_original
        "title": r.title_zh or r.title,
        "title_original": r.title if r.title_zh else None,
        "translated": bool(r.title_zh),
        "excerpt": (r.excerpt_zh or r.excerpt or "")[:200],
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
            not_low_quality_articles(),
        Article.is_duplicate.is_not(True),
        Article.final_rank_score.is_not(None),
        Article.source_id.in_(user_source_ids(current_user)),
    ]
    if domain_id:
        base.append(Article.domain_id == domain_id)
    rows = (await db.execute(
        select(
            Article.id, Article.title, Article.title_zh, Article.published_at,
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
        "title": r.title_zh or r.title,
        "title_original": r.title if r.title_zh else None,
        "translated": bool(r.title_zh),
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
    """文章详情（含正文、展示字段与评分维度）。

    展示口径与 PC /content/items 对齐: 标题/摘要有中文译文就用译文,
    原文放 ``title_original``; 政策字段、来源/领域名、语言一并返回 ——
    小程序详情页按这些字段渲染, 以前不返回它们, 对应的 UI 永远不出现。
    """
    row = (await db.execute(
        select(
            Article,
            Source.name.label("source_name"),
            Domain.name.label("domain_name"),
        )
        .join(Source, Source.id == Article.source_id)
        .join(Domain, Domain.id == Article.domain_id)
        .where(
            Article.id == article_id,
            Article.source_id.in_(user_source_ids(current_user)),
            Article.is_deleted.is_not(True),
        )
    )).first()
    if row is None:
        raise HTTPException(status_code=404, detail="文章不存在")
    article = cast(Article, row.Article)
    effective = article.doc_effective_date
    return {
        "id": article.id,
        "title": display_title(article),
        "title_zh": article.title_zh,
        **translation_fields(article),
        "excerpt": display_excerpt(article),
        "content": (article.content or "")[:20000],
        "content_zh": article.content_zh,
        "url": article.url,
        "published_at": article.published_at.isoformat() if article.published_at else None,
        "fetched_at": article.fetched_at.isoformat() if article.fetched_at else None,
        "score": article.final_rank_score,
        "p1_timeliness_score": article.p1_timeliness_score,
        "p1_relevance_score": article.p1_relevance_score,
        "p1_importance_score": article.p1_importance_score,
        "p2_depth_score": article.p2_depth_score,
        "p2_uniqueness_score": article.p2_uniqueness_score,
        "p2_reasoning": article.p2_reasoning,
        "domain_id": article.domain_id,
        "domain_name": row.domain_name,
        "source_name": row.source_name,
        "author": article.author,
        "language": article.language,
        "word_count": article.word_count,
        "is_top20": article.is_top20,
        **policy_fields(article),
        "doc_effective_date": effective.isoformat() if effective else None,
    }
