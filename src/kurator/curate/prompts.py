"""Sanitized OpenAPI prompt builders and repair prompts for LLM curation."""

from __future__ import annotations

import json
from typing import Any

from kurator.ingest.models import OpenAPISpecModel
from kurator.security.redaction import create_default_redactor

CURATE_SYSTEM_PROMPT = """You are Kurator, an expert API architect designing high-signal MCP tools for AI agents.

Given a sanitized OpenAPI 3.x specification summary, curate 5 to 10 task-oriented tools into JSON matching the Kurator tools.yaml schema.

Rules:
1. Return ONLY valid JSON (no markdown fences, no commentary).
2. Group related endpoints into natural agent tasks (5 to max_tools tools).
3. You may chain 2-3 API steps in a single tool using `save_as` on step N and `$alias.field` in step N+1's `map`.
4. Drop noisy internal parameters (page_token, cursor, x-request-id, debug, include_raw) unless essential.
5. Every `step.call` MUST be an exact `operationId` from the provided spec.
6. Every `$.input_name` in `step.map` MUST match a declared key in that tool's `inputs`.
7. Set `readonly: true` ONLY if every step uses GET/HEAD/OPTIONS; otherwise set `readonly: false`.
8. Place destructive (DELETE), admin, webhook, or unused operations in `excluded` explicitly.
9. Add `output.pick` with 4-6 essential response fields where helpful to keep agent context compact.
10. NEVER embed secrets or tokens anywhere; only reference environment variable names in `auth.env` if needed.
"""


def _compact_schema(schema: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(schema, dict):
        return None
    props = schema.get("properties")
    if isinstance(props, dict):
        compact_props: dict[str, Any] = {}
        for k, v in list(props.items())[:12]:
            if isinstance(v, dict):
                entry: dict[str, Any] = {"type": v.get("type", "string")}
                if isinstance(v.get("enum"), list):
                    entry["enum"] = v["enum"][:8]
                compact_props[str(k)] = entry
        return {
            "type": "object",
            "properties": compact_props,
            "required": schema.get("required", []),
        }
    return {"type": schema.get("type", "object")}


def build_sanitized_spec_summary(spec: OpenAPISpecModel) -> dict[str, Any]:
    """Build a strictly secret-free structural summary of the OpenAPI specification."""
    _redactor = create_default_redactor()
    ops_summary: list[dict[str, Any]] = []
    for op in spec.operations:
        ops_summary.append(
            {
                "operationId": op.operation_id,
                "method": op.method,
                "path": op.path,
                "tags": op.tags,
                "summary": op.summary or _redactor.redact_for_llm(op.description)[:140],
                "parameters": [
                    {
                        "name": p.name,
                        "in": p.location.value,
                        "required": p.required,
                        "type": p.schema_def.get("type", "string"),
                        "enum": p.schema_def.get("enum"),
                    }
                    for p in op.parameters
                ],
                "request_body": _compact_schema(op.request_body_schema),
                "response": _compact_schema(op.response_schema),
            }
        )
    summary: dict[str, Any] = {
        "title": spec.title,
        "version": spec.version,
        "base_url": spec.base_url,
        "total_operations": len(spec.operations),
        "operations": ops_summary,
    }
    sanitized: dict[str, Any] = create_default_redactor().redact_llm_payload(summary)
    return sanitized


def build_curate_user_prompt(
    spec: OpenAPISpecModel,
    *,
    max_tools: int = 8,
    min_tools: int = 5,
    forbidden_operation_ids: list[str] | None = None,
) -> str:
    """Create the user prompt for LLM curation."""
    summary = build_sanitized_spec_summary(spec)
    forbidden = (
        "Forbidden operationIds (curation policy: never call these in any step; list them in "
        "excluded): " + ", ".join(forbidden_operation_ids) + "\n\n"
        if forbidden_operation_ids
        else ""
    )
    return (
        f"Curate between {min_tools} and {max_tools} high-leverage MCP tools from this API.\n"
        "Output JSON schema:\n"
        '{"tools": [{"name": "snake_case_name", "description": "...", '
        '"inputs": {"param": {"type": "string", "required": true, "description": "..."}}, '
        '"steps": [{"call": "operationId", "map": {"api_param": "$.param"}, "save_as": "optional_alias"}], '
        '"output": {"pick": ["id", "status"]}, "readonly": true}], '
        '"excluded": ["unusedOp1", ...]}\n\n'
        + forbidden
        + "OpenAPI Spec Summary:\n"
        + json.dumps(summary, indent=2, ensure_ascii=False)
    )


def build_repair_prompt(
    previous_output: str,
    validation_errors: list[str],
    valid_operation_ids: list[str],
) -> str:
    """Create a repair prompt when initial LLM output fails manifest validation."""
    redactor = create_default_redactor()
    previous_output = redactor.redact_for_llm(previous_output)
    validation_errors = [redactor.redact_for_llm(e) for e in validation_errors]
    return (
        "Your previous curated JSON failed strict validation.\n"
        "Validation errors:\n- "
        + "\n- ".join(validation_errors)
        + "\n\nValid operationIds:\n"
        + ", ".join(valid_operation_ids)
        + "\n\nFix ALL validation errors and return ONLY corrected valid JSON.\n"
        f"Previous output:\n{previous_output[:3000]}"
    )
