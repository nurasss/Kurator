"""Manifest validation against OpenAPI spec, step mappings, readonly flags, and secret hygiene."""

from __future__ import annotations

import re
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from kurator.ingest.models import OpenAPISpecModel, OperationSpec, ParameterLocation
from kurator.manifest.models import AuthConfig, Manifest, ToolSpec
from kurator.security.redaction import contains_secret_pattern

TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
ENV_VAR_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_PATH_PLACEHOLDER_RE = re.compile(r"\{([^}]+)\}")
MIN_OUTPUT_MAX_BYTES = 256
MAX_OUTPUT_MAX_BYTES = 1_048_576


class ValidationIssue(BaseModel):
    """Single validation error or warning."""

    severity: Literal["error", "warning"]
    path: str
    message: str


class ValidationResult(BaseModel):
    """Structured result from validating a Manifest against an OpenAPISpecModel."""

    valid: bool
    errors: list[ValidationIssue] = Field(default_factory=list)
    warnings: list[ValidationIssue] = Field(default_factory=list)
    coverage_ratio: float = 1.0
    uncovered_operations: list[str] = Field(default_factory=list)


def _walk_mapping_values(value: Any) -> list[str]:
    strings: list[str] = []
    if isinstance(value, str):
        strings.append(value)
    elif isinstance(value, dict):
        for v in value.values():
            strings.extend(_walk_mapping_values(v))
    elif isinstance(value, list):
        for item in value:
            strings.extend(_walk_mapping_values(item))
    return strings


def _unmapped_required_values(
    op: OperationSpec, step_map: dict[str, Any], auth: AuthConfig | None
) -> list[tuple[str, str]]:
    """Required query/header parameters and body properties a step never maps (B-09)."""
    auth_query: set[str] = set()
    auth_headers: set[str] = set()
    if auth is not None and auth.type == "bearer":
        auth_headers.add("authorization")
    elif auth is not None and auth.type == "api_key":
        (auth_query if auth.location == "query" else auth_headers).add(
            auth.name if auth.location == "query" else auth.name.lower()
        )
    mapped_headers = {k.lower() for k in step_map}
    gaps: list[tuple[str, str]] = []
    for param in op.parameters:
        if not param.required:
            continue
        if (
            param.location == ParameterLocation.QUERY
            and param.name not in step_map
            and param.name not in auth_query
        ):
            gaps.append(("query parameter", param.name))
        elif (
            param.location == ParameterLocation.HEADER
            and param.name.lower() not in mapped_headers
            and param.name.lower() not in auth_headers
        ):
            gaps.append(("header", param.name))
    if "body" not in step_map and op.method in {"POST", "PUT", "PATCH"}:
        schema = op.request_body_schema
        required = schema.get("required") if isinstance(schema, dict) else None
        for prop in required if isinstance(required, list) else []:
            if str(prop) not in step_map:
                gaps.append(("body property", str(prop)))
    return gaps


def _validate_tool(
    tool: ToolSpec,
    tool_idx: int,
    spec: OpenAPISpecModel,
    errors: list[ValidationIssue],
    warnings: list[ValidationIssue],
    auth: AuthConfig | None = None,
) -> None:
    prefix = f"tools[{tool_idx}] ({tool.name})"

    if not TOOL_NAME_RE.match(tool.name):
        errors.append(
            ValidationIssue(
                severity="error",
                path=f"{prefix}.name",
                message=(f"Tool name '{tool.name}' must match ^[a-zA-Z0-9_-]{{1,64}}$."),
            )
        )

    if not tool.description.strip():
        errors.append(
            ValidationIssue(
                severity="error",
                path=f"{prefix}.description",
                message="Tool description must not be empty.",
            )
        )

    if not tool.steps:
        errors.append(
            ValidationIssue(
                severity="error",
                path=f"{prefix}.steps",
                message="Tool must define at least one API step.",
            )
        )
        return

    saved_aliases: set[str] = set()
    has_mutating_step = False

    for step_idx, step in enumerate(tool.steps):
        step_path = f"{prefix}.steps[{step_idx}]"
        op = spec.get_operation(step.call)
        if op is None:
            errors.append(
                ValidationIssue(
                    severity="error",
                    path=f"{step_path}.call",
                    message=f"Referenced operationId '{step.call}' does not exist in OpenAPI spec.",
                )
            )
        else:
            if op.is_mutating:
                has_mutating_step = True
            for placeholder in sorted(set(_PATH_PLACEHOLDER_RE.findall(op.path))):
                if placeholder not in step.map:
                    errors.append(
                        ValidationIssue(
                            severity="error",
                            path=f"{step_path}.map",
                            message=(
                                f"Step calling '{step.call}' must map required path parameter "
                                f"'{{{placeholder}}}'."
                            ),
                        )
                    )
            for kind, name in _unmapped_required_values(op, step.map, auth):
                warnings.append(
                    ValidationIssue(
                        severity="warning",
                        path=f"{step_path}.map",
                        message=(
                            f"Step calling '{step.call}' does not map required {kind} '{name}'; "
                            "the runtime refuses the call before any HTTP request."
                        ),
                    )
                )

        for map_key, map_val in step.map.items():
            for raw_expr in _walk_mapping_values(map_val):
                if raw_expr.startswith("$."):
                    root_input = raw_expr[2:].split(".", 1)[0]
                    if root_input not in tool.inputs:
                        errors.append(
                            ValidationIssue(
                                severity="error",
                                path=f"{step_path}.map.{map_key}",
                                message=(
                                    f"Mapping '{raw_expr}' references undeclared input "
                                    f"'{root_input}'."
                                ),
                            )
                        )
                elif raw_expr.startswith("$") and len(raw_expr) > 1:
                    alias = raw_expr[1:].split(".", 1)[0]
                    if alias not in saved_aliases:
                        errors.append(
                            ValidationIssue(
                                severity="error",
                                path=f"{step_path}.map.{map_key}",
                                message=(
                                    f"Mapping '{raw_expr}' references '{alias}', which was not "
                                    "defined via save_as on an earlier step."
                                ),
                            )
                        )

        if step.save_as:
            if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", step.save_as):
                errors.append(
                    ValidationIssue(
                        severity="error",
                        path=f"{step_path}.save_as",
                        message=f"Invalid save_as identifier '{step.save_as}'.",
                    )
                )
            else:
                saved_aliases.add(step.save_as)

    if tool.readonly is True and has_mutating_step:
        errors.append(
            ValidationIssue(
                severity="error",
                path=f"{prefix}.readonly",
                message=(
                    "Tool marks readonly=true but calls a mutating HTTP method "
                    "(POST, PUT, PATCH, or DELETE)."
                ),
            )
        )
    elif tool.readonly is None:
        warnings.append(
            ValidationIssue(
                severity="warning",
                path=f"{prefix}.readonly",
                message=(
                    "Tool omits explicit 'readonly'; runtime will infer "
                    f"readonly={str(not has_mutating_step).lower()}."
                ),
            )
        )

    if tool.output is not None and tool.output.max_bytes is not None:
        if (
            tool.output.max_bytes < MIN_OUTPUT_MAX_BYTES
            or tool.output.max_bytes > MAX_OUTPUT_MAX_BYTES
        ):
            errors.append(
                ValidationIssue(
                    severity="error",
                    path=f"{prefix}.output.max_bytes",
                    message=(
                        f"output.max_bytes ({tool.output.max_bytes}) must be between "
                        f"{MIN_OUTPUT_MAX_BYTES} and {MAX_OUTPUT_MAX_BYTES}."
                    ),
                )
            )


def _scan_for_secrets(manifest: Manifest, errors: list[ValidationIssue]) -> None:
    dumped = manifest.model_dump()
    for field_path, text in _iter_strings(dumped, ""):
        if contains_secret_pattern(text):
            errors.append(
                ValidationIssue(
                    severity="error",
                    path=field_path,
                    message=(
                        "Potential literal secret detected in manifest. "
                        "Secrets must only be referenced by environment variable name."
                    ),
                )
            )


def _iter_strings(obj: Any, prefix: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(obj, str):
        found.append((prefix, obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            next_prefix = f"{prefix}.{k}" if prefix else str(k)
            found.extend(_iter_strings(v, next_prefix))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.extend(_iter_strings(item, f"{prefix}[{idx}]"))
    return found


def validate_manifest(
    manifest: Manifest,
    spec: OpenAPISpecModel,
    *,
    strict: bool = False,
) -> ValidationResult:
    """Validate a manifest against an OpenAPI spec, mapping rules, and secret hygiene."""
    errors: list[ValidationIssue] = []
    warnings: list[ValidationIssue] = []

    parsed_base = urlparse(manifest.source.base_url.strip())
    if parsed_base.scheme.lower() not in {"http", "https"} or not parsed_base.hostname:
        errors.append(
            ValidationIssue(
                severity="error",
                path="source.base_url",
                message=(
                    f"source.base_url ('{manifest.source.base_url}') must be a valid "
                    "http or https URL with a hostname."
                ),
            )
        )

    if manifest.auth.type in {"bearer", "api_key"}:
        if not manifest.auth.env:
            errors.append(
                ValidationIssue(
                    severity="error",
                    path="auth.env",
                    message=f"auth.env must name an environment variable when auth.type='{manifest.auth.type}'.",
                )
            )
        elif not ENV_VAR_RE.match(manifest.auth.env):
            errors.append(
                ValidationIssue(
                    severity="error",
                    path="auth.env",
                    message=(
                        f"auth.env ('{manifest.auth.env}') must be an uppercase environment "
                        "variable name matching ^[A-Z][A-Z0-9_]{{1,63}}$ (never a literal secret)."
                    ),
                )
            )

    seen_names: set[str] = set()
    for idx, tool in enumerate(manifest.tools):
        if tool.name in seen_names:
            errors.append(
                ValidationIssue(
                    severity="error",
                    path=f"tools[{idx}].name",
                    message=f"Duplicate tool name '{tool.name}'.",
                )
            )
        seen_names.add(tool.name)
        _validate_tool(tool, idx, spec, errors, warnings, manifest.auth)

    _scan_for_secrets(manifest, errors)

    spec_op_ids = spec.operation_ids
    referenced_ops = manifest.referenced_operation_ids()
    excluded_set = set(manifest.excluded)

    for idx, exc_id in enumerate(manifest.excluded):
        if exc_id not in spec_op_ids:
            issue = ValidationIssue(
                severity="error" if strict else "warning",
                path=f"excluded[{idx}]",
                message=f"Excluded operationId '{exc_id}' does not exist in OpenAPI spec.",
            )
            (errors if strict else warnings).append(issue)
        elif exc_id in referenced_ops:
            errors.append(
                ValidationIssue(
                    severity="error",
                    path=f"excluded[{idx}]",
                    message=(
                        f"Operation '{exc_id}' is both referenced by a tool and listed in "
                        "excluded (excluded operations must never be called)."
                    ),
                )
            )

    accounted_ops = (referenced_ops | excluded_set) & spec_op_ids
    uncovered = sorted(spec_op_ids - accounted_ops)
    if uncovered:
        issue = ValidationIssue(
            severity="error" if strict else "warning",
            path="excluded",
            message=(
                f"{len(uncovered)} spec operation(s) are neither mapped to tools nor listed "
                f"in 'excluded': {', '.join(uncovered[:8])}" + ("..." if len(uncovered) > 8 else "")
            ),
        )
        (errors if strict else warnings).append(issue)

    if spec.spec_hash and not manifest.source.spec_hash.strip():
        issue = ValidationIssue(
            severity="error" if strict else "warning",
            path="source.spec_hash",
            message=(
                "Manifest source.spec_hash is empty, so spec drift cannot be detected. "
                "Run 'kurator sync' or 'kurator init' to record it."
            ),
        )
        (errors if strict else warnings).append(issue)
    elif spec.spec_hash and manifest.source.spec_hash != spec.spec_hash:
        issue = ValidationIssue(
            severity="error" if strict else "warning",
            path="source.spec_hash",
            message=(
                "Manifest spec_hash differs from the loaded OpenAPI spec. "
                "Run 'kurator sync' to inspect changes."
            ),
        )
        (errors if strict else warnings).append(issue)

    coverage_ratio = len(accounted_ops) / len(spec_op_ids) if spec_op_ids else 1.0

    return ValidationResult(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        coverage_ratio=round(coverage_ratio, 4),
        uncovered_operations=uncovered,
    )
