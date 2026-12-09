"""OpenAPI ingest, $ref resolution, normalization, and raw 1:1 baseline generation."""

from kurator.ingest.loader import compute_spec_hash, is_http_url, load_raw_spec, parse_spec_text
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
from kurator.ingest.raw import build_raw_manifest, build_raw_tool_for_operation
from kurator.ingest.resolver import resolve_refs

__all__ = [
    "HttpMethod",
    "MUTATING_METHODS",
    "OpenAPISpecModel",
    "OperationSpec",
    "ParameterLocation",
    "ParameterSpec",
    "SpecQualityReport",
    "build_raw_manifest",
    "build_raw_tool_for_operation",
    "compute_spec_hash",
    "is_http_url",
    "load_raw_spec",
    "parse_openapi",
    "parse_spec_text",
    "resolve_refs",
]
