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

    API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    DEFAULT_MODEL = "glm-4-plus"
    ALTERNATIVE_MODEL = "glm-4-flash"
    ALTERNATIVE_MODELS = ["glm-4", "glm-4-flash"]
    DISPLAY_NAME = "GLM"

    @property
    def provider_name(self) -> str:
        return "glm"
