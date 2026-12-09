"""OpenAPI spec loading from local files, inline text, and SSRF-hardened HTTP(S) URLs."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import socket
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
import yaml

from kurator.exceptions import ExternalServiceError, SpecParseError

MAX_REMOTE_SPEC_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_REDIRECT_HOPS = 3
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})


def compute_spec_hash(doc: dict[str, Any]) -> str:
    """Compute a deterministic sha256 digest of the canonicalized OpenAPI document."""
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def parse_spec_text(text: str, source_name: str = "<inline>") -> tuple[dict[str, Any], str]:
    """Parse raw JSON or YAML OpenAPI text into (doc, spec_hash)."""
    stripped = text.strip()
    if not stripped:
        raise SpecParseError(f"OpenAPI specification '{source_name}' is empty.")

    doc: Any = None
    if stripped.startswith("{"):
        try:
            doc = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise SpecParseError(f"Invalid JSON in '{source_name}': {exc}") from exc
    else:
        try:
            doc = yaml.safe_load(stripped)
        except yaml.YAMLError as exc:
            raise SpecParseError(f"Invalid YAML in '{source_name}': {exc}") from exc

    if not isinstance(doc, dict):
        raise SpecParseError(
            f"OpenAPI specification '{source_name}' must be a mapping/object at top level."
        )

    return doc, compute_spec_hash(doc)


def is_http_url(source: str) -> bool:
    """Return True if source looks like an HTTP or HTTPS URL (or another URI scheme)."""
    lower = source.strip().lower()
    return "://" in lower and (
        lower.startswith("http://")
        or lower.startswith("https://")
        or lower.startswith("file://")
        or lower.startswith("ftp://")
        or lower.startswith("gopher://")
    )


def _is_blocked_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        if _is_blocked_ip(ip_obj.ipv4_mapped):
            return True
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_remote_url(url: str) -> str:
    """Validate that url uses http/https and resolves strictly to public IP addresses."""
    trimmed = url.strip()
    parsed = urlparse(trimmed)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise SpecParseError(
            f"Unsupported URL scheme '{scheme or 'none'}'. Only http and https are allowed."
        )
    hostname = parsed.hostname
    if not hostname:
        raise SpecParseError(f"Remote URL '{trimmed}' must include a valid hostname.")

    # Check IP literals directly before DNS lookup
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_blocked_ip(literal_ip):
            raise SpecParseError(
                f"Blocked remote URL '{trimmed}': private, loopback, or link-local IP addresses are not permitted."
            )
        return trimmed

    port = parsed.port or (443 if scheme == "https" else 80)
    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise SpecParseError(f"Unable to resolve hostname '{hostname}': {exc}") from exc

    if not addr_infos:
        raise SpecParseError(f"Hostname '{hostname}' resolved to no addresses.")

    for info in addr_infos:
        sockaddr = info[4]
        raw_ip = str(sockaddr[0]).split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise SpecParseError(f"Invalid resolved address '{raw_ip}' for '{hostname}'.") from exc
        if _is_blocked_ip(resolved_ip):
            raise SpecParseError(
                f"Blocked remote URL '{trimmed}': host '{hostname}' resolves to non-public address {raw_ip}."
            )

    return trimmed


def _read_limited_response(response: httpx.Response, max_bytes: int, source_url: str) -> str:
    content_length = response.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > max_bytes:
                raise SpecParseError(
                    f"Remote OpenAPI specification '{source_url}' exceeds maximum size of {max_bytes} bytes."
                )
        except ValueError:
            pass

    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_bytes():
        total += len(chunk)
        if total > max_bytes:
            raise SpecParseError(
                f"Remote OpenAPI specification '{source_url}' exceeds maximum size of {max_bytes} bytes."
            )
        chunks.append(chunk)

    raw_bytes = b"".join(chunks)
    encoding = response.encoding or "utf-8"
    return raw_bytes.decode(encoding, errors="replace")


def fetch_remote_spec_text(
    url: str,
    *,
    http_client: httpx.Client | None = None,
    timeout: float = 20.0,
    max_bytes: int = MAX_REMOTE_SPEC_BYTES,
) -> str:
    """Fetch a remote OpenAPI document with SSRF checks, safe redirects, and a byte cap."""
    current_url = validate_remote_url(url)
    owns_client = http_client is None
    client = http_client or httpx.Client(follow_redirects=False, timeout=timeout)

    try:
        for _hop in range(MAX_REDIRECT_HOPS + 1):
            try:
                with client.stream(
                    "GET",
                    current_url,
                    follow_redirects=False,
                    timeout=timeout,
                ) as response:
                    if response.status_code in _REDIRECT_STATUS_CODES:
                        location = response.headers.get("location")
                        if not location:
                            raise ExternalServiceError(
                                f"Redirect response from '{current_url}' missing Location header."
                            )
                        next_url = urljoin(current_url, location)
                        current_url = validate_remote_url(next_url)
                        continue

                    response.raise_for_status()
                    return _read_limited_response(response, max_bytes, current_url)
            except httpx.HTTPError as exc:
                raise ExternalServiceError(
                    f"Failed to fetch OpenAPI specification from URL '{current_url}': {exc}"
                ) from exc

        raise SpecParseError(
            f"Too many redirects (>{MAX_REDIRECT_HOPS}) fetching OpenAPI specification from '{url}'."
        )
    finally:
        if owns_client:
            client.close()


def load_raw_spec(
    source: str | Path,
    *,
    http_client: httpx.Client | None = None,
    timeout: float = 20.0,
) -> tuple[dict[str, Any], str, str]:
    """Load OpenAPI document from local file path or SSRF-validated URL.

    Returns (parsed_dict, spec_hash, normalized_source).
    """
    source_str = str(source).strip()
    if is_http_url(source_str):
        text = fetch_remote_spec_text(source_str, http_client=http_client, timeout=timeout)
        doc, spec_hash = parse_spec_text(text, source_name=source_str)
        return doc, spec_hash, source_str

    path = Path(source_str)
    if not path.exists() or not path.is_file():
        raise SpecParseError(f"OpenAPI specification file not found: '{source_str}'.")

    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SpecParseError(f"Unable to read OpenAPI file '{source_str}': {exc}") from exc

    doc, spec_hash = parse_spec_text(content, source_name=str(path))
    return doc, spec_hash, str(path)
