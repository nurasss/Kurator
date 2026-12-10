import { useEffect, useState } from "react";
import { callPlaygroundTool } from "../../api";
import type { Lang, ManifestData, PlaygroundCallResponse, ToolSpec } from "../../types";

interface PlaygroundTabProps {
  lang: Lang;
  specContent: string;
  manifestYaml: string;
  manifest: ManifestData;
  readonly: boolean;
}

function defaultArgValue(name: string, type: string, enumVals?: unknown[] | null): unknown {
  if (enumVals && enumVals.length > 0) return enumVals[0];
  if (type === "integer") return 42;
  if (type === "number") return 1000;
  if (type === "boolean") return true;
  if (type === "array") return ["enhancement"];
  if (type === "object") return { key: "value" };
  const lower = name.toLowerCase();
  if (lower.includes("owner")) return "kurator-org";
  if (lower.includes("repo")) return "mcp-gateway";
  if (lower.includes("order")) return "ORD-KZ-90412";
  if (lower.includes("sku")) return "SKU-IPH16-256-BLK";
  if (lower.includes("city")) return "Almaty";
  return `sample_${name}`;
}

export function PlaygroundTab({
  lang,
  specContent,
  manifestYaml,
  manifest,
  readonly,
}: PlaygroundTabProps) {
  const [selectedName, setSelectedName] = useState<string>(manifest.tools[0]?.name ?? "");
  const [formValues, setFormValues] = useState<Record<string, unknown>>({});
  const [running, setRunning] = useState(false);
  const [response, setResponse] = useState<PlaygroundCallResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const selectedTool: ToolSpec | undefined =
    manifest.tools.find((t) => t.name === selectedName) ?? manifest.tools[0];

  useEffect(() => {
    if (!selectedTool) return;
    const init: Record<string, unknown> = {};
    for (const [k, spec] of Object.entries(selectedTool.inputs)) {
      if (spec.required || spec.default != null || (spec.enum && spec.enum.length > 0)) {
        init[k] =
          spec.default != null
            ? spec.default
            : defaultArgValue(k, spec.type, spec.enum);
      }
    }
    setFormValues(init);
    setErrorMsg(null);
  }, [selectedTool?.name]);

  const execute = async () => {
    if (!selectedTool) return;
    setRunning(true);
    setErrorMsg(null);
    setResponse(null);
    try {
      const cleanedArgs: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(formValues)) {
        if (v === "" || v === undefined) continue;
        const spec = selectedTool.inputs[k];
        if (spec?.type === "integer" && typeof v === "string") {
          cleanedArgs[k] = Number.parseInt(v, 10);
        } else if (spec?.type === "number" && typeof v === "string") {
          cleanedArgs[k] = Number.parseFloat(v);
        } else if (spec?.type === "array" && typeof v === "string") {
          cleanedArgs[k] = v.split(",").map((s) => s.trim()).filter(Boolean);
        } else {
          cleanedArgs[k] = v;
        }
      }

      const res = await callPlaygroundTool({
        spec_content: specContent,
        manifest_yaml: manifestYaml,
        tool_name: selectedTool.name,
        arguments: cleanedArgs,
        readonly,
      });
      setResponse(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  };

  if (!selectedTool) {
    return <div className="alert alert-warn">No tools defined in manifest.</div>;
  }

  const isToolReadonly = selectedTool.effective_readonly ?? selectedTool.readonly ?? true;

  return (
    <div className="playground-grid">
      {/* Tool List */}
      <div className="studio-panel">
        <div className="studio-panel-head">
          <h3>MCP Tools ({manifest.tools.length})</h3>
        </div>
        {manifest.tools.map((tool) => {
          const ro = tool.effective_readonly ?? tool.readonly ?? true;
          const locked = readonly && !ro;
          return (
            <button
              key={tool.name}
              id={`pg-tool-${tool.name}`}
              type="button"
              className={`pg-tool-item ${selectedTool.name === tool.name ? "active" : ""} ${
                locked ? "locked" : ""
              }`}
              onClick={() => setSelectedName(tool.name)}
            >
              <div style={{ display: "flex", justifyContent: "space-between", gap: 6, alignItems: "center" }}>
                <span className="mono" style={{ fontSize: 12.5, fontWeight: 600 }}>
                  {tool.name}
                </span>
                <span className={`badge ${locked ? "badge-danger" : ro ? "badge-ok" : "badge-warn"}`}>
                  {locked ? "blocked" : ro ? "read" : "write"}
                </span>
              </div>
              <div style={{ fontSize: 11.5, color: "var(--ink-secondary)", marginTop: 4 }}>
                {tool.steps.map((s) => s.call).join(" → ")}
              </div>
            </button>
          );
        })}
      </div>

      {/* Input Form */}
      <div className="studio-panel">
        <div className="studio-panel-head">
          <h3 className="mono" style={{ fontSize: 16 }}>
            {selectedTool.name}
          </h3>
          <span className={`badge ${isToolReadonly ? "badge-ok" : "badge-warn"}`}>
            {isToolReadonly ? "readonly" : "mutating"}
          </span>
        </div>

        <p style={{ fontSize: 13.5, color: "var(--ink-secondary)", marginBottom: 16 }}>
          {selectedTool.description}
        </p>

        {readonly && !isToolReadonly && (
          <div className="alert alert-warn" style={{ marginBottom: 14 }}>
            {lang === "ru"
              ? "Режим --readonly включён. Попробуйте нажать «Выполнить», чтобы увидеть реальную серверную блокировку."
              : "--readonly is enabled. Click Execute to verify server-side ReadOnlyViolationError."}
          </div>
        )}

        <div style={{ display: "flex", flexDirection: "column", gap: 12, marginBottom: 18 }}>
          {Object.keys(selectedTool.inputs).length === 0 ? (
            <div className="mono" style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
              No input parameters required.
            </div>
          ) : (
            Object.entries(selectedTool.inputs).map(([key, spec]) => {
              const val = formValues[key];
              return (
                <div key={key}>
                  <label
                    htmlFor={`pg-arg-${key}`}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      fontSize: 12.5,
                      fontWeight: 600,
                      marginBottom: 4,
                    }}
                  >
                    <span className="mono">
                      {key} {spec.required ? "*" : ""}
                    </span>
                    <span className="mono" style={{ color: "var(--ink-muted)" }}>
                      {spec.type}
                    </span>
                  </label>
                  {spec.enum && spec.enum.length > 0 ? (
                    <select
                      id={`pg-arg-${key}`}
                      className="select"
                      value={String(val ?? "")}
                      onChange={(e) => setFormValues({ ...formValues, [key]: e.target.value })}
                    >
                      <option value="">-- optional --</option>
                      {spec.enum.map((opt) => (
                        <option key={String(opt)} value={String(opt)}>
                          {String(opt)}
                        </option>
                      ))}
                    </select>
                  ) : spec.type === "boolean" ? (
                    <select
                      id={`pg-arg-${key}`}
                      className="select"
                      value={String(val ?? "")}
                      onChange={(e) =>
                        setFormValues({
                          ...formValues,
                          [key]: e.target.value === "true" ? true : e.target.value === "false" ? false : "",
                        })
                      }
                    >
                      <option value="">-- optional --</option>
                      <option value="true">true</option>
                      <option value="false">false</option>
                    </select>
                  ) : (
                    <input
                      id={`pg-arg-${key}`}
                      className="input"
                      value={
                        Array.isArray(val)
                          ? val.join(", ")
                          : val === undefined
                            ? ""
                            : String(val)
                      }
                      onChange={(e) => setFormValues({ ...formValues, [key]: e.target.value })}
                    />
                  )}
                  {spec.description && (
                    <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 3 }}>
                      {spec.description}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>

        <button
          id="pg-execute-btn"
          type="button"
          className="btn btn-primary"
          style={{ width: "100%" }}
          disabled={running}
          onClick={execute}
        >
          {running
            ? lang === "ru"
              ? "Выполнение через Mock API…"
              : "Calling Mock API…"
            : lang === "ru"
              ? "Выполнить тул (Mock API)"
              : "Execute Tool (Mock API)"}
        </button>
      </div>

      {/* Response & Redacted Trace */}
      <div className="studio-panel">
        <div className="studio-panel-head">
          <h3>{lang === "ru" ? "Трасса и MCP-ответ" : "Execution Trace & MCP Output"}</h3>
          {response && (
            <span className="badge badge-ok tabular">{response.result.duration_ms} ms</span>
          )}
        </div>

        {errorMsg && (
          <div id="pg-error-banner" className="alert alert-error" style={{ marginBottom: 14 }}>
            {errorMsg}
          </div>
        )}

        {!response && !errorMsg && (
          <p style={{ fontSize: 13.5, color: "var(--ink-secondary)" }}>
            {lang === "ru"
              ? "Нажмите «Выполнить тул», чтобы прогнать реальный KuratorRuntime через встроенный OpenAPI Mock и проверить цепочки вызовов, output.pick и защиту от утечки секретов."
              : "Click Execute Tool to run real KuratorRuntime against the built-in OpenAPI Mock and inspect chained HTTP steps, output.pick, and redacted logs."}
          </p>
        )}

        {response && (
          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div>
              <h4 style={{ fontSize: 13, marginBottom: 8 }}>
                HTTP Steps ({response.result.steps.length})
              </h4>
              {response.result.steps.map((st) => (
                <div
                  key={st.step_index}
                  style={{
                    padding: "8px 10px",
                    border: "1px solid var(--border-hairline)",
                    borderRadius: 6,
                    marginBottom: 6,
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <span className="mono" style={{ fontWeight: 600 }}>
                      {st.method} {st.operation_id}
                    </span>
                    <span className="badge badge-ok tabular">
                      HTTP {st.status_code} · {st.duration_ms} ms
                    </span>
                  </div>
                  <div className="mono" style={{ color: "var(--ink-muted)", marginTop: 3, wordBreak: "break-all" }}>
                    {st.url}
                  </div>
                </div>
              ))}
            </div>

            <div className="code-panel">
              <div className="code-panel-bar">
                <span>MCP Output (_kurator_untrusted_data)</span>
                <span>truncated: {String(response.result.output.truncated)}</span>
              </div>
              <pre>{JSON.stringify(response.result.output, null, 2)}</pre>
            </div>

            <div className="code-panel">
              <div className="code-panel-bar">
                <span>Redacted Structured Log (stderr)</span>
                <span>secrets scrubbed</span>
              </div>
              <pre>{JSON.stringify(response.logs, null, 2)}</pre>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
