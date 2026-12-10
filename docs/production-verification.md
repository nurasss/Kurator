> **Superseded.** This v0.2.0 note was written before the 0.2.1 fixes (SEC-01, SEC-02, DATA-07, httpx decompression, Studio sync) and reports figures of that time (67 tests, 86.93 %). Current, command-backed results and the list of unexecuted checks (Docker, live LLM, GUI clients, publication) are in [`release-readiness-v0.2.1.md`](release-readiness-v0.2.1.md).

# Kurator v0.2.0 — Local Production Verification

**Date:** 2026-12-10  
**Baseline:** final v0.2.0 source tree in `work/Kurator`; the extracted source had no Git metadata.  
**Scope:** local CI gates, offline evaluations, MCP transport integration, and an installed-wheel Studio smoke. No deployment or publication was performed.

## Environment

- Python 3.12.16; uv 0.13.13
- Node.js 24.22.3; npm 11.21.3
- The CI workflow pins Node.js 22.24.0, so the local frontend build ran on a newer Node version. The Python and uv versions match the workflow.
- Dependencies were installed through the configured package-manager routes. Python commands used a scratch virtual environment at `/workspace/scratch/40621c72220c/qa-venv`.

## Checks

The CI order now builds the frontend before installing the editable Python project. The following completed successfully:

```bash
uv lock --check
npm --prefix web ci --no-audit --no-fund
npm --prefix web run build
uv sync --dev --locked
uv run ruff check src tests
uv run mypy src/kurator
```

The local `uv sync` and `uv run` commands used `UV_PROJECT_ENVIRONMENT=/workspace/scratch/40621c72220c/qa-venv`.

Coverage gates passed:

| Check | Result | Coverage |
| --- | ---: | ---: |
| Full suite | 67 passed | 86.93% |
| `tests/test_ingest.py` | 9 passed | 84.55% |
| `tests/test_manifest.py` | 5 passed | 81.73% |
| `tests/test_runtime.py` | 15 passed | 86.78% |

The test environment injects a SOCKS proxy that is not part of the project dependencies. For pytest only, the standard upper- and lower-case HTTP/HTTPS/ALL proxy variables were unset so the local MCP HTTP end-to-end test could connect to loopback. The real MCP stdio subprocess and Streamable HTTP client test passed.

Both strict demo validations passed: GitHub Developer Workspace (7 tools, 19 exclusions) and Kaspi Merchant KZ (7 tools, 15 exclusions), each with 100% specification coverage.

Both offline CI evaluation gates passed with the configured thresholds (`--min-success 0.75`, `--min-in-scope-success 0.95`):

- `github-dev-v2-benchmark`: 20 tasks × 1 run
- `demo-marketplace-kz-v2-benchmark`: 20 tasks × 1 run

These are deterministic `offline_synthetic` evaluations using the local router; usage and cost are estimates. They are not live LLM benchmark results.

## Wheel smoke

`uv build` produced the v0.2.0 wheel and source distribution. The wheel was installed into a fresh virtual environment and run with `/tmp` as the working directory, outside the repository. With a dummy Studio token:

- `/api/v1/health` returned 200 with `auth_required=true` and `frontend_built=true`.
- The SPA root and bundled JavaScript asset returned 200.
- The catalog returned 401 without a token or with a wrong token, and 200 with the dummy Bearer token.
- `/api/v1/examples` returned both packaged demos and their packaged benchmark datasets.
- `/api/v1/examples/kaspi-merchant-kz` returned 200 with valid strict manifest validation and the Marketplace benchmark dataset.

## Limits

- No Docker or Podman CLI is installed, so local image build and container smoke checks could not run. The Docker checks in the release workflow were not exercised here.
- The `/usr/bin/chromium` wrapper points to a missing `/usr/lib/chromium/chromium`; Playwright's browser executable is also absent. The protected API and SPA assets were checked over HTTP, but the auth modal was not visually driven in a browser.
- All 12 checked LLM provider credential variables were unset. No live provider benchmark, deployment, registry publish, or remote service smoke was run.
