import { lazy, Suspense, useState } from "react";
import type { OperationSpec } from "../../types";
import { ToolBuilder } from "./ToolBuilder";
import "../../styles/builder.css";
import { exportProject } from "../../api";
import type { Lang, ManifestData, ValidationResult } from "../../types";

const ManifestEditor = lazy(() => import("./ManifestEditor"));

interface CurateTabProps {
  operations: OperationSpec[];
  undo?: () => void;
  redo?: () => void;
  specContent: string;
  lang: Lang;
  manifestYaml: string;
  manifest: ManifestData;
  validation: ValidationResult;
  schemaTokens: number;
  rawSchemaTokens: number;
  busy: boolean;
  dirty: boolean;
  onChangeYaml: (yaml: string) => void;
  onRunCurate: (maxTools: number, mode: "heuristic" | "raw" | "llm") => Promise<void>;
  onValidate: (strict: boolean) => Promise<void>;
}

export function CurateTab({
  operations,
  undo,
  redo,
  specContent,
  lang,
  manifestYaml,
  manifest,
  validation,
  schemaTokens,
  rawSchemaTokens,
  busy,
  dirty,
  onChangeYaml,
  onRunCurate,
  onValidate,
}: CurateTabProps) {
  const [maxTools, setMaxTools] = useState<number>(7);
  const [mode, setMode] = useState<"heuristic" | "raw" | "llm">("heuristic");
  const [strict, setStrict] = useState<boolean>(true);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");
  const [builder, setBuilder] = useState(false);
  const [monaco, setMonaco] = useState(false);

  const reductionPct =
    rawSchemaTokens > 0
      ? Math.round((1 - schemaTokens / rawSchemaTokens) * 1000) / 10
      : 0;

  const download = (blob: Blob, filename: string) => {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const downloadProject = async () => {
    setExporting(true);
    setExportError("");
    try {
      download(await exportProject(specContent, manifestYaml), "kurator-project.zip");
    } catch (err) {
      setExportError(err instanceof Error ? err.message : String(err));
    } finally {
      setExporting(false);
    }
  };

  return (
    <div>
      <div className="controls-row">
        <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
          <span>Max tools:</span>
          <input
            id="curate-max-tools-range"
            type="range"
            min={3}
            max={12}
            value={maxTools}
            onChange={(e) => setMaxTools(Number(e.target.value))}
          />
          <strong className="mono tabular">{maxTools}</strong>
        </label>

        <div className="segmented">
          {(["heuristic", "raw", "llm"] as const).map((m) => (
            <button
              key={m}
              id={`curate-mode-${m}`}
              type="button"
              className={mode === m ? "active" : ""}
              onClick={() => setMode(m)}
            >
              {m === "heuristic" ? "Offline Heuristic" : m === "raw" ? "Raw 1:1" : "Live LLM"}
            </button>
          ))}
        </div>

        <button
          id="run-curate-btn"
          type="button"
          className="btn btn-primary btn-sm"
          disabled={busy}
          onClick={() => onRunCurate(maxTools, mode)}
        >
          {busy
            ? lang === "ru"
              ? "Курирование…"
              : "Curating…"
            : lang === "ru"
              ? "Пересобрать манифест"
              : "Run Curate"}
        </button>

        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13, marginLeft: "auto" }}>
          <input
            id="validate-strict-checkbox"
            type="checkbox"
            checked={strict}
            onChange={(e) => setStrict(e.target.checked)}
          />
          <span>--strict</span>
        </label>

        <button
          id="validate-manifest-btn"
          type="button"
          className="btn btn-sm"
          disabled={busy}
          onClick={() => onValidate(strict)}
        >
          {lang === "ru" ? "Проверить" : "Validate"}
        </button>

        <button
          id="download-yaml-btn"
          type="button"
          className="btn btn-sm"
          onClick={() => download(new Blob([manifestYaml], { type: "text/yaml;charset=utf-8" }), "tools.yaml")}
        >
          tools.yaml ↓
        </button>
        <button
          id="download-project-btn"
          type="button"
          className="btn btn-sm"
          disabled={dirty || busy || exporting || !validation.valid}
          title="openapi.yaml + tools.yaml"
          onClick={downloadProject}
        >
          {exporting ? "…" : lang === "ru" ? "Проект ZIP ↓" : "Project ZIP ↓"}
        </button>
      </div>
      {exportError && !dirty && <div className="alert alert-error" role="alert">{exportError}</div>}

      {/* Validation Status */}
      {dirty ? (
        <div className="alert alert-warn" role="status" style={{ marginBottom: 16 }}>
          {lang === "ru"
            ? "Проверьте изменения YAML, чтобы обновить список инструментов и продолжить."
            : "Validate your YAML edits to update the tool list and continue."}
        </div>
      ) : !validation.valid ? (
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          <strong>{lang === "ru" ? "Ошибки валидации:" : "Validation errors:"}</strong>
          <ul style={{ margin: "6px 0 0 18px", padding: 0 }}>
            {validation.errors.map((e, i) => (
              <li key={i} className="mono" style={{ fontSize: 12.5 }}>
                [{e.path}] {e.message}
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <div className="alert alert-ok" style={{ marginBottom: 16 }}>
          <strong>VALID</strong> · {manifest.tools.length} tools · {manifest.excluded.length}{" "}
          excluded · coverage {(validation.coverage_ratio * 100).toFixed(0)}% · schema{" "}
          {schemaTokens.toLocaleString()} tokens ({reductionPct < 0 ? "+" : ""}{-reductionPct}% vs raw)
        </div>
      )}

      {!dirty && validation.warnings.length > 0 && (
        <div className="alert alert-warn" style={{ marginBottom: 16 }}>
          <strong>Warnings ({validation.warnings.length}):</strong>
          <ul style={{ margin: "4px 0 0 18px", padding: 0 }}>
            {validation.warnings.map((w, i) => (
              <li key={i} className="mono" style={{ fontSize: 12 }}>
                [{w.path}] {w.message}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="controls-row">
        <div className="segmented">
          <button className={!builder ? "active" : ""} onClick={() => setBuilder(false)}>
            {lang === "ru" ? "Обзор" : "Overview"}
          </button>
          <button id="open-builder" className={builder ? "active" : ""} onClick={() => setBuilder(true)}>
            {lang === "ru" ? "Конструктор шагов" : "Step builder"}
          </button>
        </div>
        <button id="yaml-undo" className="btn btn-sm" disabled={!undo || busy} onClick={undo}>
          ↶ {lang === "ru" ? "Отменить" : "Undo"}
        </button>
        <button id="yaml-redo" className="btn btn-sm" disabled={!redo || busy} onClick={redo}>
          ↷ {lang === "ru" ? "Повторить" : "Redo"}
        </button>
      </div>
      <div className="studio-split">
        {/* Visual Tool Cards */}
        <div className="studio-panel">
          {builder ? <ToolBuilder lang={lang} busy={busy} operations={operations}
            yaml={manifestYaml} onChange={onChangeYaml} /> : <>
          <div className="studio-panel-head">
            <h3>
              {lang === "ru" ? "Курированные MCP-инструменты" : "Curated MCP Tools"} (
              {manifest.tools.length})
            </h3>
            <span className="badge badge-neutral">
              auth: {manifest.auth.type} {manifest.auth.env ? `(${manifest.auth.env})` : ""}
            </span>
          </div>

          <div className="tool-card-list">
            {manifest.tools.map((tool) => {
              const isReadOnly = tool.effective_readonly ?? tool.readonly ?? true;
              return (
                <div key={tool.name} className="tool-card">
                  <div className="tool-card-head">
                    <span className="mono" style={{ fontWeight: 700, fontSize: 13.5 }}>
                      {tool.name}
                    </span>
                    <div style={{ display: "flex", gap: 6 }}>
                      {tool.steps.length > 1 && (
                        <span className="badge badge-accent">chain×{tool.steps.length}</span>
                      )}
                      <span className={`badge ${isReadOnly ? "badge-ok" : "badge-warn"}`}>
                        {isReadOnly ? "readonly" : "mutating"}
                      </span>
                    </div>
                  </div>
                  <p style={{ fontSize: 13, color: "var(--ink-secondary)", marginBottom: 8 }}>
                    {tool.description}
                  </p>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                    {Object.entries(tool.inputs).map(([k, spec]) => (
                      <span key={k} className="badge badge-neutral">
                        {k}: {spec.type}
                        {spec.required ? "*" : ""}
                      </span>
                    ))}
                  </div>
                  <div className="chain-flow">
                    {tool.steps.map((step, idx) => (
                      <span key={`${step.call}-${idx}`} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                        <span className="chain-step">
                          {step.call}
                          {step.save_as ? ` → $${step.save_as}` : ""}
                        </span>
                        {idx < tool.steps.length - 1 && <span className="chain-arrow">→</span>}
                      </span>
                    ))}
                    {tool.output?.pick && tool.output.pick.length > 0 && (
                      <span className="badge badge-ok" style={{ marginLeft: "auto" }}>
                        pick: {tool.output.pick.slice(0, 3).join(", ")}
                        {tool.output.pick.length > 3 ? "…" : ""}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          <div style={{ marginTop: 18 }}>
            <h4 style={{ fontSize: 14, marginBottom: 8 }}>
              excluded ({manifest.excluded.length})
            </h4>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {manifest.excluded.map((op) => (
                <span key={op} className="badge badge-neutral">
                  {op}
                </span>
              ))}
            </div>
          </div>
          </>}
        </div>

        {/* Editable YAML */}
        <div className="studio-panel">
          <div className="studio-panel-head">
            <h3>tools.yaml</h3>
            <div className="segmented">
              <button className={!monaco ? "active" : ""} onClick={() => setMonaco(false)}>
                {lang === "ru" ? "Текст" : "Text"}
              </button>
              <button id="open-monaco" className={monaco ? "active" : ""} onClick={() => setMonaco(true)}>
                Monaco
              </button>
            </div>
          </div>
          {monaco ? <Suspense fallback={<p>Monaco…</p>}>
            <ManifestEditor lang={lang} busy={busy} operations={operations} yaml={manifestYaml} onChange={onChangeYaml} />
          </Suspense> : <textarea
            id="tools-yaml-editor"
            className="textarea"
            readOnly={busy}
            rows={34}
            value={manifestYaml}
            onChange={(e) => onChangeYaml(e.target.value)}
            spellCheck={false}
          />}
        </div>
      </div>
    </div>
  );
}
