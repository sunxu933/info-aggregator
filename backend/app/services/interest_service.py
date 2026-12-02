"""兴趣画像与新领域推荐 (无感偏好采集)。

三路无感信号:
- 点击"阅读原文" (user_interest_signals.article_click)
- 搜索关键词 (user_interest_signals.search)
- 反馈行为 (scoring_feedback 表直接读取, 无需重复落行)

画像聚合 14 天窗口内的信号, 交给 LLM 推荐 0~3 个与现有领域**不重叠**的
新领域; 用户点"一键创建"后自动完成建域 + 触发音源自动发现。
"""

import copy
import json
import logging
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.article import Article
from app.models.domain import Domain
from app.models.scoring_feedback import ScoringFeedback
from app.models.user_interest_signal import UserInterestSignal

logger = logging.getLogger(__name__)

PROFILE_WINDOW_DAYS = 14
MAX_CLICKED_ARTICLES = 30
MAX_SEARCH_TERMS = 20
REC_CACHE_TTL_SECONDS = 6 * 3600
REC_CACHE_MAX_ENTRIES = 256
_REC_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

REQUEST_TIMEOUT_SECONDS = 90.0


async def record_signal(
    db: AsyncSession,
    user_id: UUID,
    signal_type: str,
    *,
    article_id: int | None = None,
    detail: dict[str, Any] | None = None,
    weight: float = 1.0,
) -> UserInterestSignal:
    """落一行行为信号。调用方负责 commit。"""
    row = UserInterestSignal(
        user_id=user_id,
        signal_type=signal_type,
        article_id=article_id,
        detail=detail,
        weight=weight,
    )
    db.add(row)
    await db.flush()
    invalidate_recommendations(user_id)
    return row


async def collect_profile(db: AsyncSession, user_id: UUID) -> dict[str, Any]:
    """聚合 14 天窗口内的信号, 产出喂给 LLM 的上下文。"""
    since = datetime.now(UTC) - timedelta(days=PROFILE_WINDOW_DAYS)

    # 1) 点击的文章 (按 weight 与新近度排序, 取标题/摘要喂给 LLM)
    clicked = (await db.execute(
        select(Article.title, Article.excerpt)
        .join(UserInterestSignal, UserInterestSignal.article_id == Article.id)
        .where(
            UserInterestSignal.user_id == user_id,
            UserInterestSignal.signal_type == "article_click",
            UserInterestSignal.created_at >= since,
        )
        .order_by(desc(UserInterestSignal.created_at))
        .limit(MAX_CLICKED_ARTICLES)
    )).fetchall()

    # 2) 搜索词
    search_rows = (await db.execute(
        select(UserInterestSignal.detail, UserInterestSignal.created_at)
        .where(
            UserInterestSignal.user_id == user_id,
            UserInterestSignal.signal_type == "search",
            UserInterestSignal.created_at >= since,
        )
        .order_by(desc(UserInterestSignal.created_at))
        .limit(MAX_SEARCH_TERMS)
    )).fetchall()
    search_terms = []
    for detail, _ in search_rows:
        term = (detail or {}).get("query")
        if term and term not in search_terms:
            search_terms.append(term)

    # 3) 反馈过的文章 (正/负反馈都是强信号)
    feedback = (await db.execute(
        select(
            Article.title,
            ScoringFeedback.auto_relevance_score,
            ScoringFeedback.corrected_final_score,
            ScoringFeedback.notes,
        )
        .join(Article, Article.id == ScoringFeedback.article_id)
        .where(
            ScoringFeedback.user_id == user_id,
            ScoringFeedback.created_at >= since,
        )
        .order_by(desc(ScoringFeedback.created_at))
        .limit(MAX_CLICKED_ARTICLES)
    )).fetchall()

    # 4) 已忽略/已接受的推荐领域 (避免反复推荐同一个)
    dismissed_rows = (await db.execute(
        select(UserInterestSignal.detail)
        .where(
            UserInterestSignal.user_id == user_id,
            UserInterestSignal.signal_type.in_(["rec_dismissed", "rec_accepted"]),
            UserInterestSignal.created_at >= since,
        )
    )).fetchall()
    dismissed = sorted({
        str(name) for d, in dismissed_rows
        if (name := (d or {}).get("name")) is not None
    })

    return {
        "clicked": [
            {"title": t, "excerpt": (e or "")[:160]} for t, e in clicked if t
        ],
        "search_terms": search_terms,
        "feedback": [
            {
                "title": t,
                "relevance": rel,
                "final": qual,
                "notes": (n or "")[:120],
            }
            for t, rel, qual, n in feedback if t
        ],
        "dismissed_or_accepted": dismissed,
    }


def _existing_domain_names(domains: Sequence[Domain]) -> list[str]:
    names = []
    for d in domains:
        names.append(d.name)
    return names


def _build_prompt(profile: dict[str, Any], existing_names: list[str]) -> str:
    clicked_lines = "\n".join(
        f"- {c['title']}  (摘要: {c['excerpt']}...)" for c in profile["clicked"]
    ) or "（近两周无点击记录）"
    search_line = "、".join(profile["search_terms"]) or "（无搜索记录）"
    feedback_lines = "\n".join(
        f"- {f['title']}  (相关性:{f['relevance']} 最终分:{f['final']})"
        + (f" 备注:{f['notes']}" if f["notes"] else "")
        for f in profile["feedback"]
    ) or "（近两周无反馈记录）"
    dismissed_line = "、".join(n for n in profile["dismissed_or_accepted"] if n) or "（无）"
    existing_line = "、".join(existing_names) or "（无）"

    return f"""你是资讯聚合平台的领域规划助手。平台按"领域"组织文章: 每个领域有名称、
描述、关键词表, 由自动发现的信息源持续供稿。请根据用户近两周的行为信号,
判断其当前真实关注点, 推荐 0~3 个值得**新增**的资讯领域。

【已有领域(严禁重复或仅换说法)】{existing_line}
【用户已忽略/已创建过的推荐】{dismissed_line}

【近两周点击阅读的文章】
{clicked_lines}

【近两周搜索关键词】{search_line}

【近两周反馈过的文章】
{feedback_lines}

要求:
1. 推荐必须来自用户信号的真实聚合倾向, 宁缺毋滥 —— 信号不足以支撑一个
   持续供邀的领域时, 推荐空数组。
2. 与已有领域明显不同(例如已有"AI企业应用"就不要再推"AI技术动态")。
3. 领域应有持续的内容供给能力(存在稳定更新的媒体/信源)。
4. name ≤ 12 个汉字; description 一句话说明边界(包含什么、不包含什么);
   keywords 8~15 个中英混合词, 值为 0~1 重要度; rationale 一句话说明依据
   了哪些用户信号。
5. 严格输出 JSON 数组, 不要任何其他文本或代码围栏:
[{{"name": "...", "description": "...", "keywords": {{"词": 0.9}}, "rationale": "..."}}]"""


def _parse_recommendations(raw: str) -> list[dict[str, Any]]:
    """从 LLM 输出里鲁棒地抠出 JSON 数组。"""
    text = (raw or "").strip()
    # 剥掉代码围栏
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return []
    out = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        keywords = item.get("keywords")
        out.append({
            "name": name[:40],
            "description": str(item.get("description") or "").strip()[:200],
            "keywords": keywords if isinstance(keywords, dict) and keywords else {},
            "rationale": str(item.get("rationale") or "").strip()[:300],
        })
    return out[:3]


async def _generate_recommendations_uncached(
    db: AsyncSession, user_id: UUID
) -> dict[str, Any]:
    """画像 -> LLM -> 推荐列表。LLM 不可用时优雅降级为空列表。"""
    profile = await collect_profile(db, user_id)

    # 信号太少直接返回, 不烧 LLM
    signal_count = (
        len(profile["clicked"]) + len(profile["search_terms"]) + len(profile["feedback"])
    )
    if signal_count < 5:
        return {
            "suggestions": [],
            "reason": "行为信号还太少(需要点击/搜索/反馈累计 5 次以上), 先多用几天",
            "signal_count": signal_count,
        }

    domains = (await db.execute(
        select(Domain).where(
            Domain.status == "active",
            Domain.user_id == user_id,
        )
    )).scalars().all()
    existing_names = _existing_domain_names(domains)

    prompt = _build_prompt(profile, existing_names)
    from app.services.llm_scoring.factory import create_llm_client

    llm = None
    try:
        # 跟随 settings.scoring_provider (密钥由工厂按 provider 解析),
        # 不再写死 DeepSeek —— 2026-11-25 起评分/翻译/推荐统一切 GLM。
        llm = create_llm_client(settings.scoring_provider, timeout=REQUEST_TIMEOUT_SECONDS)
        raw = await llm.chat(
            prompt,
            max_tokens=1500,
            temperature=0.4,
            system="你是严谨的 JSON 输出助手, 只输出 JSON。",
        )
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
        logger.warning(f"LLM recommendation call failed: {exc}")
        return {
            "suggestions": [],
            "reason": f"LLM 调用失败: {type(exc).__name__}",
            "signal_count": signal_count,
        }
    finally:
        if llm is not None:
            await llm.close()

    suggestions = _parse_recommendations(raw)
    # 过滤与现有域重名(大小写不敏感) 与 用户已忽略/已接受的推荐 ——
    # 只靠提示词约束不可靠, 代码层兜底。
    lowered = {n.lower() for n in existing_names}
    dismissed = {
        n.lower() for n in profile.get("dismissed_or_accepted", []) if n
    }
    suggestions = [
        s for s in suggestions
        if s["name"].lower() not in lowered
        and s["name"].lower() not in dismissed
    ]

    return {
        "suggestions": suggestions,
        "reason": None if suggestions else "LLM 认为当前信号不足以推荐新领域",
        "signal_count": signal_count,
    }


def invalidate_recommendations(user_id: UUID) -> None:
    _REC_CACHE.pop(str(user_id), None)


async def generate_recommendations(db: AsyncSession, user_id: UUID) -> dict[str, Any]:
    key = str(user_id)
    cached = _REC_CACHE.get(key)
    if cached and time.monotonic() - cached[0] < REC_CACHE_TTL_SECONDS:
        return copy.deepcopy(cached[1])
    result = await _generate_recommendations_uncached(db, user_id)
    now = time.monotonic()
    for cached_key, (created_at, _) in list(_REC_CACHE.items()):
        if now - created_at >= REC_CACHE_TTL_SECONDS:
            _REC_CACHE.pop(cached_key, None)
    while len(_REC_CACHE) >= REC_CACHE_MAX_ENTRIES:
        _REC_CACHE.pop(next(iter(_REC_CACHE)))
    _REC_CACHE[key] = (now, copy.deepcopy(result))
    return result


async def create_domain_from_recommendation(
    db: AsyncSession,
    user_id: UUID,
    name: str,
    description: str,
    keywords: dict[str, float],
) -> tuple[Domain, bool]:
    """一键建域: 查重 -> (空关键词时 LLM 生成) -> 创建 -> 落 rec_accepted 信号。调用方负责 commit。

    Returns:
        (Domain, created) — created=False 表示同名域已存在。
    """
    normalized = (name or "").strip()
    existing = (await db.execute(
        select(Domain).where(
            Domain.name == normalized,
            Domain.user_id == user_id,
        )
    )).scalar_one_or_none()
    if existing is not None:
        return existing, False

    clean_keywords = {
        str(k).strip(): float(v)
        for k, v in (keywords or {}).items()
        if str(k).strip()
    }
    if not clean_keywords:
        # 小程序"自建领域"只填名称, keywords 为空。没有关键词, 信源发现
        # 直接返回空 (搜索策略无词可查, 链接扩散无源可扩), 领域永远是空壳
        # 而 UI 却承诺"约 1~2 小时出内容"。这里服务端兜底调 LLM 生成;
        # LLM 不可用时保持空 —— 建域仍成功, 只是发现会慢/少。
        from app.services.keyword_suggester import suggest_keywords

        try:
            clean_keywords = await suggest_keywords(normalized, description or None)
            logger.info(
                "自建领域 %r 无关键词, LLM 生成 %d 个",
                normalized, len(clean_keywords),
            )
        except Exception as exc:  # noqa: BLE001 - 关键词生成失败不挡建域
            logger.warning(
                "自建领域 %r 关键词生成失败, 以空关键词建域: %s", normalized, exc,
            )

    domain = Domain(
        user_id=user_id,
        name=normalized[:40],
        description=(description or "").strip()[:500] or None,
        keywords=clean_keywords,
        status="active",
    )
    db.add(domain)
    await db.flush()

    await record_signal(
        db, user_id, "rec_accepted",
        detail={"name": normalized, "keywords": clean_keywords},
    )
    return domain, True
