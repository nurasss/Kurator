"""Tests for EvalKit mock server, task generation, offline & live eval, and reports."""

from __future__ import annotations

import json

import httpx

from kurator.curate import curate_spec
from kurator.evalkit import (
    OpenAPIMockTransport,
    generate_eval_tasks,
    render_html_report,
    render_markdown_report,
    run_eval,
    score_tool_against_prompt,
)
from kurator.ingest import OpenAPISpecModel, build_raw_manifest
from tests.conftest import FakeLLMClient


async def test_mock_transport_stateful_post_get_and_base_prefix(
    sample_spec: OpenAPISpecModel,
) -> None:
    transport = OpenAPIMockTransport(sample_spec)
    async with httpx.AsyncClient(base_url=sample_spec.base_url, transport=transport) as client:
        # POST /v1/orders -> base_path /v1 stripped automatically
        r_post = await client.post("/orders", json={"customer_id": "c-7", "total": 5000})
        assert r_post.status_code == 201
        created_id = r_post.json()["id"]

        r_get = await client.get(f"/orders/{created_id}")
        assert r_get.status_code == 200
        assert r_get.json()["id"] == created_id

        r_404 = await client.get("/nonexistent-route")
        assert r_404.status_code == 404


async def test_offline_eval_deterministic_and_variant_agnostic_scoring(
    sample_spec: OpenAPISpecModel,
) -> None:
    manifest, _ = curate_spec(sample_spec, max_tools=5, min_tools=4, offline=True)
    raw_manifest = build_raw_manifest(sample_spec)

    # Identical scoring function for raw & curated regardless of pool size
    prompt_tokens = {"list", "orders", "status"}
    raw_list_tool = next(t for t in raw_manifest.tools if t.name == "listOrders")
    curated_list_tool = raw_list_tool.model_copy(deep=True)
    assert score_tool_against_prompt(raw_list_tool, prompt_tokens) == score_tool_against_prompt(
        curated_list_tool, prompt_tokens
    )

    tasks = generate_eval_tasks(sample_spec, manifest, count=10, offline=True)
    assert len(tasks) == 10
    assert any(t.category == "multi_step" for t in tasks)

    report_1 = await run_eval(sample_spec, manifest, tasks_count=10, runs=1, offline=True)
    report_2 = await run_eval(sample_spec, manifest, tasks_count=10, runs=1, offline=True)

    assert report_1.mode == "offline_benchmark"
    assert report_1.curated_metrics == report_2.curated_metrics
    assert report_1.raw_metrics == report_2.raw_metrics
    assert report_1.deltas == report_2.deltas
    assert [
        (t.task_id, t.variant, t.success, t.expected_operations, t.actual_operations)
        for t in report_1.traces
    ] == [
        (t.task_id, t.variant, t.success, t.expected_operations, t.actual_operations)
        for t in report_2.traces
    ]

    assert report_1.curated_metrics.schema_tokens < report_1.raw_metrics.schema_tokens

    md = render_markdown_report(report_1)
    html = render_html_report(report_1)
    assert "Side-by-Side Metrics" in md
    assert "eval-mock-token" not in md
    assert "Kurator Evaluation Report" in html
    assert "eval-mock-token" not in html


async def test_sandbox_base_url_blocks_writes_unless_allow_writes(
    sample_spec: OpenAPISpecModel,
) -> None:
    manifest, _ = curate_spec(sample_spec, max_tools=6, min_tools=5, offline=True)
    mutating_methods: list[str] = []

    class RecordingTransport(httpx.AsyncBaseTransport):
        def __init__(self) -> None:
            self.inner = OpenAPIMockTransport(sample_spec)

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                mutating_methods.append(request.method)
            return await self.inner.handle_async_request(request)

    # Without allow_writes=True, base_url enforces readonly=True and blocks mutations!
    await run_eval(
        sample_spec,
        manifest,
        tasks_count=8,
        runs=1,
        offline=True,
        base_url="https://sandbox.example.com/v1",
        http_transport=RecordingTransport(),
    )
    assert mutating_methods == []

    # With allow_writes=True, mutating tool calls are allowed against sandbox
    await run_eval(
        sample_spec,
        manifest,
        tasks_count=8,
        runs=1,
        offline=True,
        base_url="https://sandbox.example.com/v1",
        allow_writes=True,
        http_transport=RecordingTransport(),
    )
    assert len(mutating_methods) >= 1


async def test_live_llm_eval_with_fake_client(sample_spec: OpenAPISpecModel) -> None:
    manifest, _ = curate_spec(sample_spec, max_tools=5, min_tools=4, offline=True)
    # Build canned responses: for each of 2 tasks x 2 variants (raw + curated), first turn calls tool, second finishes
    # Raw needs listOrders, Curated needs list_orders (or whichever first task expects)
    tasks = generate_eval_tasks(sample_spec, manifest, count=1, offline=True)
    expected_op = tasks[0].expected_operations[0]
    curated_tool = next(
        t.name for t in manifest.tools if any(s.call == expected_op for s in t.steps)
    )

    responses = [
        # Raw turn 1: call expected_op directly, turn 2: done
        json.dumps([]),  # unused placeholder; FakeLLMClient returns content unless overridden
    ]
    _ = responses

    class ToolCallingFakeLLM(FakeLLMClient):
        def complete(self, messages, *, tools=None, response_format=None):  # type: ignore[override]
            from kurator.curate.llm import LLMResponse

            has_tool_reply = any(m.get("role") == "tool" for m in messages)
            if has_tool_reply:
                return LLMResponse(
                    content="Done.",
                    prompt_tokens=100,
                    completion_tokens=20,
                    cost_usd=0.0001,
                    model="fake",
                )
            tool_names = [t["function"]["name"] for t in (tools or [])]
            chosen = curated_tool if curated_tool in tool_names else expected_op
            # Supply minimal required args if needed
            args = {"order_id": "ord-1", "customer_id": "c1", "total": 100}
            return LLMResponse(
                content="",
                tool_calls=[{"id": "tc_1", "name": chosen, "arguments": json.dumps(args)}],
                prompt_tokens=180,
                completion_tokens=40,
                cost_usd=0.0002,
                model="fake",
            )

    report = await run_eval(
        sample_spec,
        manifest,
        tasks_count=1,
        runs=1,
        offline=False,
        llm_client=ToolCallingFakeLLM(),
    )
    assert report.mode == "live_llm"
    assert report.curated_metrics.total_runs == 1
