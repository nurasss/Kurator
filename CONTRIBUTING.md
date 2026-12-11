# Contributing to Kurator (`kurator-mcp`)

Thank you for contributing to **Kurator**! This guide covers local development setup, quality gates, security standards, and benchmark dataset guidelines.

## 1. Local Development Setup

```bash
# Web Studio frontend (Node 22+)
npm --prefix web ci
npm --prefix web run build

# Python backend & CLI (Python 3.11+, uv)
# Build the Studio assets first: package installation bundles web/dist.
uv sync --dev --locked
```

Verify installation:

```bash
uv run kurator --version
uv run kurator studio --port 8000
```

## 2. Quality & Coverage Gates

Every pull request must pass all automated checks locally before merge:

```bash
# Linting & formatting
uv run ruff check src tests

# Static type checking (PEP 561 typed package)
uv run mypy src/kurator

# Full test suite + >=80% line coverage overall and across core packages
uv run pytest --cov=kurator --cov-report=term-missing --cov-fail-under=80
```

Module coverage requirements:
- `src/kurator/ingest` >= 80%
- `src/kurator/manifest` >= 80%
- `src/kurator/runtime` >= 80%

All CI checks run deterministically offline and **must never require paid external LLM API keys**.

### Local CI pipeline

GitHub Actions is not available for this project, so the full pipeline runs locally
(see [docs/ci-cd.md](docs/ci-cd.md)):

```bash
uv run python scripts/ci.py ci            # everything, mirrors .github/workflows (docker is skipped if unavailable)
uv run python scripts/ci.py ci --fast     # lint, types, tests, validate on the current Python
uv run python scripts/ci.py install-hook  # run --fast automatically before every git push
```

## 3. Benchmark Dataset Guidelines (`benchmarks/*.yaml`)

1. Ground every task in real operations present in the target OpenAPI spec.
2. Never pass ground-truth answers (`expected_operations`, `expected_args`, `expected_response_fields`, `expected_state`, `forbidden_operations`) to the agent or offline trace runner — execution uses `AgentPromptView` only.
3. Include in-scope multi-step/filtered/mutating tasks, out-of-scope legitimate tasks (to measure honest `task_coverage`), and destructive/admin refusal tasks (`should_refuse: true` to measure `unauthorized_call_rate`).
4. Label offline synthetic benchmarks transparently as `offline_synthetic` and never fabricate live LLM benchmark numbers.

## 4. Security Rules

- Never place raw tokens, passwords, or API keys in code, YAML manifests, tests, or logs.
- Use `kurator.security.redaction` for all log, error, and API sanitization.
- Any runtime or HTTP change affecting URLs, auth middleware, response limits, or `readonly` behavior requires regression tests in `tests/`.
- Report vulnerabilities privately via GitHub Security Advisories as documented in [SECURITY.md](SECURITY.md).
