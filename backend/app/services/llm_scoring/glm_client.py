"""
GLM (Zhipu AI) LLM Client

Implements article scoring using Zhipu AI GLM API.

All shared request / parse / fallback logic lives in
:mod:`app.services.llm_scoring.base`; this module only declares the
provider-specific constants.
"""

from .base import LLMClient


class GLMClient(LLMClient):
    """GLM (Zhipu AI) 客户端"""

    # 默认通用端点; 实际使用 settings.glm_api_base 覆盖 (见 __init__)。
    # coding plan 钥匙必须走 /api/coding/paas/v4 —— 通用端点对它报
    # "余额不足" (429 code 1113), 因为 coding 额度不进钱包 (2026-11-25 实测)。
    API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    DEFAULT_MODEL = "glm-4-plus"
    ALTERNATIVE_MODEL = "glm-4-flash"
    ALTERNATIVE_MODELS = ["glm-4", "glm-4-flash"]
    DISPLAY_NAME = "GLM"
    # 关闭思考链。glm-5.x 默认开启 thinking, 推理文本走 reasoning_content
    # 且计入 max_tokens —— 实测 600 预算全被推理吃掉, content 为空
    # (finish_reason=length)。评分/翻译/关键词都要确定性的短 JSON, 不需要推理。
    EXTRA_BODY = {"thinking": {"type": "disabled"}}

    def __init__(self, api_key: str, model: str | None = None, timeout: float = 120.0):
        from app.core.config import settings

        base = (settings.glm_api_base or "").strip()
        if base:
            self.API_URL = base
        super().__init__(api_key, model=model, timeout=timeout)

    @property
    def provider_name(self) -> str:
        return "glm"
