# Kurator 0.2.1 — Release Readiness (OSS / self-hosted profile)

**Date:** 2026-12-10 · **Source:** local git history (`git log`), no remote pushed · **Version in tree:** `0.2.0` (the `0.2.1` version bump and tag are left to the maintainers)

**Environment (differs from CI):** Windows 10, Python 3.14.9 (CI: 3.12.16), Node 26.11.1 (CI: 22.24.0), uv 0.13.0 (CI: 0.13.13). Results below were produced by running the listed commands; nothing was mocked in place of a network check except the in-process `httpx.MockTransport` used by tests that are *about* client behaviour.

## Verdict

**P0 backlog items B-01, B-02, B-13, B-03 and B-04 are closed with regression tests (each test was shown failing before the fix). All local gates are green. A release is still *not* ready: the items in "Not done / needs a human" below remain, and the `httpx` dependency itself is still vulnerable because no fixed release exists.**

## Requirement → evidence → result

| Requirement | Test / command | Result | Status |
| --- | --- | --- | --- |
| B-01 / SEC-01 secrets never reach the LLM (title, summary, description, tags, enum, parameters, base_url, repair prompt) | `tests/test_curate_secrets.py` (fake client captures payload; `litellm.completion` kwargs captured) — failed before, passes after | pass | Closed |
| B-01 follow-up: identifiers survive LLM redaction (long operationIds with digits) | `tests/test_curate_llm_policy.py` (unit check + prompt and repair payloads contain every operationId; random key and hex digest still masked) — failed before, passes after | pass | Closed |
| SEC-02 / FR-3 LLM curation never ships policy-excluded operations | `tests/test_curate_llm_policy.py` (forbidden list in prompt; violation → repair; repeated violation → tools dropped, warning) — failed before, passes after | pass | Closed |
| B-02 / SEC-02 heuristic never emits excluded ops; warning below minimum; `--max-tools` > 12 warns | `tests/test_curate_policy.py` (admin-only GET, admin GET + regular GET, max_tools 20) | pass | Closed |
| B-13 / DATA-07 excluded∩steps is an error (strict and non-strict) and runtime fails closed before HTTP | `tests/test_excluded_enforcement.py` (validate x2 modes; runtime with `MockTransport`: 0 requests, MCP `is_error`) | pass | Closed |
| B-03 / SEC-05 / SEC-11 decompression bombs and encoding chains (runtime and ingest URL) | `tests/test_decompression_limits.py` (300 MiB gzip bomb; `gzip, gzip, deflate`; peak traced memory < 16 MiB; request carries `Accept-Encoding: identity`) | pass | Closed (mitigated) |
| B-03 fixed httpx version | PyPI JSON: latest stable `0.29.0`, only `1.0.dev*` pre-releases beyond it; OSV `CVE-2026-142228`: `last_affected 0.29.0` | no fixed release | **Open (external)** — lock stays at 0.29.0; see SECURITY.md |
| SEC-05 SCA in CI | `.github/workflows/ci.yml` job `dependency-audit` (pip-audit osv+pypi, `npm audit --omit=dev`); run locally: pip-audit osv/pypi "No known vulnerabilities", npm audit 0 | pass locally; **CI not run** | Added, unverified in CI |
| B-04 Studio sync adopts the user's spec | `tests/test_studio_sync_export.py::test_custom_v1_to_v2_...` (new `spec_hash`, `parsed_spec`, strict validate vs v2 ok / vs v1 fails) + manual browser scenario in the built-in browser: custom v1 → v2 apply gave "2 ops → 1 tools", stale-results notice, `data-spec-hash` = new hash | pass | Closed |
| B-04 playground/eval invalidation and visible re-validation errors | Implemented via results epoch (`key`) and `loadError`; verified only by the browser scenario (stale notice shown); no automated UI test (no JS test runner in the repo) | partial | Closed, UI part manual |
| B-08 export uses chosen path | `test_export_uses_chosen_manifest_path_in_every_command`; browser: path `./my apis/pets tools.yaml` is shell-quoted as one argument | pass | Closed |
| DATA-02 strict rejects empty `spec_hash` | `test_empty_spec_hash_rejected_only_in_strict` | pass | Closed |
| REL-08 / B-06 docs | `docs/rc-verification-v0.2.0.md` marked historical; OpenAPI subset, `map`, `output.pick` documented; README/setup/release notes no longer promise `pipx install kurator-mcp`; CHANGELOG `[Unreleased]`, SECURITY.md updated | done | Closed |
| Gates: `uv lock --check`, `uv sync --dev --locked` | run | exit 0 | pass |
| Gates: `npm ci` + `npm run build` | run | exit 0 | pass |
| Gates: `ruff check src tests`, `mypy src/kurator` | run | clean (44 source files) | pass |
| Gates: full pytest, coverage ≥ 80 | `pytest --cov=kurator` | 125 passed, 88.42 % | pass |
| Gates: per-module coverage | ingest / manifest / runtime | 84.60 % / 82.20 % / 85.11 % | pass |
| Gates: strict validate of both examples | `kurator validate … --strict` | VALID (github-dev 7 tools/19 excluded; kaspi 7/15) | pass |
| Gates: offline eval of both datasets (`--min-success 0.75 --min-in-scope-success 0.95`) | `kurator eval … --offline` | exit 0 (deterministic `offline_synthetic`, not a live LLM result) | pass |
| Gates: `uv build` | run | `kurator_mcp-0.2.0` wheel + sdist built | pass |
| Installed wheel in a clean venv outside the repo | `uv pip install dist/*.whl`; `kurator studio` with a dummy token | `/api/v1/health` 200 (`frontend_built: true`, `auth_required: true`), SPA `/` 200, catalog 401 without token and with wrong token, 200 with token, examples 200 | pass |
| B-09 / DATA-06 missing required value in `map` → error before HTTP (query, header, body, chained `$alias.field`); validator warns on unmapped required parameters | `tests/test_map_missing_values.py` (5 failed before the fix; the chain case previously sent `POST /orders` without the required body) | pass | Closed (behaviour change, DEC-05 decided by the owner) |
| B-11 / FR-10 unified CLI/API error classification, model priority, provider-specific key check | `tests/test_error_contract.py` (error-type/exit/HTTP table for every class, `--model` → `KURATOR_MODEL` → default, key of another provider rejected, CLI `[error_type]` lines, Typer usage error untyped, API body `error_type`, curate stats `model_source`) | pass | Closed |
| Pin external GitHub Actions by commit SHA | `ci.yml`, `release.yml`: 7 actions resolved with `git ls-remote`; each SHA equals the commit of the major tag in use (`v4`, `v5`, `v3`, `release/v1`) | pinned; **CI not run** | Closed (unverified in CI) |

## Not done / needs a human

1. **Docker:** the Docker CLI (29.10.1) is installed but the daemon is not running (`dockerDesktopLinuxEngine` pipe missing). `docker build -t kurator:local .` and the container smoke (health 200, 401 without token, 200 with token) were **not executed**.
2. **Live LLM eval** on both datasets (≥ 3 repeats, one model, one budget — DEC-03) — needs real API keys and a budget; not run. Nothing in this repo is a live benchmark result.
3. **Client matrix** Claude Desktop / Cursor (GUI) — not run. Only the SDK-level stdio and streamable-HTTP client tests (inside the pytest suite) ran.
4. **CI itself** (GitHub Actions, including the new `dependency-audit` job) — not run; nothing was pushed.
5. **GitHub Environment `release`** with required reviewers, **PyPI Trusted Publisher** for `kurator-mcp`, **GHCR** and **tag/publication** — human actions.
6. **httpx**: watch for a fixed stable release; then `uv lock --upgrade-package httpx`, re-run the `SSRFGuarded*Backend` test in `tests/test_ingest.py` and the full gates. pip-audit/OSV version queries do not currently flag these CVEs, so the regression tests are the only automated control.
7. **Supply chain follow-ups:** Docker base images (`node`, `python`, `ghcr.io/astral-sh/uv`) are still referenced by tag, not digest; pinned Action SHAs need an update process (for example Dependabot for `github-actions`).
8. Version bump to `0.2.1`, CI toolchain parity (Python 3.12 / Node 22 locally), and a browser test runner for Studio (UI behaviour of B-04 was verified manually only).

## Decisions needed from the owner (ТЗ 17.3)

| ID | Question | Interim rule in the ТЗ | What this work assumed / what you must decide |
| --- | --- | --- | --- |
| DEC-01 | Name and version of the next release | ТЗ 1.0 ≠ program 1.0.0 | Tree still says `0.2.0`; decide `0.2.1` vs `0.3.0` |
| DEC-02 | Supported HTTP clients / auth variants | Private Bearer profile; no general OAuth claims | No OAuth claims added |
| DEC-03 | Live model, repeats, budget | Assign before any paid run | Needed to run item 2 |
| DEC-04 | Full OAS 3.1 vs documented subset | Publish the actual subset | Documented the subset (local refs, JSON bodies); decide whether to widen it |
| DEC-05 | Strict semantics of missing `map` / `output.pick` | Fix current behaviour first, then compatible fix | **Decided by the owner: yes.** B-09 implemented (required value missing → error before HTTP); `output.pick` fallback unchanged and documented |
| DEC-06 | Load/SLO and deployment environment | Baseline of section 10 needs agreement | Not addressed |
| DEC-07 | Supported Python versions and GUI clients | Only verified combos in the release matrix | Verified here: Python 3.14.9 on Windows only; CI uses 3.12 |
| DEC-08 | Maintenance, SECURITY contact, publication | Real owners/channels before release | SECURITY.md still points at GitHub advisories; confirm |
| DEC-09 | Universal LLM config file | CLI/env is the contract | Unchanged |
| DEC-10 | Senim / OSS / hosted boundary | Core is standalone | Unchanged |

Additional decision caused by this work: the CI `dependency-audit` job passes today only because the advisories for httpx are not in the scanners' data. Decide whether to add an explicit allow-list entry (and an expiry) once the scanners start reporting them without a fix.
