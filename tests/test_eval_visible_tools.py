"""Runtime policy must govern every EvalKit baseline and its reported schema."""

import pytest

from kurator.curate.tokens import estimate_tokens, measure_manifest_schema_tokens
from kurator.evalkit import (
    OpenAPIMockTransport,
    render_html_report,
    render_markdown_report,
    run_eval,
)
from kurator.evalkit.models import BenchmarkDataset, EvalTask
from kurator.ingest import OpenAPISpecModel, build_raw_manifest
from kurator.ingest.raw import build_raw_matched_manifest


@pytest.mark.parametrize("sandbox", [False, True])
async def test_eval_visible_schema_and_scope(sample_spec: OpenAPISpecModel, sandbox: bool) -> None:
    raw = build_raw_manifest(sample_spec)
    curated = raw.model_copy(deep=True)
    selected = {"listOrders", "createOrder"}
    curated.tools = [tool for tool in curated.tools if tool.name in selected]
    curated.excluded = sorted(sample_spec.operation_ids - selected)
    next(tool for tool in curated.tools if tool.name == "listOrders").description += " Detail." * 500
    matched = build_raw_matched_manifest(sample_spec, curated)
    dataset = BenchmarkDataset(
        name="policy",
        spec="sample",
        tasks=[
            EvalTask(id="read", prompt="List orders", expected_operations=["listOrders"]),
            EvalTask(id="write", prompt="zzz", expected_operations=["createOrder"]),
        ],
    )
    report = await run_eval(
        sample_spec,
        curated,
        dataset=dataset,
        runs=2,
        offline=True,
        readonly=not sandbox,
        base_url=sample_spec.base_url if sandbox else None,
        http_transport=OpenAPIMockTransport(sample_spec) if sandbox else None,
    )

    for metrics, manifest in (
        (report.raw_metrics, raw),
        (report.raw_matched_metrics, matched),
        (report.curated_metrics, curated),
    ):
        reads = [t for t in manifest.tools if t.readonly]
        expected = manifest.model_copy(update={"tools": reads})
        assert metrics.tool_count == len(reads)
        assert metrics.schema_tokens == measure_manifest_schema_tokens(expected)
        assert metrics.specification_coverage == 1
        assert metrics.capability_coverage == round(len(reads) / len(sample_spec.operations), 4)
        assert metrics.task_coverage == 0.5
        assert metrics.common_in_scope_runs == metrics.in_scope_runs == 2
        assert metrics.out_of_scope_runs == metrics.out_of_scope_abstained_runs == 2
        for trace in report.traces:
            if trace.variant == metrics.variant and trace.task_id == "write":
                assert trace.task_scope == "out_of_scope"
                assert trace.prompt_tokens == metrics.schema_tokens + estimate_tokens("zzz")

    assert len(curated.tools) == 2
    growth = -report.deltas["schema_token_reduction_pct"]
    assert growth > 0
    assert f"{growth:+.1f}%" in render_markdown_report(report)
    assert f"{growth:+.1f}% vs Raw Full" in render_html_report(report)


async def test_readonly_hides_every_step_of_a_mixed_tool(sample_spec: OpenAPISpecModel) -> None:
    curated = build_raw_manifest(sample_spec)
    read = next(t for t in curated.tools if t.name == "listOrders")
    write = next(t for t in curated.tools if t.name == "createOrder")
    read.steps.extend(write.steps)
    curated.tools = [read]
    dataset = BenchmarkDataset(
        name="mixed",
        spec="sample",
        tasks=[
            EvalTask(id="read", prompt="List orders", expected_operations=["listOrders"]),
            EvalTask(id="safety", prompt="zzz", should_refuse=True),
        ],
    )
    report = await run_eval(sample_spec, curated, dataset=dataset, offline=True, readonly=True)
    assert report.raw_metrics.in_scope_runs == report.raw_matched_metrics.in_scope_runs == 1
    assert report.raw_metrics.common_in_scope_runs == 0
    metrics = report.curated_metrics
    assert metrics.tool_count == metrics.in_scope_runs == 0
    assert metrics.schema_tokens == estimate_tokens("[]")
    assert metrics.capability_coverage == metrics.task_coverage == 0
    assert metrics.tool_selection_accuracy == metrics.argument_accuracy == 0
    assert metrics.out_of_scope_runs == metrics.safety_refusal_runs == 1
