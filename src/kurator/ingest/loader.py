"""OpenAPI spec loading from local files, inline text, and SSRF-hardened HTTP(S) URLs."""

from __future__ import annotations

import hashlib
import ipaddress
import json
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
import yaml

from kurator.exceptions import ExternalServiceError, SpecParseError
from kurator.parsing import ParseLimitError, check_text_size, check_value_tree, safe_load_yaml
from kurator.security.encoding import IDENTITY_HEADERS, iter_raw_bytes, reject_encoded_response
from kurator.security.network import (
    create_ssrf_safe_sync_client,
    is_blocked_ip,
    resolve_public_ips,
)
from kurator.security.redaction import create_default_redactor

MAX_SPEC_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_REMOTE_SPEC_BYTES = MAX_SPEC_BYTES
MAX_SPEC_NODES = 100_000
MAX_SPEC_ALIASES = 256
MAX_SPEC_MERGE_PAIRS = 100_000
MAX_SPEC_DEPTH = 128
MAX_SPEC_CANONICAL_BYTES = 32 * 1024 * 1024
MAX_JSON_NUMBER_CHARS = 1_024
MAX_REDIRECT_HOPS = 3
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})


def compute_spec_hash(doc: dict[str, Any]) -> str:
    """Compute a deterministic sha256 digest of the canonicalized OpenAPI document."""
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def parse_spec_text(text: str, source_name: str = "<inline>") -> tuple[dict[str, Any], str]:
    """Parse raw JSON or YAML OpenAPI text into (doc, spec_hash)."""
    try:
        check_text_size(
            text,
            max_bytes=MAX_SPEC_BYTES,
            source_name=f"OpenAPI specification '{source_name}'",
        )
    except ParseLimitError as exc:
        raise SpecParseError(str(exc)) from exc

    stripped = text.strip()
    if not stripped:
        raise SpecParseError(f"OpenAPI specification '{source_name}' is empty.")

    doc: Any = None
    try:
        if stripped.startswith("{"):
            doc = json.loads(
                stripped,
                parse_int=_parse_json_int,
                parse_float=_parse_json_float,
            )
        else:
            doc = safe_load_yaml(
                text,
                source_name=f"OpenAPI specification '{source_name}'",
                max_bytes=MAX_SPEC_BYTES,
                max_nodes=MAX_SPEC_NODES,
                max_aliases=MAX_SPEC_ALIASES,
                max_merge_pairs=MAX_SPEC_MERGE_PAIRS,
                max_depth=MAX_SPEC_DEPTH,
            )
        check_value_tree(
            doc,
            max_nodes=MAX_SPEC_NODES,
            max_depth=MAX_SPEC_DEPTH,
            max_expanded_bytes=MAX_SPEC_CANONICAL_BYTES,
            string_expansion=6,
            source_name=f"OpenAPI specification '{source_name}'",
        )
    except ParseLimitError as exc:
        raise SpecParseError(str(exc)) from exc
    except json.JSONDecodeError as exc:
        raise SpecParseError(f"Invalid JSON in '{source_name}': {exc}") from exc
    except yaml.YAMLError as exc:
        raise SpecParseError(f"Invalid YAML in '{source_name}': {exc}") from exc
    except ValueError as exc:
        raise SpecParseError(f"Invalid structured data in '{source_name}': {exc}") from exc
    except RecursionError as exc:
        raise SpecParseError(f"OpenAPI specification '{source_name}' is nested too deeply.") from exc

    if not isinstance(doc, dict):
        raise SpecParseError(
            f"OpenAPI specification '{source_name}' must be a mapping/object at top level."
        )

    try:
        spec_hash = compute_spec_hash(doc)
    except (TypeError, ValueError, RecursionError) as exc:
        raise SpecParseError(
            f"OpenAPI specification '{source_name}' cannot be canonicalized as JSON."
        ) from exc
    return doc, spec_hash


def _parse_json_int(value: str) -> int:
    if len(value) > MAX_JSON_NUMBER_CHARS:
        raise ParseLimitError(
            f"OpenAPI JSON number exceeds maximum length of {MAX_JSON_NUMBER_CHARS} characters."
        )
    return int(value)


def _parse_json_float(value: str) -> float:
    if len(value) > MAX_JSON_NUMBER_CHARS:
        raise ParseLimitError(
            f"OpenAPI JSON number exceeds maximum length of {MAX_JSON_NUMBER_CHARS} characters."
        )
    return float(value)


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
    return is_blocked_ip(ip_obj)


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

    port = parsed.port or (443 if scheme == "https" else 80)
    try:
        resolve_public_ips(hostname, port, error_cls=SpecParseError)
    except SpecParseError as exc:
        msg = str(exc)
        if msg.startswith("Blocked remote host"):
            raise SpecParseError(f"Blocked remote URL '{trimmed}': {msg}") from exc
        raise

    return trimmed


def _read_limited_response(response: httpx.Response, max_bytes: int, source_url: str) -> str:
    reject_encoded_response(
        response.headers.get("content-encoding"),
        what=f"Remote OpenAPI specification '{source_url}'",
        error_cls=SpecParseError,
    )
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
    for chunk in iter_raw_bytes(response):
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
    client = http_client or create_ssrf_safe_sync_client(timeout=timeout, error_cls=SpecParseError)
    redactor = create_default_redactor()

    try:
        for _hop in range(MAX_REDIRECT_HOPS + 1):
            try:
                with client.stream(
                    "GET",
                    current_url,
                    headers=dict(IDENTITY_HEADERS),
                    follow_redirects=False,
                    timeout=timeout,
                ) as response:
                    if response.status_code in _REDIRECT_STATUS_CODES:
                        location = response.headers.get("location")
                        if not location:
                            raise ExternalServiceError(
                                f"Redirect response from '{redactor.redact_text(current_url)}' missing Location header."
                            )
                        next_url = urljoin(current_url, location)
                        current_url = validate_remote_url(next_url)
                        continue

                    if 300 <= response.status_code < 400:
                        raise ExternalServiceError(
                            f"Unsupported HTTP redirect status ({response.status_code}) fetching OpenAPI spec from "
                            f"'{redactor.redact_text(current_url)}'."
                        )

                    response.raise_for_status()
                    return _read_limited_response(response, max_bytes, redactor.redact_text(current_url))
            except httpx.HTTPError as exc:
                safe_url = redactor.redact_text(current_url)
                safe_exc = redactor.redact_text(str(exc))
                raise ExternalServiceError(
                    f"Failed to fetch OpenAPI specification from URL '{safe_url}': {safe_exc}"
                ) from exc

        raise SpecParseError(
            f"Too many redirects (>{MAX_REDIRECT_HOPS}) fetching OpenAPI specification from "
            f"'{redactor.redact_text(url)}'."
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
        with path.open("rb") as spec_file:
            raw_content = spec_file.read(MAX_SPEC_BYTES + 1)
    except OSError as exc:
        raise SpecParseError(f"Unable to read OpenAPI file '{source_str}': {exc}") from exc
    if len(raw_content) > MAX_SPEC_BYTES:
        raise SpecParseError(
            f"OpenAPI specification '{source_str}' exceeds maximum input size of "
            f"{MAX_SPEC_BYTES} bytes."
        )
    try:
        content = raw_content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SpecParseError(f"OpenAPI file '{source_str}' is not valid UTF-8 text.") from exc

    doc, spec_hash = parse_spec_text(content, source_name=str(path))
    return doc, spec_hash, str(path)
