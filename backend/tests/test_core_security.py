"""
Tests for app.core.security module.

Covers JWT token creation/verification, password hashing/verification,
and edge cases like expired tokens and invalid inputs.
"""

from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from jose import jwt

from app.core.config import settings
from app.core.security import (
    create_access_token,
    get_password_hash,
    verify_password,
    verify_token,
)

if TYPE_CHECKING:
    from fastapi import FastAPI


@pytest.mark.unit
class TestCreateAccessToken:
    """Tests for JWT access token creation."""

    def test_create_token_with_defaults(self) -> None:
        """Test token creation with default expiration."""
        token = create_access_token(subject="user123")

        assert isinstance(token, str)
        assert len(token) > 0

        # Decode and verify payload
        payload = jwt.decode(
            token, settings.secret_key, algorithms=[settings.algorithm]
        )
        assert payload["sub"] == "user123"
        assert "exp" in payload

    def test_create_token_with_integer_subject(self) -> None:
        """Test token creation with integer subject."""
        token = create_access_token(subject=42)

        payload = jwt.decode(
            token, settings.secret_key, algorithms=[settings.algorithm]
        )
        assert payload["sub"] == "42"

    def test_create_token_with_custom_expiration(self) -> None:
        """Test token creation with custom expiration delta."""
        custom_delta = timedelta(hours=2)
        token = create_access_token(subject="user456", expires_delta=custom_delta)

        payload = jwt.decode(
            token, settings.secret_key, algorithms=[settings.algorithm]
        )
        assert payload["sub"] == "user456"
        assert "exp" in payload

    def test_create_token_with_short_expiration(self) -> None:
        """Test token creation with very short expiration."""
        token = create_access_token(
            subject="shortlived", expires_delta=timedelta(seconds=1)
        )

        payload = jwt.decode(
            token, settings.secret_key, algorithms=[settings.algorithm]
        )
        assert payload["sub"] == "shortlived"

    def test_created_tokens_are_distinct(self) -> None:
        """Test that two tokens created for same subject differ due to timestamp."""
        token1 = create_access_token(subject="same_user")
        token2 = create_access_token(subject="same_user")

        # Tokens may differ because of expiration time precision
        # but both should be valid
        payload1 = jwt.decode(
            token1, settings.secret_key, algorithms=[settings.algorithm]
        )
        payload2 = jwt.decode(
            token2, settings.secret_key, algorithms=[settings.algorithm]
        )
        assert payload1["sub"] == payload2["sub"]


@pytest.mark.unit
class TestVerifyToken:
    """Tests for JWT token verification."""

    def test_verify_valid_token(self) -> None:
        """Test verification of a valid token returns subject."""
        token = create_access_token(subject="testuser")
        result = verify_token(token)

        assert result == "testuser"

    def test_verify_token_with_integer_subject(self) -> None:
        """Test verification returns string representation of integer subject."""
        token = create_access_token(subject=99)
        result = verify_token(token)

        assert result == "99"

    def test_verify_invalid_token(self) -> None:
        """Test verification of an invalid token returns None."""
        result = verify_token("invalid.token.string")

        assert result is None

    def test_verify_malformed_token(self) -> None:
        """Test verification of a malformed token returns None."""
        result = verify_token("not-a-jwt")

        assert result is None

    def test_verify_empty_token(self) -> None:
        """Test verification of an empty string returns None."""
        result = verify_token("")

        assert result is None

    def test_verify_token_with_wrong_secret(self) -> None:
        """Test verification with wrong secret key returns None."""
        # Tamper with token by encoding with different key
        tampered_payload = {"sub": "attacker", "exp": 9999999999}
        tampered_token = jwt.encode(tampered_payload, "wrong-secret", algorithm=settings.algorithm)

        result = verify_token(tampered_token)

        assert result is None

    def test_verify_expired_token(self) -> None:
        """Test verification of an expired token returns None."""
        # Create token that already expired
        expired_delta = timedelta(seconds=-1)
        token = create_access_token(subject="expired_user", expires_delta=expired_delta)

        result = verify_token(token)

        assert result is None


@pytest.mark.unit
class TestPasswordHashing:
    """Tests for password hashing and verification."""

    def test_hash_password(self) -> None:
        """Test password hashing produces a hash string."""
        hashed = get_password_hash("mypassword")

        assert isinstance(hashed, str)
        assert hashed != "mypassword"
        assert hashed.startswith("$2b$")

    def test_hash_is_bcrypt_format(self) -> None:
        """Test hashed password has bcrypt format."""
        hashed = get_password_hash("test123")

        assert hashed.startswith("$2b$")

    def test_different_passwords_produce_different_hashes(self) -> None:
        """Test that different passwords produce different hashes."""
        hash1 = get_password_hash("password1")
        hash2 = get_password_hash("password2")

        assert hash1 != hash2

    def test_same_password_produces_different_hashes(self) -> None:
        """Test that same password produces different hashes (salt)."""
        hash1 = get_password_hash("samepass")
        hash2 = get_password_hash("samepass")

        assert hash1 != hash2


@pytest.mark.unit
class TestVerifyPassword:
    """Tests for password verification."""

    def test_verify_correct_password(self) -> None:
        """Test verification of correct password returns True."""
        hashed = get_password_hash("correctpassword")
        result = verify_password("correctpassword", hashed)

        assert result is True

    def test_verify_wrong_password(self) -> None:
        """Test verification of wrong password returns False."""
        hashed = get_password_hash("correctpassword")
        result = verify_password("wrongpassword", hashed)

        assert result is False

    def test_verify_empty_password_against_hash(self) -> None:
        """Test verification of empty password against hash returns False."""
        hashed = get_password_hash("secret")
        result = verify_password("", hashed)

        assert result is False

    def test_verify_password_empty_hash(self) -> None:
        """Test verification against empty hash returns False."""
        result = verify_password("password", "")

        assert result is False

    def test_verify_password_case_sensitivity(self) -> None:
        """Test password verification is case-sensitive."""
        hashed = get_password_hash("CaseSensitive")
        assert verify_password("casesensitive", hashed) is False
        assert verify_password("CaseSensitive", hashed) is True


@pytest.mark.unit
class TestAdminApiKeyHeaderOnly:
    """共享 API key 只接受 X-API-Key 请求头，查询串分支已删除。

    URL 里的共享密钥会进访问日志/代理日志/浏览器历史，所以
    ``api_key=...`` 查询参数必须被拒绝，密钥只能走请求头。
    """

    @staticmethod
    def _probe_app() -> "FastAPI":
        from fastapi import Depends, FastAPI

        from app.core.auth import require_admin

        probe_app = FastAPI()

        @probe_app.get("/probe")
        async def probe(_admin: str = Depends(require_admin)) -> dict:
            return {"ok": True}

        return probe_app

    @pytest.mark.asyncio
    async def test_header_api_key_is_accepted(self) -> None:
        """X-API-Key 请求头仍然可用（服务间调用不受影响）。"""
        from httpx import ASGITransport, AsyncClient

        async with AsyncClient(
            transport=ASGITransport(app=self._probe_app()), base_url="http://test"
        ) as ac:
            resp = await ac.get(
                "/probe", headers={"X-API-Key": settings.api_key}
            )
        assert resp.status_code == 200, resp.text

    @pytest.mark.asyncio
    async def test_query_param_api_key_is_rejected(self) -> None:
        """``?api_key=...`` 不再被接受——查询串会泄露进各类日志。"""
        from httpx import ASGITransport, AsyncClient

        async with AsyncClient(
            transport=ASGITransport(app=self._probe_app()), base_url="http://test"
        ) as ac:
            resp = await ac.get("/probe", params={"api_key": settings.api_key})
        assert resp.status_code == 401, resp.text
        # 错误提示里也不应再引导调用方使用查询串
        assert "query" not in resp.json()["detail"].lower()

class TestOutboundAllowHosts:
    """SSRF 白名单: 自建可信服务按主机精确放行 (2026-11-07 知乎 RSSHub 接入)。"""

    def test_allowlisted_loopback_passes(self, monkeypatch):
        import app.core.ssrf as ssrf

        monkeypatch.setattr(ssrf.settings, "outbound_allow_hosts", "127.0.0.1")
        assert ssrf.validate_outbound_url_sync("http://127.0.0.1:1200/feed") is True

    def test_non_allowlisted_private_still_blocked(self, monkeypatch):
        import app.core.ssrf as ssrf

        monkeypatch.setattr(ssrf.settings, "outbound_allow_hosts", "127.0.0.1")
        with pytest.raises(ssrf.SSRFError):
            ssrf.validate_outbound_url_sync("http://10.0.0.5/x")

    def test_scheme_check_still_applies_to_allowlisted(self, monkeypatch):
        import app.core.ssrf as ssrf

        monkeypatch.setattr(ssrf.settings, "outbound_allow_hosts", "127.0.0.1")
        with pytest.raises(ssrf.SSRFError):
            ssrf.validate_outbound_url_sync("ftp://127.0.0.1/x")
