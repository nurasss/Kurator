# Changelog

All notable changes to **Kurator** (`kurator-mcp`) are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] - 2026-12-12

- Ships the interactive developer guide in Studio and as a standalone offline HTML download.
- Adds VS Code command tests and dependency checks to the local release pipeline. Local delivery verifies package metadata and GitHub asset digests before publishing.
- Updates the YAML and ZIP readers. Users of Studio 0.4 and 0.5 should upgrade before importing projects from others.
- Retains version 1 manifests. Existing projects need no format conversion.

## [0.5.0] - 2026-12-12

- Generate installable stdio servers, Docker projects and Codex, VS Code and Claude configuration fragments. Support vendoring a trusted release wheel.
- Search, export and add validated local manifest bundles.
- Standalone servers support upstream OAuth client credentials, opt-in GET caching and aggregate metrics.
- Added the Kurator VS Code extension for offline generation, diagnostics and evaluation.

## [0.4.0] - 2026-12-12

- Added a visual tool builder with drag-and-drop ordering, mapping controls and dependency warnings.
- Added a bundled Monaco editor with manifest completions, undo/redo and visual API change review.
- Added explicit browser-local saves and reopening validated project ZIPs. Browser storage is not encrypted.

## [0.3.0] - 2026-12-12

- Added smart grouping, read-chain inference and an optional offline intent guard.
- Added holdout-based manifest optimization, fixed-dataset model comparison and automatic local Ollama discovery.
- Added public schema benchmarks, compound path support and relative server URL resolution.
- Moved all checks and release delivery to local scripts.

## [0.2.2] - 2026-12-12

### Added
- Studio exports a strictly validated ZIP with the active OpenAPI document and a portable `tools.yaml`.
- Run `npm --prefix web run setup` in a checkout to install frontend dependencies, build Studio and sync the locked Python environment.
- Playwright now covers curation, editing, validation, Playground calls, benchmark reports, export downloads and sync previews.

### Fixed
- CLI init and sync resolve local specs relative to the manifest. Sync checks the result before writing and preserves the original file when an update would break validation.
- Sync compares parameter, request and response schemas with `--old-spec`. It also detects missing required mappings without a previous spec.
- Evaluation measures schema size, tool count and task scope after runtime access filters. Reports display increases as well as reductions.
- Studio invalidates stale results after edits, preserves the latest benchmark across tabs and refreshes tool schemas after validation.
- Setup instructions use the source checkout. The exported GitHub Actions workflow uses a versioned local wheel and pinned actions.

## [0.2.1] - 2026-12-11

### Security
- **Supply chain** — Every GitHub Action in `ci.yml` and `release.yml` is pinned to a full commit SHA (with the version in a comment); each SHA is the commit the previously used major tag pointed to, so behaviour is unchanged.
- **SEC-01 / B-01** — Secrets in OpenAPI `title`/`summary`/`description`/`tags`/`enum`/parameters/`base_url` no longer reach the LLM provider: all outgoing messages (including the repair prompt) are redacted at the client boundary (`LiteLLMClient`, `RedactingLLMClient`), and prompt fields are sanitized (JWT, bearer, provider keys, URL userinfo, token/key/secret query params, long high-entropy strings).
- **SEC-02 / B-02** — The offline heuristic never emits policy-excluded operations (admin/debug/internal/webhook/audit/DELETE/deprecated). When fewer than `min_tools` remain it returns the smaller set with a warning (`stats["warnings"]`, CLI warning). `--max-tools` above 12 produces a warning instead of silent truncation.
- **SEC-01 follow-up** — The high-entropy scrub no longer masks word-built identifiers, so long operationIds with digits (Kubernetes-style `readCoreV1NamespacedPersistentVolumeClaimStatus`) reach the LLM intact in the prompt and the repair prompt; random keys, ALLCAPS keys and hex digests are still masked.
- **SEC-02 (LLM curation)** — LLM curation applies the same exclusion policy as the heuristic: forbidden operationIds are listed in the prompt and omitted from the repair prompt's valid list; a violation triggers the repair pass, and a repeated violation drops the offending tools and reports a warning (`stats["warnings"]`). Policy-forbidden operations can still be added to a manifest by hand.
- **DATA-07 / B-13** — An operation both called by a tool and listed in `excluded` is an error in every validation mode, and the runtime refuses such a tool before any HTTP request.
- **SEC-05 / SEC-11 / B-03** — httpx 0.29.0 (latest stable; no fixed release exists) is exposed to CVE-2026-142228 / CVE-2026-142229 (decompression). Runtime and URL ingest now send `Accept-Encoding: identity`, read raw bytes with a hard limit and refuse any response declaring `Content-Encoding`. New CI `dependency-audit` job (pip-audit + `npm audit --omit=dev`).
- **DATA-02** — `--strict` rejects an empty `source.spec_hash`.

### Changed
- **B-09 / DATA-06 (behaviour change)** — A missing value for a required query parameter, header or JSON body property now fails **before any HTTP request**, in every step of a chain (previously the parameter was silently omitted and the request was sent, so a later mutating step could run with an incomplete body). Upstream-auth values count as present; optional missing values are still omitted. `kurator validate` warns when a step does not map a required parameter.

- **B-11 / FR-10** — One error classification for CLI and Studio API: every error has a stable `error_type` (printed as `Error [type] (exit N)` and returned in API error bodies next to `exit_code`) and a defined HTTP status. Model selection is `--model` → `KURATOR_MODEL` → default and is recorded in curate stats (`model`, `model_source`). The LLM key check now requires the selected provider's own key (previously any provider's key passed, so `openai/…` with only `ANTHROPIC_API_KEY` set reached the provider and failed there). A missing key raises `LLMNotConfiguredError` in both CLI (exit 2, unchanged) and API (HTTP 400, unchanged) and names the expected variable.

### Fixed
- **CLI encoding** — Report output no longer depends on the console code page: redirected stdout/stderr are UTF-8 with `errors="replace"` (interactive consoles keep their encoding, `serve` is untouched). `kurator eval` redirected under cp1252 used to crash with `UnicodeEncodeError`.
- **Redaction performance (found by the load baseline)** — The URL-userinfo redaction pattern added for SEC-01 was quadratic: a 16 KiB upstream response took ~1.2 s to redact. It is now linear (bounded scheme/userinfo length).
- **Hidden blocked tools** — A tool that calls an `excluded` operation is no longer advertised in `tools/list` (it still refuses calls before any HTTP request); the runtime logs `tool_hidden_excluded`.
- **Export (FR-14)** — The Docker command uses a locally built `kurator:local` image (with the `docker build` step) instead of the unpublished `ghcr.io/nurasss/kurator:latest`; Studio shows a "no image published yet" note.
- **B-04** — Studio "Apply Sync" adopts the user's new spec (not the bundled demo v2): `/api/v1/sync` now also returns `spec_hash` and `parsed_spec`; the UI stores them, re-validates (errors are shown) and discards stale Playground/Eval results.
- **B-08** — Export configs use the user-chosen manifest path (editable field); the Docker command maps it under `/work`.

### Build, CI and tests
- Base images in the `Dockerfile` are pinned by digest; `.github/dependabot.yml` adds weekly grouped updates for GitHub Actions, Docker, npm (`/web`) and uv.
- CI runs lint, types and tests on Python 3.11 and 3.12; a new `studio-e2e` job drives real Chromium (Playwright) against `kurator studio` (custom spec v1 → v2 sync, export path, Docker note, Playground).
- `benchmarks/load/run_load.py`: local load baseline tool (not an SLO).

### Documentation
- Documented the supported OpenAPI subset, `map` missing-value semantics and `output.pick` fallback; marked `docs/rc-verification-v0.2.0.md` historical; README no longer promises `pipx install kurator-mcp` before publication; added `docs/release-readiness-v0.2.1.md`.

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
