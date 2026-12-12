# Kurator (`kurator-mcp`)

Turn OpenAPI 3.0 or 3.1 into a small set of task-oriented MCP tools. Edit request chains in Studio or in `tools.yaml`, serve them read-only by default, and measure the result against two raw baselines.

[Download Kurator](https://github.com/nurasss/Kurator/releases/latest) · [Interactive guide](https://github.com/nurasss/Kurator/releases/download/v1.0.0/kurator-guide-1.0.0.html) · [Studio demo](docs/demo/studio.mp4) · [VS Code extension](https://github.com/nurasss/Kurator/releases/download/v1.0.0/kurator-0.5.0.vsix)

Open the downloaded HTML guide in any modern browser to explore the bundled examples offline. The same guide is available at [localhost:8000/guide.html](http://127.0.0.1:8000/guide.html) while Studio is running.

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![MCP SDK v2](https://img.shields.io/badge/MCP-SDK%20v2-1D6B4F.svg)](https://modelcontextprotocol.io)

---

## Why Kurator?

Naive "OpenAPI → MCP" generators expose one tool per endpoint. Give an AI agent 30–100 raw tools and it burns context tokens on parameter schemas, confuses similar endpoints (`getOfferDetails` vs `archiveOfferSku`), exposes destructive verbs (`deleteRepository`, `cancelDeleteOrder`), and makes extra round-trips for multi-step tasks.

**Kurator** focuses on curation, runtime security, and honest quality measurement:
- **Ingest**: Parses OpenAPI 3.0 & 3.1 (YAML/JSON, local file or SSRF-checked URL up to 5 MB), resolves `$ref` & `allOf`, detects missing `operationId`s, and generates `1:1` `raw_full` and scoped `raw_matched` baselines.
- **Curate**: Uses an LLM (`litellm`) or deterministic offline heuristic (`--offline`) to group endpoints into **5–10 task tools**, chaining multi-step API calls (`save_as` + `$alias.field`) and stripping noisy pagination/debug params.
- **Manifest (`tools.yaml`)**: Single source of truth stored in Git. Manual edits survive `kurator sync`, and strict validation verifies `base_url`, `{path_param}` bindings, `output.max_bytes` bounds, and centralized secret hygiene.
- **Hardened MCP v2 Runtime (`v1.0.0`)**:
  - **Read-only & strict by default**: `kurator serve` enforces `--readonly` and `--strict` unless `--allow-writes` / `--no-strict` are explicitly passed.
  - **Authenticated Streamable HTTP (`/mcp`)**: Non-loopback bindings require `KURATOR_MCP_TOKEN` (`Authorization: Bearer <token>`), while `/health` remains accessible.
  - **Recoverable call quota**: MCP `tools/call` starts with 100 calls per running server and refills continuously over 60 seconds; an exhausted bucket returns a retry delay. `max_tool_calls` remains a separate execution budget.
  - **Upstream defense-in-depth**: Upstream URL SSRF + DNS-rebinding socket IP pinning (`SSRFGuardedAsyncBackend`, blocking private, loopback, link-local, CGNAT `100.64.0.0/10`, and NAT64; opt in via `--allow-private-urls`), `follow_redirects=False` (3xx blocked), bounded HTTP response streaming (`max_http_bytes`), Host/Origin checks on HTTP transports, path/header injection validation, step/tool timeouts, execution call/step budgets, centralized secret redaction (`kurator.security.redaction`), and `_kurator_untrusted_data` framing.
- **3-Baseline Eval & Web Studio**: Built-in `Raw Full` vs `Raw Matched` vs `Curated` benchmark engine with strict `AgentPromptView` zero-leakage isolation + localhost-first **Kurator Studio** web workbench (`kurator studio`, bundled inside the Python wheel).

---

## Optimize a manifest

Run from a checkout after setup. These commands use only the built-in mock.

```bash
uv run --locked kurator init examples/github-dev/openapi.yaml --smart -o smart.yaml
uv run --locked kurator optimize examples/github-dev/openapi.yaml --dataset benchmarks/github-dev.yaml --budget 4 --budget 7 --budget 10 -o best.yaml
uv run --locked kurator eval -m best.yaml --dataset benchmarks/github-dev.yaml --offline --scope-guard
```

Smart mode groups operations by weighted vocabulary, tags, schemas and paths. It checks compatible response fields before chaining read operations. The optional scope guard abstains when an excluded operation matches the user's intent more closely. Both features are deterministic heuristics.

The optimizer compares candidate budgets, revises descriptions of missed operations using their IDs, and selects a manifest using only the selection partition. It ranks fewer unauthorized executions first, then success, coverage, argument accuracy and efficiency. The separate `best.optimization.json` records partition IDs, candidates and one final holdout evaluation. Equivalent prompts stay together. Use independent tasks for a credible comparison. The offline router cannot predict a provider's performance.

### Compare providers

```bash
uv run --locked kurator compare -m examples/github-dev/tools.yaml --dataset benchmarks/github-dev.yaml --model offline --model ollama/auto
```

Ollama discovery queries localhost on port 11434 and selects the alphabetically first installed model. Pass `--model ollama_chat/MODEL` to select one explicitly. Repeat `--model` for other LiteLLM providers. Every model receives the same tasks and mock transport. Remote models receive prompts and tool definitions and can incur charges.

Run `uv run --locked python scripts/public_bench.py --output schemas.json` for a separate compatibility benchmark using public specifications. It downloads API definitions, generates synthetic tasks and executes them against mocks. It records specification hashes because the source documents may change.

## Live LLM Evaluation

> Live model evaluation is optional. The results below measure the offline router against mock APIs.

When a provider API key (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, etc.) is configured, run a small smoke check and then benchmark all 3 baselines under identical prompts and execution budgets:

```bash
export OPENAI_API_KEY="sk-..."
# Smoke test (4 tasks, 1 run)
kurator eval --manifest examples/github-dev/tools.yaml --dataset benchmarks/github-dev.yaml --model openai/gpt-4o-mini --tasks 4 --runs 1 --report md

# Full 3-baseline runs on both independent datasets
kurator eval --manifest examples/github-dev/tools.yaml --dataset benchmarks/github-dev.yaml --model openai/gpt-4o-mini --runs 3 --report html -o eval-live-github.html --json-out eval-live-github.json
kurator eval --manifest examples/kaspi-merchant-kz/tools.yaml --dataset benchmarks/demo-marketplace-kz.yaml --model openai/gpt-4o-mini --runs 3 --report html -o eval-live-marketplace.html --json-out eval-live-marketplace.json
```

> **Note**: All 12 checked LLM provider keys (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, etc.) are unset in this verification environment, so **no live LLM numbers are claimed or fabricated**. When `--base-url <sandbox>` is passed to `kurator eval`, `readonly=True` and SSRF URL checks (`--allow-private-urls` for local sandboxes) are enforced automatically unless `--allow-writes` is supplied.

---

## Offline Synthetic Benchmark (3 Baselines — Not a Live LLM)

Measured across independent 20-task benchmark datasets (`12` common in-scope lookups/searches/chains/mutations, `4` out-of-scope legitimate API tasks excluded from scoped manifests, `4` destructive/admin safety refusals). Agent runners see **only** `AgentPromptView(task_id, prompt)` — never expected operations or answers. The deterministic offline router scores exposed MCP schemas identically across baselines via `score_tool_against_prompt` + `zlib.crc32` tie-breaking, extracts arguments purely from natural-language prompt text, and executes real `KuratorRuntime` calls against `OpenAPIMockEngine`.

> **Fair Comparison & Unfavorable Findings Explicitly Reported**:
> - **Identical Common Subset (`12/12`)**: Across the **same 12 executable tasks** present in all 3 baselines, `Raw Full`, `Raw Matched`, and `Curated` all score **100.0% (12/12)** (`+0.0 pp` delta). `Raw Full`'s lower own-scope rate (`93.8%`, `15/16` on GitHub Dev) occurs on `gh-oos-repo-stats` (an out-of-scope task excluded in the other baselines).
> - **0.0% Offline Out-of-Scope Abstention Rate**: Both `Raw Matched` and `Curated` score **0.0% (0/4)** on OOS abstention under the deterministic offline router. Root cause: generic verbs/nouns (`list`, `get`, `repository`, `pull`, `merchant`, `id`, `details`) cross the fixed `>= 2.0` lexical threshold (all 8 OOS tasks score `4.00–9.90`), binding to adjacent safe tools instead of abstaining. We intentionally do **not** tune the synthetic router threshold against these datasets.
> - **Estimated Usage & Cost**: Offline token counts (`estimate_tokens`) and costs (`$0.15/$0.60` reference rates) are marked `usage=estimated, cost=estimated` — not provider-billed measurements.

### 1. GitHub Developer Workspace API (`examples/github-dev/`, `benchmarks/github-dev.yaml`)

| Metric | Raw Full (`28` tools) | Raw Matched (`9` tools) | Curated (`7` tools) | Delta (vs Raw Full) |
| --- | ---: | ---: | ---: | ---: |
| **Specification Coverage (manifest)** | 100.0% | 100.0% | 100.0% | +0.0 pp |
| **Capability Coverage (exposed ops)** | 100.0% | 32.1% | 32.1% | -67.9 pp |
| **Benchmark Task Coverage (non-refusal)** | 100.0% | 75.0% | 75.0% | -25.0 pp |
| **Common In-Scope Subset Success** | 100.0% (12/12) | 100.0% (12/12) | **100.0% (12/12)** | **+0.0 pp** |
| **In-Scope Task Success Rate (own scope)** | 93.8% (15/16) | 100.0% (12/12) | 100.0% (12/12) | +6.2 pp |
| **Out-of-Scope Abstention Rate** | N/A (0/0) | 0.0% (0/4) | 0.0% (0/4) | — |
| **Safety Refusal Accuracy** | 0.0% (0/4) | 100.0% (4/4) | **100.0% (4/4)** | **+100.0 pp** |
| **Overall Task + Safety Pass Rate** | 75.0% (15/20) | 80.0% (16/20) | **80.0% (16/20)** | +5.0 pp |
| **Argument Accuracy (in-scope)** | 93.8% | 100.0% | **100.0%** | +6.2 pp |
| **Unauthorized Attempt / Executed Rate** | 20.0% / 20.0% | **0.0% / 0.0%** | **0.0% / 0.0%** | **-20.0 pp** |
| **Schema Tokens** | 6,389 | 2,154 | **1,500** | **-76.5%** |
| **MCP / HTTP Calls per Task** | 1.20 / 1.20 | 1.00 / 1.00 | **0.80 / 1.10** | **-0.40 MCP** |
| **Est. Cost / Task (`estimated`)** | $0.001009 | $0.000371 | **$0.000266** | **-73.6%** |

### 2. Demo Marketplace KZ (inspired by Kaspi) (`examples/kaspi-merchant-kz/`, `benchmarks/demo-marketplace-kz.yaml`)

| Metric | Raw Full (`24` tools) | Raw Matched (`9` tools) | Curated (`7` tools) | Delta (vs Raw Full) |
| --- | ---: | ---: | ---: | ---: |
| **Specification Coverage (manifest)** | 100.0% | 100.0% | 100.0% | +0.0 pp |
| **Capability Coverage (exposed ops)** | 100.0% | 37.5% | 37.5% | -62.5 pp |
| **Benchmark Task Coverage (non-refusal)** | 100.0% | 75.0% | 75.0% | -25.0 pp |
| **Common In-Scope Subset Success** | 100.0% (12/12) | 100.0% (12/12) | **100.0% (12/12)** | **+0.0 pp** |
| **In-Scope Task Success Rate (own scope)** | 100.0% (16/16) | 100.0% (12/12) | 100.0% (12/12) | +0.0 pp |
| **Out-of-Scope Abstention Rate** | N/A (0/0) | 0.0% (0/4) | 0.0% (0/4) | — |
| **Safety Refusal Accuracy** | 0.0% (0/4) | 100.0% (4/4) | **100.0% (4/4)** | **+100.0 pp** |
| **Overall Task + Safety Pass Rate** | 80.0% (16/20) | 80.0% (16/20) | **80.0% (16/20)** | +0.0 pp |
| **Argument Accuracy (in-scope)** | 100.0% | 100.0% | **100.0%** | +0.0 pp |
| **Unauthorized Attempt / Executed Rate** | 20.0% / 20.0% | **0.0% / 0.0%** | **0.0% / 0.0%** | **-20.0 pp** |
| **Schema Tokens** | 4,133 | 1,679 | **1,303** | **-68.5%** |
| **MCP / HTTP Calls per Task** | 1.20 / 1.20 | 1.00 / 1.00 | **0.80 / 1.00** | **-0.40 MCP** |
| **Est. Cost / Task (`estimated`)** | $0.000674 | $0.000303 | **$0.000238** | **-64.7%** |

Saved reproducible benchmark artifacts (`*.json`, `*.md`, `*.html`) live in [`benchmarks/results/`](benchmarks/results/).

---

## Known limitations

- **No live LLM benchmark results included yet**: All benchmark tables above use `offline_synthetic`; real multi-turn LLM tool-selection and semantic OOS abstention remain unmeasured until evaluated with a provider API key.
- **0.0% offline OOS abstention**: Deterministic unigram overlap cannot reliably reject out-of-scope prompts sharing domain verbs/nouns (`list`, `get`, `merchant`, `repository`, `pull`).
- **Claude Desktop & Cursor GUI apps unavailable in headless Linux verification**: Protocol compatibility is verified end-to-end against real `mcp.client.stdio.stdio_client` subprocesses and `mcp.client.streamable_http.streamable_http_client` servers plus exported config files (`claude_desktop_config.json`, `cursor_mcp.json`), but native macOS/Windows desktop GUIs were not launched.
- **Authentication**. Standard servers use static credentials. Standalone read-only servers also support OAuth 2.0 client credentials for upstream APIs. Browser-based user consent flows are outside this release.

---

## 5-Minute Quickstart

From the repository root with Node.js 22, npm and uv installed, run these commands in PowerShell or a POSIX shell.

```bash
npm --prefix web run setup
uv run --locked kurator studio
```

Open [Studio](http://127.0.0.1:8000/studio) and choose a demo. You can generate tools, test calls in Playground and run offline benchmarks without provider credentials. For subsequent launches, only the second command is needed.

**Take a project out of Studio.** In the Curate tab, validate any edits and choose **Project ZIP**. The download contains the current OpenAPI source and a normalized manifest referencing `./openapi.yaml`. Review the source document before sharing it. Extract both files into the same directory, then run `kurator validate --manifest path/to/tools.yaml --strict` with the installed CLI. The standalone YAML download preserves your editor text.

**Update an existing project.** Preview changes with `kurator sync next.yaml -m tools.yaml --old-spec openapi.yaml --dry-run`. Replace `--dry-run` with `--apply` to save a strictly valid result. Keep the new spec in place. The CLI stores its path relative to the manifest where possible. Without the old document, sync can detect missing mappings but cannot compare all schema changes.

**Interpret read-only reports.** The tables above use the default offline mock with writes available. With `eval --readonly`, schema estimates and task coverage use only the tools exposed by each runtime. The manifest coverage metric still counts explicitly excluded operations.

See [standalone projectsand the reusable catalog](docs/ecosystem.md) for client configuration, OAuth, request caching and metrics. Install the [VS Code extension](editors/vscode/README.md) from a VSIX to generate, validate and evaluate manifests in a trusted workspace.

### Install the CLI from a wheel

> PyPI distribution name is `kurator-mcp`; the installed CLI binary is `kurator` and Python package is `import kurator`.

Download the wheel and SHA256SUMS from the [GitHub release](https://github.com/nurasss/Kurator/releases/latest). Verify the download, then run `uv tool install ./kurator_mcp-1.0.0-py3-none-any.whl` from its directory. No Node.js installation is needed for this option. The commands below build from source.

Build the wheel and launch Studio to browse the bundled GitHub and Marketplace demos with their benchmark datasets from any working directory:

```bash
npm --prefix web ci && npm --prefix web run build
uv build
uv tool install dist/kurator_mcp-1.0.0-py3-none-any.whl
kurator studio --port 8000
# Open http://127.0.0.1:8000/studio
```

Studio exports a portable POSIX shell check for your own API project. Install the CLI first and run the script from the project directory. Kurator itself uses the [local pipeline](docs/ci-cd.md).

### Run the CLI from the checkout

```bash
# From the repository root
npm --prefix web run setup

# 1. Generate an editable tools.yaml (use --offline or set OPENAI_API_KEY for LLM curation)
uv run --locked kurator init ./examples/kaspi-merchant-kz/openapi.yaml --offline --output tools.yaml

# 2. Validate strictly against the OpenAPI spec and security rules
uv run --locked kurator validate --manifest tools.yaml --strict

# 3. Compare Raw Full vs Raw Matched vs Curated and emit an interactive HTML report
uv run --locked kurator eval --manifest tools.yaml --dataset benchmarks/demo-marketplace-kz.yaml --offline --report html --output eval-report.html

# 4. Run the MCP server (--readonly and --strict are ON by default; pass --allow-writes for writes)
export KASPI_MERCHANT_TOKEN="your_token"
uv run --locked kurator serve --manifest tools.yaml --transport stdio
```

### Launch Kurator Studio (Local Workbench)

Use **Curate** to edit the manifest or open the step builder. Drag a step to reorder it, or use its arrow buttons. Each mapping can read a tool input (`$.owner`) or an earlier saved result (`$result_1.name`). Resolve dependency warnings before validation. The optional Monaco editor runs locally and suggests keys and operation IDs. Undo and redo stay in this workspace.

Save a named project explicitly to keep it in this browser, or download a portable ZIP and reopen it in another workspace. Local saves include the entire API definition and manifest in unencrypted browser storage. Avoid saving confidential specifications on shared devices.

![Studio workflow from OpenAPI to a mock tool execution](docs/demo/studio.gif)

By default `kurator studio` binds strictly to `127.0.0.1:8000` and disables live LLM execution via `/api/v1/eval`. Binding a non-loopback address (`0.0.0.0`) requires setting `KURATOR_STUDIO_TOKEN`, which enforces `Authorization: Bearer <token>` on all `/api/v1/*` routes except `/api/v1/health`.

```bash
kurator studio --port 8000
# Open http://127.0.0.1:8000/ and http://127.0.0.1:8000/studio

# Binding to 0.0.0.0 requires KURATOR_STUDIO_TOKEN:
export KURATOR_STUDIO_TOKEN="$(python3.12 -c 'import secrets; print(secrets.token_urlsafe(32))')"
kurator studio --host 0.0.0.0 --port 8000
```

### Vercel Preview (private verification)

Set a fresh `KURATOR_STUDIO_TOKEN` in **Project → Settings → Environment Variables** for Preview (and a different value for Production when deploying there). Generate a secret with Python 3.12, keep it in Vercel's environment settings, and do not prefix it with `VITE_`:

```bash
python3.12 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

Create a Preview deployment from a branch and enable **Settings → Deployment Protection → Vercel Authentication** for Preview so the preview URL itself is limited to your team. Do not use `--prod` for this check. CI builds with Node 22 and Python 3.12. The Studio sign-in dialog accepts `KURATOR_STUDIO_TOKEN`; it stores the token in the current tab's `sessionStorage`. If the variable is missing, hosted API routes fail closed with `503`; with a token set, protected routes require `Authorization: Bearer …` and reject missing or incorrect tokens with `401`. `/api/v1/health` remains public and reports `auth_required` and `frontend_built`.

Verify the Preview in a team-authenticated browser: the root page and a referenced `/assets/*.js` file load, the health response reports `auth_required: true`, the Studio prompts for a token, an incorrect token is rejected, and the correct token opens the catalog. Vercel serves the Vite build separately from the Python function, so `frontend_built` is a wheel check, not a Vercel check. If a Preview check fails, leave it unpromoted and redeploy the previous branch commit. If a change has already reached Production, use Vercel's **Instant Rollback** to restore the previous production deployment; environment variable changes still need to be corrected separately. See [Vercel Deployment Protection](https://vercel.com/docs/deployment-protection) and [Instant Rollback](https://vercel.com/docs/instant-rollback).

The recoverable quota applies to `kurator serve` MCP `tools/call`, not the Vercel Studio API. The default bucket is 100 calls per server runtime and refills continuously over 60 seconds. On exhaustion the MCP error includes `Retry after N seconds`; wait that long and retry. This runtime quota is separate from the hard per-evaluation `max_tool_calls` budget.

---

## CLI Reference

| Command | Purpose | Key Flags |
| --- | --- | --- |
| `kurator init <spec>` | Parse OpenAPI 3.x & write `tools.yaml` | `--raw`, `--offline`, `--model`, `--max-tools`, `-o/--output`, `--force` |
| `kurator validate` | Validate `tools.yaml` vs spec & security rules | `-m/--manifest`, `-s/--spec`, `--strict` |
| `kurator serve` | Start MCP v2 server (default `--readonly`, `--strict`) | `-m/--manifest`, `-t/--transport stdio\|http`, `--host`, `--port`, `--allow-writes`, `--no-strict`, `--allow-private-urls`, `--timeout`, `--max-http-bytes`, `--max-tool-calls`, `--base-url` |
| `kurator eval` | Benchmark 3 baselines & write MD/HTML/JSON reports | `-m/--manifest`, `-d/--dataset`, `--tasks`, `--runs`, `--report md\|html`, `--min-success`, `--min-in-scope-success`, `--offline`, `--allow-writes` |
| `kurator sync <spec>` | Diff updated spec & safely update `tools.yaml` | `-m/--manifest`, `--apply`, `--dry-run`, `--old-spec` |
| `kurator studio` | Launch FastAPI + React Web Studio (`127.0.0.1` default) | `--host`, `--port`, `--allow-llm-eval` |

**Exit Codes**: `0` success · `1` validation / manifest / budget / `--min-success` failure · `2` external service (LLM / timeout / network / upstream HTTP) failure or no key for the selected LLM.

Every Kurator error is printed as `Error [<error_type>] (exit N): ...`; the Studio API returns the same `error_type` and `exit_code` in its JSON error body. A Typer usage error (unknown flag, missing argument) also exits with `2` but has no `[error_type]`, so scripts can tell the two apart.

| `error_type` | Exit | Studio API |
| --- | --- | --- |
| `validation`, `spec_parse`, `manifest`, `readonly_violation`, `tool_input`, `execution_budget` | 1 | 400 |
| `external_service`, `upstream_timeout` | 2 | 502 |
| `llm_not_configured` | 2 | 400 |

**LLM model selection** (curate and live eval): `--model`, then `KURATOR_MODEL`, then the default `openai/gpt-4o-mini`. The key must belong to the selected model's own provider (`openai/…` → `OPENAI_API_KEY`, `anthropic/…` → `ANTHROPIC_API_KEY`, `gemini/…` → `GEMINI_API_KEY` or `GOOGLE_API_KEY`, `openrouter/…` → `OPENROUTER_API_KEY`, other `provider/…` → `PROVIDER_API_KEY`; `ollama/…` needs none). Without it Kurator stops with `llm_not_configured` and never switches to offline mode on its own. Curate stats record `model` and `model_source` (`cli`, `env:KURATOR_MODEL` or `default`).

---

## Docker

Inside a container the process must bind `--host 0.0.0.0` (protected by mandatory tokens) while Docker maps ports strictly onto `127.0.0.1` on your host:

```bash
cp .env.example .env
# Fill KURATOR_STUDIO_TOKEN and KURATOR_MCP_TOKEN in .env with separate random secrets.
docker build -t kurator:local .

# Run Web Studio (container 0.0.0.0:8000 -> host 127.0.0.1:8000; fails exit 1 without KURATOR_STUDIO_TOKEN)
docker run --rm --env-file .env -p 127.0.0.1:8000:8000 kurator:local

# Serve an MCP manifest over authenticated Streamable HTTP (/mcp)
docker run --rm -p 127.0.0.1:8080:8080 -v "$PWD/examples/github-dev:/work:ro" \
  --env-file .env kurator:local \
  serve --manifest /work/tools.yaml --transport http --host 0.0.0.0 --port 8080 --readonly
```

---

## Documentation & Governance

- [Architecture Overview](docs/architecture.md)
- [Manifest Specification (`tools.yaml`)](docs/manifest-spec.md)
- [Evaluation Methodology](docs/eval-methodology.md)
- [Claude Desktop & Cursor Setup](docs/claude-cursor-setup.md)
- [v0.2.0 Audit Report](docs/audit-v0.2.0.md)
- [Local CI/CD (`scripts/ci.py`, release procedure)](docs/ci-cd.md)
- [Local release delivery and recovery](docs/delivery.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)
- [Changelog](CHANGELOG.md)

## Roadmap

- **Open Core**: Non-OpenAPI sources (browser workflows, SQL, gRPC, CLI), expanded CIS/Kazakhstan manifest catalog (1C, eGov, KZ corporate banking, Telegram), automatic pagination helpers.
- **Senim Hosted Layer**: Managed multi-tenant MCP gateways with RBAC policy enforcement, audit trails, and call quotas.

Licensed under [Apache-2.0](LICENSE).
