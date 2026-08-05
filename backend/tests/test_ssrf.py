"""
Unit tests for the SSRF guard.

Only IP literals and blocked hostnames are used so the tests never depend on
external DNS or network access.
"""

import pytest

from app.core.ssrf import SSRFError, validate_outbound_url_sync


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/health",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://100.64.0.1/",
        "http://0.0.0.0/",
        "http://localhost/",
        "http://metadata.google.internal/computeMetadata/v1/",
    ],
)
def test_private_and_metadata_urls_rejected(url: str) -> None:
    with pytest.raises(SSRFError):
        validate_outbound_url_sync(url)


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/file",
        "file:///etc/passwd",
        "http://user:pass@example.com/",
        "http://",
    ],
)
def test_invalid_schemes_and_credentials_rejected(url: str) -> None:
    with pytest.raises(SSRFError):
        validate_outbound_url_sync(url)


def test_public_ip_literal_allowed() -> None:
    assert validate_outbound_url_sync("http://8.8.8.8/") is True


def test_allow_private_override() -> None:
    assert (
        validate_outbound_url_sync(
            "http://127.0.0.1:8000/health", allow_private=True
        )
        is True
    )
