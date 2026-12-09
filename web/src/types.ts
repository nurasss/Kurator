export type Lang = "ru" | "en";
export type Theme = "light" | "dark";
export type RoutePath = "/" | "/studio";
export type StudioTabId = "ingest" | "curate" | "playground" | "eval" | "sync";

export interface ParameterSpec {
  name: string;
  location: "path" | "query" | "header" | "cookie";
  required: boolean;
  description: string;
  schema_def: Record<string, unknown>;
  example?: unknown;
}

export interface OperationSpec {
  operation_id: string;
  auto_generated_id: boolean;
  method: string;
  path: string;
  summary: string;
  description: string;
  tags: string[];
  parameters: ParameterSpec[];
  request_body_schema: Record<string, unknown> | null;
  request_body_required: boolean;
  response_schema: Record<string, unknown> | null;
  deprecated: boolean;
}

export interface SpecQualityReport {
  total_operations: number;
  missing_operation_ids: string[];
  missing_descriptions: string[];
  mutating_operations: number;
  readonly_operations: number;
  tags: Record<string, number>;
  warnings: string[];
}

export interface ParsedSpec {
  title: string;
  version: string;
  openapi_version: string;
  description: string;
  base_url: string;
  spec_hash: string;
  raw_schema_tokens: number;
  quality: SpecQualityReport;
  operations: OperationSpec[];
}

export interface ToolInputSpec {
  type: "string" | "integer" | "number" | "boolean" | "array" | "object";
  required: boolean;
  description?: string;
  enum?: unknown[] | null;
  default?: unknown;
  minimum?: number | null;
  maximum?: number | null;
}

export interface ToolStep {
  call: string;
  map?: Record<string, unknown>;
  save_as?: string | null;
}

export interface ToolSpec {
  name: string;
  description: string;
  inputs: Record<string, ToolInputSpec>;
  steps: ToolStep[];
  output?: { pick?: string[] | null; max_bytes?: number | null } | null;
  readonly?: boolean | null;
  effective_readonly?: boolean;
}

export interface ManifestData {
  version: number;
  source: { spec: string; spec_hash: string; base_url: string };
  auth: { type: string; env?: string | null; in?: string; name?: string; prefix?: string };
  tools: ToolSpec[];
  excluded: string[];
}

export interface ValidationIssue {
  severity: "error" | "warning";
  path: string;
  message: string;
}

export interface ValidationResult {
  valid: boolean;
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
  coverage_ratio: number;
  uncovered_operations: string[];
}

export interface VariantMetrics {
  variant: "raw" | "curated";
  tool_count: number;
  schema_tokens: number;
  success_rate: number;
  tool_selection_accuracy: number;
  calls_per_task: number;
  tokens_per_task: number;
  cost_per_task_usd: number;
  total_runs: number;
  passed_runs: number;
}

export interface TaskRunTrace {
  task_id: string;
  prompt: string;
  category: string;
  variant: "raw" | "curated";
  run_index: number;
  success: boolean;
  tool_selection_accuracy: number;
  calls: Array<Record<string, unknown>>;
  expected_operations: string[];
  actual_operations: string[];
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: number;
  latency_ms: number;
  failure_reason?: string | null;
}

export interface EvalReport {
  spec_title: string;
  spec_version: string;
  manifest_path: string;
  mode: "live_llm" | "offline_benchmark";
  model: string;
  tasks_count: number;
  runs_per_task: number;
  raw_metrics: VariantMetrics;
  curated_metrics: VariantMetrics;
  deltas: Record<string, number>;
  traces: TaskRunTrace[];
  created_at: string;
}

export interface ExampleBundle {
  slug: string;
  title: string;
  subtitle_ru: string;
  subtitle_en: string;
  region: string;
  auth_env: string;
  raw_tool_count: number;
  curated_tool_count: number;
  excluded_count: number;
  eval_summary: {
    mode: string;
    tasks_count: number;
    raw: VariantMetrics;
    curated: VariantMetrics;
    deltas: Record<string, number>;
  };
  tools_preview: Array<{
    name: string;
    description: string;
    readonly: boolean;
    steps: ToolStep[];
    inputs: string[];
    pick?: string[] | null;
  }>;
  excluded_preview: string[];
  tools_yaml_preview: string;
}

export interface ExampleDetail extends ExampleBundle {
  spec_yaml: string;
  spec_v2_yaml: string;
  manifest_yaml: string;
  parsed_spec: ParsedSpec;
  manifest: ManifestData;
  validation: ValidationResult;
  eval_report: EvalReport;
  markdown_report: string;
  html_report: string;
}

export interface StepTrace {
  step_index: number;
  operation_id: string;
  method: string;
  url: string;
  status_code: number;
  duration_ms: number;
  request_params: Record<string, unknown>;
  response_preview: unknown;
}

export interface PlaygroundCallResponse {
  result: {
    tool_name: string;
    ok: boolean;
    output: Record<string, unknown>;
    steps: StepTrace[];
    duration_ms: number;
    log_entry: Record<string, unknown>;
    error?: string | null;
  };
  logs: Array<Record<string, unknown>>;
  active_tools: string[];
}

export interface SyncDiffResponse {
  diff: {
    spec_hash_changed: boolean;
    old_hash: string;
    new_hash: string;
    added_operations: string[];
    removed_operations: string[];
    changed_operations: Array<{
      operation_id: string;
      change_type: "added" | "removed" | "modified";
      details: string;
    }>;
    affected_tools: string[];
    unchanged_tools: string[];
  };
  applied: boolean;
  manifest_yaml: string;
  validation: ValidationResult;
}

export interface ExportConfigsResponse {
  version: string;
  claude_desktop_json: string;
  cursor_mcp_json: string;
  docker_command: string;
  cli_serve_stdio: string;
  cli_serve_http: string;
  github_actions_yaml: string;
}

export interface CatalogItem {
  slug: string;
  name: string;
  category: string;
  region: string;
  status: "ready" | "roadmap";
  endpoints: number;
  curated_tools: number;
  auth: string;
  description_ru: string;
  description_en: string;
}
