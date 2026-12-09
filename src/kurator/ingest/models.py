"""Data models for normalized OpenAPI 3.x specifications."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
MUTATING_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class ParameterLocation(StrEnum):
    """Supported OpenAPI parameter locations."""

    PATH = "path"
    QUERY = "query"
    HEADER = "header"
    COOKIE = "cookie"


class ParameterSpec(BaseModel):
    """Normalized OpenAPI operation parameter."""

    name: str
    location: ParameterLocation
    required: bool = False
    description: str = ""
    schema_def: dict[str, Any] = Field(default_factory=dict)
    example: Any = None


class OperationSpec(BaseModel):
    """Normalized OpenAPI operation."""

    operation_id: str
    auto_generated_id: bool = False
    method: HttpMethod
    path: str
    summary: str = ""
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    parameters: list[ParameterSpec] = Field(default_factory=list)
    request_body_schema: dict[str, Any] | None = None
    request_body_required: bool = False
    request_body_example: Any = None
    response_schema: dict[str, Any] | None = None
    response_example: Any = None
    deprecated: bool = False

    @property
    def is_mutating(self) -> bool:
        """Return True if the HTTP method modifies state."""
        return self.method in MUTATING_METHODS


class SpecQualityReport(BaseModel):
    """Quality diagnostics for an ingested OpenAPI specification."""

    total_operations: int = 0
    missing_operation_ids: list[str] = Field(default_factory=list)
    missing_descriptions: list[str] = Field(default_factory=list)
    mutating_operations: int = 0
    readonly_operations: int = 0
    tags: dict[str, int] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class OpenAPISpecModel(BaseModel):
    """Normalized OpenAPI 3.0 / 3.1 specification."""

    title: str
    version: str = "1.0.0"
    openapi_version: str
    description: str = ""
    base_url: str = "https://api.example.com"
    spec_source: str = ""
    spec_hash: str = ""
    operations: list[OperationSpec] = Field(default_factory=list)
    security_schemes: dict[str, Any] = Field(default_factory=dict)
    quality: SpecQualityReport = Field(default_factory=SpecQualityReport)

    @property
    def operation_ids(self) -> set[str]:
        """Set of all operationIds in the specification."""
        return {op.operation_id for op in self.operations}

    def get_operation(self, operation_id: str) -> OperationSpec | None:
        """Look up an operation by its operationId."""
        for op in self.operations:
            if op.operation_id == operation_id:
                return op
        return None
