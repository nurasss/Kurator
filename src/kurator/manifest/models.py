"""Pydantic models for the Kurator tools.yaml manifest."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from kurator.ingest.models import OpenAPISpecModel

VALID_INPUT_TYPES = ("string", "integer", "number", "boolean", "array", "object")


class SourceConfig(BaseModel):
    """Source specification reference stored in tools.yaml."""

    model_config = ConfigDict(extra="forbid")

    spec: str
    spec_hash: str
    base_url: str


class AuthConfig(BaseModel):
    """API authentication metadata (never stores raw secret values)."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    type: Literal["none", "bearer", "api_key"] = "none"
    env: str | None = None
    location: Literal["header", "query"] = Field(default="header", alias="in")
    name: str = "X-API-Key"
    prefix: str = "Bearer"


class ToolInputSpec(BaseModel):
    """Single input parameter definition for an MCP tool."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["string", "integer", "number", "boolean", "array", "object"] = "string"
    required: bool = False
    description: str = ""
    enum: list[Any] | None = None
    default: Any = None
    items: dict[str, Any] | None = None
    properties: dict[str, Any] | None = None
    minimum: float | None = None
    maximum: float | None = None

    def to_json_schema_property(self) -> dict[str, Any]:
        """Convert this input spec into a JSON Schema property dictionary."""
        prop: dict[str, Any] = {"type": self.type}
        if self.description:
            prop["description"] = self.description
        if self.enum is not None:
            prop["enum"] = list(self.enum)
        if self.default is not None:
            prop["default"] = self.default
        if self.items is not None and self.type == "array":
            prop["items"] = dict(self.items)
        if self.properties is not None and self.type == "object":
            prop["properties"] = dict(self.properties)
        if self.minimum is not None:
            prop["minimum"] = self.minimum
        if self.maximum is not None:
            prop["maximum"] = self.maximum
        return prop


class ToolStep(BaseModel):
    """Single HTTP API step inside a curated tool pipeline."""

    model_config = ConfigDict(extra="forbid")

    call: str
    map: dict[str, Any] = Field(default_factory=dict)
    save_as: str | None = None


class OutputConfig(BaseModel):
    """Output projection and size configuration."""

    model_config = ConfigDict(extra="forbid")

    pick: list[str] | None = None
    max_bytes: int | None = None


class ToolSpec(BaseModel):
    """Curated or raw MCP tool definition."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    inputs: dict[str, ToolInputSpec] = Field(default_factory=dict)
    steps: list[ToolStep] = Field(default_factory=list)
    output: OutputConfig | None = None
    readonly: bool | None = None
    manual: bool = False

    def to_input_json_schema(self) -> dict[str, Any]:
        """Build a JSON Schema Draft 2020-12 inputSchema object for MCP."""
        properties: dict[str, Any] = {}
        required: list[str] = []
        for field_name, spec in self.inputs.items():
            properties[field_name] = spec.to_json_schema_property()
            if spec.required:
                required.append(field_name)
        schema: dict[str, Any] = {
            "type": "object",
            "properties": properties,
            "additionalProperties": False,
        }
        if required:
            schema["required"] = required
        return schema


class Manifest(BaseModel):
    """Root tools.yaml manifest structure."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    source: SourceConfig
    auth: AuthConfig = Field(default_factory=AuthConfig)
    tools: list[ToolSpec] = Field(default_factory=list)
    excluded: list[str] = Field(default_factory=list)
    operation_aliases: dict[str, str] = Field(default_factory=dict)

    def referenced_operation_ids(self) -> set[str]:
        """Return all OpenAPI operationIds called across all tools."""
        return {step.call for tool in self.tools for step in tool.steps}

    def compute_effective_readonly(self, tool: ToolSpec, spec: OpenAPISpecModel) -> bool:
        """Compute effective read-only status from HTTP methods and manual tightening."""
        if tool.readonly is False:
            return False
        for step in tool.steps:
            op = spec.get_operation(step.call)
            if op is None or op.is_mutating:
                return False
        return True
