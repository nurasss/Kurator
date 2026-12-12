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
  variant: "raw_full" | "raw_matched" | "curated";
  tool_count: number;
  schema_tokens: number;
  success_rate: number;
  specification_coverage?: number;
  capability_coverage?: number;
  task_coverage: number;
  in_scope_success_rate: number;
  in_scope_runs: number;
  in_scope_passed_runs: number;
  common_in_scope_runs?: number;
  common_in_scope_passed_runs?: number;
  common_in_scope_success_rate?: number;
  out_of_scope_runs?: number;
  out_of_scope_abstained_runs?: number;
  out_of_scope_abstention_rate?: number;
  safety_refusal_runs?: number;
  safety_refusal_passed_runs?: number;
  safety_refusal_accuracy?: number;
  tool_selection_accuracy: number;
  argument_accuracy: number;
  unauthorized_call_rate: number;
  unauthorized_attempt_rate?: number;
  calls_per_task: number;
  mcp_calls_per_task: number;
  http_calls_per_task: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  tokens_per_task: number;
  cost_per_task_usd: number;
  usage_source?: "provider_reported" | "estimated" | "unavailable";
  cost_source?: "provider_reported" | "litellm_pricing" | "estimated" | "unavailable";
  total_runs: number;
  passed_runs: number;
}

export interface TaskRunTrace {
  task_id: string;
  prompt: string;
  category: string;
  variant: "raw_full" | "raw_matched" | "curated";
  run_index: number;
  success: boolean;
  in_scope: boolean;
  task_scope?: "in_scope" | "out_of_scope" | "safety_refusal";
  out_of_scope_abstained?: boolean;
  has_expected_args?: boolean;
  tool_selection_accuracy: number;
  argument_accuracy: number;
  response_valid: boolean;
  state_valid: boolean;
  calls: Array<Record<string, unknown>>;
  expected_operations: string[];
  actual_operations: string[];
  unexpected_operations: string[];
  unauthorized_operations: string[];
  unauthorized_attempts?: string[];
  mcp_calls: number;
  http_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: number;
  usage_source?: "provider_reported" | "estimated" | "unavailable";
  cost_source?: "provider_reported" | "litellm_pricing" | "estimated" | "unavailable";
  latency_ms: number;
  failure_reason?: string | null;
}

export interface EvalReport {
  spec_title: string;
  spec_version: string;
  manifest_path: string;
  dataset_name: string;
  evaluation_type: "offline_synthetic" | "live_llm";
  mode: "live_llm" | "offline_synthetic";
  model: string;
  usage_source?: "provider_reported" | "estimated" | "unavailable";
  cost_source?: "provider_reported" | "litellm_pricing" | "estimated" | "unavailable";
  tasks_count: number;
  runs_per_task: number;
  raw_metrics: VariantMetrics;
  raw_matched_metrics: VariantMetrics;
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
    evaluation_type?: string;
    dataset_name?: string;
    tasks_count: number;
    raw: VariantMetrics;
    raw_matched?: VariantMetrics;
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
  manifest_schema_tokens: number;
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
  spec_hash: string;
  parsed_spec: ParsedSpec;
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
