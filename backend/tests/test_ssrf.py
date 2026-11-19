"""
Unit tests for the SSRF guard.

Only IP literals and blocked hostnames are used so the tests never depend on
external DNS or network access.
"""

import pytest

from app.core.config import settings
from app.core.ssrf import SSRFError, validate_outbound_url_sync


@pytest.fixture(autouse=True)
def isolate_outbound_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "outbound_allow_hosts", "")
    monkeypatch.setattr(settings, "outbound_allow_private", False)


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


def test_redirect_budget_never_fetches_unvalidated_target(monkeypatch: pytest.MonkeyPatch) -> None:
    import ipaddress

    import httpx

    from app.services.source_discovery.validators.url_validator import URLValidator

    monkeypatch.setattr(
        "app.core.ssrf._resolve_host",
        lambda _host: [ipaddress.ip_address("8.8.8.8")],
    )
    validator = URLValidator()
    requested = []

    def redirect(url: str) -> httpx.Response:
        requested.append(url)
        target = (
            "http://127.0.0.1/private"
            if len(requested) == 5
            else f"https://example.com/hop-{len(requested)}"
        )
        return httpx.Response(
            302,
            headers={"location": target},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(validator._client, "get", redirect)
    result = validator.validate_accessibility("https://example.com/start")
    validator.close()

    assert result.is_valid is False
    assert len(requested) == 5
    assert "http://127.0.0.1/private" not in requested
