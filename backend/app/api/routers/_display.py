"""文章展示层的共用格式化（列表接口之间保持一致）。

现在只有 articles.py / content.py 两个路由文件各写各的 dict，很容易漂移
（比如一个端点过滤了软删除、另一个没过滤）。展示类的公共逻辑放这里。
"""

from typing import Any

from app.utils.timeutils import isoformat_utc


def display_published_at(article: Any) -> tuple[str | None, bool]:
    """返回 (展示用时间 ISO 字符串, 是否为"收录时间"估算)。

    为什么需要回退
    --------------
    内容流里每篇文章都该有时间，但实测 web_scrape 来源的文章有 **78%** 缺
    ``published_at``（RSS 来源几乎不缺）。缺日期时前端 ``formatTime`` 返回
    null —— 页面上一个时间都不显示，看起来像"这篇没有日期"。

    回退到 ``fetched_at``（我们收录到它的时间），并打上 ``estimated`` 标记：
    语义上这是**收录时间**，不是发布日期，前端要显示成"收录于…"而不是
    冒充发布日期（否则一篇 2024 年的旧文今天才被抓到，会显示成"今天"）。

    Args:
        article: ORM Article 实例（或任何有 published_at/fetched_at 的对象）

    Returns:
        (时间 ISO 字符串或 None, 是否为估算)
    """
    published = getattr(article, "published_at", None)
    if published is not None:
        return isoformat_utc(published), False

    fetched = getattr(article, "fetched_at", None)
    if fetched is not None:
        return isoformat_utc(fetched), True

    return None, False


def time_fields(article: Any) -> dict[str, Any]:
    """给列表接口用的 dict 片段：发布/收录时间三件套。

    ``published_at``/``published_at_estimated`` 语义见 :func:`display_published_at`；
    ``fetched_at`` 单独给出，前端用它展示"收录于"徽章并计算与发布时间的差值
    （差值大说明是补收的旧文，新鲜度要看发布时间而不是收录时间）。

    列表推导式里解包两个返回值很别扭，用这个直接展开即可::

        {**time_fields(article), "id": article.id, ...}
    """
    ts, estimated = display_published_at(article)
    fetched = getattr(article, "fetched_at", None)
    return {
        "published_at": ts,
        "published_at_estimated": estimated,
        "fetched_at": isoformat_utc(fetched),
    }


def display_title(article: Any) -> str:
    """展示用标题：有中文译文就用译文。"""
    translated = getattr(article, "title_zh", None)
    if translated:
        return str(translated)
    return str(getattr(article, "title", "") or "")


def display_excerpt(article: Any) -> str | None:
    """展示用摘要：有中文译文就用译文。"""
    translated = getattr(article, "excerpt_zh", None)
    if translated:
        return str(translated)
    excerpt = getattr(article, "excerpt", None)
    return str(excerpt) if excerpt else None


def translation_fields(article: Any) -> dict[str, Any]:
    """译文字段片段：``{"title_original": ..., "translated": ...}``。

    ``title_original`` 保留原文（显示"原文: …"），``translated`` 标记
    当前展示的是译文。
    """
    title_zh = getattr(article, "title_zh", None)
    return {
        "title_original": getattr(article, "title", None),
        "translated": bool(title_zh),
    }


def policy_fields(article: Any) -> dict[str, Any]:
    """政策结构化字段片段。

    抽不到就是 None，前端据此不渲染那几行徽标。``has_policy_fields``
    让前端一眼判断"这条是不是政策文件"。
    """
    fields = {
        "doc_issuing_authority": getattr(article, "doc_issuing_authority", None),
        "doc_region": getattr(article, "doc_region", None),
        "doc_number": getattr(article, "doc_number", None),
        "doc_type": getattr(article, "doc_type", None),
        "doc_effective_date": getattr(article, "doc_effective_date", None),
    }
    fields["has_policy_fields"] = any(v is not None for v in fields.values())
    return fields
