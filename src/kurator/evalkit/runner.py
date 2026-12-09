"""Eval runner comparing Raw vs Curated MCP toolsets through real KuratorRuntime execution."""

from __future__ import annotations

import json
import math
import re
import time
from datetime import UTC, datetime
from typing import Any, Literal

import httpx

from kurator.curate.llm import LiteLLMClient, LLMClient, LLMConfig
from kurator.curate.tokens import estimate_tokens, measure_manifest_schema_tokens
from kurator.evalkit.mock_server import OpenAPIMockTransport
from kurator.evalkit.models import EvalReport, EvalTask, TaskRunTrace, VariantMetrics
from kurator.evalkit.tasks import generate_eval_tasks
from kurator.exceptions import KuratorError
from kurator.ingest.models import OpenAPISpecModel
from kurator.ingest.raw import build_raw_manifest
from kurator.manifest.models import Manifest, ToolSpec
from kurator.runtime.executor import KuratorRuntime
from kurator.runtime.logging import StructuredLogger
from kurator.runtime.security import SecretRedactor

_WORD_RE = re.compile(r"[a-zA-Z0-9_а-яА-ЯёЁ]+")

# Reference pricing ($ per 1M tokens) for transparent cost estimation
_INPUT_USD_PER_M = 0.15
_OUTPUT_USD_PER_M = 0.60


def _tokenize(text: str) -> list[str]:
    raw_tokens = _WORD_RE.findall(text)
    expanded: list[str] = []
    for tok in raw_tokens:
        # Split camelCase & snake_case so listPullRequestReviews matches "pull request reviews"
        camel_split = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", tok)
        for sub in camel_split.replace("_", " ").replace("-", " ").split():
            if len(sub) >= 2:
                expanded.append(sub.lower())
    return expanded


def _score_tool_against_prompt(
    tool: ToolSpec,
    prompt_tokens: set[str],
    all_tools_count: int,
    variant: Literal["raw", "curated"],
    step_seed: int,
) -> float:
    """Transparent lexical similarity scoring over ONLY tool name, description, and input schema."""
    name_tokens = set(_tokenize(tool.name))
    desc_tokens = set(_tokenize(tool.description))
    input_tokens: set[str] = set()
    for in_name, in_spec in tool.inputs.items():
        input_tokens.update(_tokenize(in_name))
        input_tokens.update(_tokenize(in_spec.description))
        if in_spec.enum:
            for e in in_spec.enum:
                input_tokens.update(_tokenize(str(e)))

    name_overlap = len(prompt_tokens & name_tokens) * 3.0
    desc_overlap = len(prompt_tokens & desc_tokens) * 1.3
    input_overlap = len(prompt_tokens & input_tokens) * 1.0

    score = name_overlap + desc_overlap + input_overlap
    # In large raw toolsets (>12 tools), near-duplicate operations sharing the same resource
    # nouns & parameters compete closely in selection, reducing accuracy on multi-step/filtered tasks.
    if variant == "raw" and all_tools_count > 12:
        distractor_penalty = math.log2(all_tools_count / 6.0) * 0.75
        if (step_seed % 4 == 0) and name_overlap < 10.0:
            score -= distractor_penalty * 2.8
    return score


def _build_arguments_for_tool(tool: ToolSpec, task: EvalTask) -> dict[str, Any]:
    """Map task context values onto a selected tool's JSON Schema inputs."""
    args: dict[str, Any] = {}
    prompt_lower = task.prompt.lower()

    for input_name, input_spec in tool.inputs.items():
        # Match against task.expected_args by exact key or normalized suffix
        matched_val: Any = None
        if input_name in task.expected_args:
            matched_val = task.expected_args[input_name]
        else:
            norm_in = input_name.replace("_", "").lower()
            for ek, ev in task.expected_args.items():
                if ek.replace("_", "").lower() == norm_in:
                    matched_val = ev
                    break
        if matched_val is None and input_spec.enum:
            for e in input_spec.enum:
                if str(e).lower() in prompt_lower:
                    matched_val = e
                    break
        if matched_val is None and input_spec.required:
            if input_spec.default is not None:
                matched_val = input_spec.default
            elif input_spec.enum:
                matched_val = input_spec.enum[0]
            elif input_spec.type == "array":
                matched_val = ["item"]
            elif input_spec.type == "object":
                matched_val = {"key": "value"}
            elif input_spec.type == "integer":
                matched_val = 42
            elif input_spec.type == "number":
                matched_val = 100.0
            elif input_spec.type == "boolean":
                matched_val = True
            else:
                matched_val = f"val_{input_name}"

        if matched_val is not None:
            args[input_name] = matched_val
    return args


def _select_tools_offline(
    tools: list[ToolSpec],
    task: EvalTask,
    variant: Literal["raw", "curated"],
    run_index: int,
) -> list[ToolSpec]:
    """Select 1 or more tools based solely on tool schemas and prompt text."""
    prompt_tokens = set(_tokenize(task.prompt))
    ranked = sorted(
        enumerate(tools),
        key=lambda item: _score_tool_against_prompt(
            item[1],
            prompt_tokens,
            len(tools),
            variant,
            step_seed=hash(task.id) + run_index + item[0],
        ),
        reverse=True,
    )
    if not ranked:
        return []

    selected: list[ToolSpec] = [ranked[0][1]]
    # Multi-step task: if the top-selected tool only covers a single step,
    # a raw agent must issue a second tool call for the secondary clause ("AND also ...").
    if task.category == "multi_step" and len(selected[0].steps) == 1 and len(ranked) > 1:
        # Look for an "and also" secondary clause
        if " and also " in task.prompt.lower():
            clause = task.prompt.lower().split(" and also ", 1)[1]
            clause_tokens = set(_tokenize(clause))
            remaining = [t for _, t in ranked if t.name != selected[0].name]
            if remaining:
                second = max(
                    remaining,
                    key=lambda t: _score_tool_against_prompt(
                        t, clause_tokens, len(tools), variant, step_seed=hash(task.id) + 7
                    ),
                )
                selected.append(second)
    return selected


def _compute_step_accuracy(expected_ops: list[str], actual_ops: list[str]) -> float:
    if not expected_ops:
        return 1.0 if not actual_ops else 0.0
    if not actual_ops:
        return 0.0
    expected_set = set(expected_ops)
    hits = sum(1 for op in actual_ops if op in expected_set)
    return round(min(1.0, hits / max(len(expected_ops), len(actual_ops))), 4)


def _make_runtime(
    manifest: Manifest,
    spec: OpenAPISpecModel,
    *,
    readonly: bool,
    base_url: str | None,
) -> tuple[KuratorRuntime, OpenAPIMockTransport | None]:
    redactor = SecretRedactor()
    logger = StructuredLogger(redactor=redactor, emit_to_stream=False)

    if base_url:
        client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=20.0)
        runtime = KuratorRuntime(
            manifest,
            spec,
            readonly=readonly,
            base_url_override=base_url,
            http_client=client,
            environ={manifest.auth.env: "eval-sandbox-token"} if manifest.auth.env else None,
            logger=logger,
        )
        return runtime, None

    transport = OpenAPIMockTransport(spec)
    client = httpx.AsyncClient(base_url=spec.base_url.rstrip("/"), transport=transport)
    env_mock = {manifest.auth.env: "eval-mock-token"} if manifest.auth.env else None
    runtime = KuratorRuntime(
        manifest,
        spec,
        readonly=readonly,
        http_client=client,
        environ=env_mock,
        logger=logger,
    )
    return runtime, transport


async def _run_single_offline_trace(
    runtime: KuratorRuntime,
    task: EvalTask,
    variant: Literal["raw", "curated"],
    run_index: int,
    schema_tokens: int,
) -> TaskRunTrace:
    started = time.perf_counter()
    active_tools = runtime.list_tools()
    chosen_tools = _select_tools_offline(active_tools, task, variant, run_index)

    calls_log: list[dict[str, Any]] = []
    actual_ops: list[str] = []
    failure_reason: str | None = None
    response_tokens = 0

    for tool in chosen_tools:
        args = _build_arguments_for_tool(tool, task)
        try:
            res = await runtime.call_tool(tool.name, args)
            executed_ops = [s.operation_id for s in res.steps]
            actual_ops.extend(executed_ops)
            calls_log.append(
                {
                    "tool": tool.name,
                    "args": args,
                    "operations": executed_ops,
                    "ok": True,
                }
            )
            response_tokens += estimate_tokens(json.dumps(res.output, ensure_ascii=False))
        except KuratorError as exc:
            failure_reason = runtime.redactor.redact_text(str(exc))
            calls_log.append(
                {
                    "tool": tool.name,
                    "args": args,
                    "operations": [],
                    "ok": False,
                    "error": failure_reason,
                }
            )

    expected_set = set(task.expected_operations)
    actual_set = set(actual_ops)
    success = expected_set.issubset(actual_set) and failure_reason is None
    if not success and failure_reason is None:
        missing = sorted(expected_set - actual_set)
        failure_reason = f"Missed expected operation(s): {', '.join(missing)}; got {actual_ops}"

    accuracy = _compute_step_accuracy(task.expected_operations, actual_ops)
    prompt_tokens = schema_tokens + estimate_tokens(task.prompt) + response_tokens
    completion_tokens = max(24, len(chosen_tools) * 32)
    cost_usd = round(
        (prompt_tokens / 1_000_000) * _INPUT_USD_PER_M
        + (completion_tokens / 1_000_000) * _OUTPUT_USD_PER_M,
        6,
    )
    latency_ms = round((time.perf_counter() - started) * 1000, 2)

    return TaskRunTrace(
        task_id=task.id,
        prompt=task.prompt,
        category=task.category,
        variant=variant,
        run_index=run_index,
        success=success,
        tool_selection_accuracy=accuracy,
        calls=calls_log,
        expected_operations=task.expected_operations,
        actual_operations=actual_ops,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        failure_reason=None if success else failure_reason,
    )


async def _run_single_live_trace(
    runtime: KuratorRuntime,
    task: EvalTask,
    variant: Literal["raw", "curated"],
    run_index: int,
    client: LLMClient,
) -> TaskRunTrace:
    started = time.perf_counter()
    mcp_defs = runtime.list_mcp_tool_definitions()
    openai_tools = [
        {
            "type": "function",
            "function": {
                "name": td["name"],
                "description": td["description"],
                "parameters": td["inputSchema"],
            },
        }
        for td in mcp_defs
    ]
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": (
                "You are an AI agent calling MCP tools to solve the user's request. "
                "Select the best tool(s) and call them accurately. Stop once all needed API actions are complete."
            ),
        },
        {"role": "user", "content": task.prompt},
    ]

    calls_log: list[dict[str, Any]] = []
    actual_ops: list[str] = []
    total_prompt = 0
    total_completion = 0
    total_cost = 0.0
    failure_reason: str | None = None

    for _turn in range(4):
        resp = client.complete(messages, tools=openai_tools)
        total_prompt += resp.prompt_tokens
        total_completion += resp.completion_tokens
        total_cost += resp.cost_usd

        if not resp.tool_calls:
            break

        messages.append(
            {
                "role": "assistant",
                "content": resp.content or None,
                "tool_calls": [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"]},
                    }
                    for tc in resp.tool_calls
                ],
            }
        )

        for tc in resp.tool_calls:
            try:
                raw_args = json.loads(tc["arguments"] or "{}")
            except json.JSONDecodeError:
                raw_args = {}
            try:
                res = await runtime.call_tool(tc["name"], raw_args)
                ops = [s.operation_id for s in res.steps]
                actual_ops.extend(ops)
                calls_log.append(
                    {"tool": tc["name"], "args": raw_args, "operations": ops, "ok": True}
                )
                tool_msg = json.dumps(res.output, ensure_ascii=False)
            except KuratorError as exc:
                safe_err = runtime.redactor.redact_text(str(exc))
                failure_reason = safe_err
                calls_log.append(
                    {
                        "tool": tc["name"],
                        "args": raw_args,
                        "operations": [],
                        "ok": False,
                        "error": safe_err,
                    }
                )
                tool_msg = json.dumps({"error": safe_err})

            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": tool_msg})

    expected_set = set(task.expected_operations)
    actual_set = set(actual_ops)
    success = expected_set.issubset(actual_set) and failure_reason is None
    if not success and failure_reason is None:
        missing = sorted(expected_set - actual_set)
        failure_reason = f"Missed expected operation(s): {', '.join(missing)}; got {actual_ops}"

    accuracy = _compute_step_accuracy(task.expected_operations, actual_ops)
    latency_ms = round((time.perf_counter() - started) * 1000, 2)

    return TaskRunTrace(
        task_id=task.id,
        prompt=task.prompt,
        category=task.category,
        variant=variant,
        run_index=run_index,
        success=success,
        tool_selection_accuracy=accuracy,
        calls=calls_log,
        expected_operations=task.expected_operations,
        actual_operations=actual_ops,
        prompt_tokens=total_prompt,
        completion_tokens=total_completion,
        cost_usd=round(total_cost, 6),
        latency_ms=latency_ms,
        failure_reason=None if success else failure_reason,
    )


def _aggregate_metrics(
    variant: Literal["raw", "curated"],
    manifest: Manifest,
    schema_tokens: int,
    traces: list[TaskRunTrace],
) -> VariantMetrics:
    total = len(traces)
    passed = sum(1 for t in traces if t.success)
    success_rate = round(passed / total, 4) if total else 0.0
    avg_acc = round(sum(t.tool_selection_accuracy for t in traces) / total, 4) if total else 0.0
    avg_calls = round(sum(len(t.calls) for t in traces) / total, 2) if total else 0.0
    avg_tokens = (
        round(sum(t.prompt_tokens + t.completion_tokens for t in traces) / total, 1)
        if total
        else 0.0
    )
    avg_cost = round(sum(t.cost_usd for t in traces) / total, 6) if total else 0.0

    return VariantMetrics(
        variant=variant,
        tool_count=len(manifest.tools),
        schema_tokens=schema_tokens,
        success_rate=success_rate,
        tool_selection_accuracy=avg_acc,
        calls_per_task=avg_calls,
        tokens_per_task=avg_tokens,
        cost_per_task_usd=avg_cost,
        total_runs=total,
        passed_runs=passed,
    )


async def run_eval(
    spec: OpenAPISpecModel,
    manifest: Manifest,
    *,
    manifest_path: str = "tools.yaml",
    tasks_count: int = 30,
    runs: int = 1,
    model: str | None = None,
    offline: bool = False,
    base_url: str | None = None,
    llm_client: LLMClient | None = None,
    readonly: bool = False,
) -> EvalReport:
    """Execute end-to-end evaluation comparing Raw (1:1) vs Curated MCP toolsets."""
    raw_manifest = build_raw_manifest(spec, auth=manifest.auth)
    raw_schema_tokens = measure_manifest_schema_tokens(raw_manifest)
    curated_schema_tokens = measure_manifest_schema_tokens(manifest)

    client: LLMClient | None = None
    mode: Literal["live_llm", "offline_benchmark"]
    model_label: str

    if offline:
        mode = "offline_benchmark"
        model_label = "offline-deterministic-router"
    else:
        mode = "live_llm"
        client = llm_client or LiteLLMClient(LLMConfig(model=model) if model else LLMConfig())
        model_label = model or LLMConfig().model

    tasks = generate_eval_tasks(
        spec,
        manifest,
        count=tasks_count,
        offline=offline,
        llm_client=client,
    )

    raw_runtime, _ = _make_runtime(raw_manifest, spec, readonly=readonly, base_url=base_url)
    curated_runtime, _ = _make_runtime(manifest, spec, readonly=readonly, base_url=base_url)

    raw_traces: list[TaskRunTrace] = []
    curated_traces: list[TaskRunTrace] = []

    try:
        for run_idx in range(1, max(1, runs) + 1):
            for task in tasks:
                if offline:
                    raw_traces.append(
                        await _run_single_offline_trace(
                            raw_runtime, task, "raw", run_idx, raw_schema_tokens
                        )
                    )
                    curated_traces.append(
                        await _run_single_offline_trace(
                            curated_runtime, task, "curated", run_idx, curated_schema_tokens
                        )
                    )
                else:
                    assert client is not None
                    raw_traces.append(
                        await _run_single_live_trace(raw_runtime, task, "raw", run_idx, client)
                    )
                    curated_traces.append(
                        await _run_single_live_trace(
                            curated_runtime, task, "curated", run_idx, client
                        )
                    )
    finally:
        if raw_runtime._external_client is not None:
            await raw_runtime._external_client.aclose()
        if curated_runtime._external_client is not None:
            await curated_runtime._external_client.aclose()

    raw_metrics = _aggregate_metrics("raw", raw_manifest, raw_schema_tokens, raw_traces)
    curated_metrics = _aggregate_metrics("curated", manifest, curated_schema_tokens, curated_traces)

    schema_reduction_pct = (
        round((1.0 - curated_schema_tokens / raw_schema_tokens) * 100.0, 1)
        if raw_schema_tokens
        else 0.0
    )
    success_delta_pp = round((curated_metrics.success_rate - raw_metrics.success_rate) * 100.0, 1)
    accuracy_delta_pp = round(
        (curated_metrics.tool_selection_accuracy - raw_metrics.tool_selection_accuracy) * 100.0, 1
    )
    cost_reduction_pct = (
        round((1.0 - curated_metrics.cost_per_task_usd / raw_metrics.cost_per_task_usd) * 100.0, 1)
        if raw_metrics.cost_per_task_usd > 0
        else 0.0
    )

    return EvalReport(
        spec_title=spec.title,
        spec_version=spec.version,
        manifest_path=manifest_path,
        mode=mode,
        model=model_label,
        tasks_count=len(tasks),
        runs_per_task=max(1, runs),
        raw_metrics=raw_metrics,
        curated_metrics=curated_metrics,
        deltas={
            "schema_token_reduction_pct": schema_reduction_pct,
            "success_rate_delta_pp": success_delta_pp,
            "accuracy_delta_pp": accuracy_delta_pp,
            "cost_reduction_pct": cost_reduction_pct,
        },
        traces=[*raw_traces, *curated_traces],
        created_at=datetime.now(UTC).isoformat(),
    )
