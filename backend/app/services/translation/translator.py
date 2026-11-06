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
