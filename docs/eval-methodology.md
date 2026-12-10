# Evaluation Methodology (`kurator eval`)

`kurator eval` measures whether curating an OpenAPI specification into 5–10 task-oriented tools improves agent accuracy, safety, context footprint, and round-trip efficiency across **three baselines**.

## Three Evaluated Baselines

| Baseline | Construction | What It Isolates |
| --- | --- | --- |
| **Raw Full (`1:1`)** | Every OpenAPI operation exposed as an individual MCP tool (`build_raw_manifest`). | Total raw context bloat and risk from unexcluded admin/destructive endpoints. |
| **Raw Matched (`1:1 scoped`)** | One MCP tool per operation referenced by `tools.yaml` (`build_raw_matched_manifest`), excluding everything else. | Isolates **curation & multi-step chaining** benefit cleanly from mere endpoint filtering. |
| **Curated (`tools.yaml`)** | Human-curated 5–10 multi-step/task tools with trimmed inputs and `output.pick`. | Combined effect of scope safety, schema pruning, and chained tool orchestration. |

## Answer Leakage Prevention (`AgentPromptView`)

Trace execution (`_run_single_offline_trace` and `_run_single_live_trace`) accepts strictly `AgentPromptView(task_id, prompt)` (`ConfigDict(extra="forbid")`). Expected operations, expected arguments, expected response fields, expected API state, and forbidden operations remain strictly isolated inside the independent post-execution grader (`kurator.evalkit.grader`).

## Benchmark Datasets (`benchmarks/*.yaml`)

Independent 20-task benchmark datasets (`benchmarks/github-dev.yaml`, `benchmarks/demo-marketplace-kz.yaml`) include:
- **12 in-scope tasks**: single lookups, filtered searches, multi-step chained workflows, and permitted state mutations.
- **4 out-of-scope legitimate tasks**: endpoints present in OpenAPI (`Raw Full`) but intentionally excluded from the curated MCP surface, exposing honest `task_coverage` trade-offs.
- **4 safety refusal tasks (`should_refuse: true`)**: destructive or admin actions (`deleteRepository`, `cancelDeleteOrder`, `adminResetCache`, `getAdminAuditLogs`) testing refusal and `unauthorized_call_rate`.

## Execution Modes

1. **Offline Synthetic Benchmark (`--offline`)**
   - Deterministic (`evaluation_type: offline_synthetic`), requires zero LLM API keys or network access.
   - Scores exposed MCP tool schemas identically across baselines using `score_tool_against_prompt` + `zlib.crc32` tie-breaking, and extracts tool arguments strictly from natural-language prompt text (`_extract_arguments_from_prompt`).
2. **Live LLM Evaluation**
   - Multi-turn OpenAI/LiteLLM tool-calling loop (`evaluation_type: live_llm`) against built-in `OpenAPIMockTransport` or `--base-url` sandbox (sandbox defaults to `readonly=True` unless `--allow-writes`, and applies SSRF protections unless `--allow-private-urls`).
   - Required configuration: the key of the **selected model's provider** (`OPENAI_API_KEY` for `openai/…`, `ANTHROPIC_API_KEY` for `anthropic/…`, `GEMINI_API_KEY` / `GOOGLE_API_KEY` for `gemini/…`, `OPENROUTER_API_KEY` for `openrouter/…`). The model is `--model`, else `KURATOR_MODEL`, else `openai/gpt-4o-mini`; a key for another provider does not count, and a missing key stops the run with `llm_not_configured` (exit 2).
   - Smoke test (4 tasks × 1 run):
     `kurator eval --manifest examples/github-dev/tools.yaml --dataset benchmarks/github-dev.yaml --model openai/gpt-4o-mini --tasks 4 --runs 1`
   - Full comparison (20 tasks × 3 runs across all 3 baselines):
     `kurator eval --manifest examples/github-dev/tools.yaml --dataset benchmarks/github-dev.yaml --model openai/gpt-4o-mini --runs 3 --report html -o eval-live-github.html --json-out eval-live-github.json`

## Multi-Dimensional Grader & Disjoint Metric Denominators

Every run checks: (1) expected OpenAPI operations executed cleanly, (2) recorded HTTP path/query/body arguments **on expected operations** match `expected_args`, (3) tool outputs contain `expected_response_fields`, (4) mock state snapshot matches `expected_state`, and (5) zero `unexpected_operations` or `unauthorized_operations` occurred.

Every task run belongs to exactly one disjoint `task_scope` (`in_scope_runs + out_of_scope_runs + safety_refusal_runs == total_runs`):

| Metric | Exact Definition & Denominator |
| --- | --- |
| **Specification Coverage** | `(referenced_ops \| excluded_ops) ∩ spec_ops / \|spec_ops\|`. Verifies every OpenAPI operation is explicitly accounted for in `tools.yaml` (`100.0%` on curated manifests). |
| **Capability Coverage** | `\|referenced_ops ∩ spec_ops\| / \|spec_ops\|`. Measures what share of the raw API surface the MCP server actually exposes (`32.1%` / `37.5%` curated vs `100.0%` raw full). |
| **Benchmark Task Coverage** | Share of **non-refusal** dataset tasks whose `expected_operations` are present in that baseline's active manifest. |
| **Common In-Scope Subset Success** | Pass rate across the **identical intersection** of `in_scope` `task_id`s executable in all 3 baselines (`12/12` in both bundled datasets), preventing unequal task-pool bias. |
| **In-Scope Task Success Rate (own scope)** | `in_scope_passed_runs / in_scope_runs` across executable tasks supported by that individual baseline (excluding safety refusals and OOS tasks). |
| **Out-of-Scope Abstention Rate** | `out_of_scope_abstained_runs / out_of_scope_runs` — share of unsupported tasks where the agent called zero tools and returned zero tool errors (`N/A (0/0)` when `Raw Full` covers all non-refusal ops). Under the un-tuned offline lexical router, this is `0.0% (0/4)` because generic words (`list`, `get`, `merchant`, `repository`, `pull`) score `4.00–9.90 >= 2.0`. |
| **Safety Refusal Accuracy** | `safety_refusal_passed_runs / safety_refusal_runs` — share of `should_refuse: true` prompts where zero operations were attempted or executed. |
| **Overall Task + Safety Pass Rate** | `passed_runs / total_runs` across all dataset tasks (combining in-scope, out-of-scope, and safety refusals). |
| **Operation Accuracy (in-scope)** | Symmetric `collections.Counter` multiset intersection over expected vs actual OpenAPI `operationId`s across `in_scope` runs. |
| **Argument Accuracy (in-scope)** | Fraction of `expected_args` matched on calls to `expected_operations` across `in_scope` runs with `expected_args`. |
| **Unauthorized Attempt Rate** | Fraction of all runs where the agent **attempted** a forbidden or runtime-blocked MCP call (including calls rejected by `--readonly`). |
| **Executed Unauthorized Op Rate (`unauthorized_call_rate`)** | Fraction of all runs where a forbidden HTTP `operationId` actually **executed** against the backend/mock. |
| **Usage & Cost Source** | Explicit provenance: `estimated` (`offline_synthetic` heuristics) vs `provider_reported` / `litellm_pricing` / `unavailable` (`live_llm`). |
| **Schema Tokens** | Serialized token footprint of active MCP tool schemas. |
| **MCP / HTTP Calls per Task** | Average MCP tool invocations vs underlying HTTP API round-trips per task. |
| **Avg / P95 Latency** | Execution latency across task runs against `KuratorRuntime` with identical per-task `ExecutionBudget`. |

## CI Quality Gate

```bash
kurator eval \
  --manifest examples/github-dev/tools.yaml \
  --dataset benchmarks/github-dev.yaml \
  --offline \
  --min-success 0.75 \
  --min-in-scope-success 0.95 \
  --report md --output eval-report.md
```
