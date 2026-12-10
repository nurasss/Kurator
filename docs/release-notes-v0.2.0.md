# Release Notes — `kurator-mcp` v0.2.0

Kurator (`kurator-mcp`) is an open-source CLI and MCP v2 runtime server that curates large OpenAPI 3.0/3.1 specs into 5–10 task-oriented tools backed by a Git-tracked `tools.yaml` manifest, secure `--readonly` defaults, Web Studio workbench, and zero-leakage 3-baseline benchmarks.

> **Package naming note**: PyPI distribution is **`kurator-mcp`** (`pipx install kurator-mcp` / `pip install kurator-mcp`); Python package import remains `import kurator` and CLI binary remains `kurator`.

## Highlights in v0.2.0

- **Secure by Default**:
  - `kurator serve` and `KuratorRuntime` default to **`readonly=True`** and **`--strict`** validation (`--allow-writes` / `--no-strict` to opt out).
  - HTTP transports enforce **Bearer token authentication** on non-loopback binds (`KURATOR_MCP_TOKEN` for `/mcp`, `KURATOR_STUDIO_TOKEN` for Studio `/api/v1/*` except `/health`) alongside unconditional **`Host` (`421`) and `Origin` (`403`)** DNS-rebinding checks and SPA path-traversal protection.
  - Remote OpenAPI ingest and upstream HTTP calls enforce **DNS-rebinding IP pinning** (`SSRFGuardedSyncBackend` / `SSRFGuardedAsyncBackend`), block private, loopback, link-local, CGNAT (`100.64.0.0/10`), and NAT64 IP ranges, reject HTTP redirects (`follow_redirects=False` on runtime), reject path traversal (`.`/`..`) & header CRLF injection, stream HTTP bodies under strict `max_http_bytes` caps (`aiter_bytes()`), enforce `ExecutionBudget` limits & asyncio timeouts, and centralize secret redaction in `kurator.security.redaction`.
- **Leak-Free 3-Baseline Evaluation (`kurator eval`)**:
  - Evaluates **`Raw Full` (1:1)** vs **`Raw Matched` (scoped 1:1)** vs **`Curated` (`tools.yaml`)** on independent 20-task benchmarks (`benchmarks/*.yaml`) using `AgentPromptView(task_id, prompt)` isolation so expected operations/answers never leak into execution.
  - Reports **`Common In-Scope Subset Success`** (`100.0%` / `12/12` across all 3 baselines offline), separated **`Specification Coverage`** (`100.0%`) vs **`Capability Coverage`** (`32.1%` / `37.5%`), **`Out-of-Scope Abstention Rate`** (honestly showing `0.0%` for the un-tuned offline lexical router), **`Safety Refusal Accuracy`** (`100.0%` vs `0.0%` on `Raw Full`), **`Unauthorized Attempt Rate`** vs **`Executed Unauthorized Op Rate`**, and explicit **`Usage / Cost Source`** (`estimated` vs `provider_reported` / `litellm_pricing`).
- **Standalone Wheel + Docker Experience**:
  - Python wheel bundles built Kurator Studio assets under `kurator/web/static` so `kurator studio` works immediately after `pipx install kurator-mcp`.
  - Docker and `docker-compose.yml` bind containers cleanly with host ports restricted to `127.0.0.1` and fail fast without auth tokens.

## Installation

> Not yet published: at the time of writing neither PyPI nor GHCR contains this release. Build from source (`uv build`) and install the wheel from `dist/` until the maintainers publish.

## GitHub Repository Metadata

- **About**: `Curate large OpenAPI 3.x specs into 5–10 safe MCP tools with editable tools.yaml, --readonly defaults, Web Studio & 3-baseline eval.`
- **Topics**: `mcp`, `model-context-protocol`, `openapi`, `ai-agents`, `python`, `fastapi`, `mcp-server`, `llm-tools`, `agent-evaluation`, `devsecops`

## Known Scope / External Caveats

- **Live LLM Benchmark**: All 12 provider API key env vars are unset in the release verification VM; verified results are `offline_synthetic` (`usage=estimated, cost=estimated`). Live runs require e.g. `OPENAI_API_KEY` + `kurator eval --model openai/gpt-4o-mini --runs 3`.
- **Desktop GUI Clients**: Native `claude` and `cursor` GUI binaries are unavailable in this headless Linux environment; MCP v2 protocol compatibility is verified via real `stdio_client` subprocesses and `streamable_http_client` servers alongside generated JSON configs.
- **CI/CD Publication**: PyPI and GHCR publishing runs only after all quality gates pass from a stable `vMAJOR.MINOR.PATCH` tag that exactly matches `pyproject.toml`; manual publishing also requires `workflow_dispatch` with `dry_run=false`. Manual dry runs can validate a branch, while dry runs selected on a tag also check its version. The workflow uploads the verified wheel and sdist once and publishes those same files to PyPI. It builds and smoke-tests the Docker image before either publisher runs, then publishes that tested image artifact. GHCR names are normalized to lowercase and receive version, `latest`, and commit tags. Both publish jobs use the `release` environment.
