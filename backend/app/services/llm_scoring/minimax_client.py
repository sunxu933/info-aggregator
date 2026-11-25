"""
MiniMax LLM Client

Implements chat/scoring via the MiniMax open platform (token plan keys bill
against purchased resource packages, not a wallet).

All shared request / parse / fallback logic lives in
:mod:`app.services.llm_scoring.base`; this module only declares the
provider-specific constants plus MiniMax's payload-level error convention.
"""

from typing import Any

from .base import LLMClient


class MiniMaxClient(LLMClient):
    """MiniMax 客户端 (token plan / 资源包计费)"""

    DEFAULT_API_URL = "https://api.minimax.chat/v1/text/chatcompletion_v2"
    DEFAULT_MODEL = "MiniMax-M3.1-Flash"
    ALTERNATIVE_MODEL = "MiniMax-M2.1"
    DISPLAY_NAME = "MiniMax"

    def __init__(self, api_key: str, model: str | None = None, timeout: float = 120.0):
        import httpx

        from app.core.config import settings

        self.API_URL = (settings.minimax_api_base or "").strip() or self.DEFAULT_API_URL
        super().__init__(api_key, model=model, timeout=timeout)
        # 基类用 base_url + 空路径发请求, httpx 会拼出带尾斜杠的 URL;
        # MiniMax 对带尾斜杠的 POST 回 307, 所以这里重建客户端并允许跟随。
        self._client = httpx.AsyncClient(
            base_url=self.API_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            follow_redirects=True,
        )

    @property
    def provider_name(self) -> str:
        return "minimax"

    def _check_payload(self, payload: dict[str, Any]) -> None:
        """MiniMax 的业务错误包在 HTTP 200 里 (base_resp.status_code != 0)。

        实测: 模型下线返回 HTTP 200 + base_resp.code 2069。不在这里拦住的
        话, 通用解析层只会看到 "choices 缺失" 并当成一次性格式故障。
        """
        base_resp = payload.get("base_resp") or {}
        code = base_resp.get("status_code") or 0
        if code not in (0, None):
            raise ValueError(
                f"MiniMax API error {code}: {base_resp.get('status_msg')}"
            )
