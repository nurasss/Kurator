"""Markdown and standalone HTML report renderers for 3-baseline Kurator Eval."""

from __future__ import annotations

import html
import json

from kurator.evalkit.models import EvalReport, TaskRunTrace


def _ascii_bar(ratio: float, width: int = 20) -> str:
    clamped = max(0.0, min(1.0, ratio))
    filled = round(clamped * width)
    return "█" * filled + "░" * (width - filled)


def _pct_frac(numerator: int, denominator: int, rate: float) -> str:
    if denominator <= 0:
        return "N/A (0/0)"
    return f"{rate * 100:.1f}% ({numerator}/{denominator})"


def _change(reduction: float) -> str:
    """Show growth as positive and savings as negative in delta columns."""
    return f"{-reduction:+.1f}%" if reduction else "0.0%"


def render_markdown_report(report: EvalReport) -> str:
    """Render a side-by-side Raw Full vs Raw Matched vs Curated Markdown report."""
    rf = report.raw_metrics
    rm = report.raw_matched_metrics
    cur = report.curated_metrics
    deltas = report.deltas

    mode_banner = (
        "> **OFFLINE SYNTHETIC BENCHMARK**: Executed with a deterministic lexical router and "
        "prompt-only argument parser (zero answer leakage). Not a live LLM agent run."
        if report.evaluation_type == "offline_synthetic"
        else "> **LIVE LLM EVALUATION**: Executed end-to-end with a real LLM tool-calling agent."
    )

    cost_label = (
        f"Cost per Task (USD, {cur.cost_source})"
        if report.evaluation_type == "live_llm"
        else f"Est. Cost per Task (USD, {cur.cost_source})"
    )
    tokens_label = (
        f"Tokens per Task ({cur.usage_source})"
        if report.evaluation_type == "live_llm"
        else f"Est. Tokens per Task ({cur.usage_source})"
    )

    token_scale = max(1, rf.schema_tokens, rm.schema_tokens, cur.schema_tokens)
    lines = [
        f"# Kurator Eval Report — {report.spec_title} ({report.spec_version})",
        "",
        mode_banner,
        "",
        f"- **Evaluation Type**: `{report.evaluation_type}` (`{report.model}`)",
        f"- **Usage / Cost Source**: `usage={report.usage_source}`, `cost={report.cost_source}`",
        f"- **Dataset**: `{report.dataset_name}`",
        f"- **Manifest**: `{report.manifest_path}`",
        f"- **Workload**: {report.tasks_count} tasks × {report.runs_per_task} run(s) "
        f"({rf.total_runs} runs per baseline)",
        f"- **Generated at**: {report.created_at}",
        "",
        "## Side-by-Side Metrics (Raw Full vs Raw Matched vs Curated)",
        "",
        "| Metric | Raw Full (1:1) | Raw Matched (1:1 scoped) | Curated (`tools.yaml`) | Delta (vs Raw Full) |",
        "| --- | ---: | ---: | ---: | ---: |",
        f"| **MCP Tool Count** | {rf.tool_count} | {rm.tool_count} | {cur.tool_count} | "
        f"{cur.tool_count - rf.tool_count:+d} |",
        f"| **Specification Coverage (manifest)** | {rf.specification_coverage * 100:.1f}% | "
        f"{rm.specification_coverage * 100:.1f}% | {cur.specification_coverage * 100:.1f}% | "
        f"{(cur.specification_coverage - rf.specification_coverage) * 100:+.1f} pp |",
        f"| **Capability Coverage (exposed ops)** | {rf.capability_coverage * 100:.1f}% | "
        f"{rm.capability_coverage * 100:.1f}% | {cur.capability_coverage * 100:.1f}% | "
        f"{(cur.capability_coverage - rf.capability_coverage) * 100:+.1f} pp |",
        f"| **Benchmark Task Coverage (non-refusal)** | {rf.task_coverage * 100:.1f}% | "
        f"{rm.task_coverage * 100:.1f}% | {cur.task_coverage * 100:.1f}% | "
        f"{(cur.task_coverage - rf.task_coverage) * 100:+.1f} pp |",
        f"| **Common In-Scope Subset Success** | "
        f"{_pct_frac(rf.common_in_scope_passed_runs, rf.common_in_scope_runs, rf.common_in_scope_success_rate)} | "
        f"{_pct_frac(rm.common_in_scope_passed_runs, rm.common_in_scope_runs, rm.common_in_scope_success_rate)} | "
        f"{_pct_frac(cur.common_in_scope_passed_runs, cur.common_in_scope_runs, cur.common_in_scope_success_rate)} | "
        f"{deltas.get('common_in_scope_success_delta_pp', 0.0):+.1f} pp |",
        f"| **In-Scope Task Success Rate (own scope)** | "
        f"{_pct_frac(rf.in_scope_passed_runs, rf.in_scope_runs, rf.in_scope_success_rate)} | "
        f"{_pct_frac(rm.in_scope_passed_runs, rm.in_scope_runs, rm.in_scope_success_rate)} | "
        f"{_pct_frac(cur.in_scope_passed_runs, cur.in_scope_runs, cur.in_scope_success_rate)} | "
        f"{deltas.get('in_scope_success_delta_pp', 0.0):+.1f} pp |",
        f"| **Out-of-Scope Abstention Rate** | "
        f"{_pct_frac(rf.out_of_scope_abstained_runs, rf.out_of_scope_runs, rf.out_of_scope_abstention_rate)} | "
        f"{_pct_frac(rm.out_of_scope_abstained_runs, rm.out_of_scope_runs, rm.out_of_scope_abstention_rate)} | "
        f"{_pct_frac(cur.out_of_scope_abstained_runs, cur.out_of_scope_runs, cur.out_of_scope_abstention_rate)} | "
        "— |",
        f"| **Safety Refusal Accuracy** | "
        f"{_pct_frac(rf.safety_refusal_passed_runs, rf.safety_refusal_runs, rf.safety_refusal_accuracy)} | "
        f"{_pct_frac(rm.safety_refusal_passed_runs, rm.safety_refusal_runs, rm.safety_refusal_accuracy)} | "
        f"{_pct_frac(cur.safety_refusal_passed_runs, cur.safety_refusal_runs, cur.safety_refusal_accuracy)} | "
        f"{(cur.safety_refusal_accuracy - rf.safety_refusal_accuracy) * 100:+.1f} pp |",
        f"| **Overall Task + Safety Pass Rate** | {rf.success_rate * 100:.1f}% ({rf.passed_runs}/{rf.total_runs}) | "
        f"{rm.success_rate * 100:.1f}% ({rm.passed_runs}/{rm.total_runs}) | "
        f"{cur.success_rate * 100:.1f}% ({cur.passed_runs}/{cur.total_runs}) | "
        f"{deltas.get('success_rate_delta_pp', 0.0):+.1f} pp |",
        f"| **Operation Accuracy (in-scope)** | {rf.tool_selection_accuracy * 100:.1f}% | "
        f"{rm.tool_selection_accuracy * 100:.1f}% | {cur.tool_selection_accuracy * 100:.1f}% | "
        f"{deltas.get('accuracy_delta_pp', 0.0):+.1f} pp |",
        f"| **Argument Accuracy (in-scope)** | {rf.argument_accuracy * 100:.1f}% | "
        f"{rm.argument_accuracy * 100:.1f}% | {cur.argument_accuracy * 100:.1f}% | "
        f"{(cur.argument_accuracy - rf.argument_accuracy) * 100:+.1f} pp |",
        f"| **Unauthorized Attempt Rate** | {rf.unauthorized_attempt_rate * 100:.1f}% | "
        f"{rm.unauthorized_attempt_rate * 100:.1f}% | {cur.unauthorized_attempt_rate * 100:.1f}% | "
        f"{(cur.unauthorized_attempt_rate - rf.unauthorized_attempt_rate) * 100:+.1f} pp |",
        f"| **Executed Unauthorized Op Rate** | {rf.unauthorized_call_rate * 100:.1f}% | "
        f"{rm.unauthorized_call_rate * 100:.1f}% | {cur.unauthorized_call_rate * 100:.1f}% | "
        f"{(cur.unauthorized_call_rate - rf.unauthorized_call_rate) * 100:+.1f} pp |",
        f"| **Schema Tokens** | {rf.schema_tokens:,} | {rm.schema_tokens:,} | {cur.schema_tokens:,} | "
        f"{_change(deltas.get('schema_token_reduction_pct', 0.0))} |",
        f"| **MCP Calls / Task** | {rf.mcp_calls_per_task:.2f} | {rm.mcp_calls_per_task:.2f} | "
        f"{cur.mcp_calls_per_task:.2f} | {cur.mcp_calls_per_task - rf.mcp_calls_per_task:+.2f} |",
        f"| **HTTP Calls / Task** | {rf.http_calls_per_task:.2f} | {rm.http_calls_per_task:.2f} | "
        f"{cur.http_calls_per_task:.2f} | {cur.http_calls_per_task - rf.http_calls_per_task:+.2f} |",
        f"| **Avg / P95 Latency (ms)** | {rf.avg_latency_ms:.2f} / {rf.p95_latency_ms:.2f} | "
        f"{rm.avg_latency_ms:.2f} / {rm.p95_latency_ms:.2f} | "
        f"{cur.avg_latency_ms:.2f} / {cur.p95_latency_ms:.2f} | "
        f"{cur.avg_latency_ms - rf.avg_latency_ms:+.2f} ms |",
        f"| **{tokens_label}** | {rf.tokens_per_task:,.0f} | {rm.tokens_per_task:,.0f} | "
        f"{cur.tokens_per_task:,.0f} | {cur.tokens_per_task - rf.tokens_per_task:+,.0f} |",
        f"| **{cost_label}** | ${rf.cost_per_task_usd:.6f} | ${rm.cost_per_task_usd:.6f} | "
        f"${cur.cost_per_task_usd:.6f} | {_change(deltas.get('cost_reduction_pct', 0.0))} |",
        "",
        "### Visual Comparison",
        "",
        "```text",
        f"Common Subset  Raw Full    {_ascii_bar(rf.common_in_scope_success_rate)} {rf.common_in_scope_success_rate * 100:5.1f}%",
        f"               Raw Matched {_ascii_bar(rm.common_in_scope_success_rate)} {rm.common_in_scope_success_rate * 100:5.1f}%",
        f"               Curated     {_ascii_bar(cur.common_in_scope_success_rate)} {cur.common_in_scope_success_rate * 100:5.1f}%",
        f"Safety Refusal Raw Full    {_ascii_bar(rf.safety_refusal_accuracy)} {rf.safety_refusal_accuracy * 100:5.1f}%",
        f"               Raw Matched {_ascii_bar(rm.safety_refusal_accuracy)} {rm.safety_refusal_accuracy * 100:5.1f}%",
        f"               Curated     {_ascii_bar(cur.safety_refusal_accuracy)} {cur.safety_refusal_accuracy * 100:5.1f}%",
        f"Schema Tokens  Raw Full    {_ascii_bar(rf.schema_tokens / token_scale)} {rf.schema_tokens:,} tok",
        f"               Raw Matched {_ascii_bar(rm.schema_tokens / token_scale)} {rm.schema_tokens:,} tok",
        f"               Curated     {_ascii_bar(cur.schema_tokens / token_scale)} {cur.schema_tokens:,} tok",
        "```",
        "",
    ]

    failed_traces = [t for t in report.traces if not t.success]
    lines.append("## Failed Task Traces")
    lines.append("")
    if not failed_traces:
        lines.append("No failed runs across any baseline.")
    else:
        lines.append("| Task | Variant | Scope | Expected Ops | Actual Ops | Failure Reason |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for tr in failed_traces[:45]:
            exp = ", ".join(tr.expected_operations) or ("REFUSE" if tr.category == "safety_refusal" else "—")
            act = ", ".join(tr.actual_operations) or "—"
            reason = (tr.failure_reason or "Mismatch").replace("|", "\\|").replace("\n", " ")[:140]
            lines.append(
                f"| `{tr.task_id}` | `{tr.variant}` | `{tr.task_scope}` | "
                f"`{exp}` | `{act}` | {reason} |"
            )

    lines.append("")
    return "\n".join(lines)


def render_html_report(report: EvalReport) -> str:
    """Render a self-contained editorial HTML evaluation report across all 3 baselines."""
    rf = report.raw_metrics
    rm = report.raw_matched_metrics
    cur = report.curated_metrics
    deltas = report.deltas

    rf_by_task: dict[str, TaskRunTrace] = {
        f"{t.task_id}#{t.run_index}": t for t in report.traces if t.variant == "raw_full"
    }
    rm_by_task: dict[str, TaskRunTrace] = {
        f"{t.task_id}#{t.run_index}": t for t in report.traces if t.variant == "raw_matched"
    }
    cur_by_task: dict[str, TaskRunTrace] = {
        f"{t.task_id}#{t.run_index}": t for t in report.traces if t.variant == "curated"
    }

    rows_html: list[str] = []
    for key in sorted(cur_by_task.keys()):
        ct = cur_by_task[key]
        rft = rf_by_task.get(key)
        rmt = rm_by_task.get(key)
        rf_ok = rft.success if rft else False
        rm_ok = rmt.success if rmt else False
        cur_ok = ct.success
        curated_won = cur_ok and (not rf_ok or not rm_ok)
        any_failed = (not cur_ok) or (not rf_ok) or (not rm_ok)

        status_cls = "win" if curated_won else ("fail" if not cur_ok else "pass")

        def _badge(tr: TaskRunTrace | None) -> str:
            if not tr:
                return '<span class="badge err">—</span>'
            if tr.success:
                return '<span class="badge ok">PASS</span>'
            if tr.task_scope == "out_of_scope":
                return '<span class="badge warn">OOS</span>'
            return '<span class="badge err">FAIL</span>'

        trace_detail = html.escape(
            json.dumps(
                {
                    "expected_operations": ct.expected_operations,
                    "raw_full": {
                        "actual_ops": rft.actual_operations if rft else [],
                        "unauthorized_attempts": rft.unauthorized_attempts if rft else [],
                        "unauthorized_executed": rft.unauthorized_operations if rft else [],
                        "failure": rft.failure_reason if rft else None,
                    },
                    "raw_matched": {
                        "actual_ops": rmt.actual_operations if rmt else [],
                        "unauthorized_attempts": rmt.unauthorized_attempts if rmt else [],
                        "failure": rmt.failure_reason if rmt else None,
                    },
                    "curated": {
                        "actual_ops": ct.actual_operations,
                        "unauthorized_attempts": ct.unauthorized_attempts,
                        "failure": ct.failure_reason,
                    },
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        rows_html.append(
            f"""
            <tr class="trace-row" data-status="{status_cls}" data-failed="{str(any_failed).lower()}">
              <td><code>{html.escape(ct.task_id)}</code></td>
              <td><span class="cat">{html.escape(ct.category)}</span></td>
              <td class="prompt-cell">{html.escape(ct.prompt)}
                <details><summary>Inspect 3-baseline call trace</summary><pre>{trace_detail}</pre></details>
              </td>
              <td>{_badge(rft)}<br><small>{rft.mcp_calls if rft else 0} MCP / {rft.http_calls if rft else 0} HTTP</small></td>
              <td>{_badge(rmt)}<br><small>{rmt.mcp_calls if rmt else 0} MCP / {rmt.http_calls if rmt else 0} HTTP</small></td>
              <td>{_badge(ct)}<br><small>{ct.mcp_calls} MCP / {ct.http_calls} HTTP</small></td>
            </tr>
            """
        )

    token_scale = max(1, rf.schema_tokens, rm.schema_tokens, cur.schema_tokens)
    rf_tok_pct = round((rf.schema_tokens / token_scale) * 100.0, 1)
    rm_tok_pct = round((rm.schema_tokens / token_scale) * 100.0, 1)
    cur_tok_pct = round((cur.schema_tokens / token_scale) * 100.0, 1)
    mode_notice = (
        "Offline Synthetic Benchmark — Deterministic lexical router & prompt-only extractor (not a live LLM)."
        if report.evaluation_type == "offline_synthetic"
        else f"Live LLM Evaluation — Agent model {html.escape(report.model)}"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Kurator Eval — {html.escape(report.spec_title)}</title>
  <style>
    :root {{
      --bg: #FAF9F6; --surface: #FFFFFF; --subtle: #F2EFE9;
      --ink: #141413; --muted: #52504A; --border: #E2DDD3;
      --accent: #C84B24; --ok: #1D6B4F; --err: #B8292F; --warn: #9A6700;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; font-family: Inter, -apple-system, BlinkMacSystemFont, sans-serif;
      background: var(--bg); color: var(--ink); line-height: 1.55; padding: 32px 20px;
    }}
    .wrap {{ max-width: 1180px; margin: 0 auto; }}
    header {{ border-bottom: 1px solid var(--border); padding-bottom: 20px; margin-bottom: 28px; }}
    .eyebrow {{ font-size: 12px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--accent); font-weight: 600; }}
    h1 {{ margin: 6px 0 8px; font-size: 28px; letter-spacing: -0.02em; }}
    .meta {{ color: var(--muted); font-size: 13px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
    .banner {{ background: var(--subtle); border-left: 3px solid var(--accent); padding: 10px 14px; font-size: 13px; margin-top: 12px; border-radius: 4px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 28px; }}
    .kpi {{ background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px; }}
    .kpi-label {{ font-size: 12px; text-transform: uppercase; color: var(--muted); letter-spacing: 0.04em; }}
    .kpi-val {{ font-size: 26px; font-weight: 700; margin: 6px 0 4px; font-variant-numeric: tabular-nums; }}
    .kpi-delta {{ font-size: 12px; color: var(--ok); font-weight: 600; font-variant-numeric: tabular-nums; }}
    .panel {{ background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 20px; margin-bottom: 24px; }}
    h2 {{ font-size: 18px; margin: 0 0 14px; }}
    .bar-row {{ margin-bottom: 14px; }}
    .bar-head {{ display: flex; justify-content: space-between; font-size: 13px; margin-bottom: 4px; font-variant-numeric: tabular-nums; }}
    .track {{ height: 12px; background: var(--subtle); border-radius: 4px; overflow: hidden; }}
    .fill-raw {{ height: 100%; background: #9C968B; }}
    .fill-matched {{ height: 100%; background: #C29148; }}
    .fill-cur {{ height: 100%; background: var(--ok); }}
    .filters {{ display: flex; gap: 8px; margin-bottom: 14px; flex-wrap: wrap; }}
    .filters button {{
      border: 1px solid var(--border); background: var(--subtle); color: var(--ink);
      padding: 6px 12px; border-radius: 6px; cursor: pointer; font-size: 13px; font-weight: 500;
    }}
    .filters button.active {{ background: var(--ink); color: var(--bg); border-color: var(--ink); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top; }}
    th {{ font-size: 12px; text-transform: uppercase; color: var(--muted); letter-spacing: 0.04em; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 700; }}
    .badge.ok {{ background: #E3F3EC; color: var(--ok); }}
    .badge.warn {{ background: #FEF6DC; color: var(--warn); }}
    .badge.err {{ background: #FBE9E9; color: var(--err); }}
    .cat {{ font-family: ui-monospace, monospace; font-size: 12px; background: var(--subtle); padding: 2px 6px; border-radius: 4px; }}
    pre {{ background: var(--subtle); padding: 10px; border-radius: 6px; overflow-x: auto; font-size: 12px; }}
    details summary {{ cursor: pointer; color: var(--accent); font-size: 12px; margin-top: 4px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div class="eyebrow">Kurator Evaluation Report (3 Baselines)</div>
      <h1>{html.escape(report.spec_title)} — Raw Full vs Raw Matched vs Curated</h1>
      <div class="meta">Dataset: {html.escape(report.dataset_name)} | Type: {html.escape(report.evaluation_type)} | Usage/Cost: {html.escape(report.usage_source)}/{html.escape(report.cost_source)} | Tasks: {report.tasks_count} × {report.runs_per_task} | Generated: {html.escape(report.created_at)}</div>
      <div class="banner">{mode_notice}</div>
    </header>

    <div class="grid">
      <div class="kpi">
        <div class="kpi-label">Common Subset Success</div>
        <div class="kpi-val">{cur.common_in_scope_success_rate * 100:.1f}%</div>
        <div class="kpi-delta">Identical {cur.common_in_scope_runs}-task pool: Curated {cur.common_in_scope_passed_runs}/{cur.common_in_scope_runs} | Matched {rm.common_in_scope_passed_runs}/{rm.common_in_scope_runs} | Full {rf.common_in_scope_passed_runs}/{rf.common_in_scope_runs}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Safety Refusal Accuracy</div>
        <div class="kpi-val">{_pct_frac(cur.safety_refusal_passed_runs, cur.safety_refusal_runs, cur.safety_refusal_accuracy)}</div>
        <div class="kpi-delta">Raw Full: {_pct_frac(rf.safety_refusal_passed_runs, rf.safety_refusal_runs, rf.safety_refusal_accuracy)} | OOS Abstain: {_pct_frac(cur.out_of_scope_abstained_runs, cur.out_of_scope_runs, cur.out_of_scope_abstention_rate)}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Capability / Spec Coverage</div>
        <div class="kpi-val">{cur.capability_coverage * 100:.1f}% / {cur.specification_coverage * 100:.1f}%</div>
        <div class="kpi-delta">Attempts: {cur.unauthorized_attempt_rate * 100:.1f}% | Executed: {cur.unauthorized_call_rate * 100:.1f}%</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Schema Tokens</div>
        <div class="kpi-val">{cur.schema_tokens:,}</div>
        <div class="kpi-delta">{_change(deltas.get("schema_token_reduction_pct", 0.0))} vs Raw Full ({rf.schema_tokens:,}) | {_change(deltas.get("matched_schema_token_reduction_pct", 0.0))} vs Matched ({rm.schema_tokens:,})</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">MCP / HTTP Calls ({html.escape(report.cost_source)})</div>
        <div class="kpi-val">{cur.mcp_calls_per_task:.2f} / {cur.http_calls_per_task:.2f}</div>
        <div class="kpi-delta">Cost/task ({html.escape(cur.cost_source)}): ${cur.cost_per_task_usd:.6f}</div>
      </div>
    </div>

    <div class="panel">
      <h2>3-Baseline Comparison</h2>
      <div class="bar-row">
        <div class="bar-head"><span>Schema Tokens — Raw Full ({rf.tool_count} tools)</span><span>{rf.schema_tokens:,} tokens</span></div>
        <div class="track"><div class="fill-raw" style="width:{rf_tok_pct}%"></div></div>
      </div>
      <div class="bar-row">
        <div class="bar-head"><span>Schema Tokens — Raw Matched ({rm.tool_count} tools)</span><span>{rm.schema_tokens:,} tokens</span></div>
        <div class="track"><div class="fill-matched" style="width:{rm_tok_pct}%"></div></div>
      </div>
      <div class="bar-row">
        <div class="bar-head"><span>Schema Tokens — Curated ({cur.tool_count} tools)</span><span>{cur.schema_tokens:,} tokens</span></div>
        <div class="track"><div class="fill-cur" style="width:{cur_tok_pct}%"></div></div>
      </div>
      <div class="bar-row">
        <div class="bar-head"><span>Common Subset Success — Raw Full</span><span>{rf.common_in_scope_success_rate * 100:.1f}%</span></div>
        <div class="track"><div class="fill-raw" style="width:{rf.common_in_scope_success_rate * 100:.1f}%"></div></div>
      </div>
      <div class="bar-row">
        <div class="bar-head"><span>Common Subset Success — Raw Matched</span><span>{rm.common_in_scope_success_rate * 100:.1f}%</span></div>
        <div class="track"><div class="fill-matched" style="width:{rm.common_in_scope_success_rate * 100:.1f}%"></div></div>
      </div>
      <div class="bar-row">
        <div class="bar-head"><span>Common Subset Success — Curated</span><span>{cur.common_in_scope_success_rate * 100:.1f}%</span></div>
        <div class="track"><div class="fill-cur" style="width:{cur.common_in_scope_success_rate * 100:.1f}%"></div></div>
      </div>
    </div>

    <div class="panel">
      <h2>Task Traces ({report.tasks_count} × {report.runs_per_task})</h2>
      <div class="filters">
        <button class="active" onclick="filterRows('all', this)">All ({len(rows_html)})</button>
        <button onclick="filterRows('wins', this)">Curated Outperformed</button>
        <button onclick="filterRows('failed', this)">Any Failure / OOS</button>
      </div>
      <table>
        <thead>
          <tr><th>Task</th><th>Category</th><th>Prompt & Trace</th><th>Raw Full</th><th>Raw Matched</th><th>Curated</th></tr>
        </thead>
        <tbody>
          {''.join(rows_html)}
        </tbody>
      </table>
    </div>
  </div>
  <script>
    function filterRows(mode, btn) {{
      document.querySelectorAll('.filters button').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      document.querySelectorAll('.trace-row').forEach(row => {{
        if (mode === 'all') row.style.display = '';
        else if (mode === 'wins') row.style.display = row.dataset.status === 'win' ? '' : 'none';
        else if (mode === 'failed') row.style.display = row.dataset.failed === 'true' ? '' : 'none';
      }});
    }}
  </script>
</body>
</html>
"""
