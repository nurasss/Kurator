"""Local JSON Pointer $ref and allOf resolver for OpenAPI 3.x documents."""

from __future__ import annotations

import copy
from typing import Any

from kurator.exceptions import SpecParseError


def _unescape_pointer_segment(segment: str) -> str:
    return segment.replace("~1", "/").replace("~0", "~")


def _lookup_json_pointer(root: dict[str, Any], ref: str) -> Any:
    if not ref.startswith("#/"):
        raise SpecParseError(
            f"Unsupported non-local $ref '{ref}'. Only local '#/' refs are supported."
        )
    parts = [_unescape_pointer_segment(p) for p in ref[2:].split("/")]
    current: Any = root
    for part in parts:
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list):
            try:
                idx = int(part)
                current = current[idx]
            except (ValueError, IndexError) as exc:
                raise SpecParseError(
                    f"Dangling $ref '{ref}': invalid list index '{part}'."
                ) from exc
        else:
            raise SpecParseError(f"Dangling $ref '{ref}': segment '{part}' not found.")
    return current


def _merge_all_of(items: list[dict[str, Any]]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    properties: dict[str, Any] = {}
    required: list[str] = []

    for item in items:
        if not isinstance(item, dict):
            continue
        for key, value in item.items():
            if key == "properties" and isinstance(value, dict):
                properties.update(value)
            elif key == "required" and isinstance(value, list):
                for r in value:
                    if r not in required:
                        required.append(r)
            elif key not in merged:
                merged[key] = copy.deepcopy(value)
            elif key == "description" and not merged.get("description"):
                merged[key] = value

    if properties:
        merged["properties"] = properties
        if "type" not in merged:
            merged["type"] = "object"
    if required:
        merged["required"] = required
    return merged


def _resolve_node(node: Any, root: dict[str, Any], visiting: frozenset[str]) -> Any:
    if isinstance(node, list):
        return [_resolve_node(item, root, visiting) for item in node]

    if not isinstance(node, dict):
        return node

    if "$ref" in node and isinstance(node["$ref"], str):
        ref = node["$ref"]
        if ref in visiting:
            return {
                "type": "object",
                "description": node.get("description") or f"Recursive reference to {ref}",
            }
        target = _lookup_json_pointer(root, ref)
        resolved_target = _resolve_node(copy.deepcopy(target), root, visiting | {ref})
        siblings = {k: _resolve_node(v, root, visiting) for k, v in node.items() if k != "$ref"}
        if isinstance(resolved_target, dict) and siblings:
            merged = copy.deepcopy(resolved_target)
            for k, v in siblings.items():
                if k == "description" and v:
                    merged["description"] = v
                elif k not in merged:
                    merged[k] = v
            return merged
        return resolved_target

    resolved_dict: dict[str, Any] = {}
    for key, value in node.items():
        resolved_dict[key] = _resolve_node(value, root, visiting)

    if "allOf" in resolved_dict and isinstance(resolved_dict["allOf"], list):
        all_of_items = [item for item in resolved_dict.pop("allOf") if isinstance(item, dict)]
        merged = _merge_all_of(all_of_items)
        # Preserve outer keys (description, example, title, extra properties/required)
        for k, v in resolved_dict.items():
            if k == "properties" and isinstance(v, dict):
                merged.setdefault("properties", {})
                merged["properties"].update(v)
            elif k == "required" and isinstance(v, list):
                existing = merged.setdefault("required", [])
                for r in v:
                    if r not in existing:
                        existing.append(r)
            else:
                merged[k] = v
        return merged

    return resolved_dict


def resolve_refs(doc: dict[str, Any]) -> dict[str, Any]:
    """Deeply resolve local JSON Pointer $ref references and allOf compositions."""
    if not isinstance(doc, dict):
        raise SpecParseError("OpenAPI document root must be a JSON/YAML object.")
    resolved = _resolve_node(copy.deepcopy(doc), doc, frozenset())
    if not isinstance(resolved, dict):
        raise SpecParseError("Resolved OpenAPI document must remain an object.")
    return resolved
