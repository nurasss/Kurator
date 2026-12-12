import { useEffect, useRef, useState } from "react";
import { fetchExportConfigs, syncSpec } from "../../api";
import { OperationDiff } from "./OperationDiff";
import type { ExportConfigsResponse, Lang, ParsedSpec, SyncDiffResponse } from "../../types";

export interface AppliedSync {
  manifestYaml: string;
  specContent: string;
  specHash: string;
  parsedSpec: ParsedSpec;
}

const DEMO_SLUGS = new Set(["github-dev", "kaspi-merchant-kz"]);

function defaultManifestPath(slug: string): string {
  return DEMO_SLUGS.has(slug) ? `./examples/${slug}/tools.yaml` : "./tools.yaml";
}

interface SyncExportTabProps {
  parsedSpec: ParsedSpec;
  lang: Lang;
  specContent: string;
  v2SpecDefault: string;
  manifestYaml: string;
  slug: string;
  readonly: boolean;
  onApplySynced: (applied: AppliedSync) => Promise<void>;
}

export function SyncExportTab({
  parsedSpec,
  lang,
  specContent,
  v2SpecDefault,
  manifestYaml,
  slug,
  readonly,
  onApplySynced,
}: SyncExportTabProps) {
  const [manifestPath, setManifestPath] = useState(defaultManifestPath(slug));
  const [newSpecText, setNewSpecText] = useState(v2SpecDefault || specContent);
  const [diffResult, setDiffResult] = useState<SyncDiffResponse | null>(null);
  const [before, setBefore] = useState(parsedSpec.operations);
  const [exportsData, setExportsData] = useState<ExportConfigsResponse | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    setNewSpecText(v2SpecDefault || specContent);
    setDiffResult(null);
  }, [slug, v2SpecDefault]);

  useEffect(() => {
    setManifestPath(defaultManifestPath(slug));
  }, [slug]);

  useEffect(() => {
    let active = true;
    setExportError(null);
    setExportsData(null);
    fetchExportConfigs({
      manifest_yaml: manifestYaml,
      server_slug: `kurator-${slug}`,
      manifest_path: manifestPath.trim() || "./tools.yaml",
      readonly,
      port: 8080,
    })
      .then((data) => {
        if (active) setExportsData(data);
      })
      .catch((error) => {
        if (active) setExportError(error instanceof Error ? error.message : String(error));
      });
    return () => { active = false; };
  }, [manifestYaml, slug, readonly, manifestPath]);

  const runSync = async (apply: boolean) => {
    setBusy(true);
    setSyncError(null);
    try {
      const res = await syncSpec({
        old_spec_content: specContent,
        new_spec_content: newSpecText,
        manifest_yaml: manifestYaml,
        apply,
      });
      if (!mounted.current) return;
      setBefore(parsedSpec.operations);
      if (apply) {
        await onApplySynced({
          manifestYaml: res.manifest_yaml,
          specContent: newSpecText,
          specHash: res.spec_hash,
          parsedSpec: res.parsed_spec,
        });
      }
      setDiffResult(res);
    } catch (err) {
      setSyncError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const copyBlock = (id: string, value: string) => {
    navigator.clipboard?.writeText(value).catch(() => {});
    setCopiedId(id);
    window.setTimeout(() => setCopiedId(null), 1500);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
      {/* Spec Sync Section */}
      <div className="studio-panel">
        <div className="studio-panel-head">
          <div>
            <h3>
              {lang === "ru"
                ? "Обновление спецификации (kurator sync)"
                : "Non-Destructive Spec Sync (kurator sync)"}
            </h3>
            <p style={{ fontSize: 13, color: "var(--ink-secondary)", marginTop: 4 }}>
              {lang === "ru"
                ? "Сравните новую версию OpenAPI со старым spec_hash. Все ваши ручные правки в tools.yaml сохраняются без перезаписи."
                : "Diff an updated OpenAPI spec against spec_hash. All manual edits in tools.yaml are preserved untouched."}
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {v2SpecDefault && (
              <button
                id="sync-load-v2-btn"
                type="button"
                className="btn btn-sm"
                onClick={() => setNewSpecText(v2SpecDefault)}
              >
                Load Demo Spec v2
              </button>
            )}
            <button
              id="sync-dry-run-btn"
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busy}
              onClick={() => runSync(false)}
            >
              Compute Diff
            </button>
            <button
              id="sync-apply-btn"
              type="button"
              className="btn btn-curated btn-sm"
              disabled={busy}
              onClick={() => runSync(true)}
            >
              Apply Sync (Preserve Edits)
            </button>
          </div>
        </div>

        {syncError && (
          <div className="alert alert-error" style={{ marginBottom: 12 }}>
            {syncError}
          </div>
        )}

        <div className="studio-split">
          <div>
            <label style={{ display: "block", fontSize: 12.5, fontWeight: 600, marginBottom: 6 }}>
              Updated OpenAPI YAML / JSON (v2)
            </label>
            <textarea
              id="sync-v2-textarea"
              className="textarea"
              rows={14}
              readOnly={busy}
              value={newSpecText}
              onChange={(e) => {
                setNewSpecText(e.target.value);
                setDiffResult(null);
                setSyncError(null);
              }}
            />
          </div>

          <div>
            {diffResult ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div className={`alert ${diffResult.applied ? "alert-ok" : "alert-warn"}`}>
                  <strong>
                    {diffResult.applied
                      ? "Sync Applied (existing tools preserved)"
                      : diffResult.diff.spec_hash_changed
                        ? "Spec drift detected"
                        : "Spec unchanged"}
                  </strong>
                </div>

                <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                  <span className="badge badge-ok">
                    +{diffResult.diff.added_operations.length} added
                  </span>
                  <span className="badge badge-danger">
                    -{diffResult.diff.removed_operations.length} removed
                  </span>
                  <span className="badge badge-warn">
                    {diffResult.diff.affected_tools.length} affected tools
                  </span>
                  <span className="badge badge-neutral">
                    {diffResult.diff.unchanged_tools.length} preserved untouched
                  </span>
                </div>

                <OperationDiff before={before} result={diffResult} lang={lang} />
                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Change</th>
                        <th>Operation</th>
                        <th>Details</th>
                      </tr>
                    </thead>
                    <tbody>
                      {diffResult.diff.changed_operations.map((ch, i) => (
                        <tr key={i}>
                          <td>
                            <span
                              className={`badge ${
                                ch.change_type === "added"
                                  ? "badge-ok"
                                  : ch.change_type === "removed"
                                    ? "badge-danger"
                                    : "badge-warn"
                              }`}
                            >
                              {ch.change_type}
                            </span>
                          </td>
                          <td className="mono">{ch.operation_id}</td>
                          <td style={{ fontSize: 12.5 }}>{ch.details}</td>
                        </tr>
                      ))}
                      {diffResult.diff.changed_operations.length === 0 && (
                        <tr>
                          <td colSpan={3} style={{ color: "var(--ink-muted)" }}>
                            No operation changes detected.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : (
              <div style={{ padding: 20, border: "1px dashed var(--border-strong)", borderRadius: 8, color: "var(--ink-secondary)", fontSize: 13.5 }}>
                {lang === "ru"
                  ? "Нажмите «Compute Diff», чтобы увидеть добавленные, удалённые и изменённые операции между текущей спекой и v2."
                  : "Click Compute Diff to inspect added, removed, and modified operations between v1 and v2."}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Export Configs */}
        <div className="studio-panel">
          <div className="studio-panel-head">
            <h3>{lang === "ru" ? "Экспорт и подключение к MCP-клиентам" : "Export Client Configs & CI"}</h3>
            <span className="badge badge-neutral">
              {readonly ? "--readonly active" : "read + write"}
            </span>
          </div>

          <div style={{ marginBottom: 12 }}>
            <label
              htmlFor="export-manifest-path"
              style={{ display: "block", fontSize: 12.5, fontWeight: 600, marginBottom: 6 }}
            >
              {lang === "ru" ? "Путь к tools.yaml" : "Path to tools.yaml"}
            </label>
            <input
              id="export-manifest-path"
              className="input"
              type="text"
              value={manifestPath}
              onChange={(e) => setManifestPath(e.target.value)}
            />
          </div>

          {exportError && <div className="alert alert-error">{exportError}</div>}
          {exportsData && <div className="studio-split">
            <div className="code-panel">
              <div className="code-panel-bar">
                <span>Claude Desktop (claude_desktop_config.json)</span>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  style={{ color: "#f2efe9" }}
                  onClick={() => copyBlock("claude", exportsData.claude_desktop_json)}
                >
                  {copiedId === "claude" ? "Copied" : "Copy"}
                </button>
              </div>
              <pre>{exportsData.claude_desktop_json}</pre>
            </div>

            <div className="code-panel">
              <div className="code-panel-bar">
                <span>Cursor (.cursor/mcp.json)</span>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  style={{ color: "#f2efe9" }}
                  onClick={() => copyBlock("cursor", exportsData.cursor_mcp_json)}
                >
                  {copiedId === "cursor" ? "Copied" : "Copy"}
                </button>
              </div>
              <pre>{exportsData.cursor_mcp_json}</pre>
            </div>

            <div className="code-panel">
              <div className="code-panel-bar">
                <span>CLI & Docker Serve</span>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  style={{ color: "#f2efe9" }}
                  onClick={() => copyBlock("docker", `${exportsData.cli_serve_stdio}\n${exportsData.docker_command}`)}
                >
                  {copiedId === "docker" ? "Copied" : "Copy"}
                </button>
              </div>
              <p id="docker-unpublished-note" style={{ fontSize: 12.5, margin: "8px 0", color: "var(--ink-secondary)" }}>
                {lang === "ru"
                  ? "Образ Docker ещё не опубликован: сначала соберите kurator:local из репозитория."
                  : "No Docker image is published yet: build kurator:local from a repository checkout first."}
              </p>
              <pre>{`${exportsData.cli_serve_stdio}\n${exportsData.cli_serve_http}\n\n${exportsData.docker_command}`}</pre>
            </div>

            <div className="code-panel">
              <div className="code-panel-bar">
                <span>{lang === "ru" ? "Локальная проверка (sh)" : "Local CI gate (sh)"}</span>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  style={{ color: "#f2efe9" }}
                  onClick={() => copyBlock("ci", exportsData.local_ci_script)}
                >
                  {copiedId === "ci" ? "Copied" : "Copy"}
                </button>
              </div>
              <pre>{exportsData.local_ci_script}</pre>
            </div>
          </div>}
        </div>
    </div>
  );
}
