import { useEffect, useState } from "react";
import { curateSpec, fetchExampleDetail, ingestSpec, validateManifest } from "../api";
import { Projects, type Project } from "../components/studio/Projects";
import { CurateTab } from "../components/studio/CurateTab";
import { EvalTab } from "../components/studio/EvalTab";
import { ImportSpecModal } from "../components/studio/ImportSpecModal";
import { IngestTab } from "../components/studio/IngestTab";
import { PlaygroundTab } from "../components/studio/PlaygroundTab";
import { SyncExportTab, type AppliedSync } from "../components/studio/SyncExportTab";
import { COPY } from "../i18n";
import type {
  EvalReport,
  Lang,
  ManifestData,
  ParsedSpec,
  StudioTabId,
  ValidationResult,
} from "../types";

interface StudioPageProps {
  lang: Lang;
  initialSlug: string;
  authVersion?: number;
}

export function StudioPage({ lang, initialSlug, authVersion = 0 }: StudioPageProps) {
  const t = COPY[lang].studio;
  const [slug, setSlug] = useState<string>(initialSlug || "github-dev");
  const [activeTab, setActiveTab] = useState<StudioTabId>("curate");
  const [readonly, setReadonly] = useState<boolean>(true);
  const [showImport, setShowImport] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(true);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState<boolean>(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [specContent, setSpecContent] = useState<string>("");
  const [v2SpecDefault, setV2SpecDefault] = useState<string>("");
  const [parsedSpec, setParsedSpec] = useState<ParsedSpec | null>(null);
  const [manifestYaml, setManifestYaml] = useState<string>("");
  const [history, setHistory] = useState<{ past: string[]; future: string[] }>({ past: [], future: [] });
  const [manifest, setManifest] = useState<ManifestData | null>(null);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [schemaTokens, setSchemaTokens] = useState<number>(0);
  // Bumped whenever the spec/manifest pair changes so Playground/Eval results are discarded.
  const [resultsEpoch, setResultsEpoch] = useState<number>(0);
  const [staleNotice, setStaleNotice] = useState<string | null>(null);

  const [initialReport, setInitialReport] = useState<EvalReport | null>(null);
  const [initialMd, setInitialMd] = useState<string>("");
  const [initialHtml, setInitialHtml] = useState<string>("");

  const loadDemo = async (targetSlug: string) => {
    setLoading(true);
    setLoadError(null);
    setStaleNotice(null);
    try {
      const detail = await fetchExampleDetail(targetSlug, readonly);
      setHistory({ past: [], future: [] });
      setDirty(false);
      setSlug(targetSlug);
      setSpecContent(detail.spec_yaml);
      setV2SpecDefault(detail.spec_v2_yaml);
      setParsedSpec(detail.parsed_spec);
      setManifestYaml(detail.manifest_yaml);
      setManifest(detail.manifest);
      setValidation(detail.validation);
      setSchemaTokens(detail.manifest_schema_tokens);
      setInitialReport(detail.eval_report);
      setInitialMd(detail.markdown_report);
      setInitialHtml(detail.html_report);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDemo(slug);
  }, [authVersion]);

  const clearResults = () => {
    setInitialReport(null);
    setInitialMd("");
    setInitialHtml("");
    setResultsEpoch((n) => n + 1);
  };

  const adoptManifest = (
    yaml: string,
    result: Awaited<ReturnType<typeof validateManifest>>
  ) => {
    setManifestYaml(yaml);
    setManifest({ ...result.manifest, tools: result.tools });
    setValidation(result.validation);
    setSchemaTokens(result.schema_tokens);
    setDirty(false);
  };

  const editYaml = (yaml: string, direction?: "undo" | "redo") => {
    if (yaml === manifestYaml || busy) return;
    // Limit memory for large imported manifests as well as long editing sessions.
    const limit = Math.max(1, Math.min(60, Math.floor(4_000_000 / (manifestYaml.length || 1))));
    setHistory(({ past, future }) => ({
      past: direction === "undo" ? past.slice(0, -1) : [...past, manifestYaml].slice(-limit),
      future: direction === "undo" ? [...future, manifestYaml] : direction === "redo" ? future.slice(0, -1) : [],
    }));
    setManifestYaml(yaml);
    setLoadError(null);
    if (!dirty) clearResults();
    setDirty(true);
  };

  const openProject = async (project: Project) => {
    setBusy(true);
    setLoadError(null);
    try {
      const { parsed_spec } = await ingestSpec({ content: project.spec, source_name: "openapi.yaml" });
      const checked = await validateManifest({
        spec_content: project.spec, manifest_yaml: project.yaml, strict: true,
      });
      setHistory({ past: [], future: [] });
      setSpecContent(project.spec);
      setParsedSpec(parsed_spec);
      setSlug("local-project");
      setV2SpecDefault("");
      adoptManifest(project.yaml, checked);
      setStaleNotice(null);
      clearResults();
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const generateManifest = async (
    content: string,
    source: string,
    maxTools: number,
    mode: "heuristic" | "raw" | "llm"
  ) => {
    const { manifest_yaml } = await curateSpec({
      spec_content: content,
      source_name: source,
      max_tools: maxTools,
      mode,
    });
    // Validation also supplies input schemas and effective read-only flags for Playground.
    const checked = await validateManifest({ spec_content: content, manifest_yaml, strict: true });
    adoptManifest(manifest_yaml, checked);
    clearResults();
    setStaleNotice(null);
  };

  const handleCurate = async (maxTools: number, mode: "heuristic" | "raw" | "llm") => {
    setBusy(true);
    setLoadError(null);
    try {
      await generateManifest(specContent, `${slug}.yaml`, maxTools, mode);
      setHistory(({ past }) => ({ past: [...past, manifestYaml].slice(-60), future: [] }));
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleValidate = async (strict: boolean) => {
    setBusy(true);
    setLoadError(null);
    try {
      const res = await validateManifest({
        spec_content: specContent,
        manifest_yaml: manifestYaml,
        strict,
      });
      adoptManifest(manifestYaml, res);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleImportedSpec = async (
    importedYaml: string,
    newParsed: ParsedSpec,
    label: string
  ) => {
    setBusy(true);
    setLoadError(null);
    try {
      // Keep the current workspace intact on failure. The modal displays the error.
      await generateManifest(importedYaml, label, 7, "heuristic");
      setHistory({ past: [], future: [] });
      setSlug(label.toLowerCase().replace(/[^a-z0-9-]+/g, "-") || "custom-api");
      setSpecContent(importedYaml);
      setV2SpecDefault("");
      setParsedSpec(newParsed);
      setActiveTab("curate");
    } finally {
      setBusy(false);
    }
  };

  const handleApplySynced = async (applied: AppliedSync) => {
    setBusy(true);
    setLoadError(null);
    try {
      const res = await validateManifest({
        spec_content: applied.specContent,
        manifest_yaml: applied.manifestYaml,
        strict: false,
      });
      adoptManifest(applied.manifestYaml, res);
      setHistory({ past: [], future: [] });
      setSpecContent(applied.specContent);
      setParsedSpec(applied.parsedSpec);
      setV2SpecDefault("");
      clearResults();
      setStaleNotice(
        lang === "ru"
          ? "Спецификация обновлена: прежние результаты Playground и Eval сброшены как устаревшие."
          : "Spec updated: previous Playground and Eval results were discarded as stale."
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="studio-shell" data-spec-hash={parsedSpec?.spec_hash ?? ""}>
      <div className="workbench-bar">
        <div className="container workbench-inner">
          <div className="workbench-left">
            <h1 style={{ fontSize: 18 }}>{t.title}</h1>
            <div className="segmented">
              <button
                id="demo-switch-github-dev"
                type="button"
                className={slug === "github-dev" ? "active" : ""}
                disabled={loading || busy}
                onClick={() => loadDemo("github-dev")}
              >
                GitHub Dev API
              </button>
              <button
                id="demo-switch-kaspi-merchant-kz"
                type="button"
                className={slug === "kaspi-merchant-kz" ? "active" : ""}
                disabled={loading || busy}
                onClick={() => loadDemo("kaspi-merchant-kz")}
              >
                Demo Marketplace KZ
              </button>
            </div>

            <button
              id="open-import-modal-btn"
              type="button"
              className="btn btn-sm"
              disabled={loading || busy}
              onClick={() => setShowImport(true)}
            >
              + {t.importSpec}
            </button>
          </div>

          <div className="workbench-right">
            {parsedSpec && manifest && validation && (
              <>
                <span className="badge badge-neutral tabular">
                  {parsedSpec.operations.length} ops → {manifest.tools.length} tools
                </span>
                {dirty ? (
                  <span className="badge badge-warn">{lang === "ru" ? "Не проверено" : "Unchecked"}</span>
                ) : (
                  <span className={`badge ${validation.valid ? "badge-ok" : "badge-danger"}`}>
                    {validation.valid ? "VALID" : `${validation.errors.length} err`}
                  </span>
                )}
              </>
            )}

            <button
              id="studio-readonly-toggle"
              type="button"
              disabled={loading || busy}
              className={`readonly-toggle ${readonly ? "active" : ""}`}
              onClick={() => {
                setReadonly((r) => !r);
                clearResults();
              }}
              aria-pressed={readonly}
            >
              <span>{readonly ? "LOCKED" : "OPEN"}</span>
              <span>{readonly ? t.readonlyOn : t.readonlyOff}</span>
            </button>
          </div>
        </div>
      </div>

      <div className="studio-tabs-bar">
        <div className="container studio-tabs" role="tablist">
          {(Object.keys(t.tabs) as StudioTabId[]).map((tabId) => (
            <button
              key={tabId}
              id={`studio-tab-${tabId}`}
              type="button"
              role="tab"
              disabled={busy || (dirty && tabId !== "curate" && tabId !== "ingest")}
              aria-selected={activeTab === tabId}
              className={`studio-tab ${activeTab === tabId ? "active" : ""}`}
              onClick={() => setActiveTab(tabId)}
            >
              {t.tabs[tabId]}
            </button>
          ))}
        </div>
      </div>

      <div className="container studio-content">
        {loadError && (
          <div className="alert alert-error" style={{ marginBottom: 16 }}>
            {loadError}
          </div>
        )}

        {staleNotice && (
          <div className="alert alert-warn" id="stale-results-notice" style={{ marginBottom: 16 }}>
            {staleNotice}
          </div>
        )}

        {loading || !parsedSpec || !manifest || !validation ? (
          <div className="studio-panel" style={{ padding: 32, textAlign: "center" }}>
            Loading Kurator Studio workbench…
          </div>
        ) : (
          <>
            {activeTab === "ingest" && <IngestTab spec={parsedSpec} lang={lang} />}
            {activeTab === "curate" && (
              <Projects lang={lang} spec={specContent} yaml={manifestYaml} busy={busy}
                canSave={!dirty && validation.valid} onOpen={openProject} />
            )}
            {activeTab === "curate" && (
              <CurateTab
                key={parsedSpec.spec_hash}
                operations={parsedSpec.operations}
                undo={history.past.length ? () => editYaml(history.past[history.past.length - 1], "undo") : undefined}
                redo={history.future.length ? () => editYaml(history.future[history.future.length - 1], "redo") : undefined}
                specContent={specContent}
                lang={lang}
                manifestYaml={manifestYaml}
                manifest={manifest}
                validation={validation}
                schemaTokens={schemaTokens}
                rawSchemaTokens={parsedSpec.raw_schema_tokens}
                busy={busy}
                dirty={dirty}
                onChangeYaml={editYaml}
                onRunCurate={handleCurate}
                onValidate={handleValidate}
              />
            )}
            {activeTab === "playground" && (
              <PlaygroundTab
                key={`pg-${resultsEpoch}`}
                lang={lang}
                specContent={specContent}
                manifestYaml={manifestYaml}
                manifest={manifest}
                readonly={readonly}
              />
            )}
            <div hidden={activeTab !== "eval"}>
              <EvalTab
                key={`ev-${resultsEpoch}`}
                lang={lang}
                specContent={specContent}
                manifestYaml={manifestYaml}
                readonly={readonly}
                initialReport={initialReport}
                initialMarkdown={initialMd}
                initialHtml={initialHtml}
              />
            </div>
            {activeTab === "sync" && (
              <SyncExportTab
                parsedSpec={parsedSpec}
                lang={lang}
                specContent={specContent}
                v2SpecDefault={v2SpecDefault}
                manifestYaml={manifestYaml}
                slug={slug}
                readonly={readonly}
                onApplySynced={handleApplySynced}
              />
            )}
          </>
        )}
      </div>

      {showImport && (
        <ImportSpecModal
          lang={lang}
          onClose={() => setShowImport(false)}
          onImported={handleImportedSpec}
        />
      )}
    </main>
  );
}
