"""OpenAPI ingest, $ref resolution, normalization, and raw 1:1 baseline generation."""

from kurator.ingest.loader import (
    MAX_REMOTE_SPEC_BYTES,
    compute_spec_hash,
    fetch_remote_spec_text,
    is_http_url,
    load_raw_spec,
    parse_spec_text,
    validate_remote_url,
)
from kurator.ingest.models import (
    MUTATING_METHODS,
    HttpMethod,
    OpenAPISpecModel,
    OperationSpec,
    ParameterLocation,
    ParameterSpec,
    SpecQualityReport,
)
from kurator.ingest.parser import parse_openapi
from kurator.ingest.raw import (
    build_raw_manifest,
    build_raw_matched_manifest,
    build_raw_tool_for_operation,
)
from kurator.ingest.resolver import resolve_refs

__all__ = [
    "HttpMethod",
    "MAX_REMOTE_SPEC_BYTES",
    "MUTATING_METHODS",
    "OpenAPISpecModel",
    "OperationSpec",
    "ParameterLocation",
    "ParameterSpec",
    "SpecQualityReport",
    "build_raw_manifest",
    "build_raw_matched_manifest",
    "build_raw_tool_for_operation",
    "compute_spec_hash",
    "fetch_remote_spec_text",
    "is_http_url",
    "load_raw_spec",
    "parse_openapi",
    "parse_spec_text",
    "resolve_refs",
    "validate_remote_url",
]
