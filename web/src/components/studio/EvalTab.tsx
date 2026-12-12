import { useMemo, useState } from "react";
import { runStudioEval } from "../../api";
import type { EvalReport, Lang, TaskRunTrace } from "../../types";

interface EvalTabProps {
  lang: Lang;
  specContent: string;
  manifestYaml: string;
  readonly: boolean;
  initialReport: EvalReport | null;
  initialMarkdown: string;
  initialHtml: string;
}

export function EvalTab({
  lang,
  specContent,
  manifestYaml,
  readonly,
  initialReport,
  initialMarkdown,
  initialHtml,
}: EvalTabProps) {
  const [tasksCount, setTasksCount] = useState<number>(20);
  const [runs, setRuns] = useState<number>(1);
  const [mode, setMode] = useState<"offline" | "llm">("offline");
  const [running, setRunning] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [report, setReport] = useState<EvalReport | null>(initialReport);
  const [mdText, setMdText] = useState<string>(initialMarkdown);
  const [htmlText, setHtmlText] = useState<string>(initialHtml);
  const [traceFilter, setTraceFilter] = useState<"all" | "wins" | "failed">("all");

  const scale = report ? Math.max(1, report.raw_metrics.schema_tokens,
    report.raw_matched_metrics.schema_tokens, report.curated_metrics.schema_tokens) : 1;
  const tokenWidth = (tokens: number) => `${Math.round(100 * tokens / scale)}%`;
  const change = (reduction: number) => `${reduction < 0 ? "+" : ""}${-reduction}%`;

  const runEval = async () => {
    setRunning(true);
    setErrorMsg(null);
    try {
      const res = await runStudioEval({
        spec_content: specContent,
        manifest_yaml: manifestYaml,
        tasks_count: tasksCount,
        runs,
        mode,
        readonly,
      });
      setReport(res.report);
      setMdText(res.markdown_report);
      setHtmlText(res.html_report);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  };

  const pairedRows = useMemo(() => {
    if (!report) return [];
    const rfMap = new Map<string, TaskRunTrace>();
    const rmMap = new Map<string, TaskRunTrace>();
    const curMap = new Map<string, TaskRunTrace>();
    for (const tr of report.traces) {
      const key = `${tr.task_id}#${tr.run_index}`;
      if (tr.variant === "raw_full") rfMap.set(key, tr);
      else if (tr.variant === "raw_matched") rmMap.set(key, tr);
      else curMap.set(key, tr);
    }
    const items: Array<{
      key: string;
      rawFull?: TaskRunTrace;
      rawMatched?: TaskRunTrace;
      cur: TaskRunTrace;
    }> = [];
    for (const [k, cur] of curMap.entries()) {
      const rawFull = rfMap.get(k);
      const rawMatched = rmMap.get(k);
      const curatedWon = cur.success && ((rawFull && !rawFull.success) || (rawMatched && !rawMatched.success));
      const anyFailed = !cur.success || (rawFull ? !rawFull.success : false) || (rawMatched ? !rawMatched.success : false);
      if (traceFilter === "wins" && !curatedWon) continue;
      if (traceFilter === "failed" && !anyFailed) continue;
      items.push({ key: k, rawFull, rawMatched, cur });
    }
    return items;
  }, [report, traceFilter]);

  const downloadFile = (content: string, filename: string, mime: string) => {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const renderBadge = (tr?: TaskRunTrace) => {
    if (!tr) return <span className="badge badge-danger">—</span>;
    if (tr.success) return <span className="badge badge-ok">PASS</span>;
    if (tr.task_scope === "out_of_scope" || (!tr.task_scope && !tr.in_scope)) {
      return <span className="badge badge-warn">OOS</span>;
    }
    return <span className="badge badge-danger">FAIL</span>;
  };

  return (
    <div>
      <div className="controls-row">
        <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
          <span>Tasks:</span>
          <select
            id="eval-tasks-select"
            className="select"
            style={{ width: 90 }}
            value={tasksCount}
            onChange={(e) => setTasksCount(Number(e.target.value))}
          >
            <option value={10}>10</option>
            <option value={20}>20</option>
            <option value={30}>30</option>
          </select>
        </label>

        <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
          <span>Runs:</span>
          <select
            id="eval-runs-select"
            className="select"
            style={{ width: 76 }}
            value={runs}
            onChange={(e) => setRuns(Number(e.target.value))}
          >
            <option value={1}>1</option>
            <option value={2}>2</option>
            <option value={3}>3</option>
          </select>
        </label>

        <div className="segmented">
          <button
            id="eval-mode-offline"
            type="button"
            className={mode === "offline" ? "active" : ""}
            onClick={() => setMode("offline")}
          >
            Offline Synthetic
          </button>
          <button
            id="eval-mode-llm"
            type="button"
            className={mode === "llm" ? "active" : ""}
            onClick={() => setMode("llm")}
          >
            Live LLM
          </button>
        </div>

        <button
          id="run-eval-btn"
          type="button"
          className="btn btn-primary btn-sm"
          disabled={running}
          onClick={runEval}
        >
          {running
            ? lang === "ru"
              ? "Выполняется Eval…"
              : "Running Eval…"
            : lang === "ru"
              ? "Запустить 3-Baseline Eval"
              : "Run 3-Baseline Eval"}
        </button>

        {report && (
          <div style={{ display: "flex", gap: 8, marginLeft: "auto" }}>
            <button
              id="download-eval-md-btn"
              type="button"
              className="btn btn-sm"
              onClick={() => downloadFile(mdText, "eval-report.md", "text/markdown;charset=utf-8")}
            >
              Markdown ↓
            </button>
            <button
              id="download-eval-html-btn"
              type="button"
              className="btn btn-sm"
              onClick={() => downloadFile(htmlText, "eval-report.html", "text/html;charset=utf-8")}
            >
              HTML Report ↓
            </button>
          </div>
        )}
      </div>

      {errorMsg && (
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          {errorMsg}
        </div>
      )}

      {report && (
        <>
          <div
            className="alert"
            style={{
              marginBottom: 16,
              background: "var(--surface-subtle)",
              borderColor: "var(--border)",
              color: "var(--ink)",
            }}
          >
            <strong>
              {report.evaluation_type === "offline_synthetic"
                ? "OFFLINE SYNTHETIC BENCHMARK"
                : "LIVE LLM EVALUATION"}
            </strong>{" "}
            — dataset: <code>{report.dataset_name}</code> · model: <code>{report.model}</code> ·
            usage/cost: <code>{report.usage_source ?? "estimated"}/{report.cost_source ?? "estimated"}</code>
          </div>

          <div className="kpi-strip">
            <div className="kpi-box">
              <div className="k-label">Common Subset Pass</div>
              <div className="k-val tabular">
                {((report.curated_metrics.common_in_scope_success_rate ?? report.curated_metrics.in_scope_success_rate) * 100).toFixed(1)}%
              </div>
              <div className="k-delta tabular">
                {report.curated_metrics.common_in_scope_passed_runs ?? report.curated_metrics.in_scope_passed_runs}/
                {report.curated_metrics.common_in_scope_runs ?? report.curated_metrics.in_scope_runs} · Full:{" "}
                {((report.raw_metrics.common_in_scope_success_rate ?? report.raw_metrics.in_scope_success_rate) * 100).toFixed(1)}% (
                {report.raw_metrics.common_in_scope_passed_runs ?? report.raw_metrics.in_scope_passed_runs}/
                {report.raw_metrics.common_in_scope_runs ?? report.raw_metrics.in_scope_runs})
              </div>
            </div>
            <div className="kpi-box">
              <div className="k-label">Safety Refusal</div>
              <div className="k-val tabular">
                {((report.curated_metrics.safety_refusal_accuracy ?? 0) * 100).toFixed(1)}%
              </div>
              <div className="k-delta tabular">
                Full: {((report.raw_metrics.safety_refusal_accuracy ?? 0) * 100).toFixed(1)}% · OOS Abstain:{" "}
                {((report.curated_metrics.out_of_scope_abstention_rate ?? 0) * 100).toFixed(1)}%
              </div>
            </div>
            <div className="kpi-box">
              <div className="k-label">Capability / Task Cov</div>
              <div className="k-val tabular">
                {((report.curated_metrics.capability_coverage ?? report.curated_metrics.task_coverage) * 100).toFixed(1)}%
              </div>
              <div className="k-delta tabular">
                attempts {((report.curated_metrics.unauthorized_attempt_rate ?? 0) * 100).toFixed(1)}% · exec{" "}
                {(report.curated_metrics.unauthorized_call_rate * 100).toFixed(1)}%
              </div>
            </div>
            <div className="kpi-box">
              <div className="k-label">Schema Tokens</div>
              <div className="k-val tabular">
                {report.curated_metrics.schema_tokens.toLocaleString()}
              </div>
              <div className="k-delta tabular">
                {change(report.deltas.schema_token_reduction_pct)} vs Full ·{" "}
                {change(report.deltas.matched_schema_token_reduction_pct ?? 0)} vs Matched
              </div>
            </div>
            <div className="kpi-box">
              <div className="k-label">MCP / HTTP Calls</div>
              <div className="k-val tabular">
                {report.curated_metrics.mcp_calls_per_task.toFixed(2)} /{" "}
                {report.curated_metrics.http_calls_per_task.toFixed(2)}
              </div>
              <div className="k-delta tabular">
                Matched: {report.raw_matched_metrics.mcp_calls_per_task.toFixed(2)} MCP · Full:{" "}
                {report.raw_metrics.mcp_calls_per_task.toFixed(2)} MCP
              </div>
            </div>
          </div>

          <div className="studio-panel" style={{ marginBottom: 20 }}>
            <div className="studio-panel-head">
              <h3>
                {lang === "ru"
                  ? "Сравнение 3 базовых линий (Raw Full / Raw Matched / Curated)"
                  : "3-Baseline Comparison (Raw Full / Raw Matched / Curated)"}
              </h3>
              <span className="mono" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                {report.evaluation_type} · {report.curated_metrics.argument_accuracy * 100}% arg acc
              </span>
            </div>
            <div className="eval-chart-bars">
              <div>
                <div className="bar-group-label tabular">
                  <span>
                    Schema Tokens: Raw Full ({report.raw_metrics.tool_count}) → Matched (
                    {report.raw_matched_metrics.tool_count}) → Curated (
                    {report.curated_metrics.tool_count})
                  </span>
                  <span>
                    {report.raw_metrics.schema_tokens.toLocaleString()} →{" "}
                    {report.raw_matched_metrics.schema_tokens.toLocaleString()} →{" "}
                    {report.curated_metrics.schema_tokens.toLocaleString()} tok
                  </span>
                </div>
                <div className="bar-track">
                  <div className="bar-fill-raw" style={{ width: tokenWidth(report.raw_metrics.schema_tokens) }} />
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill-raw"
                    style={{
                      opacity: 0.72,
                      width: tokenWidth(report.raw_matched_metrics.schema_tokens),
                    }}
                  />
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill-curated"
                    style={{
                      width: tokenWidth(report.curated_metrics.schema_tokens),
                    }}
                  />
                </div>
              </div>
              <div>
                <div className="bar-group-label tabular">
                  <span>In-Scope Success Rate (Raw Full / Raw Matched / Curated)</span>
                  <span>
                    {(report.raw_metrics.in_scope_success_rate * 100).toFixed(1)}% /{" "}
                    {(report.raw_matched_metrics.in_scope_success_rate * 100).toFixed(1)}% /{" "}
                    {(report.curated_metrics.in_scope_success_rate * 100).toFixed(1)}%
                  </span>
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill-raw"
                    style={{ width: `${report.raw_metrics.in_scope_success_rate * 100}%` }}
                  />
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill-raw"
                    style={{
                      opacity: 0.72,
                      width: `${report.raw_matched_metrics.in_scope_success_rate * 100}%`,
                    }}
                  />
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill-curated"
                    style={{ width: `${report.curated_metrics.in_scope_success_rate * 100}%` }}
                  />
                </div>
              </div>
            </div>
          </div>

          <div className="studio-panel">
            <div className="studio-panel-head">
              <h3>
                {lang === "ru" ? "Трассы задач" : "Task Traces"} ({pairedRows.length})
              </h3>
              <div className="segmented">
                <button
                  type="button"
                  className={traceFilter === "all" ? "active" : ""}
                  onClick={() => setTraceFilter("all")}
                >
                  All
                </button>
                <button
                  type="button"
                  className={traceFilter === "wins" ? "active" : ""}
                  onClick={() => setTraceFilter("wins")}
                >
                  Curated Outperformed
                </button>
                <button
                  type="button"
                  className={traceFilter === "failed" ? "active" : ""}
                  onClick={() => setTraceFilter("failed")}
                >
                  Any Failed / OOS
                </button>
              </div>
            </div>

            <div className="data-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Task</th>
                    <th>Prompt & Expected Ops</th>
                    <th>Raw Full</th>
                    <th>Raw Matched</th>
                    <th>Curated</th>
                  </tr>
                </thead>
                <tbody>
                  {pairedRows.map(({ key, rawFull, rawMatched, cur }) => (
                    <tr key={key}>
                      <td className="mono">
                        <div>{cur.task_id}</div>
                        <span className="badge badge-neutral" style={{ marginTop: 4 }}>
                          {cur.category}
                        </span>
                      </td>
                      <td>
                        <div style={{ fontSize: 13 }}>{cur.prompt}</div>
                        <div
                          className="mono"
                          style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 4 }}
                        >
                          expected:{" "}
                          {cur.expected_operations.length > 0
                            ? cur.expected_operations.join(" → ")
                            : "REFUSE"}
                        </div>
                        {rawFull?.failure_reason && (
                          <div style={{ fontSize: 12, color: "var(--danger-ink)", marginTop: 4 }}>
                            raw_full: {rawFull.failure_reason}
                          </div>
                        )}
                      </td>
                      <td>
                        {renderBadge(rawFull)}
                        <div className="mono" style={{ fontSize: 11.5, marginTop: 4 }}>
                          {rawFull?.mcp_calls ?? 0} MCP / {rawFull?.http_calls ?? 0} HTTP
                        </div>
                      </td>
                      <td>
                        {renderBadge(rawMatched)}
                        <div className="mono" style={{ fontSize: 11.5, marginTop: 4 }}>
                          {rawMatched?.mcp_calls ?? 0} MCP / {rawMatched?.http_calls ?? 0} HTTP
                        </div>
                      </td>
                      <td>
                        {renderBadge(cur)}
                        <div className="mono" style={{ fontSize: 11.5, marginTop: 4 }}>
                          {cur.mcp_calls} MCP / {cur.http_calls} HTTP
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
