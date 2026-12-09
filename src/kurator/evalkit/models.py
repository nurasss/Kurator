"""Pydantic models for EvalKit tasks, traces, metrics, and reports."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class EvalTask(BaseModel):
    """Single natural-language evaluation task grounded in an OpenAPI spec."""

    id: str
    prompt: str
    category: Literal["single_lookup", "filtered_search", "multi_step", "mutation"] = (
        "single_lookup"
    )
    expected_operations: list[str] = Field(default_factory=list)
    expected_args: dict[str, Any] = Field(default_factory=dict)
    description: str = ""


class TaskRunTrace(BaseModel):
    """Execution trace of one task on either raw or curated toolset."""

    task_id: str
    prompt: str
    category: str
    variant: Literal["raw", "curated"]
    run_index: int
    success: bool
    tool_selection_accuracy: float
    calls: list[dict[str, Any]] = Field(default_factory=list)
    expected_operations: list[str] = Field(default_factory=list)
    actual_operations: list[str] = Field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    failure_reason: str | None = None


class VariantMetrics(BaseModel):
    """Aggregate metrics for raw or curated toolset across all eval runs."""

    variant: Literal["raw", "curated"]
    tool_count: int
    schema_tokens: int
    success_rate: float
    tool_selection_accuracy: float
    calls_per_task: float
    tokens_per_task: float
    cost_per_task_usd: float
    total_runs: int
    passed_runs: int


class EvalReport(BaseModel):
    """Full comparison report between raw and curated MCP servers."""

    spec_title: str
    spec_version: str
    manifest_path: str
    mode: Literal["live_llm", "offline_benchmark"]
    model: str
    tasks_count: int
    runs_per_task: int
    raw_metrics: VariantMetrics
    curated_metrics: VariantMetrics
    deltas: dict[str, float] = Field(default_factory=dict)
    traces: list[TaskRunTrace] = Field(default_factory=list)
    created_at: str
