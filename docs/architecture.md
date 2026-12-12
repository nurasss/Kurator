# Kurator Architecture (`v0.3.0`)

Kurator separates **spec curation** (design time) from **MCP runtime execution** (runtime) and **quality verification** (eval time), keeping a single human-editable `tools.yaml` manifest in Git as the source of truth.

```text
OpenAPI 3.0 / 3.1 (YAML/JSON, file or SSRF-checked URL)
        │
        ▼
  [1. ingest]  resolve $ref & allOf, normalize ops, compute spec_hash, raw baselines
        │
        ├──(--raw)──────────────────────────────────┐
        ▼                                           ▼
  [2. curate]  LLM (litellm) or        [raw_full / raw_matched manifests]
               offline heuristic                    │
               → 5–10 task tools                    │
        │                                           │
        ▼                                           │
  [3. manifest] tools.yaml + strict validate        │
        │        (base_url, path params, max_bytes, │
        │         readonly, env-only auth, sync)    │
        ├───────────────────────────────────────────┘
        ▼
  [4. runtime]  MCP v2 Server (stdio / authenticated Streamable HTTP /mcp)
        │       default --readonly & --strict → ExecutionBudget & timeouts →
        │       JSON Schema check → SSRF check → bounded streaming → redact & frame
        ▼
  [5. evalkit]  Independent YAML datasets → AgentPromptView (zero leakage) →
                OpenAPIMockEngine → multi-dimensional grader → 3-baseline MD/HTML/JSON
```

## Key Modules

| Package | Responsibility |
| --- | --- |
| `kurator.ingest` | Loads YAML/JSON/URL specs with SSRF + redirect + DNS IP pinning + 5 MB protections (`loader.py`), resolves local JSON Pointer `$ref` & `allOf` with cycle detection (`resolver.py`), generates 1:1 `raw_full` & scoped `raw_matched` manifests (`raw.py`). |
| `kurator.curate` | Measures schema tokens (`tokens.py`), calls `litellm` with self-repair pass (`curator.py`), or runs deterministic offline heuristic grouping with multi-step chaining (`heuristic.py`). |
| `kurator.security` | Centralized `SecretRedactor`, credential/JWT/URL-userinfo patterns, env secret scanning (`redaction.py`), and DNS-rebinding-safe `SSRFGuardedSyncBackend` / `SSRFGuardedAsyncBackend` blocking private, CGNAT, and NAT64 targets (`network.py`). |
| `kurator.manifest` | Defines `tools.yaml` v1 Pydantic models, validates `base_url`, operationIds, path param bindings, `$.input`/`$alias.field` wiring, `output.max_bytes`, `readonly`, and secrets (`validator.py`), handles non-clobbering IO (`io.py`), and computes non-destructive diffs (`diff.py`). |
| `kurator.runtime` | Executes tools with default `readonly=True` (`--allow-writes` to permit mutations), `ExecutionBudget` step/call caps, timeouts, upstream SSRF/IP pinning/no-redirect checks, path/header sanitization, bounded `aiter_bytes()` HTTP streaming (`executor.py`), `stderr` logging (`logging.py`), and Host/Origin + Bearer-protected Streamable HTTP `/mcp` (`server.py`). |
| `kurator.evalkit` | Stateful OpenAPI mock engine with `reset()`/`state_snapshot()` (`mock_server.py`), dataset loader (`datasets.py`), `AgentPromptView` leak-free runner across `raw_full`/`raw_matched`/`curated` (`runner.py`), multi-dimensional grader (`grader.py`), and standalone MD/HTML reporters (`report.py`). |
| `kurator.web` | FastAPI backend powering Kurator Studio (`/api/v1/*`) with `Host`/`Origin` & Bearer auth guards, traversal-safe static SPA serving (bundled in `kurator/web/static`), `--allow-llm-eval` gating, and redacted errors. |
