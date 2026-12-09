# Kurator

**Open-source curator of MCP servers from OpenAPI 3.0 / 3.1 specifications.**  
5–10 task-oriented MCP tools instead of a hundred raw endpoints — backed by a human-editable `tools.yaml` manifest, `--readonly` safety controls, and measurable Raw vs Curated evaluation.

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![MCP SDK v2](https://img.shields.io/badge/MCP-SDK%20v2-1D6B4F.svg)](https://modelcontextprotocol.io)

---

## Why Kurator?

Naive "OpenAPI → MCP" generators expose one tool per endpoint. Give an AI agent 30–100 raw tools and it burns context tokens on parameter schemas, confuses similar endpoints (`getOfferDetails` vs `archiveOfferSku`), and needs extra round-trips for multi-step tasks.

**Kurator** focuses on curation and verification:
- **Ingest**: Parses OpenAPI 3.0 & 3.1 (YAML/JSON, local file or SSRF-checked URL up to 5 MB), resolves `$ref` & `allOf`, detects missing `operationId`s, and generates a `1:1` `--raw` baseline.
- **Curate**: Uses an LLM (`litellm`) or deterministic offline heuristic (`--offline`) to group endpoints into **5–10 task tools**, chaining multi-step API calls (`save_as` + `$alias.field`) and stripping noisy pagination/debug params.
- **Manifest (`tools.yaml`)**: Single source of truth stored in Git. Manual edits survive `kurator sync` when your OpenAPI spec evolves.
- **Secure Runtime**: Official MCP v2 server over `stdio` and Streamable HTTP (`/mcp`), with JSON Schema validation before HTTP dispatch, env-only auth, `--readonly` mutation blocking, redacted `stderr` logs, and `_kurator_untrusted_data` framing.
- **Eval & Web Studio**: Built-in Raw vs Curated evaluation harness + localhost-first **Kurator Studio** web workbench (`kurator studio`).

---

## Live LLM Evaluation

To benchmark Raw vs Curated on a live model (such as `openai/gpt-4o-mini` across 3 runs):

```bash
export OPENAI_API_KEY="sk-..."
kurator eval --manifest examples/github-dev/tools.yaml --model openai/gpt-4o-mini --runs 3 --report html -o eval-live-github.html
kurator eval --manifest examples/kaspi-merchant-kz/tools.yaml --model openai/gpt-4o-mini --runs 3 --report html -o eval-live-marketplace.html
```

When `--base-url <sandbox>` is supplied to `kurator eval`, `readonly=True` is enforced automatically to prevent mutating calls against an external sandbox unless `--allow-writes` is explicitly passed.

---

## Offline benchmark (synthetic)

The offline router scores both `raw` and `curated` toolsets using the exact same variant-agnostic lexical overlap formula (`score_tool_against_prompt` over tool names, descriptions, and input schemas) with deterministic `zlib.crc32` tie-breaking, executing every selected tool call through real `KuratorRuntime` against `OpenAPIMockTransport` (`kurator eval --offline --tasks 30`).

### 1. GitHub Developer Workspace API (`examples/github-dev/`) — 28 operations → 7 tools

| Metric | Raw (1:1) | Curated (`tools.yaml`) | Delta |
| --- | ---: | ---: | ---: |
| **MCP Tool Count** | 28 | 7 | -21 |
| **Success Rate** | 80.0% (24/30) | **100.0%** (30/30) | **+20.0 pp** |
| **Tool-Selection Accuracy** | 90.0% | **100.0%** | **+10.0 pp** |
| **Schema Tokens** | 6,389 | **1,500** | **-76.5%** |
| **Calls per Task** | 1.20 | **1.00** | **-0.20** |
| **Est. Cost per Task** | $0.001017 | **$0.000275** | **-73.0%** |

### 2. Demo Marketplace KZ (inspired by Kaspi) (`examples/kaspi-merchant-kz/`) — 24 operations → 7 tools

| Metric | Raw (1:1) | Curated (`tools.yaml`) | Delta |
| --- | ---: | ---: | ---: |
| **MCP Tool Count** | 24 | 7 | -17 |
| **Success Rate** | 90.0% (27/30) | **100.0%** (30/30) | **+10.0 pp** |
| **Tool-Selection Accuracy** | 95.0% | **100.0%** | **+5.0 pp** |
| **Schema Tokens** | 4,133 | **1,303** | **-68.5%** |
| **Calls per Task** | 1.20 | **1.00** | **-0.20** |
| **Est. Cost per Task** | $0.000685 | **$0.000252** | **-63.2%** |

---

## 5-Minute Quickstart

```bash
# Install via pipx or uv
pipx install kurator
# or in this repo:
uv sync

# 1. Generate an editable tools.yaml (use --offline or set OPENAI_API_KEY for LLM curation)
kurator init ./examples/kaspi-merchant-kz/openapi.yaml --offline --output tools.yaml

# 2. Validate strictly against the OpenAPI spec and secret rules
kurator validate --manifest tools.yaml --strict

# 3. Compare Raw vs Curated performance and save an interactive HTML report
kurator eval --manifest tools.yaml --offline --tasks 30 --report html --output eval-report.html

# 4. Run the MCP server (stdio for Claude Desktop / Cursor, or Streamable HTTP)
export KASPI_MERCHANT_TOKEN="your_token"
kurator serve --manifest tools.yaml --transport stdio --readonly
```

### Launch Kurator Studio (Local Workbench)

By default `kurator studio` binds strictly to `127.0.0.1:8000` and disables live LLM execution via `/api/v1/eval`. Binding a non-loopback address (e.g. `0.0.0.0`) requires setting `KURATOR_STUDIO_TOKEN`, which enforces `Authorization: Bearer <token>` on all `/api/v1/*` routes except `/api/v1/health`.

```bash
kurator studio --port 8000
# Open http://127.0.0.1:8000/ and http://127.0.0.1:8000/studio

# Binding to 0.0.0.0 requires an access token (and optional --allow-llm-eval):
KURATOR_STUDIO_TOKEN="change-me" kurator studio --host 0.0.0.0 --port 8000
```

---

## `tools.yaml` Example

```yaml
version: 1
source:
  spec: ./openapi.yaml
  spec_hash: sha256:...
  base_url: https://api.merchant-kz.example.com/v2
auth:
  type: bearer
  env: KASPI_MERCHANT_TOKEN
tools:
  - name: get_order_context
    description: "Fetch order details and linked delivery waybill in a single call."
    inputs:
      order_id: { type: string, required: true }
    steps:
      - call: getMerchantOrder
        map: { order_id: $.order_id }
        save_as: order
      - call: getOrderWaybill
        map: { order_id: $order.id }
        save_as: details
    output:
      pick: ["id", "code", "status", "totalPrice", "city", "currency"]
    readonly: true
excluded:
  - cancelDeleteOrder
  - archiveOfferSku
  - getAdminAuditLogs
```

---

## CLI Reference

| Command | Purpose | Key Flags |
| --- | --- | --- |
| `kurator init <spec>` | Parse OpenAPI 3.x & write `tools.yaml` | `--raw`, `--offline`, `--model`, `--max-tools`, `-o/--output`, `--force` |
| `kurator validate` | Validate `tools.yaml` vs spec & security rules | `-m/--manifest`, `-s/--spec`, `--strict` |
| `kurator serve` | Start MCP v2 server (`stdio` or Streamable HTTP) | `-m/--manifest`, `-t/--transport stdio\|http`, `--port`, `--readonly`, `--base-url` |
| `kurator eval` | Benchmark Raw vs Curated & generate report | `-m/--manifest`, `--tasks`, `--runs`, `--report md\|html`, `--min-success`, `--offline`, `--allow-writes` |
| `kurator sync <spec>` | Diff updated spec & safely update `tools.yaml` | `-m/--manifest`, `--apply`, `--dry-run`, `--old-spec` |
| `kurator studio` | Launch FastAPI + React Web Studio (`127.0.0.1` default) | `--host`, `--port`, `--allow-llm-eval` |

**Exit Codes**: `0` success · `1` validation / manifest / `--min-success` failure · `2` external service (LLM / network / API) failure.

---

## Docker

```bash
docker build -t kurator:local .

# Run Web Studio bound to localhost
docker run --rm -p 127.0.0.1:8000:8000 kurator:local studio --host 127.0.0.1 --port 8000

# Serve an MCP manifest over Streamable HTTP
docker run --rm -p 127.0.0.1:8080:8080 -v "$PWD/examples/github-dev:/work:ro" \
  -e GITHUB_TOKEN="$GITHUB_TOKEN" kurator:local \
  serve --manifest /work/tools.yaml --transport http --host 0.0.0.0 --port 8080 --readonly
```

---

## Documentation & Security

- [Architecture Overview](docs/architecture.md)
- [Manifest Specification (`tools.yaml`)](docs/manifest-spec.md)
- [Evaluation Methodology](docs/eval-methodology.md)
- [Claude Desktop & Cursor Setup](docs/claude-cursor-setup.md)
- [Security Policy](SECURITY.md)
- [Changelog](CHANGELOG.md)

## Roadmap

- **Open Core**: Non-OpenAPI sources (browser workflows, SQL, gRPC, CLI), expanded CIS/Kazakhstan manifest catalog (1C, eGov, KZ corporate banking, Telegram), OAuth2 & automatic pagination helpers.
- **Senim Hosted Layer**: Managed multi-tenant MCP gateways with RBAC policy enforcement, audit trails, and call quotas.

Licensed under [Apache-2.0](LICENSE).
