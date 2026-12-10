import { useMemo, useState } from "react";
import type { Lang, ParsedSpec } from "../../types";

interface IngestTabProps {
  spec: ParsedSpec;
  lang: Lang;
}

export function IngestTab({ spec, lang }: IngestTabProps) {
  const [search, setSearch] = useState("");
  const [methodFilter, setMethodFilter] = useState<string>("ALL");
  const [expandedOp, setExpandedOp] = useState<string | null>(null);

  const filteredOps = useMemo(() => {
    const q = search.trim().toLowerCase();
    return spec.operations.filter((op) => {
      if (methodFilter !== "ALL" && op.method !== methodFilter) return false;
      if (!q) return true;
      return (
        op.operation_id.toLowerCase().includes(q) ||
        op.path.toLowerCase().includes(q) ||
        op.summary.toLowerCase().includes(q) ||
        op.tags.some((t) => t.toLowerCase().includes(q))
      );
    });
  }, [spec.operations, search, methodFilter]);

  return (
    <div>
      <div className="kpi-strip">
        <div className="kpi-box">
          <div className="k-label">OpenAPI</div>
          <div className="k-val tabular">{spec.openapi_version}</div>
          <div className="k-delta" style={{ color: "var(--ink-secondary)" }}>
            v{spec.version}
          </div>
        </div>
        <div className="kpi-box">
          <div className="k-label">{lang === "ru" ? "Операций" : "Operations"}</div>
          <div className="k-val tabular">{spec.quality.total_operations}</div>
          <div className="k-delta" style={{ color: "var(--ink-secondary)" }}>
            {spec.quality.readonly_operations} read / {spec.quality.mutating_operations} write
          </div>
        </div>
        <div className="kpi-box">
          <div className="k-label">Raw Schema Tokens</div>
          <div className="k-val tabular">{spec.raw_schema_tokens.toLocaleString()}</div>
          <div className="k-delta" style={{ color: "var(--warn-ink)" }}>
            1:1 uncurated baseline
          </div>
        </div>
        <div className="kpi-box">
          <div className="k-label">Base URL</div>
          <div className="mono" style={{ fontSize: 12, marginTop: 6, wordBreak: "break-all" }}>
            {spec.base_url}
          </div>
        </div>
        <div className="kpi-box">
          <div className="k-label">Spec Hash</div>
          <div className="mono" style={{ fontSize: 12, marginTop: 6 }}>
            {spec.spec_hash.slice(0, 20)}…
          </div>
        </div>
      </div>

      {spec.quality.warnings.length > 0 && (
        <div className="alert alert-warn" style={{ marginBottom: 16 }}>
          <strong>{lang === "ru" ? "Диагностика спеки:" : "Spec quality diagnostics:"}</strong>
          <ul style={{ margin: "6px 0 0 18px", padding: 0 }}>
            {spec.quality.warnings.map((w, idx) => (
              <li key={idx}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="controls-row">
        <input
          id="ingest-search-input"
          className="input"
          style={{ maxWidth: 320 }}
          placeholder={
            lang === "ru"
              ? "Поиск по operationId, path или тегу…"
              : "Filter by operationId, path, or tag…"
          }
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <div className="segmented">
          {["ALL", "GET", "POST", "PATCH", "PUT", "DELETE"].map((m) => (
            <button
              key={m}
              type="button"
              className={methodFilter === m ? "active" : ""}
              onClick={() => setMethodFilter(m)}
            >
              {m}
            </button>
          ))}
        </div>
        <span className="mono" style={{ fontSize: 12, color: "var(--ink-muted)", marginLeft: "auto" }}>
          {filteredOps.length} / {spec.operations.length}
        </span>
      </div>

      <div className="data-table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Method</th>
              <th>Path & OperationId</th>
              <th>Summary</th>
              <th>Params</th>
              <th>Tags</th>
            </tr>
          </thead>
          <tbody>
            {filteredOps.map((op) => {
              const isOpen = expandedOp === op.operation_id;
              return (
                <tr
                  key={op.operation_id}
                  onClick={() => setExpandedOp(isOpen ? null : op.operation_id)}
                  style={{ cursor: "pointer" }}
                >
                  <td>
                    <span
                      className={`badge ${
                        op.method === "GET"
                          ? "badge-ok"
                          : op.method === "DELETE"
                            ? "badge-danger"
                            : "badge-warn"
                      }`}
                    >
                      {op.method}
                    </span>
                  </td>
                  <td>
                    <div className="mono" style={{ fontWeight: 600, fontSize: 12.5 }}>
                      {op.operation_id}
                      {op.auto_generated_id && (
                        <span className="badge badge-accent" style={{ marginLeft: 6 }}>
                          synthesized
                        </span>
                      )}
                    </div>
                    <div className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                      {op.path}
                    </div>
                    {isOpen && (
                      <div
                        style={{
                          marginTop: 8,
                          padding: 10,
                          background: "var(--bg-subtle)",
                          borderRadius: 6,
                          fontSize: 12,
                        }}
                      >
                        <div>
                          <strong>Parameters:</strong>{" "}
                          {op.parameters.length > 0
                            ? op.parameters
                                .map(
                                  (p) =>
                                    `${p.name} (${p.location}${p.required ? ", req" : ""})`
                                )
                                .join(", ")
                            : "None"}
                        </div>
                        {op.request_body_schema && (
                          <pre style={{ marginTop: 6, fontSize: 11, overflowX: "auto" }}>
                            {JSON.stringify(op.request_body_schema, null, 2)}
                          </pre>
                        )}
                      </div>
                    )}
                  </td>
                  <td style={{ fontSize: 13, color: "var(--ink-secondary)" }}>
                    {op.summary || op.description || "—"}
                  </td>
                  <td className="mono tabular">{op.parameters.length}</td>
                  <td>
                    {op.tags.map((tg) => (
                      <span key={tg} className="badge badge-neutral" style={{ marginRight: 4 }}>
                        {tg}
                      </span>
                    ))}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
