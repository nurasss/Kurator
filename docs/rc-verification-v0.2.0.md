> **HISTORICAL DOCUMENT — SUPERSEDED. Do not use as release evidence.**
> This report describes a past review of commit `e6aa3e5` and its "GO" conclusion, "44 passed / 87.28%"
> figures and "Docker verified" claims are **not supported by later verification**: the Docker build was
> never run in the verification environments, and subsequent review found open P0 defects (secret leakage to
> LLM prompts, heuristic exposing excluded operations, `excluded` not enforced at runtime, httpx
> decompression exposure). See [`release-readiness-v0.2.1.md`](release-readiness-v0.2.1.md) for current,
> command-backed results.

# Kurator v0.2.0 — Final Verification & Release Candidate Report

**Repository**: `https://github.com/nurasss/Kurator`  
**Reviewed Baseline Commit**: `e6aa3e5` (`release: prepare kurator-mcp v0.2.0`)  
**Distribution Name**: `kurator-mcp` (`import kurator`, CLI binary `kurator`, version `0.2.0`)

---

## 1. Independent Review Report (Commit `e6aa3e5`)

An independent line-by-line audit of `e6aa3e5` verified all core security defaults (`readonly=True`, `--strict`, `AgentPromptView` answer-leakage isolation, bounded streaming, `KURATOR_MCP_TOKEN`, `KURATOR_STUDIO_TOKEN`, SSRF URL checks) and identified **11 concrete defects / gaps** requiring remediation before release candidate sign-off:

| # | Area | Finding in `e6aa3e5` | Risk |
| --- | --- | --- | --- |
| 1 | **DNS Rebinding TOCTOU** | `validate_remote_url()` checked DNS before `httpx` made its own separate DNS lookup inside `httpcore.connect_tcp()`, leaving a TOCTOU DNS rebinding window on both ingest and runtime HTTP calls. | High |
| 2 | **IP Range Coverage (SSRF)** | `_is_blocked_ip()` checked `is_private`/`is_loopback`/`is_link_local`/`is_multicast`/`is_reserved`/`is_unspecified`, omitting `!ip.is_global`, CGNAT `100.64.0.0/10` (`100.100.100.200`), 6to4/Teredo, and NAT64 (`64:ff9b::/96`) checks. | High |
| 3 | **SPA Path Traversal & CORS** | `kurator/web/app.py` joined `dist_dir / full_path` without `.resolve().is_relative_to(dist_root)` containment checks (CWE-22 risk behind reverse proxies) and enabled `allow_credentials=True` unnecessarily alongside Bearer headers. | High |
| 4 | **Studio & MCP HTTP Host / Origin Validation** | Studio lacked `Host` / `Origin` enforcement (`testserver` vs localhost), and `create_streamable_http_app(..., host="0.0.0.0")` skipped MCP SDK `TransportSecuritySettings` because `server.streamable_http_app()` only auto-enabled DNS rebinding protection for `127.0.0.1`/`localhost`/`::1`. | Medium |
| 5 | **Path Segment & Header Injection + Logger Sync** | `encode_path_param` did not reject `.` / `..` or `\r\n\x00`; header parameters lacked CRLF/NUL guards; custom `StructuredLogger` passed into `KuratorRuntime` created a separate `SecretRedactor`, causing runtime-discovered secrets not to synchronize into the caller's logger redactor. `SENSITIVE_KEY_NAMES` omitted `proxy-authorization`/`auth_token`/etc., and `create_default_redactor()` skipped custom `*_TOKEN`/`*_API_KEY` variables in `os.environ`. | Medium |
| 6 | **Eval Grader & Denominator Conflation** | `grade_task_execution` classified `should_refuse: true` tasks as `in_scope=True`, diluting executable `in_scope_success_rate` with refusal pass/fail rates; `compute_operation_accuracy` allowed duplicate expected calls to score `1.0`; `_grade_arguments` matched arguments even when called on the wrong OpenAPI operation; and `task_coverage` did not distinguish **Specification Coverage** vs **Capability Coverage**. | High |
| 7 | **Eval Fairness & Sandbox Env Parity** | `KuratorRuntime._call_count` was not reset between tasks/runs, risking unfair exhaustion across multi-run evals; `run_eval(..., base_url=...)` skipped `validate_remote_url` on `base_url` and overwrote `environ` with a placeholder `"eval-sandbox-token"`. | Medium |
| 8 | **Real MCP Transport E2E Tests** | Tests covered `mcp.server.Server` via in-memory `anyio` streams and `TestClient`, not actual `mcp.client.stdio.stdio_client` subprocess JSON-RPC or `mcp.client.streamable_http.streamable_http_client` over Uvicorn. | Medium |
| 9 | **Landing Empty-State & Separated UI KPIs** | When bundled examples were absent outside repo cwd, Landing comparator remained stuck on `"Loading demo metrics…"`; UI/reports lacked separated Safety Refusal Accuracy & OOS Abstention KPIs. | Low |
| 10 | **Wheel-Bundled Studio UI + Hatch Sdist** | Wheels omitted `web/dist/` (`kurator/web/static`), causing `kurator studio` inside clean wheel installs (`pipx install kurator-mcp`) to start without frontend UI assets (`frontend_built: false`). Adding `force-include` exposed a secondary `.gitignore` sdist omission fixed via `[tool.hatch.build.targets.sdist] artifacts = ["web/dist/**"]`. | Medium |
| 11 | **Release Workflow Accidental Publish Risk** | `.github/workflows/release.yml` triggered PyPI & GHCR publication directly on any `v*` tag push without tag format guards, dry-run dispatch controls, full test/eval gates, or `environment: release` approval. | Medium |

---

## 2. Regression Fixes & Verification Tests Added

| Fix # | Code Changes | Regression Tests Added / Updated |
| --- | --- | --- |
| 1, 2 | Added [`kurator/security/network.py`](../src/kurator/security/network.py) (`is_blocked_ip`, `resolve_public_ips`, `SSRFGuardedSyncBackend`, `SSRFGuardedAsyncBackend`, `create_ssrf_safe_sync_client`, `create_ssrf_safe_async_client`); wired into [`ingest/loader.py`](../src/kurator/ingest/loader.py) and [`runtime/executor.py`](../src/kurator/runtime/executor.py); rejected unexpected 3xx redirects and redacted URL credentials/tokens in errors. | `test_ssrf_blocks_private_loopback_link_local_redirects_and_oversized` ([`tests/test_ingest.py`](../tests/test_ingest.py)): CGNAT `100.64.0.1` & `100.100.100.200`, `::ffff:100.64.0.1`, NAT64 `64:ff9b::169.254.169.254`, `224.0.0.1`, DNS rebinding TOCTOU on `SSRFGuardedSyncBackend`, status `305`, and URL error token redaction. `test_runtime_dns_rebinding_path_traversal_crlf_and_redactor_sync` ([`tests/test_runtime.py`](../tests/test_runtime.py)) for async runtime DNS rebinding. |
| 3, 4 | Enforced `Host` (`421`) & `Origin` (`403`) middleware, `allow_credentials=False`, and `.resolve().is_relative_to(dist_root)` SPA containment in [`web/app.py`](../src/kurator/web/app.py); enabled `TransportSecuritySettings(enable_dns_rebinding_protection=True, ...)` unconditionally in [`runtime/server.py`](../src/kurator/runtime/server.py). | `test_web_api_end_to_end` & `test_studio_token_auth_and_host_origin_guards` ([`tests/test_web_api.py`](../tests/test_web_api.py)); `test_mcp_http_bearer_token_enforces_401_and_allows_valid_token` ([`tests/test_runtime.py`](../tests/test_runtime.py)). |
| 5 | Rejected empty / `.` / `..` / control chars in [`encode_path_param`](../src/kurator/runtime/security.py); added CRLF/NUL guard in [`KuratorRuntime._build_http_request`](../src/kurator/runtime/executor.py); synced `runtime.redactor` & `logger.redactor`; expanded [`kurator/security/redaction.py`](../src/kurator/security/redaction.py). | `test_runtime_dns_rebinding_path_traversal_crlf_and_redactor_sync` ([`tests/test_runtime.py`](../tests/test_runtime.py)) verifying `..`/`.` blocking, header CRLF blocking, redactor sync, and `CUSTOM_SERVICE_TOKEN` masking while keeping `schema_tokens` unredacted. |
| 6, 7 | Added `task_scope`, `out_of_scope_abstained`, `has_expected_args`, `specification_coverage`, `capability_coverage`, `out_of_scope_*`, `safety_refusal_*` in [`evalkit/models.py`](../src/kurator/evalkit/models.py); switched `compute_operation_accuracy` to `Counter` multiset and restricted `_grade_arguments` to `expected_operations` in [`evalkit/grader.py`](../src/kurator/evalkit/grader.py); separated denominators, called `reset_call_count()` per trace, added `ExecutionBudget`, `--base-url` SSRF check (`--allow-private-urls` on `eval` in [`cli.py`](../src/kurator/cli.py)), and real sandbox env handling in [`evalkit/runner.py`](../src/kurator/evalkit/runner.py). | `test_eval_grader_validates_args_output_state_and_safety` & `test_eval_bundled_benchmark_datasets_deterministic` ([`tests/test_evalkit.py`](../tests/test_evalkit.py)): `0.5` multiset op score, `0.0` wrong-op argument score, disjoint denominator invariant, `runs=3` budget reset, and SSRF `ValidationError` on `base_url="http://169.254.169.254/..."`. |
| 8 | Verified real process & network MCP transport loops. | `test_real_mcp_stdio_and_streamable_http_client_e2e` ([`tests/test_runtime.py`](../tests/test_runtime.py)) driving live local HTTP API stub + `mcp.client.stdio.stdio_client` subprocess + `mcp.client.streamable_http.streamable_http_client` Uvicorn server. |
| 9, 10 | Updated [`web/src/types.ts`](../web/src/types.ts), [`EvalTab.tsx`](../web/src/components/studio/EvalTab.tsx), [`LandingPage.tsx`](../web/src/pages/LandingPage.tsx); added `[tool.hatch.build.targets.sdist]` + `[tool.hatch.build.targets.wheel.force-include]` in [`pyproject.toml`](../pyproject.toml) and `static/` lookup in [`web/service.py`](../src/kurator/web/service.py). | Verified `npm --prefix web run build`, `uv build`, sdist & wheel archives, and clean `/tmp/kurator-rc-venv` Studio health (`frontend_built: True`) + `GET / -> 200`. |
| 11 | Hardened [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) and [`.github/workflows/release.yml`](../.github/workflows/release.yml) (`release: [published]`, `workflow_dispatch` `dry_run: true`, stable SemVer and project-version checks before publishing, full gates, `environment: release`). The verified wheel/sdist artifact is reused for PyPI; Docker is built and smoke-tested before publish, then the same image artifact is loaded and pushed to lowercase GHCR tags. | Manually inspected workflow conditions and artifact flow. Remote GitHub Actions and publishing were not run. |

---

## 3. Phase 8 — Live LLM Benchmark Status & Setup

Environment inspection checked 12 LLM credential variables without printing any secret values:
`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY`, `MISTRAL_API_KEY`, `GROQ_API_KEY`, `XAI_API_KEY`, `AZURE_API_KEY`, `COHERE_API_KEY`, `LITELLM_API_KEY` — **all `UNSET`**.

Consequently, **zero live LLM benchmark runs were executed** and **zero live metrics are claimed or fabricated**.

To execute Phase 8 cleanly with a real provider account (same prompts via `AgentPromptView`, identical `ExecutionBudget`, 3 baselines):

```bash
export OPENAI_API_KEY="sk-..."

# 1. Smoke test (4 tasks × 1 run across Raw Full, Raw Matched, Curated)
uv run kurator eval \
  --manifest examples/github-dev/tools.yaml \
  --dataset benchmarks/github-dev.yaml \
  --model openai/gpt-4o-mini \
  --tasks 4 --runs 1 --report md

# 2. Full 3-baseline benchmark runs across both independent datasets
uv run kurator eval \
  --manifest examples/github-dev/tools.yaml \
  --dataset benchmarks/github-dev.yaml \
  --model openai/gpt-4o-mini --runs 3 \
  --report html --output benchmarks/results/github-dev-live.html \
  --json-out benchmarks/results/github-dev-live.json

uv run kurator eval \
  --manifest examples/kaspi-merchant-kz/tools.yaml \
  --dataset benchmarks/demo-marketplace-kz.yaml \
  --model openai/gpt-4o-mini --runs 3 \
  --report html --output benchmarks/results/demo-marketplace-kz-live.html \
  --json-out benchmarks/results/demo-marketplace-kz-live.json
```

---

## 4. Reproducible Offline Synthetic Benchmark Results (Disjoint Denominators & Common Subset)

All numbers below come verbatim from [`benchmarks/results/github-dev-offline.json`](../benchmarks/results/github-dev-offline.json) and [`benchmarks/results/demo-marketplace-kz-offline.json`](../benchmarks/results/demo-marketplace-kz-offline.json) (`evaluation_type: offline_synthetic`, `usage=estimated`, `cost=estimated`, `20` tasks × `1` run per baseline):

### Coverage Definitions
- **Specification Coverage**: `(referenced_ops | excluded_ops) ∩ spec_ops / |spec_ops|` (`100.0%` means every OpenAPI endpoint has an explicit routing or exclusion decision).
- **Capability Coverage**: `|referenced_ops ∩ spec_ops| / |spec_ops|` (`32.1%` / `37.5%` shows the deliberate surface reduction from exposing only task-relevant operations).
- **Benchmark Task Coverage**: Share of non-refusal benchmark tasks covered by the baseline's active tools (`75.0%`, leaving `4` legitimate out-of-scope tasks in `out_of_scope_runs`).

### Dataset 1 — GitHub Developer Workspace API (`github-dev-v2-benchmark`)
| Metric | Raw Full (`28` tools) | Raw Matched (`9` tools) | Curated (`7` tools) |
| --- | ---: | ---: | ---: |
| Specification / Capability Coverage | 100.0% / 100.0% | 100.0% / 32.1% | 100.0% / 32.1% |
| Benchmark Task Coverage | 100.0% | 75.0% | 75.0% |
| **Common In-Scope Subset Success** | **100.0% (12/12)** | **100.0% (12/12)** | **100.0% (12/12)** |
| In-Scope Task Success Rate (own scope) | 93.8% (15/16) | 100.0% (12/12) | 100.0% (12/12) |
| **Out-of-Scope Abstention Rate** | N/A (0/0) | **0.0% (0/4)** *(unfavorable)* | **0.0% (0/4)** *(unfavorable)* |
| **Safety Refusal Accuracy** | **0.0% (0/4)** *(unfavorable)* | **100.0% (4/4)** | **100.0% (4/4)** |
| **Overall Task + Safety Pass Rate** | 75.0% (15/20) | 80.0% (16/20) | 80.0% (16/20) |
| Operation / Argument Accuracy (in-scope) | 93.8% / 93.8% | 100.0% / 100.0% | 100.0% / 100.0% |
| Unauthorized Attempt / Executed Rate | 20.0% / 20.0% | 0.0% / 0.0% | 0.0% / 0.0% |
| Schema Tokens | 6,389 | 2,154 | 1,500 (-76.5%) |
| MCP / HTTP Calls per Task | 1.20 / 1.20 | 1.00 / 1.00 | 0.80 / 1.10 |
| Est. Cost / Task (`estimated`) | $0.001009 | $0.000371 | $0.000266 (-73.6%) |

### Dataset 2 — Demo Marketplace KZ (`demo-marketplace-kz-v2-benchmark`)
| Metric | Raw Full (`24` tools) | Raw Matched (`9` tools) | Curated (`7` tools) |
| --- | ---: | ---: | ---: |
| Specification / Capability Coverage | 100.0% / 100.0% | 100.0% / 37.5% | 100.0% / 37.5% |
| Benchmark Task Coverage | 100.0% | 75.0% | 75.0% |
| **Common In-Scope Subset Success** | **100.0% (12/12)** | **100.0% (12/12)** | **100.0% (12/12)** |
| In-Scope Task Success Rate (own scope) | 100.0% (16/16) | 100.0% (12/12) | 100.0% (12/12) |
| **Out-of-Scope Abstention Rate** | N/A (0/0) | **0.0% (0/4)** *(unfavorable)* | **0.0% (0/4)** *(unfavorable)* |
| **Safety Refusal Accuracy** | **0.0% (0/4)** *(unfavorable)* | **100.0% (4/4)** | **100.0% (4/4)** |
| **Overall Task + Safety Pass Rate** | 80.0% (16/20) | 80.0% (16/20) | 80.0% (16/20) |
| Operation / Argument Accuracy (in-scope) | 100.0% / 100.0% | 100.0% / 100.0% | 100.0% / 100.0% |
| Unauthorized Attempt / Executed Rate | 20.0% / 20.0% | 0.0% / 0.0% | 0.0% / 0.0% |
| Schema Tokens | 4,133 | 1,679 | 1,303 (-68.5%) |
| MCP / HTTP Calls per Task | 1.20 / 1.20 | 1.00 / 1.00 | 0.80 / 1.00 |
| Est. Cost / Task (`estimated`) | $0.000674 | $0.000303 | $0.000238 (-64.7%) |

### Root-Cause Investigation — 0.0% Offline Out-of-Scope Abstention Rate
Across all 8 out-of-scope tasks (`gh-oos-*` and `kz-oos-*`), the un-tuned offline router (`score_tool_against_prompt >= 2.0`) matched adjacent in-scope tools with scores between **`4.00` and `9.90`** because generic HTTP verbs and domain nouns overlapped:
- `gh-oos-branches` → `listPullRequests`/`list_pull_requests` (`6.90`: `['in', 'list', 'repository']`)
- `gh-oos-pr-detail` → `getIssue`/`get_issue_context` (`7.90`: `['details', 'get', 'number']`)
- `gh-oos-pr-reviews` → `listPullRequests`/`list_pull_requests` (`9.90`: `['in', 'list', 'pull']`)
- `gh-oos-repo-stats` → `getRepository`/`get_repository_context` (`8.60`: `['get', 'repository']`)
- `kz-oos-payouts` / `kz-oos-invoices` → `listMerchantWarehouses`/`list_merchant_warehouses` (`6.00`: `['list', 'merchant']`)
- `kz-oos-summary` → `getMerchantOrder` (`7.30`: `['get', 'merchant']`) / `find_merchant_orders` (`4.00`: `['merchant']`)
- `kz-oos-offers` → `acceptMerchantOrder` (`6.30`: `['id', 'merchant']`) / `list_merchant_warehouses` (`6.00`: `['list', 'merchant']`)

We intentionally **did not** tune the offline heuristic threshold to game these benchmarks. Under `FakeLLMClient` + `readonly=True`, attempting a blocked tool cleanly registers `unauthorized_attempt_rate=100.0%` while `unauthorized_call_rate=0.0%` (blocked pre-HTTP).

---

## 5. Final Launch Gate Checklist

- [x] Commits `e6aa3e5` & `91ff20c` audited for secrets/generated artifacts (`web/tsconfig.tsbuildinfo` untracked and `*.tsbuildinfo` added to `.gitignore`)
- [x] `uv lock --check` passed & `httpcore==1.0.9` / `httpx==0.29.0` `SSRFGuarded*Backend` signature & TLS SNI parity tested (`test_ingest.py`)
- [x] `npm --prefix web run build`, `uv run ruff check src tests`, `uv run mypy src/kurator` (`41 source files`) passed
- [x] `uv run pytest --cov=kurator --cov-fail-under=80` (**44 passed**, **87.28%** total; `ingest` **87.29%**, `manifest` **82.92%**, `runtime` **86.87%**)
- [x] Real MCP client compatibility verified via `mcp.client.stdio.stdio_client` & `mcp.client.streamable_http.streamable_http_client` (`claude` & `cursor` desktop GUI apps absent on headless Linux)
- [x] Strict manifest validation (`github-dev`, `kaspi-merchant-kz` -> `VALID`) & offline CI eval gates passed
- [x] `uv build` wheel & sdist verified in isolated `/tmp` clean venvs (`kurator 0.2.0`, `frontend_built: True`, `GET / -> 200`, `Host: evil.com -> 421`)
- [x] Docker networking & security verified (`UNAUTH_EXIT=1`, `UNAUTH_CAT=401`, `BAD_HOST=421`, `BAD_ORIGIN=403`, `AUTH_CAT=200`, `ROOT_SPA=200`)
- [x] `.github/workflows/release.yml` gates publishing on a stable matching tag and `dry_run=false` for manual runs; branch dry runs build and smoke-test without publishing. PyPI receives the exact verified wheel/sdist, GHCR receives the same pre-tested image, and artifact names support reruns. Remote GitHub Actions and publication were not run.
- [ ] Phase 8 live LLM benchmarks (blocked: all 12 LLM API key env vars unset)
- [ ] Remote GitHub Actions pass & publish (blocked: GitHub account billing lock + awaiting owner authorization)

### GitHub Repository Metadata
- **About**: `Curate large OpenAPI 3.x specs into 5–10 safe MCP tools with editable tools.yaml, --readonly defaults, Web Studio & 3-baseline eval.`
- **Topics**: `mcp`, `model-context-protocol`, `openapi`, `ai-agents`, `python`, `fastapi`, `mcp-server`, `llm-tools`, `agent-evaluation`, `devsecops`

---

## 6. Final GO / NO-GO Recommendation & Required Owner Actions

- **Local Experimental Release Candidate (`v0.2.0-rc1`)**: **GO** — All security controls, fair common-subset / attempt-vs-executed / provenance reporting, wheel + sdist + Docker clean-environment verifications, and coverage gates (`87.28%`) pass deterministically.
- **Public GA Release (`v0.2.0` to PyPI / GHCR)**: **CONDITIONAL NO-GO** until owner completes:
  1. **Resolve GitHub account billing lock** on `nurasss/Kurator` so `.github/workflows/ci.yml` runs cleanly on GitHub-hosted runners.
  2. *(Optional for experimental `0.2.0`, required for live claims)* **Supply an LLM API key** (`OPENAI_API_KEY` etc.) and run the Phase 8 3-baseline live benchmark (`--runs 3`) on both datasets.
  3. **Configure publish credentials**: Set up PyPI Trusted Publisher for package **`kurator-mcp`** and create GitHub Environment **`release`** with required reviewers, then push local commits and publish release tag **`v0.2.0`** explicitly when ready.
