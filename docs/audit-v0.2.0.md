# Kurator v0.2.0 — Phase 1 Audit Report

**Repository**: `https://github.com/nurasss/Kurator`  
**Audit Baseline Commit**: `a605f49` (`main`)

## 1. Baseline Quality & Test Results

- `uv run ruff check src tests`: `All checks passed!`
- `uv run mypy src/kurator`: `Success: no issues found in 36 source files`
- `uv run pytest --cov=kurator --cov-report=term-missing`: `30 passed in 12.87s`, total coverage **86%** (`85.69%`)

## 2. PyPI Package Name Availability

| Candidate | PyPI JSON API Check | Status | Decision |
| --- | --- | --- | --- |
| `kurator` | `HTTP 200` (`version: "0.4"`, `"Command line tool to help with media dumps"`) | **Taken** | Rename distribution to `kurator-mcp` |
| `kurator-mcp` | `HTTP 404` | **Available** | Selected PyPI package name |
| `mcp-kurator` | `HTTP 404` | Available | Backup candidate |

Import package (`import kurator`), CLI binary (`kurator`), and manifest schema (`version: 1`) remain preserved for backward compatibility. PEP 561 marker `src/kurator/py.typed` added.

## 3. Detected Problems & Gaps to Address in v0.2.0

### Runtime Security (Phase 2)
1. **Mutating endpoints enabled by default**: `KuratorRuntime.__init__` and `kurator serve` defaulted to `readonly=False`. Defaulting to `readonly=True` with explicit `--allow-writes` reduces accidental state mutations.
2. **Non-strict validation at serve time**: `kurator serve` called `validate_manifest(..., strict=False)`. Defaulting to strict validation catches spec drift and invalid schemas before serving.
3. **Unauthenticated MCP HTTP transport**: `create_streamable_http_app` (`/mcp`) lacked Bearer token enforcement. Adding `KURATOR_MCP_TOKEN` middleware (and refusing non-loopback binds without a token) secures network-exposed MCP servers.
4. **No SSRF guard on runtime `base_url` / redirects**: `KuratorRuntime` validated remote spec URLs during ingest, but did not validate `self.base_url` before upstream calls or disable HTTP redirects.
5. **Unbounded memory buffering on upstream responses**: `KuratorRuntime.call_tool` used `await client.request(...)`, buffering full HTTP payloads before byte truncation. Bounded `client.stream()` + `aiter_bytes()` reading caps memory and aborts oversized responses early.
6. **Missing step/tool timeouts & execution budgets**: No explicit per-tool/per-step asyncio timeouts or max-step / max-call budget controls.
7. **Duplicated secret redaction**: Secret regexes and sensitive key sets were duplicated across `manifest/validator.py`, `runtime/security.py`, and `curate/llm.py`. Consolidating into `kurator.security.redaction` eliminates drift.

### Evaluation Methodology (Phase 3)
1. **Answer leakage in offline trace runner**: `evalkit/runner.py` passed `EvalTask` (including `expected_args`) directly into `_build_arguments_for_tool`. Agent runners must receive only `AgentPromptView` (task ID, prompt, candidate operations/tools).
2. **Missing Raw Matched baseline**: Comparing `Raw Full` alone against `Curated` does not isolate curation/chaining gains from scope filtering. Adding `Raw Matched` (1:1 raw tools scoped to operations referenced by the curated manifest) fixes attribution.
3. **One-dimensional grading**: Prior grading checked only `expected_operations.issubset(actual_ops)`. Multi-dimensional grading is required across argument correctness, response fields, mock store state, and unauthorized/unexpected operations.
4. **Incomplete metrics & provenance clarity**: Need coverage across out-of-scope tasks (`task_coverage`, `in_scope_success_rate`, `argument_accuracy`, `unauthorized_call_rate`, MCP vs HTTP calls, p95 latency) and explicit `offline_synthetic` vs `live_llm` labeling.

### Studio, Docker & Release Engineering (Phases 4–6)
1. **Docker container bind mismatch**: `Dockerfile` and `docker-compose.yml` ran `kurator studio --host 127.0.0.1` inside the container, preventing Docker bridge port forwarding from host `127.0.0.1:8000`. Inside containers the process must bind `0.0.0.0` (with mandatory `KURATOR_STUDIO_TOKEN`), while Compose publishes `127.0.0.1:8000:8000` on the host.
2. **Frontend auth UX & defaults**: Studio frontend needs an explicit token modal when `/api/v1/health` reports auth required or requests return `401`, and Playground should default to `readonly=true`.
3. **External Release Blockers**:
   - GitHub Actions runs on `nurasss/Kurator` currently fail due to an external repository/account billing lock (`"The job was not started because your account is locked due to a billing issue."`).
   - No live LLM provider API keys (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`) are configured in the environment; live LLM eval benchmarks require a valid key when run outside offline CI.
