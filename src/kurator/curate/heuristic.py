"""Deterministic offline heuristic curator (groups endpoints into 5-10 task-oriented tools)."""

from __future__ import annotations

import re
from typing import Any, Literal, cast

from kurator.ingest.models import OpenAPISpecModel, OperationSpec, ParameterLocation
from kurator.manifest.models import (
    AuthConfig,
    Manifest,
    OutputConfig,
    SourceConfig,
    ToolInputSpec,
    ToolSpec,
    ToolStep,
)

NOISY_PARAMS: frozenset[str] = frozenset(
    {
        "page_token",
        "next_page_token",
        "cursor",
        "x-request-id",
        "x_request_id",
        "x-correlation-id",
        "debug",
        "include_raw",
        "trace_id",
        "pretty",
    }
)

ADMIN_EXCLUDE_KEYWORDS: tuple[str, ...] = (
    "admin",
    "debug",
    "internal",
    "webhook",
    "resetcache",
    "purge",
    "impersonate",
    "audit",
)

_SAFE_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_VALID_TYPES = {"string", "integer", "number", "boolean", "array", "object"}


def _snake_case(name: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    s2 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1)
    cleaned = _SAFE_RE.sub("_", s2).strip("_").lower()
    return cleaned[:64] or "tool"


def _norm_type(
    schema: dict[str, Any] | None,
) -> Literal["string", "integer", "number", "boolean", "array", "object"]:
    if not isinstance(schema, dict):
        return "string"
    t = schema.get("type")
    if isinstance(t, list):
        non_null = [x for x in t if x != "null"]
        t = non_null[0] if non_null else "string"
    if isinstance(t, str) and t in _VALID_TYPES:
        return cast(Literal["string", "integer", "number", "boolean", "array", "object"], t)
    return "string"


def _is_noisy_param(name: str) -> bool:
    return name.lower() in NOISY_PARAMS


def _is_excluded_by_policy(op: OperationSpec) -> bool:
    if op.deprecated:
        return True
    if op.method == "DELETE":
        return True
    haystack = f"{op.operation_id} {op.path} {' '.join(op.tags)}".lower()
    return any(kw in haystack for kw in ADMIN_EXCLUDE_KEYWORDS)


def _extract_pick_fields(op: OperationSpec) -> list[str] | None:
    schema = op.response_schema
    if not isinstance(schema, dict):
        return None
    target_props = schema.get("properties")
    if not isinstance(target_props, dict):
        return None

    # Check common envelope keys like items / data / orders / results
    for envelope_key in ("items", "data", "results", "orders", "records"):
        inner = target_props.get(envelope_key)
        if isinstance(inner, dict):
            if inner.get("type") == "array" and isinstance(inner.get("items"), dict):
                item_props = inner["items"].get("properties")
                if isinstance(item_props, dict) and item_props:
                    return list(item_props.keys())[:5]
            elif isinstance(inner.get("properties"), dict):
                return list(inner["properties"].keys())[:5]

    keys = [str(k) for k in target_props.keys()]
    if len(keys) <= 6:
        return keys or None
    preferred_order = (
        "id",
        "code",
        "number",
        "name",
        "title",
        "status",
        "state",
        "total",
        "totalPrice",
    )
    picked: list[str] = [k for k in preferred_order if k in keys]
    for k in keys:
        if k not in picked:
            picked.append(k)
        if len(picked) >= 6:
            break
    return picked or None


def _build_inputs_and_map(op: OperationSpec) -> tuple[dict[str, ToolInputSpec], dict[str, Any]]:
    inputs: dict[str, ToolInputSpec] = {}
    step_map: dict[str, Any] = {}

    for param in op.parameters:
        if not param.required and _is_noisy_param(param.name):
            continue
        in_name = _snake_case(param.name)
        schema = param.schema_def or {}
        inputs[in_name] = ToolInputSpec(
            type=_norm_type(schema),
            required=param.required,
            description=param.description or f"{param.location.value} parameter {param.name}",
            enum=list(schema["enum"]) if isinstance(schema.get("enum"), list) else None,
            default=schema.get("default"),
            items=schema.get("items") if isinstance(schema.get("items"), dict) else None,
            minimum=schema.get("minimum")
            if isinstance(schema.get("minimum"), (int, float))
            else None,
            maximum=schema.get("maximum")
            if isinstance(schema.get("maximum"), (int, float))
            else None,
        )
        step_map[param.name] = f"$.{in_name}"

    if isinstance(op.request_body_schema, dict):
        props = op.request_body_schema.get("properties")
        req_set = set(op.request_body_schema.get("required") or [])
        if isinstance(props, dict):
            for prop_name, prop_schema in props.items():
                if not isinstance(prop_schema, dict):
                    prop_schema = {}
                if prop_name not in req_set and _is_noisy_param(str(prop_name)):
                    continue
                in_name = _snake_case(str(prop_name))
                if in_name in inputs:
                    in_name = f"body_{in_name}"
                inputs[in_name] = ToolInputSpec(
                    type=_norm_type(prop_schema),
                    required=str(prop_name) in req_set and op.request_body_required,
                    description=str(prop_schema.get("description") or f"Field {prop_name}"),
                    enum=(
                        list(prop_schema["enum"])
                        if isinstance(prop_schema.get("enum"), list)
                        else None
                    ),
                    default=prop_schema.get("default"),
                    items=(
                        prop_schema.get("items")
                        if isinstance(prop_schema.get("items"), dict)
                        else None
                    ),
                )
                step_map[str(prop_name)] = f"$.{in_name}"
    return inputs, step_map


def _find_response_id_field(op: OperationSpec) -> str:
    if isinstance(op.response_schema, dict):
        props = op.response_schema.get("properties")
        if isinstance(props, dict):
            for candidate in ("id", "number", "code", "order_id", "orderId"):
                if candidate in props:
                    return candidate
    return "id"


def _singularize(word: str) -> str:
    w = _snake_case(word)
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("ses") and len(w) > 4:
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and len(w) > 2:
        return w[:-1]
    return w


def _find_chained_pair(
    candidates: list[OperationSpec],
) -> tuple[OperationSpec, OperationSpec] | None:
    """Detect a primary GET /resource/{id} paired with GET /resource/{id}/<subresource>."""
    get_ops = [op for op in candidates if op.method == "GET"]
    for parent in get_ops:
        parent_segments = [s for s in parent.path.strip("/").split("/") if s]
        if not parent_segments or not (
            parent_segments[-1].startswith("{") and parent_segments[-1].endswith("}")
        ):
            continue
        for child in get_ops:
            if child.operation_id == parent.operation_id:
                continue
            if child.path.startswith(parent.path.rstrip("/") + "/"):
                # Must require no extra unknown required params beyond parent's params or id
                parent_param_names = {p.name for p in parent.parameters}
                child_req = [
                    p.name
                    for p in child.parameters
                    if p.required and p.location == ParameterLocation.PATH
                ]
                if len(child_req) <= len(parent_param_names) + 1:
                    return parent, child
    return None


def _score_operation(op: OperationSpec) -> tuple[int, int]:
    """Score operations so primary search/detail/action tools win budget slots."""
    score = 0
    if op.method == "GET":
        score += 40
    elif op.method == "POST":
        score += 34
    elif op.method in {"PATCH", "PUT"}:
        score += 24

    op_lower = op.operation_id.lower()
    if any(k in op_lower for k in ("list", "find", "search", "get")):
        score += 20
    if any(k in op_lower for k in ("create", "approve", "accept", "merge", "dispatch", "update")):
        score += 18
    if op.summary or op.description:
        score += 5
    # Fewer path segments usually means a higher-level primary resource
    depth = len([s for s in op.path.split("/") if s])
    return (score, -depth)


def curate_spec_heuristic(
    spec: OpenAPISpecModel,
    *,
    max_tools: int = 8,
    min_tools: int = 5,
    auth: AuthConfig | None = None,
) -> Manifest:
    """Heuristically curate an OpenAPI spec into 5-10 high-leverage tools with chaining."""
    target_max = max(1, min(12, max_tools))
    target_min = min(min_tools, target_max)

    eligible: list[OperationSpec] = []
    excluded: list[str] = []

    for op in spec.operations:
        if _is_excluded_by_policy(op):
            excluded.append(op.operation_id)
        else:
            eligible.append(op)

    if not eligible and spec.operations:
        # Fallback if every endpoint matched an exclusion keyword
        eligible = [op for op in spec.operations if op.method == "GET"] or list(
            spec.operations[:target_max]
        )
        excluded = [op.operation_id for op in spec.operations if op not in eligible]

    tools: list[ToolSpec] = []
    used_ops: set[str] = set()
    used_names: set[str] = set()

    # 1. Look for natural multi-step GET /item/{id} + GET /item/{id}/subresource chains
    chain_candidates = list(eligible)
    while len(tools) < max(1, target_max // 3):
        pair = _find_chained_pair(chain_candidates)
        if pair is None:
            break
        parent, child = pair
        chain_candidates = [
            op
            for op in chain_candidates
            if op.operation_id not in {parent.operation_id, child.operation_id}
        ]
        inputs, parent_map = _build_inputs_and_map(parent)
        id_field = _find_response_id_field(parent)
        alias = _singularize(parent.tags[0] if parent.tags else "primary") or "record"

        child_map: dict[str, Any] = {}
        for p in child.parameters:
            if p.name in parent_map:
                child_map[p.name] = parent_map[p.name]
            elif p.location == ParameterLocation.PATH and (
                "id" in p.name.lower() or "number" in p.name.lower() or "code" in p.name.lower()
            ):
                child_map[p.name] = f"${alias}.{id_field}"
            elif p.required:
                in_name = _snake_case(p.name)
                if in_name not in inputs:
                    inputs[in_name] = ToolInputSpec(
                        type=_norm_type(p.schema_def),
                        required=True,
                        description=p.description or f"Parameter {p.name}",
                    )
                child_map[p.name] = f"$.{in_name}"

        raw_name = f"get_{alias}_context"
        tool_name = raw_name
        idx = 2
        while tool_name in used_names:
            tool_name = f"{raw_name}_{idx}"
            idx += 1
        used_names.add(tool_name)

        desc_parent = parent.summary or parent.operation_id
        desc_child = child.summary or child.operation_id
        has_cyrillic = any("\u0400" <= ch <= "\u04ff" for ch in f"{desc_parent}{desc_child}")
        joined_desc = (
            f"{desc_parent} и связанные данные ({desc_child})."
            if has_cyrillic
            else f"{desc_parent} and retrieve linked details ({desc_child})."
        )
        tools.append(
            ToolSpec(
                name=tool_name,
                description=joined_desc,
                inputs=inputs,
                steps=[
                    ToolStep(call=parent.operation_id, map=parent_map, save_as=alias),
                    ToolStep(call=child.operation_id, map=child_map, save_as="details"),
                ],
                output=OutputConfig(pick=_extract_pick_fields(parent)),
                readonly=True,
            )
        )
        used_ops.add(parent.operation_id)
        used_ops.add(child.operation_id)

    # 2. Fill remaining budget up to target_max ensuring tag diversity + 1 safe action tool
    remaining = [op for op in eligible if op.operation_id not in used_ops]
    remaining.sort(key=_score_operation, reverse=True)

    # Ensure at least one safe non-DELETE action tool (POST/PATCH/PUT) gets prioritized when budget >= 6
    ordered_remaining: list[OperationSpec] = []
    mutating_candidates = [op for op in remaining if op.is_mutating]
    if target_max >= 6 and mutating_candidates:
        best_mut = mutating_candidates[0]
        ordered_remaining.append(best_mut)
        remaining = [op for op in remaining if op.operation_id != best_mut.operation_id]

    # Round-robin across tags first so every functional area gets represented
    by_tag: dict[str, list[OperationSpec]] = {}
    for op in remaining:
        tag = op.tags[0] if op.tags else "general"
        by_tag.setdefault(tag, []).append(op)

    tag_keys = list(by_tag.keys())
    while any(by_tag.values()):
        for tag in tag_keys:
            bucket = by_tag[tag]
            if bucket:
                ordered_remaining.append(bucket.pop(0))

    for op in ordered_remaining:
        if len(tools) >= target_max:
            break
        inputs, step_map = _build_inputs_and_map(op)
        base_name = _snake_case(op.operation_id)
        tool_name = base_name
        idx = 2
        while tool_name in used_names:
            tool_name = f"{base_name[:58]}_{idx}"
            idx += 1
        used_names.add(tool_name)

        desc = op.summary or op.description or f"Execute {op.method} {op.path}"
        if len(desc) > 220:
            desc = desc[:217] + "..."

        pick = _extract_pick_fields(op) if op.method == "GET" else None
        tools.append(
            ToolSpec(
                name=tool_name,
                description=desc,
                inputs=inputs,
                steps=[ToolStep(call=op.operation_id, map=step_map)],
                output=OutputConfig(pick=pick) if pick else None,
                readonly=not op.is_mutating,
            )
        )
        used_ops.add(op.operation_id)

    # If still below target_min and excluded has safe GET/POST ops, top up gently
    if len(tools) < target_min:
        for op in spec.operations:
            if len(tools) >= target_min:
                break
            if op.operation_id in used_ops or op.method == "DELETE":
                continue
            if op.operation_id in excluded:
                excluded.remove(op.operation_id)
            inputs, step_map = _build_inputs_and_map(op)
            base_name = _snake_case(op.operation_id)
            tool_name = base_name
            idx = 2
            while tool_name in used_names:
                tool_name = f"{base_name[:58]}_{idx}"
                idx += 1
            used_names.add(tool_name)
            tools.append(
                ToolSpec(
                    name=tool_name,
                    description=op.summary or op.description or f"{op.method} {op.path}",
                    inputs=inputs,
                    steps=[ToolStep(call=op.operation_id, map=step_map)],
                    readonly=not op.is_mutating,
                )
            )
            used_ops.add(op.operation_id)

    # Every remaining spec operation not referenced in a tool goes into excluded explicitly
    for op in spec.operations:
        if op.operation_id not in used_ops and op.operation_id not in excluded:
            excluded.append(op.operation_id)

    resolved_auth = auth or _infer_auth_from_spec(spec)
    return Manifest(
        version=1,
        source=SourceConfig(
            spec=spec.spec_source or "./openapi.yaml",
            spec_hash=spec.spec_hash,
            base_url=spec.base_url,
        ),
        auth=resolved_auth,
        tools=tools,
        excluded=excluded,
    )


def _infer_auth_from_spec(spec: OpenAPISpecModel) -> AuthConfig:
    env_prefix = re.sub(r"[^A-Z0-9]+", "_", spec.title.upper()).strip("_") or "API"
    env_prefix = env_prefix[:24]
    for scheme in spec.security_schemes.values():
        if not isinstance(scheme, dict):
            continue
        stype = str(scheme.get("type", "")).lower()
        if stype == "http" and str(scheme.get("scheme", "")).lower() == "bearer":
            return AuthConfig(type="bearer", env=f"{env_prefix}_TOKEN")
        if stype == "apikey":
            loc = str(scheme.get("in", "header")).lower()
            if loc not in {"header", "query"}:
                loc = "header"
            return AuthConfig.model_validate(
                {
                    "type": "api_key",
                    "env": f"{env_prefix}_API_KEY",
                    "in": loc,
                    "name": str(scheme.get("name") or "X-API-Key"),
                }
            )
    return AuthConfig(type="none")
