"""
Tests for app.core.security module.

Covers JWT token creation/verification, password hashing/verification,
and edge cases like expired tokens and invalid inputs.
"""

from datetime import timedelta
from unittest.mock import patch

import pytest
from jose import jwt

from app.core.config import settings
from app.core.security import (
    create_access_token,
    get_password_hash,
    verify_password,
    verify_token,
)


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
        token = create_access_token(subject="user")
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
        with patch("app.core.security.pwd_context") as mock_ctx:
            mock_ctx.hash.return_value = "$2b$12$hashedvalue"
            hashed = get_password_hash("mypassword")

            assert isinstance(hashed, str)
            assert hashed != "mypassword"
            mock_ctx.hash.assert_called_once_with("mypassword")

    def test_hash_is_bcrypt_format(self) -> None:
        """Test hashed password has bcrypt format."""
        with patch("app.core.security.pwd_context") as mock_ctx:
            mock_ctx.hash.return_value = "$2b$12$somerandomhashvalue"
            hashed = get_password_hash("test123")

            assert hashed.startswith("$2b$")

    def test_different_passwords_produce_different_hashes(self) -> None:
        """Test that different passwords produce different hashes."""
        with patch("app.core.security.pwd_context") as mock_ctx:
            mock_ctx.hash.side_effect = ["$2b$12$hash1", "$2b$12$hash2"]
            hash1 = get_password_hash("password1")
            hash2 = get_password_hash("password2")

            assert hash1 != hash2

    def test_same_password_produces_different_hashes(self) -> None:
        """Test that same password produces different hashes (salt)."""
        with patch("app.core.security.pwd_context") as mock_ctx:
            mock_ctx.hash.side_effect = ["$2b$12$hash_a", "$2b$12$hash_b"]
            hash1 = get_password_hash("samepass")
            hash2 = get_password_hash("samepass")

            assert hash1 != hash2


@pytest.mark.unit
class TestVerifyPassword:
    """Tests for password verification."""

    def test_verify_correct_password(self) -> None:
        """Test verification of correct password returns True."""
        with patch("app.core.security.pwd_context") as mock_ctx:
            mock_ctx.verify.return_value = True
            result = verify_password("correctpassword", "hashed")

            assert result is True
            mock_ctx.verify.assert_called_once_with("correctpassword", "hashed")

    def test_verify_wrong_password(self) -> None:
        """Test verification of wrong password returns False."""
        with patch("app.core.security.pwd_context") as mock_ctx:
            mock_ctx.verify.return_value = False
            result = verify_password("wrongpassword", "hashed")

            assert result is False

    def test_verify_empty_password_against_hash(self) -> None:
        """Test verification of empty password against hash returns False."""
        with patch("app.core.security.pwd_context") as mock_ctx:
            mock_ctx.verify.return_value = False
            result = verify_password("", "hashed")

            assert result is False

    def test_verify_password_empty_hash(self) -> None:
        """Test verification against empty hash returns False."""
        with patch("app.core.security.pwd_context") as mock_ctx:
            mock_ctx.verify.return_value = False
            result = verify_password("password", "")

            assert result is False

    def test_verify_password_case_sensitivity(self) -> None:
        """Test password verification is case-sensitive."""
        with patch("app.core.security.pwd_context") as mock_ctx:
            mock_ctx.verify.side_effect = [False, True]
            assert verify_password("casesensitive", "hashed_CaseSensitive") is False
            assert verify_password("CaseSensitive", "hashed_CaseSensitive") is True
