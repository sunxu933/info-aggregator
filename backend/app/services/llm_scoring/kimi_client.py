"""
Kimi (Moonshot) LLM Client

Implements article scoring using Kimi/Moonshot API.

All shared request / parse / fallback logic lives in
:mod:`app.services.llm_scoring.base`; this module only declares the
provider-specific constants.
"""

from .base import LLMClient


class KimiClient(LLMClient):
    """Kimi (Moonshot) 客户端"""

    API_URL = "https://api.moonshot.cn/v1/chat/completions"
    DEFAULT_MODEL = "moonshot-v1-128k"
    ALTERNATIVE_MODEL = "moonshot-v1-32k"
    ALTERNATIVE_MODELS = ["moonshot-v1-32k", "moonshot-v1-8k"]
    DISPLAY_NAME = "Kimi"

    @property
    def provider_name(self) -> str:
        return "kimi"
