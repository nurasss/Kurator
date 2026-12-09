"""Markdown and standalone HTML report renderers for Kurator Eval."""

from __future__ import annotations

import html
import json

from kurator.evalkit.models import EvalReport, TaskRunTrace


def _ascii_bar(ratio: float, width: int = 20) -> str:
    clamped = max(0.0, min(1.0, ratio))
    filled = round(clamped * width)
    return "█" * filled + "░" * (width - filled)


def render_markdown_report(report: EvalReport) -> str:
    """Render a side-by-side Raw vs Curated Markdown evaluation report."""
    raw = report.raw_metrics
    cur = report.curated_metrics
    deltas = report.deltas

    lines = [
        f"# Kurator Eval Report — {report.spec_title} ({report.spec_version})",
        "",
        f"- **Mode**: `{report.mode}` (`{report.model}`)",
        f"- **Manifest**: `{report.manifest_path}`",
        f"- **Workload**: {report.tasks_count} tasks × {report.runs_per_task} run(s) "
        f"({raw.total_runs} runs per variant)",
        f"- **Generated at**: {report.created_at}",
        "",
        "## Side-by-Side Metrics (Raw vs Curated)",
        "",
        "| Metric | Raw (1:1) | Curated (`tools.yaml`) | Delta |",
        "| --- | ---: | ---: | ---: |",
        f"| **MCP Tool Count** | {raw.tool_count} | {cur.tool_count} | "
        f"{cur.tool_count - raw.tool_count:+d} |",
        f"| **Success Rate** | {raw.success_rate * 100:.1f}% ({raw.passed_runs}/{raw.total_runs}) | "
        f"{cur.success_rate * 100:.1f}% ({cur.passed_runs}/{cur.total_runs}) | "
        f"{deltas.get('success_rate_delta_pp', 0.0):+.1f} pp |",
        f"| **Tool-Selection Accuracy** | {raw.tool_selection_accuracy * 100:.1f}% | "
        f"{cur.tool_selection_accuracy * 100:.1f}% | "
        f"{deltas.get('accuracy_delta_pp', 0.0):+.1f} pp |",
        f"| **Schema Tokens** | {raw.schema_tokens:,} | {cur.schema_tokens:,} | "
        f"-{deltas.get('schema_token_reduction_pct', 0.0):.1f}% |",
        f"| **Calls per Task** | {raw.calls_per_task:.2f} | {cur.calls_per_task:.2f} | "
        f"{cur.calls_per_task - raw.calls_per_task:+.2f} |",
        f"| **Tokens per Task** | {raw.tokens_per_task:,.0f} | {cur.tokens_per_task:,.0f} | "
        f"{cur.tokens_per_task - raw.tokens_per_task:+,.0f} |",
        f"| **Cost per Task (USD)** | ${raw.cost_per_task_usd:.6f} | "
        f"${cur.cost_per_task_usd:.6f} | -{deltas.get('cost_reduction_pct', 0.0):.1f}% |",
        "",
        "### Visual Comparison",
        "",
        "```text",
        f"Success Rate   Raw     {_ascii_bar(raw.success_rate)} {raw.success_rate * 100:5.1f}%",
        f"               Curated {_ascii_bar(cur.success_rate)} {cur.success_rate * 100:5.1f}%",
        f"Schema Tokens  Raw     {_ascii_bar(1.0)} {raw.schema_tokens:,} tok",
        f"               Curated {_ascii_bar(cur.schema_tokens / max(1, raw.schema_tokens))} {cur.schema_tokens:,} tok",
        "```",
        "",
    ]

    failed_traces = [t for t in report.traces if not t.success]
    lines.append("## Failed Task Traces")
    lines.append("")
    if not failed_traces:
        lines.append("No failed runs across either variant.")
    else:
        lines.append("| Task | Variant | Expected Ops | Actual Ops | Failure Reason |")
        lines.append("| --- | --- | --- | --- | --- |")
        for tr in failed_traces[:30]:
            exp = ", ".join(tr.expected_operations) or "—"
            act = ", ".join(tr.actual_operations) or "—"
            reason = (tr.failure_reason or "Mismatch").replace("|", "\\|").replace("\n", " ")[:140]
            lines.append(f"| `{tr.task_id}` | `{tr.variant}` | `{exp}` | `{act}` | {reason} |")

    lines.append("")
    return "\n".join(lines)


def render_html_report(report: EvalReport) -> str:
    """Render a self-contained editorial HTML evaluation report with SVG charts & filters."""
    raw = report.raw_metrics
    cur = report.curated_metrics
    deltas = report.deltas

    raw_by_task: dict[str, TaskRunTrace] = {
        f"{t.task_id}#{t.run_index}": t for t in report.traces if t.variant == "raw"
    }
    cur_by_task: dict[str, TaskRunTrace] = {
        f"{t.task_id}#{t.run_index}": t for t in report.traces if t.variant == "curated"
    }

    rows_html: list[str] = []
    for key in sorted(cur_by_task.keys()):
        ct = cur_by_task[key]
        rt = raw_by_task.get(key)
        raw_ok = rt.success if rt else False
        cur_ok = ct.success
        curated_won = cur_ok and not raw_ok
        any_failed = (not cur_ok) or (not raw_ok)

        status_cls = "win" if curated_won else ("fail" if not cur_ok else "pass")
        raw_badge = (
            '<span class="badge ok">PASS</span>'
            if raw_ok
            else '<span class="badge err">FAIL</span>'
        )
        cur_badge = (
            '<span class="badge ok">PASS</span>'
            if cur_ok
            else '<span class="badge err">FAIL</span>'
        )
        trace_detail = html.escape(
            json.dumps(
                {
                    "expected_operations": ct.expected_operations,
                    "raw_actual": rt.actual_operations if rt else [],
                    "curated_actual": ct.actual_operations,
                    "raw_failure": rt.failure_reason if rt else None,
                    "curated_failure": ct.failure_reason,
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
                <details><summary>Inspect call trace</summary><pre>{trace_detail}</pre></details>
              </td>
              <td>{raw_badge}<br><small>{len(rt.calls) if rt else 0} call(s)</small></td>
              <td>{cur_badge}<br><small>{len(ct.calls)} call(s)</small></td>
            </tr>
            """
        )

    raw_tok_pct = 100.0
    cur_tok_pct = round((cur.schema_tokens / max(1, raw.schema_tokens)) * 100.0, 1)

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
      --accent: #C84B24; --ok: #1D6B4F; --err: #B8292F;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; font-family: Inter, -apple-system, BlinkMacSystemFont, sans-serif;
      background: var(--bg); color: var(--ink); line-height: 1.55; padding: 32px 20px;
    }}
    .wrap {{ max-width: 1120px; margin: 0 auto; }}
    header {{ border-bottom: 1px solid var(--border); padding-bottom: 20px; margin-bottom: 28px; }}
    .eyebrow {{ font-size: 12px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--accent); font-weight: 600; }}
    h1 {{ margin: 6px 0 8px; font-size: 28px; letter-spacing: -0.02em; }}
    .meta {{ color: var(--muted); font-size: 14px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; margin-bottom: 28px; }}
    .kpi {{ background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px; }}
    .kpi-label {{ font-size: 12px; text-transform: uppercase; color: var(--muted); letter-spacing: 0.04em; }}
    .kpi-val {{ font-size: 26px; font-weight: 700; margin: 6px 0 4px; font-variant-numeric: tabular-nums; }}
    .kpi-delta {{ font-size: 13px; color: var(--ok); font-weight: 600; font-variant-numeric: tabular-nums; }}
    .panel {{ background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 20px; margin-bottom: 24px; }}
    h2 {{ font-size: 18px; margin: 0 0 14px; }}
    .bar-row {{ margin-bottom: 14px; }}
    .bar-head {{ display: flex; justify-content: space-between; font-size: 13px; margin-bottom: 4px; font-variant-numeric: tabular-nums; }}
    .track {{ height: 12px; background: var(--subtle); border-radius: 4px; overflow: hidden; }}
    .fill-raw {{ height: 100%; background: #9C968B; }}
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
    .badge.err {{ background: #FBE9E9; color: var(--err); }}
    .cat {{ font-family: ui-monospace, monospace; font-size: 12px; background: var(--subtle); padding: 2px 6px; border-radius: 4px; }}
    pre {{ background: var(--subtle); padding: 10px; border-radius: 6px; overflow-x: auto; font-size: 12px; }}
    details summary {{ cursor: pointer; color: var(--accent); font-size: 12px; margin-top: 4px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div class="eyebrow">Kurator Evaluation Report</div>
      <h1>{html.escape(report.spec_title)} — Raw vs Curated MCP</h1>
      <div class="meta">Mode: {html.escape(report.mode)} | Model: {html.escape(report.model)} | Tasks: {report.tasks_count} × {report.runs_per_task} | Generated: {html.escape(report.created_at)}</div>
    </header>

    <div class="grid">
      <div class="kpi">
        <div class="kpi-label">Success Rate</div>
        <div class="kpi-val">{cur.success_rate * 100:.1f}% <small style="font-size:14px;color:var(--muted)">vs {raw.success_rate * 100:.1f}%</small></div>
        <div class="kpi-delta">{deltas.get("success_rate_delta_pp", 0.0):+.1f} pp</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Tool Selection Accuracy</div>
        <div class="kpi-val">{cur.tool_selection_accuracy * 100:.1f}% <small style="font-size:14px;color:var(--muted)">vs {raw.tool_selection_accuracy * 100:.1f}%</small></div>
        <div class="kpi-delta">{deltas.get("accuracy_delta_pp", 0.0):+.1f} pp</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Schema Tokens</div>
        <div class="kpi-val">{cur.schema_tokens:,} <small style="font-size:14px;color:var(--muted)">vs {raw.schema_tokens:,}</small></div>
        <div class="kpi-delta">-{deltas.get("schema_token_reduction_pct", 0.0):.1f}% context</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Calls / Task</div>
        <div class="kpi-val">{cur.calls_per_task:.2f} <small style="font-size:14px;color:var(--muted)">vs {raw.calls_per_task:.2f}</small></div>
        <div class="kpi-delta">{cur.calls_per_task - raw.calls_per_task:+.2f} calls</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Est. Cost / Task</div>
        <div class="kpi-val">${cur.cost_per_task_usd:.5f}</div>
        <div class="kpi-delta">-{deltas.get("cost_reduction_pct", 0.0):.1f}% vs raw</div>
      </div>
    </div>

    <div class="panel">
      <h2>Comparison Charts</h2>
      <div class="bar-row">
        <div class="bar-head"><span>Schema Tokens — Raw ({raw.tool_count} tools)</span><span>{raw.schema_tokens:,} tokens</span></div>
        <div class="track"><div class="fill-raw" style="width:{raw_tok_pct}%"></div></div>
      </div>
      <div class="bar-row">
        <div class="bar-head"><span>Schema Tokens — Curated ({cur.tool_count} tools)</span><span>{cur.schema_tokens:,} tokens</span></div>
        <div class="track"><div class="fill-cur" style="width:{cur_tok_pct}%"></div></div>
      </div>
      <div class="bar-row">
        <div class="bar-head"><span>Success Rate — Raw</span><span>{raw.success_rate * 100:.1f}%</span></div>
        <div class="track"><div class="fill-raw" style="width:{raw.success_rate * 100:.1f}%"></div></div>
      </div>
      <div class="bar-row">
        <div class="bar-head"><span>Success Rate — Curated</span><span>{cur.success_rate * 100:.1f}%</span></div>
        <div class="track"><div class="fill-cur" style="width:{cur.success_rate * 100:.1f}%"></div></div>
      </div>
    </div>

    <div class="panel">
      <h2>Task Traces</h2>
      <div class="filters">
        <button class="active" onclick="filterTraces('all', this)">All Tasks</button>
        <button onclick="filterTraces('win', this)">Curated Won</button>
        <button onclick="filterTraces('failed', this)">Any Failed</button>
      </div>
      <table>
        <thead><tr><th>Task</th><th>Category</th><th>Prompt & Trace</th><th>Raw</th><th>Curated</th></tr></thead>
        <tbody>{"".join(rows_html)}</tbody>
      </table>
    </div>
  </div>
  <script>
    function filterTraces(mode, btn) {{
      document.querySelectorAll('.filters button').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      document.querySelectorAll('.trace-row').forEach(row => {{
        const st = row.getAttribute('data-status');
        const failed = row.getAttribute('data-failed') === 'true';
        if (mode === 'all') row.style.display = '';
        else if (mode === 'win') row.style.display = st === 'win' ? '' : 'none';
        else if (mode === 'failed') row.style.display = failed ? '' : 'none';
      }});
    }}
  </script>
</body>
</html>"""
