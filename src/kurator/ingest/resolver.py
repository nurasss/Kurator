"""Local JSON Pointer $ref and allOf resolver for OpenAPI 3.x documents."""

from __future__ import annotations

from typing import Any

from kurator.exceptions import SpecParseError
from kurator.parsing import ParseLimitError, check_value_tree

MAX_RESOLUTION_NODES = 200_000
MAX_RESOLUTION_DEPTH = 128
MAX_REF_LENGTH = 8_192
MAX_REF_SEGMENTS = 128


def _unescape_pointer_segment(segment: str) -> str:
    return segment.replace("~1", "/").replace("~0", "~")


def _lookup_json_pointer(root: dict[str, Any], ref: str) -> Any:
    if len(ref) > MAX_REF_LENGTH:
        raise SpecParseError(f"$ref exceeds maximum length of {MAX_REF_LENGTH} characters.")
    if not ref.startswith("#/"):
        raise SpecParseError(
            f"Unsupported non-local $ref '{ref}'. Only local '#/' refs are supported."
        )
    parts = [_unescape_pointer_segment(p) for p in ref[2:].split("/")]
    if len(parts) > MAX_REF_SEGMENTS:
        raise SpecParseError(f"$ref exceeds maximum pointer depth of {MAX_REF_SEGMENTS} segments.")
    current: Any = root
    for part in parts:
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list):
            try:
                idx = int(part)
                if idx < 0 or str(idx) != part:
                    raise ValueError(part)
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
    required_seen: set[Any] = set()

    def append_required(value: Any) -> None:
        try:
            if value in required_seen:
                return
            required_seen.add(value)
        except TypeError:
            # OpenAPI requires strings here. Preserve malformed, unhashable values without
            # quadratic equality scans; later schema validation can report them.
            pass
        required.append(value)

    for item in items:
        if not isinstance(item, dict):
            continue
        for key, value in item.items():
            if key == "properties" and isinstance(value, dict):
                properties.update(value)
            elif key == "required" and isinstance(value, list):
                for r in value:
                    append_required(r)
            elif key not in merged:
                merged[key] = value
            elif key == "description" and not merged.get("description"):
                merged[key] = value

    if properties:
        merged["properties"] = properties
        if "type" not in merged:
            merged["type"] = "object"
    if required:
        merged["required"] = required
    return merged


class _ResolutionBudget:
    def __init__(self) -> None:
        self.nodes = 0

    def visit(self, depth: int) -> None:
        self.nodes += 1
        if self.nodes > MAX_RESOLUTION_NODES:
            raise SpecParseError(
                f"Resolved OpenAPI document exceeds maximum node count of {MAX_RESOLUTION_NODES}."
            )
        if depth > MAX_RESOLUTION_DEPTH:
            raise SpecParseError(
                f"Resolved OpenAPI document exceeds maximum nesting depth of "
                f"{MAX_RESOLUTION_DEPTH}."
            )


def _resolve_node(
    node: Any,
    root: dict[str, Any],
    visiting: frozenset[str],
    budget: _ResolutionBudget,
    depth: int,
) -> Any:
    budget.visit(depth)
    if isinstance(node, list):
        return [_resolve_node(item, root, visiting, budget, depth + 1) for item in node]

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
        resolved_target = _resolve_node(target, root, visiting | {ref}, budget, depth + 1)
        siblings = {
            k: _resolve_node(v, root, visiting, budget, depth + 1)
            for k, v in node.items()
            if k != "$ref"
        }
        if isinstance(resolved_target, dict) and siblings:
            merged = dict(resolved_target)
            for k, v in siblings.items():
                if k == "description" and v:
                    merged["description"] = v
                elif k not in merged:
                    merged[k] = v
            return merged
        return resolved_target

    resolved_dict: dict[str, Any] = {}
    for key, value in node.items():
        resolved_dict[key] = _resolve_node(value, root, visiting, budget, depth + 1)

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
                existing_seen: set[Any] = set()
                for required_value in existing:
                    try:
                        existing_seen.add(required_value)
                    except TypeError:
                        pass
                for r in v:
                    try:
                        if r in existing_seen:
                            continue
                        existing_seen.add(r)
                    except TypeError:
                        # Keep malformed unhashable entries without quadratic scans.
                        pass
                    existing.append(r)
            else:
                merged[k] = v
        return merged

    return resolved_dict


def resolve_refs(doc: dict[str, Any]) -> dict[str, Any]:
    """Resolve local references within bounded depth and expanded-node budgets."""
    if not isinstance(doc, dict):
        raise SpecParseError("OpenAPI document root must be a JSON/YAML object.")
    try:
        check_value_tree(
            doc,
            max_nodes=MAX_RESOLUTION_NODES,
            max_depth=MAX_RESOLUTION_DEPTH,
            source_name="OpenAPI document",
        )
    except ParseLimitError as exc:
        raise SpecParseError(str(exc)) from exc
    resolved = _resolve_node(doc, doc, frozenset(), _ResolutionBudget(), 0)
    if not isinstance(resolved, dict):
        raise SpecParseError("Resolved OpenAPI document must remain an object.")
    return resolved
