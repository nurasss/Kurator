"""Raw 1:1 OpenAPI-to-MCP manifest generator (baseline for eval comparison and --raw)."""

from __future__ import annotations

import re
from typing import Any, Literal, cast

from kurator.ingest.models import OpenAPISpecModel, OperationSpec
from kurator.manifest.models import (
    AuthConfig,
    Manifest,
    SourceConfig,
    ToolInputSpec,
    ToolSpec,
    ToolStep,
)

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_VALID_INPUT_TYPES = {"string", "integer", "number", "boolean", "array", "object"}


def _sanitize_identifier(raw_name: str, fallback: str = "arg") -> str:
    cleaned = _SAFE_NAME_RE.sub("_", raw_name).strip("_")
    return (cleaned or fallback)[:64]


def _normalize_schema_type(
    schema: dict[str, Any] | None,
) -> Literal["string", "integer", "number", "boolean", "array", "object"]:
    if not isinstance(schema, dict):
        return "string"
    raw_type = schema.get("type")
    if isinstance(raw_type, list):
        non_null = [t for t in raw_type if t != "null"]
        raw_type = non_null[0] if non_null else "string"
    if isinstance(raw_type, str) and raw_type in _VALID_INPUT_TYPES:
        return cast(Literal["string", "integer", "number", "boolean", "array", "object"], raw_type)
    return "string"


def build_raw_tool_for_operation(op: OperationSpec, seen_names: set[str]) -> ToolSpec:
    """Convert a single OpenAPI operation into a 1:1 raw MCP ToolSpec."""
    base_name = _sanitize_identifier(op.operation_id, fallback=f"{op.method.lower()}_op")
    tool_name = base_name
    suffix = 2
    while tool_name in seen_names:
        tool_name = f"{base_name[:58]}_{suffix}"
        suffix += 1
    seen_names.add(tool_name)

    inputs: dict[str, ToolInputSpec] = {}
    step_map: dict[str, Any] = {}

    for param in op.parameters:
        input_name = _sanitize_identifier(param.name, fallback="param")
        if input_name in inputs:
            input_name = f"{param.location.value}_{input_name}"
        schema = param.schema_def or {}
        inputs[input_name] = ToolInputSpec(
            type=_normalize_schema_type(schema),
            required=param.required,
            description=param.description or f"{param.location.value} parameter '{param.name}'",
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
        step_map[param.name] = f"$.{input_name}"

    if isinstance(op.request_body_schema, dict):
        props = op.request_body_schema.get("properties")
        req_fields = set(op.request_body_schema.get("required") or [])
        if isinstance(props, dict) and props:
            for prop_name, prop_schema in props.items():
                if not isinstance(prop_schema, dict):
                    prop_schema = {}
                input_name = _sanitize_identifier(str(prop_name), fallback="field")
                if input_name in inputs:
                    input_name = f"body_{input_name}"
                inputs[input_name] = ToolInputSpec(
                    type=_normalize_schema_type(prop_schema),
                    required=str(prop_name) in req_fields and op.request_body_required,
                    description=str(prop_schema.get("description") or f"Body field '{prop_name}'"),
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
                    properties=(
                        prop_schema.get("properties")
                        if isinstance(prop_schema.get("properties"), dict)
                        else None
                    ),
                )
                step_map[str(prop_name)] = f"$.{input_name}"
        else:
            inputs["body"] = ToolInputSpec(
                type=_normalize_schema_type(op.request_body_schema),
                required=op.request_body_required,
                description="Request JSON payload",
            )
            step_map["body"] = "$.body"

    description_parts = [f"{op.method} {op.path}"]
    if op.summary:
        description_parts.append(op.summary)
    elif op.description:
        description_parts.append(op.description[:180])

    return ToolSpec(
        name=tool_name,
        description=" — ".join(description_parts),
        inputs=inputs,
        steps=[ToolStep(call=op.operation_id, map=step_map)],
        readonly=not op.is_mutating,
    )


def build_raw_manifest(
    spec: OpenAPISpecModel,
    *,
    auth: AuthConfig | None = None,
) -> Manifest:
    """Build a 1:1 raw Manifest with one tool per OpenAPI operation."""
    seen_names: set[str] = set()
    tools = [build_raw_tool_for_operation(op, seen_names) for op in spec.operations]
    return Manifest(
        version=1,
        source=SourceConfig(
            spec=spec.spec_source or "./openapi.yaml",
            spec_hash=spec.spec_hash,
            base_url=spec.base_url,
        ),
        auth=auth or AuthConfig(type="none"),
        tools=tools,
        excluded=[],
    )


def build_raw_matched_manifest(
    spec: OpenAPISpecModel,
    curated_manifest: Manifest,
) -> Manifest:
    """Build a 1:1 raw Manifest scoped strictly to operations referenced by curated_manifest."""
    referenced = curated_manifest.referenced_operation_ids()
    seen_names: set[str] = set()
    tools: list[ToolSpec] = []
    excluded: list[str] = []
    for op in spec.operations:
        if op.operation_id in referenced:
            tools.append(build_raw_tool_for_operation(op, seen_names))
        else:
            excluded.append(op.operation_id)

    return Manifest(
        version=1,
        source=curated_manifest.source.model_copy(),
        auth=curated_manifest.auth.model_copy(),
        tools=tools,
        excluded=excluded,
    )

