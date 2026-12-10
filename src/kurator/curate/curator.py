"""High-level curate orchestration (LLM-backed with repair pass, or offline heuristic)."""

from __future__ import annotations

import json
import re
from typing import Any

import pydantic

from kurator.curate.heuristic import (
    _infer_auth_from_spec,
    curate_spec_heuristic_with_warnings,
    is_excluded_by_policy,
)
from kurator.curate.llm import (
    LiteLLMClient,
    LLMClient,
    LLMConfig,
    RedactingLLMClient,
    resolve_model,
)
from kurator.curate.prompts import (
    CURATE_SYSTEM_PROMPT,
    build_curate_user_prompt,
    build_repair_prompt,
)
from kurator.curate.tokens import measure_manifest_schema_tokens
from kurator.ingest.models import OpenAPISpecModel
from kurator.ingest.raw import build_raw_manifest
from kurator.manifest.models import AuthConfig, Manifest, SourceConfig
from kurator.manifest.validator import validate_manifest

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    match = _JSON_BLOCK_RE.search(text)
    if match:
        text = match.group(1).strip()
    elif not text.startswith("{"):
        first = text.find("{")
        last = text.rfind("}")
        if first != -1 and last != -1 and last > first:
            text = text[first : last + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Curated JSON output must be an object.")
    return data


def _build_manifest_from_llm_payload(
    payload: dict[str, Any],
    spec: OpenAPISpecModel,
    auth: AuthConfig | None,
) -> Manifest:
    manifest = Manifest(
        version=1,
        source=SourceConfig(
            spec=spec.spec_source or "./openapi.yaml",
            spec_hash=spec.spec_hash,
            base_url=spec.base_url,
        ),
        auth=auth or _infer_auth_from_spec(spec),
        tools=payload.get("tools", []),
        excluded=list(payload.get("excluded", [])),
    )

    # Normalize readonly and fill missing excluded ops explicitly
    referenced = manifest.referenced_operation_ids()
    for tool in manifest.tools:
        tool.readonly = manifest.compute_effective_readonly(tool, spec)

    excluded_set = set(manifest.excluded)
    for op_id in sorted(spec.operation_ids):
        if op_id not in referenced and op_id not in excluded_set:
            manifest.excluded.append(op_id)
            excluded_set.add(op_id)
    return manifest


def _drop_policy_violations(
    manifest: Manifest, spec: OpenAPISpecModel, violations: set[str]
) -> tuple[Manifest, list[str]]:
    """Remove every tool that calls a policy-forbidden operation; account for freed operations."""
    kept = [t for t in manifest.tools if not ({s.call for s in t.steps} & violations)]
    dropped = [t.name for t in manifest.tools if t not in kept]
    manifest = manifest.model_copy(update={"tools": kept, "excluded": list(manifest.excluded)})
    referenced = manifest.referenced_operation_ids()
    excluded_set = set(manifest.excluded)
    for op_id in sorted(spec.operation_ids):
        if op_id not in referenced and op_id not in excluded_set:
            manifest.excluded.append(op_id)
            excluded_set.add(op_id)
    warning = (
        f"LLM output called policy-forbidden operation(s) {', '.join(sorted(violations))} after "
        f"repair; dropped tool(s) {', '.join(dropped)} and kept those operations excluded."
    )
    return manifest, [warning]


def curate_spec(
    spec: OpenAPISpecModel,
    *,
    max_tools: int = 8,
    min_tools: int = 5,
    model: str | None = None,
    offline: bool = False,
    llm_client: LLMClient | None = None,
    auth: AuthConfig | None = None,
) -> tuple[Manifest, dict[str, Any]]:
    """Curate an OpenAPI spec into a validated Manifest and return curation metrics."""
    raw_manifest = build_raw_manifest(spec, auth=auth)
    raw_tokens = measure_manifest_schema_tokens(raw_manifest)

    warnings: list[str] = []
    if offline:
        manifest, warnings = curate_spec_heuristic_with_warnings(
            spec,
            max_tools=max_tools,
            min_tools=min_tools,
            auth=auth,
        )
        mode = "offline_heuristic"
    else:
        resolved_model, model_source = resolve_model(model)
        client: LLMClient = RedactingLLMClient(
            llm_client or LiteLLMClient(LLMConfig(model=resolved_model))
        )
        forbidden = sorted(op.operation_id for op in spec.operations if is_excluded_by_policy(op))
        user_prompt = build_curate_user_prompt(
            spec,
            max_tools=max_tools,
            min_tools=min_tools,
            forbidden_operation_ids=forbidden,
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": CURATE_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]
        response = client.complete(messages)
        manifest, warnings = _parse_and_validate_or_repair(
            response.content,
            spec=spec,
            auth=auth,
            client=client,
            messages=messages,
            forbidden=set(forbidden),
        )
        mode = f"llm:{resolved_model}"

    curated_tokens = measure_manifest_schema_tokens(manifest)
    reduction_pct = (
        round((1.0 - (curated_tokens / raw_tokens)) * 100.0, 1) if raw_tokens > 0 else 0.0
    )

    stats = {
        "mode": mode,
        "raw_tool_count": len(raw_manifest.tools),
        "curated_tool_count": len(manifest.tools),
        "excluded_count": len(manifest.excluded),
        "raw_schema_tokens": raw_tokens,
        "curated_schema_tokens": curated_tokens,
        "token_reduction_pct": reduction_pct,
        "warnings": warnings,
    }
    if not offline:
        stats["model"] = resolved_model
        stats["model_source"] = model_source
        stats["provider_reported_model"] = response.model
    return manifest, stats


def _parse_and_validate_or_repair(
    content: str,
    *,
    spec: OpenAPISpecModel,
    auth: AuthConfig | None,
    client: LLMClient,
    messages: list[dict[str, Any]],
    forbidden: set[str] | None = None,
) -> tuple[Manifest, list[str]]:
    from kurator.exceptions import ExternalServiceError

    forbidden = forbidden or set()
    last_errors: list[str] = []
    current_content = content

    for attempt in range(2):
        try:
            payload = _extract_json_object(current_content)
            manifest = _build_manifest_from_llm_payload(payload, spec, auth)
            violations = sorted(manifest.referenced_operation_ids() & forbidden)
            if violations and attempt == 1:
                # Fail closed: the model ignored the policy twice, so drop the offending tools.
                manifest, warnings = _drop_policy_violations(manifest, spec, set(violations))
            else:
                warnings = []
            validation = validate_manifest(manifest, spec, strict=True)
            policy_errors = (
                [
                    f"steps: operation '{op_id}' is forbidden by curation policy "
                    "(admin/debug/internal/webhook/audit/DELETE/deprecated); remove every tool "
                    "that calls it and list it in excluded."
                    for op_id in violations
                ]
                if attempt == 0
                else []
            )
            if validation.valid and not policy_errors:
                return manifest, warnings
            last_errors = [f"{e.path}: {e.message}" for e in validation.errors] + policy_errors
        except (ValueError, json.JSONDecodeError, pydantic.ValidationError) as exc:
            last_errors = [str(exc)]

        if attempt == 0:
            repair_prompt = build_repair_prompt(
                current_content,
                last_errors,
                sorted(spec.operation_ids - forbidden),
            )
            repair_resp = client.complete(
                [
                    *messages,
                    {"role": "assistant", "content": current_content},
                    {"role": "user", "content": repair_prompt},
                ]
            )
            current_content = repair_resp.content

    raise ExternalServiceError(
        "LLM curation produced an invalid manifest after repair attempt: " + "; ".join(last_errors)
    )
