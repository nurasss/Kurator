"""Spec diffing and non-destructive manifest sync (kurator sync)."""

from __future__ import annotations

import copy
from typing import Literal

from pydantic import BaseModel, Field

from kurator.ingest.models import OpenAPISpecModel, OperationSpec
from kurator.manifest.models import AuthConfig, Manifest, ToolStep
from kurator.manifest.validator import _PATH_PLACEHOLDER_RE, _unmapped_required_values


class OperationChange(BaseModel):
    """Describes a structural change to an OpenAPI operation."""

    operation_id: str
    change_type: Literal["added", "removed", "modified"]
    details: str


class SyncDiff(BaseModel):
    """Diff between an existing manifest and a newly ingested OpenAPI spec."""

    spec_hash_changed: bool
    old_hash: str
    new_hash: str
    added_operations: list[str] = Field(default_factory=list)
    removed_operations: list[str] = Field(default_factory=list)
    changed_operations: list[OperationChange] = Field(default_factory=list)
    affected_tools: list[str] = Field(default_factory=list)
    unchanged_tools: list[str] = Field(default_factory=list)


def _op_signature(op: OperationSpec) -> tuple[object, ...]:
    parameters = {(p.name, p.location): (p.required, p.schema_def) for p in op.parameters}
    return (
        op.method,
        op.path,
        parameters,
        op.request_body_required,
        op.request_body_schema,
        op.response_schema,
        op.deprecated,
    )


def _mapping_issues(op: OperationSpec, step: ToolStep, auth: AuthConfig) -> list[str]:
    placeholders = set(_PATH_PLACEHOLDER_RE.findall(op.path))
    targets = placeholders | {p.name for p in op.parameters}
    if op.request_body_schema is not None:
        targets.add("body")
        props = op.request_body_schema.get("properties")
        if isinstance(props, dict):
            targets.update(props)
    issues = []
    stale = sorted(step.map.keys() - targets)
    if stale:
        issues.append(f"Mapped field(s) {stale} no longer present")
    gaps = [("path parameter", name) for name in sorted(placeholders - step.map.keys())]
    gaps.extend(_unmapped_required_values(op, step.map, auth))
    issues.extend(f"Missing required {kind} '{name}'" for kind, name in gaps)
    return issues


def compute_sync_diff(
    manifest: Manifest,
    new_spec: OpenAPISpecModel,
    old_spec: OpenAPISpecModel | None = None,
) -> SyncDiff:
    """Compute operations added, removed, or changed, and which manifest tools are affected."""
    new_ids = new_spec.operation_ids
    referenced = manifest.referenced_operation_ids()
    known_ids = (
        old_spec.operation_ids if old_spec is not None else (referenced | set(manifest.excluded))
    )

    added = sorted(new_ids - known_ids)
    removed = sorted(known_ids - new_ids)
    changed: list[OperationChange] = []

    for op_id in added:
        op = new_spec.get_operation(op_id)
        desc = f"{op.method} {op.path}" if op else op_id
        changed.append(
            OperationChange(
                operation_id=op_id, change_type="added", details=f"New endpoint: {desc}"
            )
        )

    for op_id in removed:
        changed.append(
            OperationChange(
                operation_id=op_id,
                change_type="removed",
                details="Operation removed from specification",
            )
        )

    modified_ids: set[str] = set()
    if old_spec is not None:
        for op_id in sorted(known_ids & new_ids):
            old_op = old_spec.get_operation(op_id)
            new_op = new_spec.get_operation(op_id)
            if old_op and new_op and _op_signature(old_op) != _op_signature(new_op):
                modified_ids.add(op_id)
                changed.append(
                    OperationChange(
                        operation_id=op_id,
                        change_type="modified",
                        details=f"Signature changed on {new_op.method} {new_op.path}",
                    )
                )
    else:
        # Without old_spec, inspect tool step mappings against new_spec parameters/body
        for tool in manifest.tools:
            for step in tool.steps:
                op = new_spec.get_operation(step.call)
                if op is None:
                    continue
                issues = _mapping_issues(op, step, manifest.auth)
                if issues and step.call not in modified_ids:
                    modified_ids.add(step.call)
                    changed.append(
                        OperationChange(
                            operation_id=step.call,
                            change_type="modified",
                            details=f"{', '.join(issues)} on {op.method} {op.path}",
                        )
                    )

    removed_set = set(removed)
    affected_tools: list[str] = []
    unchanged_tools: list[str] = []
    for tool in manifest.tools:
        tool_ops = {s.call for s in tool.steps}
        if tool_ops & (removed_set | modified_ids):
            affected_tools.append(tool.name)
        else:
            unchanged_tools.append(tool.name)

    return SyncDiff(
        spec_hash_changed=manifest.source.spec_hash != new_spec.spec_hash,
        old_hash=manifest.source.spec_hash,
        new_hash=new_spec.spec_hash,
        added_operations=added,
        removed_operations=removed,
        changed_operations=changed,
        affected_tools=affected_tools,
        unchanged_tools=unchanged_tools,
    )


def apply_sync(
    manifest: Manifest,
    new_spec: OpenAPISpecModel,
    diff: SyncDiff,
) -> Manifest:
    """Apply a non-destructive sync to manifest, preserving all existing tools and manual edits."""
    updated = copy.deepcopy(manifest)
    updated.source.spec_hash = new_spec.spec_hash
    if not updated.source.base_url and new_spec.base_url:
        updated.source.base_url = new_spec.base_url

    referenced = updated.referenced_operation_ids()
    removed_set = set(diff.removed_operations)

    # Keep valid excluded entries, drop deleted ops from excluded, add new ops to excluded explicitly
    next_excluded = [
        op for op in updated.excluded if op not in removed_set and op in new_spec.operation_ids
    ]
    seen = set(next_excluded)
    for op_id in diff.added_operations:
        if op_id not in referenced and op_id not in seen:
            next_excluded.append(op_id)
            seen.add(op_id)

    # Also ensure any remaining uncovered operations in new_spec are explicitly excluded
    for op_id in sorted(new_spec.operation_ids):
        if op_id not in referenced and op_id not in seen:
            next_excluded.append(op_id)
            seen.add(op_id)

    updated.excluded = next_excluded
    return updated
