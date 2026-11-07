"""
SSRF protection for outbound HTTP(S) requests.

Any URL that the server fetches on behalf of a user must be checked before the
request is made: schemes are restricted to http/https, credentials are
forbidden, and every resolved IP must be a public address (no loopback,
private, link-local, CGNAT, metadata or reserved ranges).

Note on DNS rebinding: validation and connection are separate steps, so a
strict deployment should also validate at connection time or pin the resolved
IP. For this project's threat model, pre-flight validation plus redirect
re-validation covers the practical attack surface.
"""

import asyncio
import ipaddress
import socket
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import settings


class SSRFError(ValueError):
    """Raised when a URL is not safe for server-side fetching."""


# Explicit deny-list instead of relying on ipaddress.is_global so behavior is
# identical across Python versions (CGNAT / benchmarking ranges differ there).
_FORBIDDEN_NETWORKS = [
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),  # CGNAT
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),  # link-local / cloud metadata
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.0.2.0/24"),  # documentation
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),  # benchmarking
    ipaddress.ip_network("198.51.100.0/24"),  # documentation
    ipaddress.ip_network("203.0.113.0/24"),  # documentation
    ipaddress.ip_network("224.0.0.0/4"),  # multicast
    ipaddress.ip_network("240.0.0.0/4"),  # reserved
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),  # ULA
    ipaddress.ip_network("fe80::/10"),  # link-local
    ipaddress.ip_network("ff00::/8"),  # multicast
]

# Hostnames blocked even before DNS (cloud metadata endpoints).
DEFAULT_BLOCKED_HOSTS = frozenset(
    {
        "169.254.169.254",
        "metadata.google.internal",
        "metadata.azure.com",
        "metadata.aws.internal",
        "instance-data",
        "localhost",
    }
)


def _ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return not any(ip in network for network in _FORBIDDEN_NETWORKS)


def _resolve_host(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise SSRFError(f"DNS resolution failed for host '{host}'") from exc
    ips = {info[4][0] for info in infos}
    if not ips:
        raise SSRFError(f"DNS resolution returned no addresses for host '{host}'")
    try:
        return [ipaddress.ip_address(ip) for ip in ips]
    except ValueError as exc:
        raise SSRFError(f"Unparseable address for host '{host}'") from exc


def validate_outbound_url_sync(
    url: str,
    *,
    allow_private: bool | None = None,
    blocked_hosts: set[str] | None = None,
) -> bool:
    """
    Validate that ``url`` is safe to fetch server-side.

    Raises :class:`SSRFError` on failure; returns True on success.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SSRFError(
            f"scheme '{parsed.scheme}' not allowed (only http/https)"
        )
    if parsed.username is not None or parsed.password is not None:
        raise SSRFError("URLs with embedded credentials are not allowed")

    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise SSRFError("URL has no host")

    blocked = DEFAULT_BLOCKED_HOSTS | set(blocked_hosts or set())
    if host in blocked:
        raise SSRFError(f"host '{host}' is blocked")

    # 精确主机白名单: 自建可信服务(本机 RSSHub 等)显式放行 —— 跳过私网
    # IP 检查, 但 scheme/凭证/封禁清单仍然生效。
    allow_hosts_raw = (settings.outbound_allow_hosts or "").strip()
    allow_hosts = {h.strip().lower() for h in allow_hosts_raw.split(",") if h.strip()}
    if host in allow_hosts:
        return True

    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        ips = _resolve_host(host)

    allow_private = settings.outbound_allow_private if allow_private is None else allow_private
    for ip in ips:
        if not allow_private and not _ip_allowed(ip):
            raise SSRFError(f"destination {ip} is not a public address")
    return True


async def validate_outbound_url(
    url: str,
    *,
    allow_private: bool | None = None,
    blocked_hosts: set[str] | None = None,
) -> bool:
    """Async wrapper around :func:`validate_outbound_url_sync`."""
    return await asyncio.to_thread(
        validate_outbound_url_sync,
        url,
        allow_private=allow_private,
        blocked_hosts=blocked_hosts,
    )


async def _ssrf_request_hook(request: httpx.Request) -> None:
    """httpx request event hook: validate every outbound request, including
    each redirect hop (a redirect is sent as a brand-new request, so this
    hook *prevents* a redirect to an internal address instead of merely
    detecting it afterwards)."""
    await validate_outbound_url(str(request.url))


def ssrf_guarded_client(**kwargs: Any) -> httpx.AsyncClient:
    """Create an ``httpx.AsyncClient`` whose every request (including redirect
    hops) passes :func:`validate_outbound_url` first.

    Discovery/crawl targets come from external pages, so any URL we request
    is attacker-influenceable; the hook keeps the deny-list (loopback, private
    ranges, cloud metadata) enforced at request time, not just pre-flight.

    Extra ``event_hooks`` passed by the caller are preserved.
    """
    import httpx

    hooks = dict(kwargs.pop("event_hooks", None) or {})
    hooks["request"] = [*hooks.get("request", []), _ssrf_request_hook]
    return httpx.AsyncClient(event_hooks=hooks, **kwargs)
