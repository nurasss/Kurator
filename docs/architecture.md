# Kurator Architecture

Kurator separates **spec curation** (design time) from **MCP runtime execution** (runtime) and **quality verification** (eval time), keeping a single human-editable `tools.yaml` manifest in Git as the source of truth.

```text
OpenAPI 3.0 / 3.1 (YAML/JSON, file or URL)
        │
        ▼
  [1. ingest]  resolve $ref & allOf, normalize ops, compute spec_hash, warn on weak specs
        │
        ├──(--raw)───────────────────────┐
        ▼                                ▼
  [2. curate]  LLM (litellm) or     [raw manifest]
               offline heuristic     (1 tool : 1 op)
               → 5–10 task tools         │
        │                                │
        ▼                                │
  [3. manifest] tools.yaml + validate    │
        │        (strict refs, readonly, │
        │         env-only auth, sync)   │
        ├────────────────────────────────┘
        ▼
  [4. runtime]  MCP v2 Server (stdio / Streamable HTTP)
        │       JSON Schema check → auth env → multi-step HTTP → output.pick → frame
        ▼
  [5. evalkit]  OpenAPIMockTransport → Raw vs Curated tasks → MD / HTML report + CI gate
```

## Key Modules

| Package | Responsibility |
| --- | --- |
| `kurator.ingest` | Loads YAML/JSON/URL specs, resolves local JSON Pointer `$ref` & `allOf` safely (with cycle detection), synthesizes missing `operationId`s, generates 1:1 raw baseline (`raw.py`). |
| `kurator.curate` | Measures schema tokens (`tokens.py`), calls `litellm` with automatic self-repair pass (`curator.py`), or runs deterministic offline heuristic grouping with multi-step chaining (`heuristic.py`). |
| `kurator.manifest` | Defines Pydantic schema for `tools.yaml`, validates references/mappings/readonly/secrets (`validator.py`), handles non-clobbering IO (`io.py`), and computes non-destructive diffs (`diff.py`). |
| `kurator.runtime` | Executes tools step-by-step (`executor.py`), resolves `$.input` and `$saved.field`, enforces `--readonly` and JSON Schema validation (`security.py`), logs redacted JSON to `stderr` (`logging.py`), serves MCP `stdio` and Streamable HTTP (`server.py`). |
| `kurator.evalkit` | Stateful OpenAPI mock transport (`mock_server.py`), task generator (`tasks.py`), side-by-side runner (`runner.py`), and standalone MD/HTML reporters (`report.py`). |
| `kurator.web` | FastAPI backend powering Kurator Studio (`/api/v1/*`) and serving the React frontend bundle. |
