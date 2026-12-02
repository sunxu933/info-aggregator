"""政策查询接口：按地区/文种/发文机关/时间查各地新政。

为什么单独一个 router
--------------------
政策跟踪要回答的问题是"**哪些城市、什么时候、出台了什么文件**"，而不是
"分数最高的 20 篇"。通用文章列表按分数排、字段少、没有政策维度，硬套在上面
既别扭又慢。这里单独一套：

- ``GET /policy/documents`` —— 查政策文件（默认按**发布时间倒序**，因为
  跟踪新政要的是"最新"，不是"最相关"）
- ``GET /policy/facets``   —— 可选的地区/文种/机关清单，给前端做筛选器

租户隔离
--------
和所有文章类端点一致：按 ``sources.user_id`` 过滤（``_user_article_scope``），
不泄露别人的文章。域级词表（``domains.semantic_config``）同样是租户私有
配置 —— 合并白名单/排除词表时只取**当前用户自己的**域，指定 domain_id
时非本人域一律 404。
"""
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import ColumnElement, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.authz import (
    is_readonly_viewer,
    not_deleted_articles,
    not_low_quality_articles,
    user_source_ids,
)
from app.db.base import get_db
from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.models.user import User
from app.schemas.policy import (
    PolicyDocumentItem,
    PolicyDocumentListResponse,
    PolicyDomainFacet,
    PolicyFacetsResponse,
)
from app.services.policy.fields import (
    hits_off_topic_groups,
    hits_required_groups,
    hits_title_exclude_groups,
)

if TYPE_CHECKING:
    pass

router = APIRouter(prefix="/policy", tags=["policy"])

# 只有抽取过结构化字段的文章才算"政策文件"
_POLICY_READY = Article.doc_fields_extracted_at.is_not(None)

# 真正的政策文件 = 有文种 **或** 有文号 **或** 标题里出现新政信号。
#
# 为什么不能只看"有发布日期": 那样会把最近抓来的**新闻稿和宣传稿**全放进
# 速览（实测第一页是"津彩时光·'城'意满满"、"一张'数智地图'守护城市'地下生命线'"）。
#
# 公文有硬特征 —— 文种（通知/办法/条例…）或文号（京建发〔2026〕460号）。
# 再加一类载体: **报道新政的新闻**（"南京市出台商品住房销售新政"）—— 标题里
# 有"新政/新规/出台"。三者的交集正好是用户要的东西: 各地出台了哪些文件。
_NEW_POLICY_SIGNALS = ("新政", "新规", "出台")
_POLICY_LIKE = or_(
    Article.doc_type.is_not(None),
    Article.doc_number.is_not(None),
    *[Article.title.ilike(f"%{sig}%") for sig in _NEW_POLICY_SIGNALS],
)


def _user_article_scope(user: User) -> ColumnElement[bool]:
    """租户隔离：只看自己拥有的信源下的文章，demo 也不例外。"""
    return Article.source_id.in_(user_source_ids(user))


def _escape_like(value: str) -> str:
    """转义 ILIKE/LIKE 通配符（``\\``、``%``、``_``）。

    用户输入直接拼 ``%{q}%`` 时，``%``/``_`` 会被当成通配符（``%`` 匹配
    任意串、``_`` 匹配单字符），搜索语义失真且可用盲测探测他人数据；
    配合 ``ilike(..., escape="\\")`` 使用。
    """
    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


def _flatten_groups(groups: dict[str, list[str]]) -> list[str]:
    return list(dict.fromkeys(word for words in groups.values() for word in words if word))


def _title_matches_any(words: list[str]) -> ColumnElement[bool]:
    return or_(*[Article.title.ilike(f"%{_escape_like(word)}%", escape="\\") for word in words])


async def _policy_domains_for(
    session: AsyncSession,
    domain_id: int | None,
    user: User,
) -> list[Domain]:
    """取参与词表合并的域，全部限定为**当前用户可见的**域。

    为什么必须按用户过滤：域词表（semantic_config）是租户私有配置。
    旧行为在 domain_id=None 时合并**所有租户**活跃域的词表 —— 另一租户配的
    排除词表会静默删掉你的文章，也能被盲测推断他人配置；domain_id 指到
    别人的域则直接读到了别人的配置。统一改为：指定域时非本人域 404，
    合并时只取本人（或 demo 观摩账号可见）的活跃域。
    """
    if domain_id is not None:
        domain = (
            await session.execute(
                select(Domain).where(
                    Domain.id == domain_id,
                    *(
                    []
                    if is_readonly_viewer(user)
                    else [Domain.user_id == user.id]
                ),
                )
            )
        ).scalar_one_or_none()
        if domain is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="领域不存在或无权访问",
            )
        return [domain]
    return list(
        (
            await session.execute(
                select(Domain).where(
                    Domain.status == "active",
                    *(
                    []
                    if is_readonly_viewer(user)
                    else [Domain.user_id == user.id]
                ),
                )
            )
        ).scalars()
    )


async def _required_groups_for(
    session: AsyncSession, domain_id: int | None, user: User
) -> dict[str, list[str]]:
    """取域级"必需语义组"（白名单）。

    没指定 domain_id 时，用当前用户所有**配置了白名单**的活跃域合并 ——
    目前只有政策域配了。
    """
    domains = await _policy_domains_for(session, domain_id, user)

    merged: dict[str, list[str]] = {}
    for dom in domains:
        cfg = dom.semantic_config or {}
        groups = cfg.get("required_groups")
        if not isinstance(groups, dict):
            continue
        for name, words in groups.items():
            if isinstance(words, list) and words:
                merged.setdefault(str(name), []).extend(str(w) for w in words)
    return merged


async def _title_exclude_groups_for(
    session: AsyncSession, domain_id: int | None, user: User
) -> dict[str, list[str]]:
    """取域级"标题层排除组"。

    与白名单配对：白名单说"要什么"，这里说"哪些明确不要"（征求意见稿、
    住建系统的非房产领域）。判定只看标题 —— 摘要里顺带一句"公开征求
    意见"就误杀的情况不能有。
    """
    domains = await _policy_domains_for(session, domain_id, user)

    merged: dict[str, list[str]] = {}
    for dom in domains:
        cfg = dom.semantic_config or {}
        groups = cfg.get("title_exclude_groups")
        if not isinstance(groups, dict):
            continue
        for name, words in groups.items():
            if isinstance(words, list) and words:
                merged.setdefault(str(name), []).extend(str(w) for w in words)
    return merged


async def _off_topic_groups_for(
    session: AsyncSession, domain_id: int | None, user: User
) -> dict[str, list[str]]:
    """取域级"跑题组"。

    榜单在聚合期会硬排除跑题文章，速览必须用同一套 —— 否则速览里会出现
    "榜单上没有、筛选器点了却没结果"的条目。判定只看标题。
    """
    domains = await _policy_domains_for(session, domain_id, user)

    merged: dict[str, list[str]] = {}
    for dom in domains:
        cfg = dom.semantic_config or {}
        groups = cfg.get("off_topic_groups")
        if not isinstance(groups, dict):
            continue
        for name, words in groups.items():
            if isinstance(words, list) and words:
                merged.setdefault(str(name), []).extend(str(w) for w in words)
    return merged


@router.get("/documents", response_model=PolicyDocumentListResponse)
async def list_policy_documents(
    domain_id: int | None = Query(None, description="限定领域"),
    region: str | None = Query(None, description="适用地区，如 北京"),
    doc_type: str | None = Query(None, description="文种，如 通知"),
    authority: str | None = Query(None, description="发文机关（模糊匹配）"),
    q: str | None = Query(None, description="标题/正文关键词"),
    days: int | None = Query(
        None, ge=1, le=3650, description="只看最近 N 天发布的"
    ),
    since: date | None = Query(None, description="发布日期起点（含）"),
    until: date | None = Query(None, description="发布日期终点（含）"),
    sort: str = Query(
        "published_at",
        pattern="^(published_at|score)$",
        description="published_at=按发布时间倒序（默认，跟踪新政）; score=按综合得分",
    ),
    skip: int = Query(0, ge=0, description="偏移"),
    limit: int = Query(50, ge=1, le=200, description="条数"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PolicyDocumentListResponse:
    """查询政策文件列表。

    默认按发布时间倒序 —— 跟踪新政要的是"最新出台了什么"，而不是"哪篇最相关"。
    """
    conditions = [
        not_deleted_articles(),
        not_low_quality_articles(),
        _POLICY_READY,
        _POLICY_LIKE,
        _user_article_scope(current_user),
    ]

    if domain_id is not None:
        conditions.append(Article.domain_id == domain_id)
    if region:
        conditions.append(Article.doc_region == region)
    if doc_type:
        conditions.append(Article.doc_type == doc_type)
    if authority:
        conditions.append(
            Article.doc_issuing_authority.ilike(
                f"%{_escape_like(authority)}%", escape="\\"
            )
        )
    if q:
        like = f"%{_escape_like(q)}%"
        conditions.append(
            or_(
                Article.title.ilike(like, escape="\\"),
                Article.doc_number.ilike(like, escape="\\"),
                Article.doc_issuing_authority.ilike(like, escape="\\"),
            )
        )

    if days is not None:
        cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)
        conditions.append(Article.published_at >= cutoff)
    if since is not None:
        conditions.append(Article.published_at >= datetime.combine(since, datetime.min.time()))
    if until is not None:
        conditions.append(
            Article.published_at <= datetime.combine(until, datetime.max.time())
        )

    order = (
        # PostgreSQL 的 DESC 默认 NULLS FIRST —— 没发布日期的会排到最前面。
        # 政策速览要的是"最新"，所以显式 NULLS LAST。
        desc(Article.published_at).nullslast()
        if sort == "published_at"
        else desc(Article.final_rank_score)
    )

    # 只取响应需要的列：Article 带 Text 正文和 768 维 embedding，全实体
    # 加载会把最多 2000 行的大字段白白拉进 Python（粗筛本身就要全部行做
    # 词表精筛，裁列是唯一既省内存又不改语义的办法）。
    required_groups = await _required_groups_for(session, domain_id, current_user)
    if required_groups:
        conditions.append(_title_matches_any(_flatten_groups(required_groups)))
    title_exclude_groups = await _title_exclude_groups_for(session, domain_id, current_user)
    if title_exclude_groups:
        conditions.append(~_title_matches_any(_flatten_groups(title_exclude_groups)))
    off_topic_groups = await _off_topic_groups_for(session, domain_id, current_user)
    if off_topic_groups:
        conditions.append(~_title_matches_any(_flatten_groups(off_topic_groups)))

    total = (
        await session.scalar(
            select(func.count()).select_from(Article).join(Source, Source.id == Article.source_id).where(*conditions)
        )
    ) or 0
    rows = (
        await session.execute(
            select(
                Article.id,
                Article.title,
                Article.url,
                Article.domain_id,
                Article.published_at,
                Article.doc_issuing_authority,
                Article.doc_region,
                Article.doc_number,
                Article.doc_type,
                Article.doc_effective_date,
                Article.final_rank_score,
                Article.excerpt,
                Source.name.label("source_name"),
            )
            .join(Source, Source.id == Article.source_id)
            .where(*conditions)
            .order_by(order, desc(Article.id))
            .offset(skip)
            .limit(limit)
        )
    ).all()

    # 域级白名单精确过滤：与 Top20 同一口径（"真新政" = 命中公文文种或新政信号）。
    #
    # 为什么不在 SQL 里做: 白名单是**域配置**（domains.semantic_config.
    # required_groups），词表随域变，而且匹配是"标题包含任一关键词"。
    # 粗筛已经把候选压到几百条，Python 侧再精筛一遍即可 —— 这样速览和
    # Top20 看到的"真政策"就是同一批，只是排序不同。
    #
    # 注意要在**分页之前**过滤，否则 total / pages 会算错。
    # Filters and pagination are evaluated in SQL.

    # 标题层排除组：与 Top20 同一口径，挡掉征求意见稿和住建系统的
    # 非房产领域文件。也要在**分页之前**过滤，否则 total / pages 算错。
    # Exclusion groups are also applied in SQL.

    # 跑题组：榜单在聚合期硬排除的，速览也要排除（同一口径）。
    page_rows = rows

    items = [
        PolicyDocumentItem(
            id=row.id,
            title=row.title or "",
            url=row.url,
            source_name=row.source_name,
            domain_id=row.domain_id,
            published_at=row.published_at,
            published_at_estimated=row.published_at is None,
            doc_issuing_authority=row.doc_issuing_authority,
            doc_region=row.doc_region,
            doc_number=row.doc_number,
            doc_type=row.doc_type,
            doc_effective_date=row.doc_effective_date,
            final_score=round(row.final_rank_score, 4)
            if row.final_rank_score is not None
            else None,
            excerpt=row.excerpt,
        )
        for row in page_rows
    ]

    page = skip // limit + 1
    return PolicyDocumentListResponse(
        items=items,
        total=total,
        page=page,
        page_size=limit,
        pages=(total + limit - 1) // limit if limit else 0,
        generated_at=datetime.now(UTC).replace(tzinfo=None),
    )


@router.get("/facets", response_model=PolicyFacetsResponse)
async def list_policy_facets(
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PolicyFacetsResponse:
    """返回可筛选的地区 / 文种 / 发文机关 / 领域清单。"""
    base = [
        not_deleted_articles(),
        not_low_quality_articles(),
        _POLICY_READY,
        _POLICY_LIKE,
        _user_article_scope(current_user),
    ]

    # 与列表端点同一套白名单过滤（口径不一致的筛选项会误导用户）
    required_groups = await _required_groups_for(session, None, current_user)
    if not required_groups:
        return PolicyFacetsResponse()

    rows = (
        (
            await session.execute(
                select(
                    Article.doc_region,
                    Article.doc_type,
                    Article.doc_issuing_authority,
                    Article.domain_id,
                    Article.title,
                )
                .where(*base)
            )
        ).all()
    )
    rows = [r for r in rows if hits_required_groups(r[4] or "", required_groups)]

    # 排除组也要同样口径 —— 否则筛选器里会出现"点了就没结果"的地区/文种
    title_exclude_groups = await _title_exclude_groups_for(session, None, current_user)
    if title_exclude_groups:
        rows = [
            r
            for r in rows
            if not hits_title_exclude_groups(r[4] or "", title_exclude_groups)
        ]

    off_topic_groups = await _off_topic_groups_for(session, None, current_user)
    if off_topic_groups:
        rows = [
            r for r in rows if not hits_off_topic_groups(r[4] or "", off_topic_groups)
        ]

    def _values(idx: int) -> list[str]:
        counter: dict[str, int] = {}
        for r in rows:
            v = r[idx]
            if v:
                counter[v] = counter.get(v, 0) + 1
        return [k for k, _ in sorted(counter.items(), key=lambda kv: -kv[1])]

    regions = _values(0)
    doc_types = _values(1)
    authorities = _values(2)

    dom_counter: dict[int, int] = {}
    for r in rows:
        if r[3] is not None:
            dom_counter[r[3]] = dom_counter.get(r[3], 0) + 1
    dom_names = {
        d.id: d.name
        for d in (
            await session.execute(
                select(Domain).where(
                    *(
                        []
                        if is_readonly_viewer(current_user)
                        else [Domain.user_id == current_user.id]
                    )
                )
            )
        ).scalars().all()
    }
    domains = [
        PolicyDomainFacet(id=dom_id, name=dom_names.get(dom_id, str(dom_id)), count=n)
        for dom_id, n in sorted(dom_counter.items(), key=lambda kv: -kv[1])
    ]

    return PolicyFacetsResponse(
        regions=regions,
        doc_types=doc_types,
        # 机构名变体很多（"北京市住建委" / "北京市住房和城乡建设委员会" /
        # "…委员会等4部门"），下拉框塞不下 —— 只给最常见的 20 个，
        # 其余靠 authority 参数的模糊匹配找。
        authorities=authorities[:20],
        domains=domains,
    )
