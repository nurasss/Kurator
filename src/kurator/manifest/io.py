"""YAML serialization and deserialization for tools.yaml manifests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pydantic
import yaml

from kurator.exceptions import ManifestError
from kurator.manifest.models import Manifest
from kurator.parsing import ParseLimitError, check_text_size, check_value_tree, safe_load_yaml

MAX_MANIFEST_BYTES = 1024 * 1024
MAX_MANIFEST_NODES = 50_000
MAX_MANIFEST_ALIASES = 128
MAX_MANIFEST_MERGE_PAIRS = 50_000
MAX_MANIFEST_DEPTH = 128
MAX_MANIFEST_EXPANDED_BYTES = 8 * 1024 * 1024

FORBIDDEN_AUTH_SECRET_KEYS = frozenset(
    {"token", "secret", "password", "api_key", "apikey", "bearer"}
)


def _check_raw_dict_for_secrets(raw: dict[str, Any]) -> None:
    auth = raw.get("auth")
    if isinstance(auth, dict):
        for key in auth:
            if str(key).lower() in FORBIDDEN_AUTH_SECRET_KEYS:
                raise ManifestError(
                    f"Secret field 'auth.{key}' is forbidden in tools.yaml. "
                    "Use 'auth.env' to specify an environment variable name instead."
                )


def _prune_defaults(data: Any) -> Any:
    """Remove null optional values so generated tools.yaml remains concise and human-friendly."""
    if isinstance(data, dict):
        cleaned: dict[str, Any] = {}
        for k, v in data.items():
            if v is None:
                continue
            if k == "manual" and v is False:
                continue
            if k == "operation_aliases" and v == {}:
                continue
            cleaned[k] = _prune_defaults(v)
        return cleaned
    if isinstance(data, list):
        return [_prune_defaults(item) for item in data]
    return data


def loads_manifest(yaml_text: str) -> Manifest:
    """Parse YAML text into a validated Manifest."""
    try:
        check_text_size(
            yaml_text,
            max_bytes=MAX_MANIFEST_BYTES,
            source_name="Manifest YAML",
        )
    except ParseLimitError as exc:
        raise ManifestError(str(exc)) from exc
    if not yaml_text or not yaml_text.strip():
        raise ManifestError("Manifest YAML is empty.")

    try:
        raw = safe_load_yaml(
            yaml_text,
            source_name="Manifest YAML",
            max_bytes=MAX_MANIFEST_BYTES,
            max_nodes=MAX_MANIFEST_NODES,
            max_aliases=MAX_MANIFEST_ALIASES,
            max_merge_pairs=MAX_MANIFEST_MERGE_PAIRS,
            max_depth=MAX_MANIFEST_DEPTH,
        )
        check_value_tree(
            raw,
            max_nodes=MAX_MANIFEST_NODES,
            max_depth=MAX_MANIFEST_DEPTH,
            max_expanded_bytes=MAX_MANIFEST_EXPANDED_BYTES,
            string_expansion=4,
            source_name="Manifest YAML",
        )
    except ParseLimitError as exc:
        raise ManifestError(str(exc)) from exc
    except yaml.YAMLError as exc:
        raise ManifestError(f"Invalid YAML in manifest: {exc}") from exc
    except ValueError as exc:
        raise ManifestError(f"Invalid YAML in manifest: {exc}") from exc

    if not isinstance(raw, dict):
        raise ManifestError("Manifest YAML root must be a mapping.")

    _check_raw_dict_for_secrets(raw)

    try:
        return Manifest.model_validate(raw)
    except pydantic.ValidationError as exc:
        raise ManifestError(f"Manifest schema validation failed: {exc}") from exc


def load_manifest(path: str | Path) -> Manifest:
    """Load and parse a tools.yaml manifest from disk."""
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise ManifestError(f"Manifest file not found: '{path}'.")
    try:
        with p.open("rb") as manifest_file:
            raw_text = manifest_file.read(MAX_MANIFEST_BYTES + 1)
    except OSError as exc:
        raise ManifestError(f"Unable to read manifest '{path}': {exc}") from exc
    if len(raw_text) > MAX_MANIFEST_BYTES:
        raise ManifestError(
            f"Manifest '{path}' exceeds maximum input size of {MAX_MANIFEST_BYTES} bytes."
        )
    try:
        text = raw_text.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ManifestError(f"Manifest '{path}' is not valid UTF-8 text.") from exc
    return loads_manifest(text)


def dump_manifest(manifest: Manifest) -> str:
    """Serialize a Manifest into clean, readable YAML."""
    raw = manifest.model_dump(by_alias=True, exclude_none=True)
    # Clean per-tool & per-input noise while preserving meaningful fields
    tools = raw.get("tools", [])
    cleaned_tools: list[dict[str, Any]] = []
    for tool in tools:
        t = dict(tool)
        if not t.get("manual", False):
            t.pop("manual", None)
        cleaned_inputs: dict[str, Any] = {}
        for in_name, in_spec in t.get("inputs", {}).items():
            spec_copy = dict(in_spec)
            if spec_copy.get("description") == "":
                spec_copy.pop("description", None)
            cleaned_inputs[in_name] = spec_copy
        t["inputs"] = cleaned_inputs

        cleaned_steps: list[dict[str, Any]] = []
        for step in t.get("steps", []):
            s = dict(step)
            if s.get("map") == {}:
                s.pop("map", None)
            cleaned_steps.append(s)
        t["steps"] = cleaned_steps
        cleaned_tools.append(t)
    raw["tools"] = cleaned_tools

    if not raw.get("operation_aliases"):
        raw.pop("operation_aliases", None)
    if raw.get("auth", {}).get("type") == "none":
        raw["auth"] = {"type": "none"}

    return yaml.safe_dump(
        _prune_defaults(raw),
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=100,
    )


def save_manifest(manifest: Manifest, path: str | Path, *, force: bool = False) -> Path:
    """Write a Manifest to disk, refusing to overwrite an existing file unless force=True."""
    target = Path(path)
    if target.exists() and not force:
        raise ManifestError(
            f"Manifest '{target}' already exists. Refusing to overwrite manual edits without --force "
            "(use 'kurator sync' to reconcile spec updates safely)."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(dump_manifest(manifest), encoding="utf-8")
    return target
