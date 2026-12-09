"""OpenAPI spec loading from local files, inline text, and HTTP(S) URLs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import yaml

from kurator.exceptions import ExternalServiceError, SpecParseError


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
    """Return True if source looks like an HTTP or HTTPS URL."""
    lower = source.strip().lower()
    return lower.startswith("http://") or lower.startswith("https://")


def load_raw_spec(
    source: str | Path,
    *,
    http_client: httpx.Client | None = None,
    timeout: float = 20.0,
) -> tuple[dict[str, Any], str, str]:
    """Load OpenAPI document from local file path or URL.

    Returns (parsed_dict, spec_hash, normalized_source).
    """
    source_str = str(source).strip()
    if is_http_url(source_str):
        try:
            if http_client is not None:
                response = http_client.get(source_str, timeout=timeout)
            else:
                with httpx.Client(follow_redirects=True, timeout=timeout) as client:
                    response = client.get(source_str)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ExternalServiceError(
                f"Failed to fetch OpenAPI specification from URL '{source_str}': {exc}"
            ) from exc
        doc, spec_hash = parse_spec_text(response.text, source_name=source_str)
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
