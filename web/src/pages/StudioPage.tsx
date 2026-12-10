import { useEffect, useState } from "react";
import { curateSpec, fetchExampleDetail, validateManifest } from "../api";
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
  const [busy, setBusy] = useState<boolean>(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [specContent, setSpecContent] = useState<string>("");
  const [v2SpecDefault, setV2SpecDefault] = useState<string>("");
  const [parsedSpec, setParsedSpec] = useState<ParsedSpec | null>(null);
  const [manifestYaml, setManifestYaml] = useState<string>("");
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
      const detail = await fetchExampleDetail(targetSlug);
      setSlug(targetSlug);
      setSpecContent(detail.spec_yaml);
      setV2SpecDefault(detail.spec_v2_yaml);
      setParsedSpec(detail.parsed_spec);
      setManifestYaml(detail.manifest_yaml);
      setManifest(detail.manifest);
      setValidation(detail.validation);
      setSchemaTokens(detail.eval_report.curated_metrics.schema_tokens);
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

  const handleCurate = async (maxTools: number, mode: "heuristic" | "raw" | "llm") => {
    if (!specContent) return;
    setBusy(true);
    setLoadError(null);
    try {
      const res = await curateSpec({
        spec_content: specContent,
        source_name: `${slug}.yaml`,
        max_tools: maxTools,
        mode,
      });
      setManifestYaml(res.manifest_yaml);
      setManifest(res.manifest);
      setValidation(res.validation);
      const valRes = await validateManifest({
        spec_content: specContent,
        manifest_yaml: res.manifest_yaml,
        strict: true,
      });
      setManifest(valRes.manifest);
      setManifest({ ...valRes.manifest, tools: valRes.tools });
      setSchemaTokens(valRes.schema_tokens);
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
      setValidation(res.validation);
      setManifest({ ...res.manifest, tools: res.tools });
      setSchemaTokens(res.schema_tokens);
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
    setStaleNotice(null);
    setResultsEpoch((n) => n + 1);
    try {
      setSlug(label.toLowerCase().replace(/[^a-z0-9-]+/g, "-") || "custom-api");
      setSpecContent(importedYaml);
      setV2SpecDefault("");
      setParsedSpec(newParsed);
      const curated = await curateSpec({
        spec_content: importedYaml,
        source_name: label,
        max_tools: 7,
        mode: "heuristic",
      });
      setManifestYaml(curated.manifest_yaml);
      setManifest(curated.manifest);
      setValidation(curated.validation);
      setInitialReport(null);
      setActiveTab("curate");
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleApplySynced = async (applied: AppliedSync) => {
    // Adopt the spec the user actually synced to (never the bundled demo v2).
    setLoadError(null);
    setSpecContent(applied.specContent);
    setParsedSpec(applied.parsedSpec);
    setManifestYaml(applied.manifestYaml);
    setV2SpecDefault("");
    // Playground/eval results were produced against the previous spec: invalidate them.
    setInitialReport(null);
    setInitialMd("");
    setInitialHtml("");
    setResultsEpoch((n) => n + 1);
    setStaleNotice(
      lang === "ru"
        ? "Спецификация обновлена: прежние результаты Playground и Eval сброшены как устаревшие."
        : "Spec updated: previous Playground and Eval results were discarded as stale."
    );
    try {
      const res = await validateManifest({
        spec_content: applied.specContent,
        manifest_yaml: applied.manifestYaml,
        strict: false,
      });
      setManifest({ ...res.manifest, tools: res.tools });
      setValidation(res.validation);
      setSchemaTokens(res.schema_tokens);
    } catch (err) {
      setLoadError(
        (lang === "ru" ? "Повторная валидация не удалась: " : "Re-validation failed: ") +
          (err instanceof Error ? err.message : String(err))
      );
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
                onClick={() => loadDemo("github-dev")}
              >
                GitHub Dev API
              </button>
              <button
                id="demo-switch-kaspi-merchant-kz"
                type="button"
                className={slug === "kaspi-merchant-kz" ? "active" : ""}
                onClick={() => loadDemo("kaspi-merchant-kz")}
              >
                Demo Marketplace KZ
              </button>
            </div>

            <button
              id="open-import-modal-btn"
              type="button"
              className="btn btn-sm"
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
                <span className={`badge ${validation.valid ? "badge-ok" : "badge-danger"}`}>
                  {validation.valid ? "VALID" : `${validation.errors.length} err`}
                </span>
              </>
            )}

            <button
              id="studio-readonly-toggle"
              type="button"
              className={`readonly-toggle ${readonly ? "active" : ""}`}
              onClick={() => setReadonly((r) => !r)}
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
              <CurateTab
                lang={lang}
                manifestYaml={manifestYaml}
                manifest={manifest}
                validation={validation}
                schemaTokens={schemaTokens}
                rawSchemaTokens={parsedSpec.raw_schema_tokens}
                busy={busy}
                onChangeYaml={setManifestYaml}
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
            {activeTab === "eval" && (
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
            )}
            {activeTab === "sync" && (
              <SyncExportTab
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
