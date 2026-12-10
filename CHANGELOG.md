# Changelog

All notable changes to **Kurator** (`kurator-mcp`) are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-10

### Packaging & Distribution
- **PyPI package rename**: Renamed distribution metadata from `kurator` (name taken on PyPI) to `kurator-mcp` (`import kurator` and CLI command `kurator` preserved unchanged), bumped version to `0.2.0`, added PEP 561 `src/kurator/py.typed` marker, and documented Phase 1 findings in `docs/audit-v0.2.0.md`.

### Security Hardening
- **Read-only & strict validation by default**: `KuratorRuntime` and `kurator serve` now default to `readonly=True` and strict manifest validation (`--allow-writes` and `--no-strict` required to opt out). `PlaygroundCallRequest.readonly` and Studio Playground toggle also default to `true`.
- **Authenticated MCP HTTP & Host/Origin protection**: Added Bearer token middleware (`KURATOR_MCP_TOKEN`) protecting `/mcp` in `create_streamable_http_app` / `kurator serve --transport http` (`0.0.0.0` requires token) and kept `TransportSecuritySettings` DNS-rebinding `Host`/`Origin` validation unconditionally enabled (`KURATOR_MCP_ALLOWED_HOSTS` / `KURATOR_MCP_ALLOWED_ORIGINS`). Applied matching `Host` (`421`) & `Origin` (`403`) middleware, `allow_credentials=False`, and CWE-22 SPA path traversal protection in `kurator.web.app`.
- **DNS-rebinding IP pinning, SSRF, redirect blocking & bounded streaming**: Added `kurator.security.network` (`SSRFGuardedSyncBackend`, `SSRFGuardedAsyncBackend`, blocking private, loopback, link-local, CGNAT `100.64.0.0/10`, 6to4/Teredo, and NAT64 targets at TCP connect time), `follow_redirects=False` and 3xx rejection, `.` / `..` path param and CRLF header checks, and `aiter_bytes()` bounded HTTP response streaming above `max_http_bytes`.
- **Timeouts & execution budgets**: Added `ExecutionBudget`, `UpstreamTimeoutError` (exit code 2), `ExecutionBudgetError` (exit code 1), per-step/per-tool asyncio timeouts, and max step/call limits.
- **Centralized secret redaction**: Consolidated patterns, JWT/URL-userinfo masking, env secret scanning, `SENSITIVE_KEY_NAMES`, and `create_default_redactor()` in `kurator.security.redaction`, synchronized between `KuratorRuntime` and `StructuredLogger`.
- **Stricter manifest checks**: Added `source.base_url` HTTP(S) check, required `{path_param}` mapping check per step, and `output.max_bytes` bounds (`256..1,048,576`).

### Evaluation Redesign
- **3-baseline comparison (`Raw Full`, `Raw Matched`, `Curated`)**: Added `build_raw_matched_manifest` to isolate curation and chaining improvements cleanly from endpoint scope filtering under identical per-task `ExecutionBudget` limits (`reset_call_count()`), `--base-url` SSRF checks (`--allow-private-urls` to opt in), and unmasked env credentials.
- **Zero answer leakage (`AgentPromptView`)**: Trace execution receives only `AgentPromptView(task_id, prompt)` with prompt-only argument extraction (`_extract_arguments_from_prompt`), preventing expected answers from influencing runs.
- **Disjoint metric denominators, common subset & attempt/executed separation**: Separated `specification_coverage` vs `capability_coverage` vs `task_coverage`, `common_in_scope_success_rate` (identical 3-baseline executable subset), `in_scope_success_rate`, `out_of_scope_abstention_rate`, `safety_refusal_accuracy`, `unauthorized_attempt_rate` vs executed `unauthorized_call_rate`, and `usage_source`/`cost_source` provenance in `kurator.evalkit` (with multiset `Counter` operation matching and argument grading scoped to `expected_operations`), plus independent 20-task datasets (`benchmarks/*.yaml`) and honest `offline_synthetic` reports (`benchmarks/results/`).

### Studio, Packaging & Testing
- **Wheel-bundled Studio UI, Docker & Release Workflows**: Bundled built `web/dist` into `kurator/web/static` inside the wheel (`kurator_mcp`), updated `Dockerfile` and `docker-compose.yml` (`127.0.0.1` port bindings + mandatory tokens), and hardened `.github/workflows/release.yml` (`release: [published]` + `dry_run` `workflow_dispatch` + full quality/coverage/wheel gates + `environment: release`).
- **Testing & docs**: Added `CONTRIBUTING.md`, `docs/release-notes-v0.2.0.md`, `docs/rc-verification-v0.2.0.md`, updated `README.md`, `SECURITY.md`, and `docs/*`, and added real MCP `stdio_client` / `streamable_http_client`, DNS rebinding TOCTOU, Host/Origin, path traversal, and metric regression tests.

## [0.1.1] - 2026-12-09

### Security
- **Studio network & auth hardening**: Default `kurator studio` bind host changed from `0.0.0.0` to `127.0.0.1`; non-loopback bindings require `KURATOR_STUDIO_TOKEN` on `/api/v1/*` except `/api/v1/health`.
- **Live LLM API gate**: `/api/v1/eval` rejects `mode="llm"` with HTTP `403` unless `kurator studio --allow-llm-eval` is enabled.
- **SSRF protection on remote OpenAPI ingest**: `validate_remote_url` and `fetch_remote_spec_text` restrict schemes to `http`/`https`, reject private/loopback/link-local IPs across redirects, and cap payloads at 5 MB.
- **Safe sandbox evaluation**: `kurator eval --base-url <url>` defaults to `readonly=True` unless `--allow-writes`.
- **Security contact**: Routed vulnerability disclosures through GitHub Security Advisories.

### Changed
- **Fair deterministic offline benchmark**: Unified scoring across raw/curated and replaced `hash()` with `zlib.crc32`.
- **Example naming**: Renamed the KZ marketplace demo spec and UI references to *Demo Marketplace KZ (inspired by Kaspi)*.

## [0.1.0] - 2026-12-09

### Added
- Initial release of Kurator: OpenAPI 3.0/3.1 ingest, 1:1 `--raw` mode, LLM & offline heuristic curation, `tools.yaml` validator and `kurator sync`, MCP v2 runtime (`stdio` & Streamable HTTP), `--readonly` guard, `SecretRedactor`, `OpenAPIMockTransport`, EvalKit, FastAPI + React Studio, Docker packaging, and CI workflows.
