"""SSRF & DNS-rebinding protections with socket-level IP pinning for HTTP transports."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterable
from typing import Any

import httpcore
import httpx

from kurator.exceptions import SpecParseError

_NAT64_NETWORKS = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)


def is_blocked_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if IP address is non-global, private, loopback, link-local, or NAT64/mapped."""
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None and is_blocked_ip(ip_obj.ipv4_mapped):
            return True
        if ip_obj.sixtofour is not None and is_blocked_ip(ip_obj.sixtofour):
            return True
        if ip_obj.teredo is not None:
            client_ip, server_ip = ip_obj.teredo
            if is_blocked_ip(client_ip) or is_blocked_ip(server_ip):
                return True
        if any(ip_obj in net for net in _NAT64_NETWORKS):
            return True

    return (
        (not ip_obj.is_global)
        or ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def resolve_public_ips(
    hostname: str,
    port: int,
    *,
    error_cls: type[Exception] = SpecParseError,
) -> list[str]:
    """Resolve hostname via DNS and verify every address is strictly global/public."""
    cleaned = hostname.strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]

    try:
        literal_ip = ipaddress.ip_address(cleaned)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if is_blocked_ip(literal_ip):
            raise error_cls(
                f"Blocked remote host '{cleaned}': non-public IP address is not permitted."
            )
        return [str(literal_ip)]

    try:
        addr_infos = socket.getaddrinfo(cleaned, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise error_cls(f"Unable to resolve hostname '{cleaned}': {exc}") from exc

    if not addr_infos:
        raise error_cls(f"Hostname '{cleaned}' resolved to no addresses.")

    public_ips: list[str] = []
    seen: set[str] = set()
    for info in addr_infos:
        sockaddr = info[4]
        raw_ip = str(sockaddr[0]).split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise error_cls(f"Invalid resolved address '{raw_ip}' for '{cleaned}'.") from exc
        if is_blocked_ip(resolved_ip):
            raise error_cls(
                f"Blocked remote host '{cleaned}': resolves to non-public address {raw_ip}."
            )
        if raw_ip not in seen:
            seen.add(raw_ip)
            public_ips.append(raw_ip)

    return public_ips


class SSRFGuardedSyncBackend(httpcore.SyncBackend):
    """Sync network backend pinning TCP connections to pre-validated public IPs."""

    def __init__(self, *, error_cls: type[Exception] = SpecParseError) -> None:
        super().__init__()
        self._error_cls = error_cls

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        ips = resolve_public_ips(host, port, error_cls=self._error_cls)
        return super().connect_tcp(
            ips[0],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


class SSRFGuardedAsyncBackend(httpcore.AnyIOBackend):
    """Async network backend pinning TCP connections to pre-validated public IPs."""

    def __init__(self, *, error_cls: type[Exception] = SpecParseError) -> None:
        super().__init__()
        self._error_cls = error_cls

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        ips = resolve_public_ips(host, port, error_cls=self._error_cls)
        return await super().connect_tcp(
            ips[0],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


def create_ssrf_safe_sync_client(
    *,
    timeout: float = 20.0,
    error_cls: type[Exception] = SpecParseError,
) -> httpx.Client:
    """Create a synchronous httpx.Client enforcing DNS-rebinding-safe SSRF IP pinning."""
    transport = httpx.HTTPTransport()
    transport._pool._network_backend = SSRFGuardedSyncBackend(error_cls=error_cls)
    return httpx.Client(transport=transport, follow_redirects=False, timeout=timeout)


def create_ssrf_safe_async_client(
    *,
    base_url: str,
    timeout: float = 15.0,
    error_cls: type[Exception] = SpecParseError,
) -> httpx.AsyncClient:
    """Create an async httpx.AsyncClient enforcing DNS-rebinding-safe SSRF IP pinning."""
    transport = httpx.AsyncHTTPTransport()
    transport._pool._network_backend = SSRFGuardedAsyncBackend(error_cls=error_cls)
    return httpx.AsyncClient(
        base_url=base_url,
        transport=transport,
        follow_redirects=False,
        timeout=timeout,
    )
