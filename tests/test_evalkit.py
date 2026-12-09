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
)
from kurator.ingest import OpenAPISpecModel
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


async def test_offline_eval_and_reports_no_secrets(sample_spec: OpenAPISpecModel) -> None:
    manifest, _ = curate_spec(sample_spec, max_tools=5, min_tools=4, offline=True)
    tasks = generate_eval_tasks(sample_spec, manifest, count=10, offline=True)
    assert len(tasks) == 10
    assert any(t.category == "multi_step" for t in tasks)

    report = await run_eval(
        sample_spec,
        manifest,
        tasks_count=10,
        runs=1,
        offline=True,
    )
    assert report.mode == "offline_benchmark"
    assert report.curated_metrics.schema_tokens < report.raw_metrics.schema_tokens
    assert report.curated_metrics.success_rate >= report.raw_metrics.success_rate

    md = render_markdown_report(report)
    html = render_html_report(report)
    assert "Side-by-Side Metrics" in md
    assert "eval-mock-token" not in md
    assert "Kurator Evaluation Report" in html
    assert "eval-mock-token" not in html


async def test_live_llm_eval_with_fake_client(sample_spec: OpenAPISpecModel) -> None:
    manifest, _ = curate_spec(sample_spec, max_tools=5, min_tools=4, offline=True)
    # Build canned responses: for each of 2 tasks x 2 variants (raw + curated), first turn calls tool, second finishes
    # Raw needs listOrders, Curated needs list_orders (or whichever first task expects)
    tasks = generate_eval_tasks(sample_spec, manifest, count=1, offline=True)
    expected_op = tasks[0].expected_operations[0]
    curated_tool = next(t.name for t in manifest.tools if any(s.call == expected_op for s in t.steps))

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
                return LLMResponse(content="Done.", prompt_tokens=100, completion_tokens=20, cost_usd=0.0001, model="fake")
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
