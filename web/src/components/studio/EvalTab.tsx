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
  const [tasksCount, setTasksCount] = useState<number>(30);
  const [runs, setRuns] = useState<number>(1);
  const [mode, setMode] = useState<"offline" | "llm">("offline");
  const [running, setRunning] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [report, setReport] = useState<EvalReport | null>(initialReport);
  const [mdText, setMdText] = useState<string>(initialMarkdown);
  const [htmlText, setHtmlText] = useState<string>(initialHtml);
  const [traceFilter, setTraceFilter] = useState<"all" | "wins" | "failed">("all");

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
    const rawMap = new Map<string, TaskRunTrace>();
    const curMap = new Map<string, TaskRunTrace>();
    for (const tr of report.traces) {
      const key = `${tr.task_id}#${tr.run_index}`;
      if (tr.variant === "raw") rawMap.set(key, tr);
      else curMap.set(key, tr);
    }
    const items: Array<{ key: string; raw?: TaskRunTrace; cur: TaskRunTrace }> = [];
    for (const [k, cur] of curMap.entries()) {
      const raw = rawMap.get(k);
      const curatedWon = cur.success && (!raw || !raw.success);
      const anyFailed = !cur.success || (raw ? !raw.success : false);
      if (traceFilter === "wins" && !curatedWon) continue;
      if (traceFilter === "failed" && !anyFailed) continue;
      items.push({ key: k, raw, cur });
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
            Offline Benchmark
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
              ? "Запустить Eval (Raw vs Curated)"
              : "Run Eval (Raw vs Curated)"}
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
          <div className="kpi-strip">
            <div className="kpi-box">
              <div className="k-label">Success Rate</div>
              <div className="k-val tabular">
                {(report.curated_metrics.success_rate * 100).toFixed(1)}%
              </div>
              <div className="k-delta tabular">
                vs {(report.raw_metrics.success_rate * 100).toFixed(1)}% raw (
                {report.deltas.success_rate_delta_pp >= 0 ? "+" : ""}
                {report.deltas.success_rate_delta_pp} pp)
              </div>
            </div>
            <div className="kpi-box">
              <div className="k-label">Tool Accuracy</div>
              <div className="k-val tabular">
                {(report.curated_metrics.tool_selection_accuracy * 100).toFixed(1)}%
              </div>
              <div className="k-delta tabular">
                vs {(report.raw_metrics.tool_selection_accuracy * 100).toFixed(1)}% raw (
                {report.deltas.accuracy_delta_pp >= 0 ? "+" : ""}
                {report.deltas.accuracy_delta_pp} pp)
              </div>
            </div>
            <div className="kpi-box">
              <div className="k-label">Schema Tokens</div>
              <div className="k-val tabular">
                {report.curated_metrics.schema_tokens.toLocaleString()}
              </div>
              <div className="k-delta tabular">
                vs {report.raw_metrics.schema_tokens.toLocaleString()} (-
                {report.deltas.schema_token_reduction_pct}%)
              </div>
            </div>
            <div className="kpi-box">
              <div className="k-label">Calls / Task</div>
              <div className="k-val tabular">{report.curated_metrics.calls_per_task.toFixed(2)}</div>
              <div className="k-delta tabular">
                vs {report.raw_metrics.calls_per_task.toFixed(2)} raw
              </div>
            </div>
            <div className="kpi-box">
              <div className="k-label">Est. Cost / Task</div>
              <div className="k-val tabular">${report.curated_metrics.cost_per_task_usd.toFixed(5)}</div>
              <div className="k-delta tabular">-{report.deltas.cost_reduction_pct}% vs raw</div>
            </div>
          </div>

          <div className="studio-panel" style={{ marginBottom: 20 }}>
            <div className="studio-panel-head">
              <h3>{lang === "ru" ? "Сравнительная визуализация" : "Side-by-Side Comparison"}</h3>
              <span className="mono" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                mode: {report.mode} ({report.model})
              </span>
            </div>
            <div className="eval-chart-bars">
              <div>
                <div className="bar-group-label tabular">
                  <span>
                    Schema Context Size (Raw {report.raw_metrics.tool_count} tools vs Curated{" "}
                    {report.curated_metrics.tool_count} tools)
                  </span>
                  <span>
                    {report.raw_metrics.schema_tokens.toLocaleString()} →{" "}
                    {report.curated_metrics.schema_tokens.toLocaleString()} tok
                  </span>
                </div>
                <div className="bar-track">
                  <div className="bar-fill-raw" style={{ width: "100%" }} />
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill-curated"
                    style={{
                      width: `${Math.round(
                        (report.curated_metrics.schema_tokens /
                          Math.max(1, report.raw_metrics.schema_tokens)) *
                          100
                      )}%`,
                    }}
                  />
                </div>
              </div>
              <div>
                <div className="bar-group-label tabular">
                  <span>Task Success Rate (Raw vs Curated)</span>
                  <span>
                    {(report.raw_metrics.success_rate * 100).toFixed(1)}% →{" "}
                    {(report.curated_metrics.success_rate * 100).toFixed(1)}%
                  </span>
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill-raw"
                    style={{ width: `${report.raw_metrics.success_rate * 100}%` }}
                  />
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill-curated"
                    style={{ width: `${report.curated_metrics.success_rate * 100}%` }}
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
                  Curated Won
                </button>
                <button
                  type="button"
                  className={traceFilter === "failed" ? "active" : ""}
                  onClick={() => setTraceFilter("failed")}
                >
                  Any Failed
                </button>
              </div>
            </div>

            <div className="data-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Task</th>
                    <th>Prompt & Expected Ops</th>
                    <th>Raw (1:1)</th>
                    <th>Curated</th>
                  </tr>
                </thead>
                <tbody>
                  {pairedRows.map(({ key, raw, cur }) => (
                    <tr key={key}>
                      <td className="mono">
                        <div>{cur.task_id}</div>
                        <span className="badge badge-neutral" style={{ marginTop: 4 }}>
                          {cur.category}
                        </span>
                      </td>
                      <td>
                        <div style={{ fontSize: 13 }}>{cur.prompt}</div>
                        <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 4 }}>
                          expected: {cur.expected_operations.join(" → ")}
                        </div>
                        {raw?.failure_reason && (
                          <div style={{ fontSize: 12, color: "var(--danger-ink)", marginTop: 4 }}>
                            raw failure: {raw.failure_reason}
                          </div>
                        )}
                      </td>
                      <td>
                        <span className={`badge ${raw?.success ? "badge-ok" : "badge-danger"}`}>
                          {raw?.success ? "PASS" : "FAIL"}
                        </span>
                        <div className="mono" style={{ fontSize: 11.5, marginTop: 4 }}>
                          {raw?.calls.length ?? 0} call(s)
                        </div>
                      </td>
                      <td>
                        <span className={`badge ${cur.success ? "badge-ok" : "badge-danger"}`}>
                          {cur.success ? "PASS" : "FAIL"}
                        </span>
                        <div className="mono" style={{ fontSize: 11.5, marginTop: 4 }}>
                          {cur.calls.length} call(s)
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
