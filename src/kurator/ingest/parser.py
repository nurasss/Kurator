"""OpenAPI 3.0 / 3.1 parser and normalizer."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast
from urllib.parse import urljoin

import httpx

from kurator.exceptions import SpecParseError
from kurator.ingest.loader import load_raw_spec, parse_spec_text
from kurator.ingest.models import (
    HttpMethod,
    OpenAPISpecModel,
    OperationSpec,
    ParameterLocation,
    ParameterSpec,
    SpecQualityReport,
)
from kurator.ingest.resolver import resolve_refs

SUPPORTED_METHODS: tuple[HttpMethod, ...] = (
    "GET",
    "POST",
    "PUT",
    "PATCH",
    "DELETE",
    "HEAD",
    "OPTIONS",
)

_NON_ALNUM_RE = re.compile(r"[^a-zA-Z0-9]+")


def _synthesize_operation_id(method: str, path: str, existing_ids: set[str]) -> str:
    tokens = [t for t in _NON_ALNUM_RE.split(path) if t]
    camel_parts: list[str] = [method.lower()]
    for tok in tokens:
        cleaned = tok.strip("{}")
        if not cleaned:
            continue
        camel_parts.append(cleaned[0].upper() + cleaned[1:])
    base = "".join(camel_parts) if len(camel_parts) > 1 else f"{method.lower()}Root"
    candidate = base
    suffix = 2
    while candidate in existing_ids:
        candidate = f"{base}{suffix}"
        suffix += 1
    return candidate


def _extract_example_from_media(media_obj: dict[str, Any] | None) -> Any:
    if not isinstance(media_obj, dict):
        return None
    if "example" in media_obj:
        return media_obj["example"]
    examples = media_obj.get("examples")
    if isinstance(examples, dict) and examples:
        first = next(iter(examples.values()))
        if isinstance(first, dict) and "value" in first:
            return first["value"]
    schema = media_obj.get("schema")
    if isinstance(schema, dict) and "example" in schema:
        return schema["example"]
    return None


def _select_json_media(content: Any) -> dict[str, Any] | None:
    if not isinstance(content, dict):
        return None
    for preferred in ("application/json", "application/problem+json", "application/vnd.api+json"):
        if preferred in content and isinstance(content[preferred], dict):
            return content[preferred]
    for media_type, media_obj in content.items():
        if "json" in str(media_type).lower() and isinstance(media_obj, dict):
            return media_obj
    if content:
        first = next(iter(content.values()))
        if isinstance(first, dict):
            return first
    return None


def _extract_parameters(
    path_params: list[Any],
    op_params: list[Any],
) -> list[ParameterSpec]:
    merged: dict[tuple[str, str], ParameterSpec] = {}
    for raw_param in [*path_params, *op_params]:
        if not isinstance(raw_param, dict):
            continue
        name = raw_param.get("name")
        loc_raw = str(raw_param.get("in", "query")).lower()
        if not name or loc_raw not in {"path", "query", "header", "cookie"}:
            continue
        loc = ParameterLocation(loc_raw)
        schema_def = raw_param.get("schema")
        if not isinstance(schema_def, dict):
            schema_def = {"type": "string"}
        required = bool(raw_param.get("required", False))
        if loc == ParameterLocation.PATH:
            required = True
        example = raw_param.get("example")
        if example is None and "example" in schema_def:
            example = schema_def["example"]
        merged[(name, loc.value)] = ParameterSpec(
            name=str(name),
            location=loc,
            required=required,
            description=str(raw_param.get("description") or "").strip(),
            schema_def=schema_def,
            example=example,
        )
    return list(merged.values())


def parse_openapi(
    source: str | Path,
    *,
    content: str | None = None,
    http_client: httpx.Client | None = None,
) -> OpenAPISpecModel:
    """Parse and normalize an OpenAPI 3.0 or 3.1 specification."""
    if content is not None:
        raw_doc, spec_hash = parse_spec_text(content, source_name=str(source))
        normalized_source = str(source)
    else:
        raw_doc, spec_hash, normalized_source = load_raw_spec(source, http_client=http_client)

    openapi_version = str(raw_doc.get("openapi", "")).strip()
    if not (openapi_version.startswith("3.0.") or openapi_version.startswith("3.1.")):
        if "swagger" in raw_doc:
            raise SpecParseError(
                f"Swagger '{raw_doc.get('swagger')}' is not supported. Kurator requires OpenAPI 3.0 or 3.1."
            )
        raise SpecParseError(
            f"Unsupported or missing 'openapi' version ('{openapi_version or 'none'}'). "
            "Expected OpenAPI 3.0.x or 3.1.x."
        )

    doc = resolve_refs(raw_doc)
    raw_info = doc.get("info")
    info: dict[str, Any] = raw_info if isinstance(raw_info, dict) else {}
    title = str(info.get("title") or "Untitled API")
    version = str(info.get("version") or "1.0.0")
    description = str(info.get("description") or "").strip()

    warnings: list[str] = []
    servers = doc.get("servers")
    base_url = "https://api.example.com"
    if isinstance(servers, list) and servers:
        first_server = servers[0]
        if isinstance(first_server, dict) and first_server.get("url"):
            base_url = str(first_server["url"]).rstrip("/")
            if str(source).startswith(("http://", "https://")) and base_url.startswith("/") and not base_url.startswith("//"):
                base_url = urljoin(str(source), base_url)
    else:
        warnings.append("No 'servers' URL found; defaulting base_url to https://api.example.com.")

    paths = doc.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise SpecParseError("OpenAPI specification contains no 'paths'.")

    operations: list[OperationSpec] = []
    used_op_ids: set[str] = set()
    missing_operation_ids: list[str] = []
    missing_descriptions: list[str] = []
    tag_counts: dict[str, int] = {}

    for path_key, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        raw_path_params = path_item.get("parameters")
        path_params: list[Any] = raw_path_params if isinstance(raw_path_params, list) else []

        for method_upper in SUPPORTED_METHODS:
            method_lower = method_upper.lower()
            raw_op = path_item.get(method_lower)
            if not isinstance(raw_op, dict):
                continue

            raw_op_id = raw_op.get("operationId")
            auto_generated = False
            if isinstance(raw_op_id, str) and raw_op_id.strip():
                op_id = raw_op_id.strip()
                if op_id in used_op_ids:
                    deduped = _synthesize_operation_id(method_upper, path_key, used_op_ids)
                    warnings.append(
                        f"Duplicate operationId '{op_id}' on {method_upper} {path_key}; "
                        f"renamed to '{deduped}'."
                    )
                    op_id = deduped
                    auto_generated = True
            else:
                op_id = _synthesize_operation_id(method_upper, path_key, used_op_ids)
                auto_generated = True
                missing_operation_ids.append(f"{method_upper} {path_key} -> {op_id}")

            used_op_ids.add(op_id)

            raw_op_params = raw_op.get("parameters")
            op_params: list[Any] = raw_op_params if isinstance(raw_op_params, list) else []
            params = _extract_parameters(path_params, op_params)

            req_body_schema: dict[str, Any] | None = None
            req_body_required = False
            req_body_example: Any = None
            req_body = raw_op.get("requestBody")
            if isinstance(req_body, dict):
                req_body_required = bool(req_body.get("required", False))
                media_obj = _select_json_media(req_body.get("content"))
                if media_obj is not None:
                    if isinstance(media_obj.get("schema"), dict):
                        req_body_schema = media_obj["schema"]
                    req_body_example = _extract_example_from_media(media_obj)

            resp_schema: dict[str, Any] | None = None
            resp_example: Any = None
            responses = raw_op.get("responses")
            if isinstance(responses, dict):
                chosen_resp: dict[str, Any] | None = None
                for code in ("200", "201", "202", "2XX", "default"):
                    candidate = responses.get(code)
                    if isinstance(candidate, dict):
                        chosen_resp = candidate
                        break
                if chosen_resp is not None:
                    media_obj = _select_json_media(chosen_resp.get("content"))
                    if media_obj is not None:
                        if isinstance(media_obj.get("schema"), dict):
                            resp_schema = media_obj["schema"]
                        resp_example = _extract_example_from_media(media_obj)

            summary = str(raw_op.get("summary") or "").strip()
            op_desc = str(raw_op.get("description") or "").strip()
            if not summary and not op_desc:
                missing_descriptions.append(op_id)

            tags_raw = raw_op.get("tags")
            tags = (
                [str(t) for t in tags_raw]
                if isinstance(tags_raw, list) and tags_raw
                else ["general"]
            )
            for t in tags:
                tag_counts[t] = tag_counts.get(t, 0) + 1

            operations.append(
                OperationSpec(
                    operation_id=op_id,
                    auto_generated_id=auto_generated,
                    method=cast(HttpMethod, method_upper),
                    path=str(path_key),
                    summary=summary,
                    description=op_desc,
                    tags=tags,
                    parameters=params,
                    request_body_schema=req_body_schema,
                    request_body_required=req_body_required,
                    request_body_example=req_body_example,
                    response_schema=resp_schema,
                    response_example=resp_example,
                    deprecated=bool(raw_op.get("deprecated", False)),
                )
            )

    if not operations:
        raise SpecParseError("OpenAPI specification contains no supported HTTP operations.")

    if missing_operation_ids:
        warnings.append(
            f"{len(missing_operation_ids)} operation(s) lacked operationId and received synthesized IDs."
        )
    if missing_descriptions:
        warnings.append(
            f"{len(missing_descriptions)} operation(s) lack both summary and description."
        )

    mutating_count = sum(1 for op in operations if op.is_mutating)
    readonly_count = len(operations) - mutating_count

    components = doc.get("components")
    sec_schemes: dict[str, Any] = {}
    if isinstance(components, dict) and isinstance(components.get("securitySchemes"), dict):
        sec_schemes = components["securitySchemes"]

    quality = SpecQualityReport(
        total_operations=len(operations),
        missing_operation_ids=missing_operation_ids,
        missing_descriptions=missing_descriptions,
        mutating_operations=mutating_count,
        readonly_operations=readonly_count,
        tags=tag_counts,
        warnings=warnings,
    )

    return OpenAPISpecModel(
        title=title,
        version=version,
        openapi_version=openapi_version,
        description=description,
        base_url=base_url,
        spec_source=normalized_source,
        spec_hash=spec_hash,
        operations=operations,
        security_schemes=sec_schemes,
        quality=quality,
    )
