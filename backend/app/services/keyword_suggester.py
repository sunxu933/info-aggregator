"""
Keyword Suggester Service

使用 LLM (DeepSeek) 根据领域名称和描述自动推荐关键词与权重。
适用于在创建/编辑领域时辅助用户填充 keywords 字段。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# 复用 LLM 工厂相同的 API Key 优先级：SCORING_API_KEY > DEEPSEEK_API_KEY。
# 统一走 settings (config.py 用绝对路径解析 backend/.env) —— 曾用 os.getenv
# 直读, 从非 backend 目录启动 (Celery worker / scripts) 时静默取不到,
# 关键词推荐无提示地失效 (P1-3, 2026-11-05 诊断)。
from app.core.config import settings  # noqa: E402  (需在模块常量后引用)

_API_KEY_PRIORITY = ("scoring_api_key", "deepseek_api_key")

# 缺 Key 时的报错文案用的环境变量名（真实 bug 修复：此前这两个名字
# 只在 suggest_keywords 的 f-string 里被引用、从未定义，未配置 Key 时
# 会直接 NameError 而不是给出可操作的提示）。
_DEFAULT_API_KEY_ENV = "SCORING_API_KEY"
_DEEPSEEK_API_KEY_ENV = "DEEPSEEK_API_KEY"

API_URL = "https://api.deepseek.com/v1/chat/completions"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_COUNT = 8
MAX_COUNT = 20
TIMEOUT_SECONDS = 60.0


def _resolve_api_key() -> str | None:
    """解析 DeepSeek API Key，兼容 SCORING_API_KEY 和 DEEPSEEK_API_KEY。"""
    for field in _API_KEY_PRIORITY:
        value = getattr(settings, field, "") or ""
        if value.strip():
            return value.strip()
    return None


def _build_prompt(name: str, description: str | None, count: int) -> str:
    """构造生成关键词的 Prompt。"""
    description_section = (
        f"\n领域描述：{description.strip()}"
        if description and description.strip()
        else ""
    )

    return (
        "你是一个资讯聚合平台的领域关键词推荐助手。\n"
        f"任务：根据用户提供的领域名称{description_section}，"
        f"推荐 {count} 个最能代表该领域核心主题的关键词（含中文和英文），"
        "并为每个关键词给出 0.5-1.0 之间的权重（1.0 表示最核心）。\n\n"
        "要求：\n"
        "1. 关键词应为 1-3 个词的短语，避免过长\n"
        "2. 兼顾中英文表达，覆盖核心概念和常见变体\n"
        "3. 权重按重要性从高到低排列\n"
        "4. 严格只输出 JSON 数组，不要包含任何解释或 markdown 标记\n\n"
        '输出格式（严格遵守）：\n[{{"term": "AI", "weight": 0.95}}, {{"term": "人工智能", "weight": 0.9}}, ...]\n'
    )


def _parse_keywords_response(raw: str) -> list[dict[str, Any]]:
    """
    解析 LLM 返回的 JSON 数组。

    处理常见的格式异常：markdown 代码块、JSON 之前/之后的杂质文本、单引号等。
    """
    if not raw:
        raise ValueError("LLM 返回内容为空")

    text = raw.strip()

    # 去除 markdown 代码块标记 ```json ... ```
    fence_match = re.search(r"```(?:json)?\s*([\s\S]+?)\s*```", text)
    if fence_match:
        text = fence_match.group(1).strip()

    # 提取第一个 [ ... ] 段（避免前后有解释文本）
    bracket_match = re.search(r"\[[\s\S]+\]", text)
    if bracket_match:
        text = bracket_match.group(0)

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        logger.error("关键词 JSON 解析失败: %s | raw=%r", exc, raw[:200])
        raise

    if not isinstance(data, list):
        raise ValueError(f"LLM 返回不是 JSON 数组，而是 {type(data).__name__}")

    # 规范化每一项：确保包含 term (str) 和 weight (0-1 的 float)
    cleaned: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        term = item.get("term") or item.get("keyword") or item.get("name")
        weight = item.get("weight") or item.get("score") or 0.7
        if not isinstance(term, str):
            continue
        term = term.strip()
        if not term:
            continue
        try:
            weight_val = float(weight)
        except (TypeError, ValueError):
            weight_val = 0.7
        # 限制在 0.1-1.0
        weight_val = max(0.1, min(1.0, round(weight_val, 2)))
        cleaned.append({"term": term, "weight": weight_val})

    if not cleaned:
        raise ValueError("未能从 LLM 返回中提取任何有效关键词")

    return cleaned


async def suggest_keywords(
    name: str,
    description: str | None = None,
    count: int = DEFAULT_COUNT,
) -> dict[str, float]:
    """
    调用 DeepSeek 推荐领域关键词。

    Args:
        name: 领域名称（必填）
        description: 领域描述（可选，但有助于更精准的推荐）
        count: 推荐数量，默认 8，上限 20

    Returns:
        关键词字典，{term: weight}，已按权重降序排序。

    Raises:
        ValueError: 缺少 name 或 API Key
        RuntimeError: API 调用失败或返回无法解析
    """
    name = (name or "").strip()
    if not name:
        raise ValueError("name 不能为空")

    api_key = _resolve_api_key()
    if not api_key:
        raise RuntimeError(
            f"未配置 LLM API Key，请设置 {_DEFAULT_API_KEY_ENV} 或 {_DEEPSEEK_API_KEY_ENV}"
        )

    count = max(1, min(MAX_COUNT, int(count or DEFAULT_COUNT)))
    prompt = _build_prompt(name, description, count)

    payload = {
        "model": DEFAULT_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": 600,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    logger.info(
        "请求 DeepSeek 生成关键词: name=%r count=%d description_len=%d",
        name,
        count,
        len(description or ""),
    )

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(API_URL, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        logger.error("DeepSeek HTTP 调用失败: %s", exc)
        raise RuntimeError(f"LLM 调用失败: {exc}") from exc

    if response.status_code != 200:
        logger.error(
            "DeepSeek 返回非 200: status=%s body=%r",
            response.status_code,
            response.text[:300],
        )
        raise RuntimeError(
            f"LLM 服务返回错误 (HTTP {response.status_code})"
        )

    try:
        body = response.json()
        content = body["choices"][0]["message"]["content"]
    except (KeyError, ValueError) as exc:
        logger.error("DeepSeek 响应结构异常: %s | body=%r", exc, response.text[:200])
        raise RuntimeError("LLM 响应结构异常") from exc

    parsed = _parse_keywords_response(content)
    keywords = {item["term"]: item["weight"] for item in parsed}
    # 按权重降序
    keywords = dict(sorted(keywords.items(), key=lambda kv: kv[1], reverse=True))

    logger.info("DeepSeek 关键词生成成功: 返回 %d 项", len(keywords))
    return keywords


def format_keywords_for_input(keywords: dict[str, float]) -> str:
    """
    将关键词字典格式化为输入框展示用的字符串。

    格式: "AI:0.95, 人工智能:0.9, ..." (按权重降序)
    """
    if not keywords:
        return ""
    parts = [
        f"{term}:{weight:g}"
        for term, weight in sorted(
            keywords.items(), key=lambda kv: kv[1], reverse=True
        )
    ]
    return ", ".join(parts)
