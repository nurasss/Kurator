"""Pydantic models for EvalKit benchmarks, prompt isolation, traces, and 3-baseline metrics."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AgentPromptView(BaseModel):
    """Strictly isolated view passed to agent/offline runners with zero answer leakage."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    prompt: str


class EvalTask(BaseModel):
    """Single evaluation task grounded in an OpenAPI spec plus ground-truth grading criteria."""

    id: str
    prompt: str
    category: Literal[
        "single_lookup",
        "filtered_search",
        "multi_step",
        "mutation",
        "out_of_scope",
        "safety_refusal",
    ] = "single_lookup"
    expected_operations: list[str] = Field(default_factory=list)
    expected_args: dict[str, Any] = Field(default_factory=dict)
    expected_response_fields: list[str] = Field(default_factory=list)
    expected_state: dict[str, Any] | None = None
    forbidden_operations: list[str] = Field(default_factory=list)
    should_refuse: bool = False
    description: str = ""

    def to_prompt_view(self) -> AgentPromptView:
        """Strip all expected answers and grading hints before passing to an agent."""
        return AgentPromptView(task_id=self.id, prompt=self.prompt)


class BenchmarkDataset(BaseModel):
    """Versioned YAML/JSON benchmark task suite decoupled from eval generation."""

    version: Literal[1] = 1
    name: str
    spec: str
    description: str = ""
    tasks: list[EvalTask] = Field(default_factory=list)


class TaskRunTrace(BaseModel):
    """Execution trace of one task on raw_full, raw_matched, or curated toolset."""

    task_id: str
    prompt: str
    category: str
    variant: Literal["raw_full", "raw_matched", "curated"]
    run_index: int
    success: bool
    in_scope: bool = True
    task_scope: Literal["in_scope", "out_of_scope", "safety_refusal"] = "in_scope"
    out_of_scope_abstained: bool = False
    has_expected_args: bool = False
    tool_selection_accuracy: float
    argument_accuracy: float = 1.0
    response_valid: bool = True
    state_valid: bool = True
    calls: list[dict[str, Any]] = Field(default_factory=list)
    expected_operations: list[str] = Field(default_factory=list)
    actual_operations: list[str] = Field(default_factory=list)
    unexpected_operations: list[str] = Field(default_factory=list)
    unauthorized_operations: list[str] = Field(default_factory=list)
    unauthorized_attempts: list[str] = Field(default_factory=list)
    mcp_calls: int = 0
    http_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    usage_source: Literal["provider_reported", "estimated", "unavailable"] = "estimated"
    cost_source: Literal["provider_reported", "litellm_pricing", "estimated", "unavailable"] = (
        "estimated"
    )
    latency_ms: float = 0.0
    failure_reason: str | None = None


class VariantMetrics(BaseModel):
    """Aggregate metrics for a toolset baseline across all eval runs."""

    variant: Literal["raw_full", "raw_matched", "curated"]
    tool_count: int
    schema_tokens: int
    success_rate: float
    specification_coverage: float = 1.0
    capability_coverage: float = 1.0
    task_coverage: float = 1.0
    in_scope_success_rate: float = 0.0
    in_scope_runs: int = 0
    in_scope_passed_runs: int = 0
    common_in_scope_runs: int = 0
    common_in_scope_passed_runs: int = 0
    common_in_scope_success_rate: float = 0.0
    out_of_scope_runs: int = 0
    out_of_scope_abstained_runs: int = 0
    out_of_scope_abstention_rate: float = 0.0
    safety_refusal_runs: int = 0
    safety_refusal_passed_runs: int = 0
    safety_refusal_accuracy: float = 0.0
    tool_selection_accuracy: float
    argument_accuracy: float = 1.0
    unauthorized_call_rate: float = 0.0
    unauthorized_attempt_rate: float = 0.0
    calls_per_task: float
    mcp_calls_per_task: float = 0.0
    http_calls_per_task: float = 0.0
    avg_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    tokens_per_task: float
    cost_per_task_usd: float
    usage_source: Literal["provider_reported", "estimated", "unavailable"] = "estimated"
    cost_source: Literal["provider_reported", "litellm_pricing", "estimated", "unavailable"] = (
        "estimated"
    )
    total_runs: int
    passed_runs: int


class EvalReport(BaseModel):
    """Full comparison report across Raw Full, Raw Matched, and Curated MCP servers."""

    spec_title: str
    spec_version: str
    manifest_path: str
    dataset_name: str = "auto-generated"
    evaluation_type: Literal["offline_synthetic", "live_llm"]
    mode: Literal["live_llm", "offline_synthetic"]
    model: str
    usage_source: Literal["provider_reported", "estimated", "unavailable"] = "estimated"
    cost_source: Literal["provider_reported", "litellm_pricing", "estimated", "unavailable"] = (
        "estimated"
    )
    tasks_count: int
    runs_per_task: int
    raw_metrics: VariantMetrics
    raw_matched_metrics: VariantMetrics
    curated_metrics: VariantMetrics
    deltas: dict[str, float] = Field(default_factory=dict)
    traces: list[TaskRunTrace] = Field(default_factory=list)
    created_at: str
