"""
DeepSeek LLM Client

Implements article scoring using the DeepSeek API.

All shared request / parse / fallback logic lives in
:mod:`app.services.llm_scoring.base`; this module only declares the
provider-specific constants.
"""

from .base import LLMClient


class DeepSeekClient(LLMClient):
    """DeepSeek 客户端"""

    API_URL = "https://api.deepseek.com/v1/chat/completions"
    DEFAULT_MODEL = "deepseek-chat"
    ALTERNATIVE_MODEL = "deepseek-chat"
    DISPLAY_NAME = "DeepSeek"

    @property
    def provider_name(self) -> str:
        return "deepseek"
