"""把非中文文章翻译成中文。

范围
----
只翻 **标题 + 摘要**（内容流上显示的就是这两样）。
正文不翻：一篇长文动辄几千 token，1574 篇存量全翻既慢又贵，而内容流
本来也只显示摘要。摘要本身还有长度上限。

判定"非中文"
----------
标题里没有中文字符就算需要翻译。标题是最直接的语言信号 —— 比正文可靠
（正文里夹一个中文标点就误判了）。已经有译文的（``title_zh`` 非空）
直接跳过。

原文保留
--------
译文**另存**到 ``articles.title_zh`` / ``articles.excerpt_zh``，不覆盖
原文 —— 原文要留着追溯，也要能换模型重译。
"""
import asyncio
import json
import logging
import re
from typing import TYPE_CHECKING, Any

from app.core.config import settings
from app.services.llm_scoring.factory import create_llm_client

if TYPE_CHECKING:
    from app.services.llm_scoring.base import LLMClient

logger = logging.getLogger(__name__)

# 标题里有中文字符就算中文
_HAS_CJK = re.compile(r"[一-鿿]")

# 摘要送去翻译的长度上限（token 粗略按字符算）
MAX_EXCERPT_CHARS = 800

TRANSLATION_PROMPT = """你是专业译者。把下面这条资讯的标题和摘要翻译成简体中文。

要求：
1. 忠实原意，不要增删信息，不要加评论。
2. 专有名词、产品名、公司名保留原文（第一次出现可用"中文（原文）"）。
3. 标题要符合中文表达习惯，不要逐字直译。
4. 只输出 JSON，格式：{{"title": "翻译后的标题", "excerpt": "翻译后的摘要"}}
5. 摘要为空时 excerpt 给空字符串。

标题：
{title}

摘要：
{excerpt}

JSON："""


def needs_translation(title: str | None, title_zh: str | None = None) -> bool:
    """判断这篇是否需要翻译。"""
    if title_zh:
        return False
    if not title:
        return False
    return not _HAS_CJK.search(title)


def detect_source_lang(title: str | None) -> str:
    """粗判原文语言（只用于记录，不做严格判断）。"""
    if not title:
        return "unknown"
    if _HAS_CJK.search(title):
        return "zh"
    return "en"


def _extract_json(text: str) -> dict[str, Any]:
    """从模型输出里取出 JSON 对象。

    模型常把 JSON 包在 ```json 围栏里，或前后带一句话 —— 都要能取出来。
    """
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"no JSON object in translation output: {text[:200]!r}")

    data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("translation output is not a JSON object")
    return data


async def translate_article(
    title: str,
    excerpt: str | None,
    *,
    client: "LLMClient | None" = None,
) -> dict[str, str]:
    """翻译一篇文章的标题与摘要。

    Args:
        title: 原文标题
        excerpt: 原文摘要（可空）
        client: LLM 客户端（默认按配置创建）

    Returns:
        {"title": ..., "excerpt": ..., "source_lang": ...}

    Raises:
        ValueError: 模型输出无法解析
    """
    llm = client or create_llm_client(settings.scoring_provider)

    prompt = TRANSLATION_PROMPT.format(
        title=title,
        excerpt=(excerpt or "")[:MAX_EXCERPT_CHARS],
    )
    raw = await llm.chat(prompt, max_tokens=1200, temperature=0)

    data = _extract_json(raw)
    translated_title = str(data.get("title") or "").strip()
    translated_excerpt = str(data.get("excerpt") or "").strip()

    if not translated_title:
        raise ValueError("translation output has no title")

    return {
        "title": translated_title,
        "excerpt": translated_excerpt,
        "source_lang": detect_source_lang(title),
    }


# ---------------------------------------------------------------------------
# 按需正文翻译 (小程序详情页「翻译正文」按钮)
# ---------------------------------------------------------------------------

# 详情页阅读场景的正文长度上限 (字符): 控制 token 成本与响应时间
MAX_CONTENT_CHARS = 12000

CONTENT_TRANSLATION_PROMPT = """你是专业新闻翻译。把下面的英文新闻正文翻译成流畅的简体中文。

要求：
1. 保留段落结构，每段独立一行
2. 只输出译文，不要任何解释、前言或 markdown 标记
3. 专有名词保留英文原名（首次出现时可附中文译名）

正文：
{content}
"""


async def translate_content(content_text: str) -> str:
    """把英文正文纯文本翻译为中文, 返回译文 (按需调用, 非批量管线)。

    分块 (2026-11-17): 单次调用超 max_tokens 会反复失败, 分段后无截断。
    并行 + 缩小块 (2026-11-26): 小程序详情页的调用要穿过云托管网关,
    网关 ~60s 掐断连接 —— 备用提供商 (MiniMax 思考型) 一块 6000 字符要
    ~90s, 两块串行必然 504。块降到 3000 并 asyncio.gather 并行后,
    总耗时 ≈ 最慢一块 (~45s), 能在网关超时内返回; 译文顺序按原块序拼接。

    Raises:
        ValueError: 正文为空
    """
    text = (content_text or "").strip()
    if not text:
        raise ValueError("正文为空, 无需翻译")

    llm = create_llm_client(settings.scoring_provider)
    CHUNK = 3000

    if len(text) <= CHUNK:
        raw = await llm.chat(
            CONTENT_TRANSLATION_PROMPT.format(content=text),
            max_tokens=8000,
            temperature=0,
        )
        translated = raw.strip()
        if not translated:
            raise ValueError("LLM 返回空译文")
        return translated

    # 分块: 各块独立并行翻译, 按原顺序拼接。
    # 并发上限 3: 超长文章 (20k+ → 7 块) 全并发容易撞提供商 RPM 限制,
    # 反而整篇失败; 3 并发下最慢一块仍远小于网关 60s。
    semaphore = asyncio.Semaphore(3)

    async def _one(chunk: str) -> str:
        async with semaphore:
            raw = await llm.chat(
                CONTENT_TRANSLATION_PROMPT.format(content=chunk),
                max_tokens=8000,
                temperature=0,
            )
        return raw.strip()

    chunks = [text[i:i + CHUNK] for i in range(0, len(text), CHUNK)]
    parts = await asyncio.gather(*(_one(chunk) for chunk in chunks))
    translated = "\n\n".join(part for part in parts if part)
    if not translated.strip():
        raise ValueError("LLM 返回空译文")
    return translated
