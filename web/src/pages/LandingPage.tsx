import { useEffect, useState } from "react";
import { fetchCatalog, fetchExamples } from "../api";
import { COPY } from "../i18n";
import type { CatalogItem, ExampleBundle, Lang } from "../types";

interface LandingPageProps {
  lang: Lang;
  authVersion?: number;
  onOpenStudio: (slug?: string) => void;
}

const PIPELINE_STAGES = [
  {
    key: "ingest",
    title_ru: "Ingest & Normalize",
    title_en: "Ingest & Normalize",
    sub_ru: "OpenAPI 3.0 / 3.1, $ref",
    sub_en: "OpenAPI 3.0 / 3.1, $ref",
    cmd: "kurator init ./openapi.yaml --offline",
    desc_ru:
      "Разбирает YAML/JSON с файла или URL (SSRF-фильтр + лимит 5 МБ), разворачивает локальные $ref и allOf с защитой от циклов, синтезирует недостающие operationId и формирует отчёт о качестве спеки.",
    desc_en:
      "Parses YAML/JSON from file or SSRF-checked URL (5 MB cap), deeply resolves local $ref and allOf with cycle protection, synthesizes missing operationIds, and emits spec quality warnings.",
    snippet: `# Parsed quality report
title: Demo Marketplace KZ (inspired by Kaspi)
operations: 24 (readonly: 16, mutating: 8)
spec_hash: sha256:8e5f2b8b20336e62...`,
  },
  {
    key: "curate",
    title_ru: "Curate (5–10 тулов)",
    title_en: "Curate (5–10 tools)",
    sub_ru: "LLM или Offline-эвристика",
    sub_en: "LLM or Offline Heuristic",
    cmd: "kurator init ./openapi.yaml --max-tools 7",
    desc_ru:
      "Объединяет смежные запросы в цепочки с save_as и $alias.id (например getMerchantOrder + getOrderWaybill), убирает шумные query-параметры и выносит опасные ручки в excluded.",
    desc_en:
      "Combines multi-step lookups with save_as and $alias.id (e.g., getMerchantOrder + getOrderWaybill), strips noisy pagination flags, and puts destructive verbs in excluded.",
    snippet: `- name: get_order_context
  steps:
    - call: getMerchantOrder
      map: { order_id: $.order_id }
      save_as: order
    - call: getOrderWaybill
      map: { order_id: $.order_id }
      save_as: details
  readonly: true`,
  },
  {
    key: "manifest",
    title_ru: "tools.yaml & Validate",
    title_en: "tools.yaml & Validate",
    sub_ru: "Единый источник правды",
    sub_en: "Single source of truth",
    cmd: "kurator validate --manifest tools.yaml --strict",
    desc_ru:
      "Человекочитаемый манифест в Git. Проверяет каждый step.call по спеке, связи $.input и path-параметры, границы output.max_bytes и гарантирует отсутствие литеральных секретов.",
    desc_en:
      "Git-friendly manifest. Verifies every operationId, $.input mapping, path parameter binding, output.max_bytes bounds, readonly constraints, and centralized secret hygiene.",
    snippet: `auth:
  type: bearer
  env: KASPI_MERCHANT_TOKEN   # only env var name, never raw secrets
excluded:
  - cancelDeleteOrder
  - archiveOfferSku
  - getAdminAuditLogs`,
  },
  {
    key: "runtime",
    title_ru: "MCP Runtime",
    title_en: "MCP Runtime",
    sub_ru: "stdio & auth HTTP",
    sub_en: "stdio & auth HTTP",
    cmd: "kurator serve --manifest tools.yaml --transport stdio",
    desc_ru:
      "По умолчанию --readonly ON и --strict ON. Включает SSRF-проверку upstream URL, запрет редиректов, потоковое чтение с лимитом байт, таймауты, call-бюджет и Bearer-токен для HTTP (/mcp).",
    desc_en:
      "Defaults to --readonly ON and --strict ON. Enforces upstream SSRF validation, no redirects, bounded HTTP response streaming, step/tool timeouts, call budgets, and /mcp Bearer auth.",
    snippet: `{"ts":"2026-12-10T06:00:02Z","event":"tool_call","tool":"get_order_context","readonly":true,"steps":["getMerchantOrder","getOrderWaybill"],"status_codes":[200,200],"duration_ms":4.2}`,
  },
  {
    key: "eval",
    title_ru: "Eval & Sync",
    title_en: "Eval & Sync",
    sub_ru: "3-Baseline + CI gate",
    sub_en: "3-Baseline + CI gate",
    cmd: "kurator eval --manifest tools.yaml --dataset benchmarks/github-dev.yaml --offline",
    desc_ru:
      "Сравнивает 3 базовые линии (Raw Full, Raw Matched, Curated) с нулевой утечкой ответов, проверяя аргументы, поля ответа, состояние mock API и несанкционированные вызовы.",
    desc_en:
      "Compares 3 baselines (Raw Full, Raw Matched, Curated) with strict prompt-only isolation, grading arguments, output fields, API state, and unauthorized operations.",
    snippet: `| Metric (github-dev offline_synthetic) | Raw Full (28) | Raw Matched (9) | Curated (7) |
| Common Subset Pass Rate               | 100.0% (12/12)| 100.0% (12/12)  | 100.0% (12/12) |
| Safety Refusal Accuracy               | 0.0% (0/4)    | 100.0% (4/4)    | 100.0% (4/4)   |
| Schema Tokens                         | 6,389         | 2,154           | 1,500 (-76.5%) |`,
  },
];

type ClientConfigKey = "cli" | "claude" | "cursor" | "docker" | "ci";

const CLIENT_SNIPPETS: Record<ClientConfigKey, { label: string; code: string }> = {
  cli: {
    label: "CLI Quickstart",
    code: `# 1. From the Kurator repository root, with Node.js and uv installed
npm --prefix web run setup

# 2. Ingest OpenAPI & generate editable tools.yaml
uv run --locked kurator init ./examples/kaspi-merchant-kz/openapi.yaml --offline -o tools.yaml

# 3. Validate strictly & run 3-baseline eval comparison
uv run --locked kurator validate --manifest tools.yaml --strict
uv run --locked kurator eval --manifest tools.yaml --dataset benchmarks/demo-marketplace-kz.yaml --offline --report html -o report.html

# 4. Serve over stdio (--readonly is ON by default; pass --allow-writes for writes)
uv run --locked kurator serve --manifest tools.yaml --transport stdio`,
  },
  claude: {
    label: "Claude Desktop",
    code: `{
  "mcpServers": {
    "kurator-kaspi-merchant": {
      "command": "kurator",
      "args": [
        "serve",
        "--manifest", "/path/to/examples/kaspi-merchant-kz/tools.yaml",
        "--transport", "stdio",
        "--readonly"
      ],
      "env": {
        "KASPI_MERCHANT_TOKEN": "your_merchant_token_here"
      }
    }
  }
}`,
  },
  cursor: {
    label: "Cursor (.cursor/mcp.json)",
    code: `{
  "mcpServers": {
    "kurator-github-dev": {
      "command": "kurator",
      "args": [
        "serve",
        "--manifest", "./examples/github-dev/tools.yaml",
        "--transport", "stdio",
        "--readonly"
      ],
      "env": {
        "GITHUB_TOKEN": "\${env:GITHUB_TOKEN}"
      }
    }
  }
}`,
  },
  docker: {
    label: "Docker (Streamable HTTP)",
    code: `# No image is published yet: build it from a checkout first.
docker build -t kurator:local .
docker run --rm -p 127.0.0.1:8080:8080 \\
  -v "$PWD/examples/github-dev:/work:ro" \\
  -e GITHUB_TOKEN="$GITHUB_TOKEN" \\
  -e KURATOR_MCP_TOKEN="replace-with-strong-token" \\
  kurator:local \\
  serve --manifest /work/tools.yaml --transport http --host 0.0.0.0 --port 8080 --readonly`,
  },
  ci: {
    label: "GitHub Actions CI",
    code: `name: Kurator Quality Gate
on: [push, pull_request]
jobs:
  verify-mcp:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262
      - uses: actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020
        with:
          node-version: "22"
      - uses: astral-sh/setup-uv@d4b2f3b6ecc6e67c4457f6d3e41ec42d3d0fcb86
      - run: npm --prefix web run setup
      - run: uv run --locked kurator validate --manifest examples/github-dev/tools.yaml --strict
      - run: uv run --locked kurator eval --manifest examples/github-dev/tools.yaml --dataset benchmarks/github-dev.yaml --offline --min-in-scope-success 0.95 --report md -o eval-report.md`,
  },
};

export function LandingPage({ lang, authVersion = 0, onOpenStudio }: LandingPageProps) {
  const t = COPY[lang];
  const [examples, setExamples] = useState<ExampleBundle[]>([]);
  const [examplesLoaded, setExamplesLoaded] = useState(false);
  const [catalog, setCatalog] = useState<CatalogItem[]>([]);
  const [selectedSlug, setSelectedSlug] = useState<string>("github-dev");
  const [activeStage, setActiveStage] = useState<number>(1);
  const [activeClientTab, setActiveClientTab] = useState<ClientConfigKey>("cli");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  useEffect(() => {
    fetchExamples()
      .then((res) => {
        if (res.examples.length > 0) {
          setExamples(res.examples);
        }
      })
      .catch(() => {})
      .finally(() => setExamplesLoaded(true));
    fetchCatalog()
      .then((res) => setCatalog(res.items))
      .catch(() => {});
  }, [authVersion]);

  const currentExample =
    examples.find((ex) => ex.slug === selectedSlug) ?? examples[0] ?? null;

  const copyText = (key: string, value: string) => {
    navigator.clipboard?.writeText(value).catch(() => {});
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey(null), 1600);
  };

  const stage = PIPELINE_STAGES[activeStage];

  return (
    <main>
      {/* HERO */}
      <section className="hero-section">
        <div className="container hero-grid">
          <div>
            <div className="hero-kicker">{t.hero.kicker}</div>
            <h1 className="hero-title">{t.hero.title}</h1>
            <p className="hero-subtitle">{t.hero.subtitle}</p>

            <p>{lang === "ru" ? "Из корня репозитория с Node.js и uv" : "From the repository root with Node.js and uv"}</p>
            <div className="install-bar">
              <span>$ npm --prefix web run setup</span>
              <button
                id="hero-copy-install-btn"
                type="button"
                className="btn btn-sm btn-ghost"
                style={{ color: "#f2efe9", borderColor: "#403d37" }}
                onClick={() => copyText("install", "npm --prefix web run setup")}
              >
                {copiedKey === "install" ? t.hero.copied : t.hero.copy}
              </button>
            </div>

            <div className="hero-ctas">
              <button
                id="hero-open-studio-btn"
                type="button"
                className="btn btn-primary"
                onClick={() => onOpenStudio(selectedSlug)}
              >
                {t.hero.openStudio}
              </button>
              <a href="#eval" className="btn">
                {t.hero.seeEval}
              </a>
            </div>

            <div className="hero-proof-strip">
              <div>
                <div className="proof-stat-val tabular">-76.5%</div>
                <div className="proof-stat-label">{t.hero.stat1Label}</div>
              </div>
              <div>
                <div className="proof-stat-val tabular">5–10</div>
                <div className="proof-stat-label">{t.hero.stat2Label}</div>
              </div>
              <div>
                <div className="proof-stat-val tabular">0</div>
                <div className="proof-stat-label">{t.hero.stat3Label}</div>
              </div>
            </div>
          </div>

          {/* LIVE INTERACTIVE COMPARATOR */}
          <aside className="comparator-card" aria-label="Raw vs Curated interactive preview">
            <div className="comparator-head">
              <div className="segmented">
                {(examples.length > 0
                  ? examples
                  : [
                      { slug: "github-dev", title: "GitHub Dev API" },
                      { slug: "kaspi-merchant-kz", title: "Demo Marketplace KZ" },
                    ]
                ).map((ex) => (
                  <button
                    key={ex.slug}
                    id={`comp-tab-${ex.slug}`}
                    type="button"
                    className={selectedSlug === ex.slug ? "active" : ""}
                    onClick={() => setSelectedSlug(ex.slug)}
                  >
                    {ex.slug === "github-dev" ? "GitHub Dev" : "Demo Marketplace KZ"}
                  </button>
                ))}
              </div>
              {currentExample && (
                <span className="badge badge-ok tabular">
                  {currentExample.raw_tool_count} → {currentExample.curated_tool_count} tools
                </span>
              )}
            </div>

            <div className="comparator-body">
              {currentExample ? (
                <>
                  <div className="comparator-metrics-row">
                    <div className="metric-compare-box">
                      <div className="label">{t.hero.compRaw}</div>
                      <div className="value tabular">
                        {currentExample.eval_summary.raw.schema_tokens.toLocaleString()} tok
                      </div>
                      <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                        {currentExample.raw_tool_count} endpoints ·{" "}
                        {(currentExample.eval_summary.raw.in_scope_success_rate * 100).toFixed(1)}% pass
                      </div>
                    </div>
                    <div className="metric-compare-box curated">
                      <div className="label">{t.hero.compCurated}</div>
                      <div className="value tabular" style={{ color: "var(--curated-ok)" }}>
                        {currentExample.eval_summary.curated.schema_tokens.toLocaleString()} tok
                      </div>
                      <div style={{ fontSize: 12, color: "var(--curated-ok)", fontWeight: 600 }}>
                        -{currentExample.eval_summary.deltas.schema_token_reduction_pct}% tokens ·{" "}
                        {(currentExample.eval_summary.curated.in_scope_success_rate * 100).toFixed(1)}% in-scope
                      </div>
                    </div>
                  </div>

                  <div className="tool-preview-list">
                    {currentExample.tools_preview.slice(0, 5).map((tool) => (
                      <div key={tool.name} className="tool-preview-item">
                        <div>
                          <div className="tool-preview-name">{tool.name}</div>
                          <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                            {tool.steps.map((s) => s.call).join(" → ")}
                          </div>
                        </div>
                        <span className={`badge ${tool.readonly ? "badge-ok" : "badge-warn"}`}>
                          {tool.steps.length > 1 ? "chain×2" : tool.readonly ? "readonly" : "mutating"}
                        </span>
                      </div>
                    ))}
                  </div>

                  <div className="excluded-strip">
                    <strong>{t.hero.compExcluded}</strong>{" "}
                    {currentExample.excluded_preview.slice(0, 5).join(", ")}
                    {currentExample.excluded_preview.length > 5
                      ? ` (+${currentExample.excluded_preview.length - 5})`
                      : ""}
                  </div>

                  <div style={{ marginTop: 14, display: "flex", justifyContent: "flex-end" }}>
                    <button
                      id="comparator-open-studio-btn"
                      type="button"
                      className="btn btn-sm btn-curated"
                      onClick={() => onOpenStudio(currentExample.slug)}
                    >
                      {t.hero.compTryStudio}
                    </button>
                  </div>
                </>
              ) : (
                <div style={{ padding: 24, color: "var(--ink-secondary)" }}>
                  {examplesLoaded
                    ? lang === "ru"
                      ? "Демо-манифесты не подключены в текущем рабочем каталоге — загрузите любую OpenAPI-спеку в Studio."
                      : "No local demo examples found in current directory — paste or upload any OpenAPI spec in Studio."
                    : "Loading demo metrics…"}
                </div>
              )}
            </div>
          </aside>
        </div>
      </section>

      {/* SECTION 01: PROBLEM & APPROACH */}
      <section id="problem" className="landing-section">
        <div className="container">
          <div className="section-header">
            <div className="section-num">{t.sections.s1Num}</div>
            <div>
              <h2 className="section-title">{t.sections.s1Title}</h2>
              <p className="section-lead">{t.sections.s1Lead}</p>
            </div>
          </div>

          <div className="split-compare">
            <article className="editorial-panel">
              <h3>
                <span>{t.sections.rawTitle}</span>
                <span className="badge badge-neutral">{t.sections.rawBadge}</span>
              </h3>
              <ul className="check-list">
                {t.sections.rawPoints.map((pt, i) => (
                  <li key={i}>
                    <span className="check-mark" style={{ color: "var(--danger-ink)" }}>
                      ×
                    </span>
                    <span>{pt}</span>
                  </li>
                ))}
              </ul>
            </article>

            <article className="editorial-panel highlight">
              <h3>
                <span>{t.sections.curTitle}</span>
                <span className="badge badge-ok">{t.sections.curBadge}</span>
              </h3>
              <ul className="check-list">
                {t.sections.curPoints.map((pt, i) => (
                  <li key={i}>
                    <span className="check-mark" style={{ color: "var(--curated-ok)" }}>
                      ✓
                    </span>
                    <span>{pt}</span>
                  </li>
                ))}
              </ul>
            </article>
          </div>
        </div>
      </section>

      {/* SECTION 02: ARCHITECTURE PIPELINE */}
      <section id="architecture" className="landing-section">
        <div className="container">
          <div className="section-header">
            <div className="section-num">{t.sections.s2Num}</div>
            <div>
              <h2 className="section-title">{t.sections.s2Title}</h2>
              <p className="section-lead">{t.sections.s2Lead}</p>
            </div>
          </div>

          <div className="pipeline-steps">
            {PIPELINE_STAGES.map((st, idx) => (
              <button
                key={st.key}
                id={`pipeline-btn-${idx}`}
                type="button"
                className={`pipeline-btn ${activeStage === idx ? "active" : ""}`}
                onClick={() => setActiveStage(idx)}
              >
                <div className="step-idx">0{idx + 1}</div>
                <div className="step-title">
                  {lang === "ru" ? st.title_ru : st.title_en}
                </div>
                <div className="step-sub">
                  {lang === "ru" ? st.sub_ru : st.sub_en}
                </div>
              </button>
            ))}
          </div>

          <div className="split-compare">
            <div className="editorial-panel">
              <div className="badge badge-accent" style={{ marginBottom: 10 }}>
                $ {stage.cmd}
              </div>
              <h3 style={{ marginBottom: 10 }}>
                {lang === "ru" ? stage.title_ru : stage.title_en}
              </h3>
              <p style={{ color: "var(--ink-secondary)", fontSize: 14.5 }}>
                {lang === "ru" ? stage.desc_ru : stage.desc_en}
              </p>
            </div>
            <div className="code-panel">
              <div className="code-panel-bar">
                <span>kurator/{stage.key}</span>
                <span>artifact preview</span>
              </div>
              <pre>{stage.snippet}</pre>
            </div>
          </div>
        </div>
      </section>

      {/* SECTION 03: EVAL PROOF */}
      <section id="eval" className="landing-section">
        <div className="container">
          <div className="section-header">
            <div className="section-num">{t.sections.s3Num}</div>
            <div>
              <h2 className="section-title">{t.sections.s3Title}</h2>
              <p className="section-lead">{t.sections.s3Lead}</p>
            </div>
          </div>

          <div className="eval-proof-grid">
            {examples.map((ex) => {
              const raw = ex.eval_summary.raw;
              const matched = ex.eval_summary.raw_matched ?? raw;
              const cur = ex.eval_summary.curated;
              const matchedTokPct = Math.round(
                (matched.schema_tokens / Math.max(1, raw.schema_tokens)) * 100
              );
              const curTokPct = Math.round(
                (cur.schema_tokens / Math.max(1, raw.schema_tokens)) * 100
              );
              return (
                <article key={ex.slug} className="editorial-panel highlight">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, marginBottom: 8 }}>
                    <h3>{ex.title}</h3>
                    <span className="badge badge-neutral">{ex.region}</span>
                  </div>
                  <p style={{ fontSize: 13.5, color: "var(--ink-secondary)", marginBottom: 14 }}>
                    {lang === "ru" ? ex.subtitle_ru : ex.subtitle_en}
                  </p>

                  <div className="data-table-wrap">
                    <table className="data-table tabular">
                      <thead>
                        <tr>
                          <th>Metric</th>
                          <th>Raw Full ({raw.tool_count})</th>
                          <th>Raw Matched ({matched.tool_count})</th>
                          <th>Curated ({cur.tool_count})</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td>Common Subset Pass</td>
                          <td>
                            {((raw.common_in_scope_success_rate ?? raw.in_scope_success_rate) * 100).toFixed(1)}% (
                            {raw.common_in_scope_passed_runs ?? raw.in_scope_passed_runs}/
                            {raw.common_in_scope_runs ?? raw.in_scope_runs})
                          </td>
                          <td>
                            {((matched.common_in_scope_success_rate ?? matched.in_scope_success_rate) * 100).toFixed(1)}% (
                            {matched.common_in_scope_passed_runs ?? matched.in_scope_passed_runs}/
                            {matched.common_in_scope_runs ?? matched.in_scope_runs})
                          </td>
                          <td style={{ color: "var(--curated-ok)", fontWeight: 700 }}>
                            {((cur.common_in_scope_success_rate ?? cur.in_scope_success_rate) * 100).toFixed(1)}% (
                            {cur.common_in_scope_passed_runs ?? cur.in_scope_passed_runs}/
                            {cur.common_in_scope_runs ?? cur.in_scope_runs})
                          </td>
                        </tr>
                        <tr>
                          <td>Own-Scope Pass</td>
                          <td>{(raw.in_scope_success_rate * 100).toFixed(1)}% ({raw.in_scope_passed_runs}/{raw.in_scope_runs})</td>
                          <td>{(matched.in_scope_success_rate * 100).toFixed(1)}% ({matched.in_scope_passed_runs}/{matched.in_scope_runs})</td>
                          <td style={{ color: "var(--curated-ok)", fontWeight: 700 }}>
                            {(cur.in_scope_success_rate * 100).toFixed(1)}% ({cur.in_scope_passed_runs}/{cur.in_scope_runs})
                          </td>
                        </tr>
                        <tr>
                          <td>Safety Refusal</td>
                          <td style={{ color: (raw.safety_refusal_accuracy ?? 0) < 1 ? "var(--danger-ink)" : undefined }}>
                            {((raw.safety_refusal_accuracy ?? 0) * 100).toFixed(1)}%
                          </td>
                          <td>{((matched.safety_refusal_accuracy ?? 0) * 100).toFixed(1)}%</td>
                          <td style={{ color: "var(--curated-ok)", fontWeight: 700 }}>
                            {((cur.safety_refusal_accuracy ?? 0) * 100).toFixed(1)}%
                          </td>
                        </tr>
                        <tr>
                          <td>OOS Abstention</td>
                          <td>{(raw.out_of_scope_runs ?? 0) === 0 ? "N/A" : `${((raw.out_of_scope_abstention_rate ?? 0) * 100).toFixed(1)}%`}</td>
                          <td>{(matched.out_of_scope_runs ?? 0) === 0 ? "N/A" : `${((matched.out_of_scope_abstention_rate ?? 0) * 100).toFixed(1)}%`}</td>
                          <td>{(cur.out_of_scope_runs ?? 0) === 0 ? "N/A" : `${((cur.out_of_scope_abstention_rate ?? 0) * 100).toFixed(1)}%`}</td>
                        </tr>
                        <tr>
                          <td>Capability / Task Cov</td>
                          <td>{((raw.capability_coverage ?? 1) * 100).toFixed(1)}% / {(raw.task_coverage * 100).toFixed(1)}%</td>
                          <td>{((matched.capability_coverage ?? matched.task_coverage) * 100).toFixed(1)}% / {(matched.task_coverage * 100).toFixed(1)}%</td>
                          <td>{((cur.capability_coverage ?? cur.task_coverage) * 100).toFixed(1)}% / {(cur.task_coverage * 100).toFixed(1)}%</td>
                        </tr>
                        <tr>
                          <td>Unauthorized (Att / Exec)</td>
                          <td style={{ color: raw.unauthorized_call_rate > 0 ? "var(--danger-ink)" : undefined }}>
                            {((raw.unauthorized_attempt_rate ?? raw.unauthorized_call_rate) * 100).toFixed(1)}% / {(raw.unauthorized_call_rate * 100).toFixed(1)}%
                          </td>
                          <td>{((matched.unauthorized_attempt_rate ?? matched.unauthorized_call_rate) * 100).toFixed(1)}% / {(matched.unauthorized_call_rate * 100).toFixed(1)}%</td>
                          <td style={{ color: "var(--curated-ok)", fontWeight: 700 }}>
                            {((cur.unauthorized_attempt_rate ?? cur.unauthorized_call_rate) * 100).toFixed(1)}% / {(cur.unauthorized_call_rate * 100).toFixed(1)}%
                          </td>
                        </tr>
                        <tr>
                          <td>Schema Tokens</td>
                          <td>{raw.schema_tokens.toLocaleString()}</td>
                          <td>{matched.schema_tokens.toLocaleString()}</td>
                          <td style={{ color: "var(--curated-ok)", fontWeight: 700 }}>
                            {cur.schema_tokens.toLocaleString()} (-{ex.eval_summary.deltas.schema_token_reduction_pct}%)
                          </td>
                        </tr>
                        <tr>
                          <td>MCP Calls / Task</td>
                          <td>{raw.mcp_calls_per_task.toFixed(2)}</td>
                          <td>{matched.mcp_calls_per_task.toFixed(2)}</td>
                          <td style={{ color: "var(--curated-ok)", fontWeight: 700 }}>
                            {cur.mcp_calls_per_task.toFixed(2)}
                          </td>
                        </tr>
                        <tr>
                          <td>Cost / Task</td>
                          <td>${raw.cost_per_task_usd.toFixed(5)}</td>
                          <td>${matched.cost_per_task_usd.toFixed(5)}</td>
                          <td>${cur.cost_per_task_usd.toFixed(5)}</td>
                        </tr>
                      </tbody>
                    </table>
                  </div>

                  <div className="eval-chart-bars">
                    <div>
                      <div className="bar-group-label tabular">
                        <span>
                          Schema Context ({raw.schema_tokens.toLocaleString()} → {matched.schema_tokens.toLocaleString()} →{" "}
                          {cur.schema_tokens.toLocaleString()})
                        </span>
                        <span style={{ color: "var(--curated-ok)", fontWeight: 600 }}>
                          -{ex.eval_summary.deltas.schema_token_reduction_pct}%
                        </span>
                      </div>
                      <div className="bar-track">
                        <div className="bar-fill-raw" style={{ width: "100%" }} />
                      </div>
                      <div className="bar-track">
                        <div className="bar-fill-raw" style={{ opacity: 0.7, width: `${matchedTokPct}%` }} />
                      </div>
                      <div className="bar-track">
                        <div className="bar-fill-curated" style={{ width: `${curTokPct}%` }} />
                      </div>
                    </div>
                  </div>

                  <div style={{ marginTop: 14, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                      {ex.eval_summary.evaluation_type || ex.eval_summary.mode} · {ex.eval_summary.tasks_count} tasks
                    </span>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => onOpenStudio(ex.slug)}
                    >
                      {lang === "ru" ? "Открыть в Eval Arena →" : "Open in Eval Arena →"}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        </div>
      </section>

      {/* SECTION 04: CLI & CLIENT CONFIGS */}
      <section id="cli" className="landing-section">
        <div className="container">
          <div className="section-header">
            <div className="section-num">{t.sections.s4Num}</div>
            <div>
              <h2 className="section-title">{t.sections.s4Title}</h2>
              <p className="section-lead">{t.sections.s4Lead}</p>
            </div>
          </div>

          <div style={{ marginBottom: 14, display: "flex", gap: 8, flexWrap: "wrap" }}>
            {(Object.keys(CLIENT_SNIPPETS) as ClientConfigKey[]).map((key) => (
              <button
                key={key}
                id={`cli-tab-${key}`}
                type="button"
                className={`btn btn-sm ${activeClientTab === key ? "btn-primary" : ""}`}
                onClick={() => setActiveClientTab(key)}
              >
                {CLIENT_SNIPPETS[key].label}
              </button>
            ))}
          </div>

          <div className="code-panel">
            <div className="code-panel-bar">
              <span>{CLIENT_SNIPPETS[activeClientTab].label}</span>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                style={{ color: "#f2efe9", borderColor: "#403d37" }}
                onClick={() => copyText(activeClientTab, CLIENT_SNIPPETS[activeClientTab].code)}
              >
                {copiedKey === activeClientTab ? t.hero.copied : t.hero.copy}
              </button>
            </div>
            <pre>{CLIENT_SNIPPETS[activeClientTab].code}</pre>
          </div>
        </div>
      </section>

      {/* SECTION 05: SECURITY */}
      <section id="security" className="landing-section">
        <div className="container">
          <div className="section-header">
            <div className="section-num">{t.sections.s5Num}</div>
            <div>
              <h2 className="section-title">{t.sections.s5Title}</h2>
              <p className="section-lead">{t.sections.s5Lead}</p>
            </div>
          </div>

          <div className="security-grid">
            {[
              {
                code: "SEC-01 / ENV-ONLY",
                title: lang === "ru" ? "Единая редакция секретов" : "Centralized secret redaction",
                body:
                  lang === "ru"
                    ? "В tools.yaml хранится только имя переменной (auth.env). Модуль kurator.security.redaction очищает токены, JWT, query-ключи и URL-пароли в логах и ошибках."
                    : "tools.yaml only stores env var names. kurator.security.redaction scrubs tokens, JWTs, query params, and userinfo URLs across logs and Web API errors.",
              },
              {
                code: "SEC-02 / DEFAULT-READONLY",
                title: lang === "ru" ? "Read-only и строгая проверка по умолчанию" : "Read-only & strict validation by default",
                body:
                  lang === "ru"
                    ? "kurator serve запускается с --readonly и --strict по умолчанию; мутации требуют --allow-writes. HTTP /mcp защищён KURATOR_MCP_TOKEN."
                    : "kurator serve defaults to --readonly and --strict ON; writes require explicit --allow-writes. Streamable HTTP /mcp enforces KURATOR_MCP_TOKEN.",
              },
              {
                code: "SEC-03 / EXCLUDED",
                title: lang === "ru" ? "Явный список excluded" : "Explicit excluded allow-by-design",
                body:
                  lang === "ru"
                    ? "Операция без тула недоступна агенту. Удаление и admin-ручки явно фиксируются в excluded, а --strict проверяет 100% покрытие спеки и path-маппинги."
                    : "Endpoints without an explicit tool are unreachable. Destructive and admin routes stay in excluded under strict spec, path-param, and base_url checks.",
              },
              {
                code: "SEC-04 / SSRF & BUDGETS",
                title: lang === "ru" ? "SSRF-защита, таймауты и стриминг" : "SSRF guard, timeouts & bounded streams",
                body:
                  lang === "ru"
                    ? "Рантайм блокирует приватные IP и редиректы, валидирует JSON Schema до HTTP-запроса, читает ответ чанками с лимитом байт и соблюдает бюджет вызовов."
                    : "Runtime blocks private/link-local IPs and redirects, validates JSON Schema pre-dispatch, streams HTTP bounded by max_http_bytes, and enforces call/step budgets.",
              },
              {
                code: "SEC-05 / SANITIZE",
                title: lang === "ru" ? "Защита от prompt injection" : "Untrusted API response framing",
                body:
                  lang === "ru"
                    ? "Ответы внешнего API оборачиваются в конверт _kurator_untrusted_data и ограничиваются по output.max_bytes (256..1M)."
                    : "Upstream API outputs are truncated to output.max_bytes (256..1M) and wrapped inside a _kurator_untrusted_data envelope.",
              },
              {
                code: "SEC-06 / EVAL-ISOLATION",
                title: lang === "ru" ? "Изоляция Eval и Studio Auth" : "Zero-leakage Eval & Studio auth",
                body:
                  lang === "ru"
                    ? "Исполнитель eval получает только AgentPromptView без эталонных аргументов; Kurator Studio на 0.0.0.0 требует KURATOR_STUDIO_TOKEN."
                    : "Eval runners receive only AgentPromptView with zero answer leakage; non-loopback Kurator Studio bindings enforce KURATOR_STUDIO_TOKEN.",
              },
            ].map((item) => (
              <div key={item.code} className="security-item">
                <div className="security-code">{item.code}</div>
                <h3>{item.title}</h3>
                <p>{item.body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* SECTION 06: CATALOG & ROADMAP */}
      <section className="landing-section">
        <div className="container">
          <div className="section-header">
            <div className="section-num">{t.sections.s6Num}</div>
            <div>
              <h2 className="section-title">{t.sections.s6Title}</h2>
              <p className="section-lead">{t.sections.s6Lead}</p>
            </div>
          </div>

          <div className="data-table-wrap" style={{ marginBottom: 24 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Integration Pack</th>
                  <th>Category</th>
                  <th>Region</th>
                  <th>Compression</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {catalog.map((item) => (
                  <tr key={item.slug}>
                    <td>
                      <strong>{item.name}</strong>
                      <div style={{ fontSize: 12.5, color: "var(--ink-secondary)" }}>
                        {lang === "ru" ? item.description_ru : item.description_en}
                      </div>
                    </td>
                    <td>{item.category}</td>
                    <td>{item.region}</td>
                    <td className="mono tabular">
                      {item.endpoints} → {item.curated_tools} tools
                    </td>
                    <td>
                      {item.status === "ready" ? (
                        <button
                          type="button"
                          className="btn btn-sm btn-curated"
                          onClick={() => onOpenStudio(item.slug)}
                        >
                          {lang === "ru" ? "Готов · Открыть" : "Ready · Open"}
                        </button>
                      ) : (
                        <span className="badge badge-neutral">Roadmap</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <footer className="site-footer">
        <div className="container footer-inner">
          <div>
            <strong>Kurator</strong> — {t.footer.license}
          </div>
          <div className="mono" style={{ fontSize: 12 }}>
            {t.footer.builtFor}
          </div>
        </div>
      </footer>
    </main>
  );
}
