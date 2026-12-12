"""Pydantic request and response schemas for Kurator Web Studio API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class IngestRequest(BaseModel):
    """Ingest an OpenAPI spec from inline text or remote URL."""

    content: str | None = None
    url: str | None = None
    source_name: str = "openapi.yaml"


class CurateRequest(BaseModel):
    """Curate an OpenAPI spec into 5-10 MCP tools or raw 1:1 baseline."""

    spec_content: str
    source_name: str = "openapi.yaml"
    max_tools: int = Field(default=8, ge=1, le=20)
    mode: Literal["heuristic", "raw", "llm"] = "heuristic"
    model: str | None = None


class ProjectRequest(BaseModel):
    """A manifest and the active OpenAPI document, both supplied inline."""

    spec_content: str
    manifest_yaml: str


class ValidateRequest(ProjectRequest):
    """Validate tools.yaml against an OpenAPI spec."""

    strict: bool = False


class SyncRequest(BaseModel):
    """Diff and optionally apply non-destructive sync against updated OpenAPI spec."""

    old_spec_content: str | None = None
    new_spec_content: str
    manifest_yaml: str
    apply: bool = False


class PlaygroundCallRequest(BaseModel):
    """Execute a manifest tool against the built-in OpenAPI Mock transport."""

    spec_content: str
    manifest_yaml: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    readonly: bool = True
    max_response_bytes: int = 32768


class EvalRequest(BaseModel):
    """Run Raw vs Curated evaluation benchmark."""

    spec_content: str
    manifest_yaml: str
    tasks_count: int = Field(default=30, ge=3, le=100)
    runs: int = Field(default=1, ge=1, le=5)
    mode: Literal["offline", "llm"] = "offline"
    model: str | None = None
    readonly: bool = False


class ExportRequest(BaseModel):
    """Generate client integration configs (Claude Desktop, Cursor, Docker, CI)."""

    manifest_yaml: str
    server_slug: str = "kurator-api"
    manifest_path: str = "./tools.yaml"
    readonly: bool = True
    port: int = 8080
