"""备用 LLM 接管: 主选最终失败时, 在 _post_chat 出口自动换备用重发一次。

背景: DeepSeek 欠费让生产 LLM 断链两天 (2026-11-25); 之后主选切 GLM
coding plan, 套餐同样可能限流。备用 = MiniMax (token plan)。

用 httpx.MockTransport 模拟主选/备用的 HTTP 行为, 不打真实 API。
"""
import json
import httpx
import pytest

from app.services.llm_scoring.glm_client import GLMClient
from app.services.llm_scoring.minimax_client import MiniMaxClient


def _ok_body(content: str) -> dict:
    return {"choices": [{"message": {"content": content}}]}


def _install_transport(client, handler) -> None:
    """把客户端的 HTTP 层换成 MockTransport (复用真实 client 的其余逻辑)。"""
    client._client = httpx.AsyncClient(
        base_url=client.API_URL,
        headers={"Authorization": f"Bearer {client.api_key}"},
        transport=httpx.MockTransport(handler),
    )


def _mk_pair(primary_status: int, *, fallback_ok: bool = True):
    """主选恒返 primary_status, 备用按 fallback_ok 返回成功/失败。"""
    calls = {"primary": 0, "fallback": 0}

    def primary_handler(request: httpx.Request) -> httpx.Response:
        calls["primary"] += 1
        return httpx.Response(primary_status, json={"error": "boom"})

    def fallback_handler(request: httpx.Request) -> httpx.Response:
        calls["fallback"] += 1
        if fallback_ok:
            body = _ok_body('{"depth_score": 0.7, "uniqueness_score": 0.6, "relevance_score": 0.8}')
            return httpx.Response(200, json=body)
        return httpx.Response(500, json={"error": "down"})

    primary = GLMClient(api_key="p-key", model="glm-5.3-flash")
    fallback = MiniMaxClient(api_key="f-key")
    _install_transport(primary, primary_handler)
    _install_transport(fallback, fallback_handler)
    primary._fallback_client = fallback
    return primary, calls


@pytest.mark.asyncio
async def test_fallback_takes_over_when_primary_throttled():
    """主选 429 重试耗尽 -> 备用接管并返回正文。"""
    import asyncio

    primary, calls = _mk_pair(429)
    # 缩短重试间隔
    resp = await primary._post_chat(
        primary._client,
        {"model": primary.model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 10},
        attempts=2, backoff=0.01,
    )
    body = resp.json()
    assert body["choices"][0]["message"]["content"]
    assert calls["primary"] == 2          # 主选重试 2 次
    assert calls["fallback"] == 1         # 备用接管 1 次


@pytest.mark.asyncio
async def test_fallback_payload_strips_primary_extras_and_bumps_budget():
    """转发给备用时: 剥掉主选专属参数 (GLM thinking), 换备用模型名, 兜底 max_tokens。"""
    import asyncio

    captured: dict = {}
    primary, calls = _mk_pair(500)
    fb = primary._fallback_client

    def spy_handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        calls["fallback"] += 1
        return httpx.Response(200, json=_ok_body("pong"))

    _install_transport(fb, spy_handler)
    await primary._post_chat(
        primary._client,
        {"model": primary.model, "messages": [{"role": "user", "content": "hi"}],
         "max_tokens": 10, "thinking": {"type": "disabled"}},
        attempts=1, backoff=0.01,
    )
    payload = captured["payload"]
    assert payload["model"] == fb.model                # 模型名换成备用的
    assert "thinking" not in payload                   # 主选专属参数被剥离
    assert payload["max_tokens"] == 1500               # 预算兜到 1500 (思考模型需要)


@pytest.mark.asyncio
async def test_no_fallback_when_primary_healthy():
    """主选正常时绝不打备用。"""
    primary, calls = _mk_pair(200)
    resp = await primary._post_chat(
        primary._client,
        {"model": primary.model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 10},
    )
    assert resp.status_code == 200
    assert calls["primary"] >= 1 and calls["fallback"] == 0


@pytest.mark.asyncio
async def test_primary_error_raised_when_fallback_also_fails():
    """备用也挂 -> 抛主选的原错误 (调用方按主选失败处理)。"""
    import asyncio

    primary, calls = _mk_pair(429, fallback_ok=False)
    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        await primary._post_chat(
            primary._client,
            {"model": primary.model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 10},
            attempts=1, backoff=0.01,
        )
    assert exc_info.value.response.status_code == 429
    # 备用有自己的重试周期 (500 可重试), 至少打过一次
    assert calls["fallback"] >= 1


@pytest.mark.asyncio
async def test_minimax_payload_level_error_is_rejected():
    """MiniMax 把业务错误包在 HTTP 200 里 (base_resp) —— 必须按失败处理, 不能当正文。"""
    minimax = MiniMaxClient(api_key="f-key")
    _install_transport(
        minimax,
        lambda request: httpx.Response(200, json={
            "choices": None, "usage": None,
            "base_resp": {"status_code": 2069, "status_msg": "model no longer available"},
        }),
    )
    with pytest.raises(ValueError, match="2069"):
        await minimax.chat("hi", max_tokens=10)
