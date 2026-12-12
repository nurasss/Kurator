import type {
  CatalogItem,
  EvalReport,
  ExampleBundle,
  ExampleDetail,
  ExportConfigsResponse,
  ManifestData,
  ParsedSpec,
  PlaygroundCallResponse,
  SyncDiffResponse,
  ValidationResult,
} from "./types";

const STUDIO_TOKEN_KEY = "kurator_studio_token";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function getStoredStudioToken(): string | null {
  return window.sessionStorage.getItem(STUDIO_TOKEN_KEY);
}

export function setStoredStudioToken(token: string): void {
  const cleaned = token.trim();
  if (cleaned) {
    window.sessionStorage.setItem(STUDIO_TOKEN_KEY, cleaned);
  }
}

export function clearStoredStudioToken(): void {
  window.sessionStorage.removeItem(STUDIO_TOKEN_KEY);
}

async function request(url: string, init?: RequestInit): Promise<Response> {
  const token = getStoredStudioToken();
  const headers = new Headers(init?.headers);
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const resp = await fetch(url, { ...init, headers });
  if (!resp.ok) {
    const data = await resp.json().catch(() => ({}));
    if (resp.status === 401) {
      window.dispatchEvent(new CustomEvent("kurator:unauthorized"));
    }
    const detail = typeof data?.detail === "string" ? data.detail : `HTTP ${resp.status}`;
    throw new ApiError(detail, resp.status);
  }
  return resp;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  return (await request(url, init)).json();
}

export async function exportProject(specContent: string, manifestYaml: string): Promise<Blob> {
  const response = await request("/api/v1/export/project", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ spec_content: specContent, manifest_yaml: manifestYaml }),
  });
  return response.blob();
}

export function fetchHealth(): Promise<{
  status: string;
  version: string;
  llm_configured: boolean;
  llm_eval_allowed: boolean;
  auth_required: boolean;
  frontend_built: boolean;
}> {
  return requestJson("/api/v1/health");
}

export function fetchExamples(): Promise<{ examples: ExampleBundle[] }> {
  return requestJson("/api/v1/examples");
}

export function fetchExampleDetail(slug: string, readonly: boolean): Promise<ExampleDetail> {
  return requestJson(`/api/v1/examples/${encodeURIComponent(slug)}?readonly=${readonly}`);
}

export function ingestSpec(payload: {
  content?: string;
  url?: string;
  source_name?: string;
}): Promise<{ spec_content: string; parsed_spec: ParsedSpec }> {
  return requestJson("/api/v1/ingest", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function uploadSpecFile(
  file: File
): Promise<{ spec_content: string; parsed_spec: ParsedSpec }> {
  const form = new FormData();
  form.append("file", file);
  return requestJson("/api/v1/ingest/upload", {
    method: "POST",
    body: form,
  });
}

export function curateSpec(payload: {
  spec_content: string;
  source_name?: string;
  max_tools: number;
  mode: "heuristic" | "raw" | "llm";
  model?: string;
}): Promise<{
  manifest_yaml: string;
  manifest: ManifestData;
  validation: ValidationResult;
  stats: Record<string, unknown>;
}> {
  return requestJson("/api/v1/curate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function validateManifest(payload: {
  spec_content: string;
  manifest_yaml: string;
  strict: boolean;
}): Promise<{
  validation: ValidationResult;
  manifest: ManifestData;
  tools: ManifestData["tools"];
  schema_tokens: number;
}> {
  return requestJson("/api/v1/validate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function syncSpec(payload: {
  old_spec_content?: string;
  new_spec_content: string;
  manifest_yaml: string;
  apply: boolean;
}): Promise<SyncDiffResponse> {
  return requestJson("/api/v1/sync", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function callPlaygroundTool(payload: {
  spec_content: string;
  manifest_yaml: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  readonly: boolean;
}): Promise<PlaygroundCallResponse> {
  return requestJson("/api/v1/playground/call", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function runStudioEval(payload: {
  spec_content: string;
  manifest_yaml: string;
  tasks_count: number;
  runs: number;
  mode: "offline" | "llm";
  model?: string;
  readonly: boolean;
}): Promise<{
  report: EvalReport;
  markdown_report: string;
  html_report: string;
}> {
  return requestJson("/api/v1/eval", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function fetchExportConfigs(payload: {
  manifest_yaml: string;
  server_slug: string;
  manifest_path: string;
  readonly: boolean;
  port: number;
}): Promise<ExportConfigsResponse> {
  return requestJson("/api/v1/export/configs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function fetchCatalog(): Promise<{ items: CatalogItem[] }> {
  return requestJson("/api/v1/catalog");
}
