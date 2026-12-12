# Local CI/CD

All gates run locally with `scripts/ci.py`. A local release builds packages and verifies them before any publication. No runner service or repository workflow is required.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (it also fetches Python 3.11 and 3.12 when missing).
- Node.js 22+ and npm (Studio build, `npm audit`, Playwright e2e).
- Docker (optional). Without a running daemon the `docker` stage is reported as `SKIPPED`.
- git.

## Commands

```bash
# everything: web, lint, types, tests (3.11 + 3.12), validate, eval, build, audit, e2e, smoke, docker
uv run python scripts/ci.py ci

# pre-push profile: lint, types, tests on the current Python minor only, validate
uv run python scripts/ci.py ci --fast

# explicit stages (dependencies are added automatically), restricted matrix, fail-fast
uv run python scripts/ci.py ci --stages lint,tests --python 3.12
uv run python scripts/ci.py ci --stages smoke        # also runs web and build
uv run python scripts/ci.py ci --fail-fast
uv run python scripts/ci.py ci --require-docker     # docker stage FAILs instead of being SKIPPED

# git hook (pre-push runs `ci --fast`)
uv run python scripts/ci.py install-hook [--force]
uv run python scripts/ci.py uninstall-hook

# release (dry run by default, see below)
uv run python scripts/ci.py release --version X.Y.Z [--tag] [--publish-pypi] [--publish-docker IMAGE]
```

A plain `python scripts/ci.py ...` works too. The exit code is `0` only if no stage `FAILED`
(`SKIPPED` does not fail the run). `--keep-going` (default) runs every stage whose dependencies passed;
`--fail-fast` skips the remaining stages after the first failure.

## Stages

| Stage | What it does |
| --- | --- |
| `web` | `npm --prefix web ci --no-audit --no-fund`, `npm --prefix web run build` |
| `lint` | `ruff check src tests scripts` |
| `types` | mypy on the Python package, CI, delivery and public benchmark scripts |
| `tests` | matrix 3.11 and 3.12, each in `.ci/venv-<ver>`: total, `ingest`, `manifest`, `runtime` pytest runs with `--cov-fail-under=80` |
| `validate` | `kurator validate --strict` for both example manifests |
| `eval` | offline eval gates (`--min-success 0.75 --min-in-scope-success 0.95`) for both datasets; reports in the run directory |
| `build` | `uv build -o <run>/dist` (not the repo `dist/`), then verifies that the wheel contains `kurator/web/static/index.html` and the sdist `web/dist/index.html` |
| `audit` | `uv export --locked --no-emit-project --no-hashes --no-dev`, `uvx pip-audit -s osv` and `-s pypi`, `npm --prefix web audit --omit=dev` |
| `e2e` | Chromium tests for Studio and the guide, followed by VS Code command tests against the installed CLI |
| `smoke` | installs the built wheel in a fresh venv (`.ci/runs/<run>/venv-smoke`), checks `kurator --version` equals the pyproject version, starts `kurator studio` on a free port with a random token and checks `/api/v1/health`, `/`, `/api/v1/catalog` (401 without token, 200 with) |
| `docker` | `docker build` (tag `kurator:local`, `SOURCE_DATE_EPOCH` from the last commit), runs the container and performs the same smoke checks; the container is always removed. `SKIPPED` when `docker info` fails |

Dependencies: `build`, `smoke` and `e2e` need `web`; `smoke` needs `build`. Stages that sync the project
(`lint`, `types`, `tests`, `validate`, `eval`, `e2e`) need `web/dist` to exist (the wheel force-includes
it), so `web` is added automatically only when `web/dist/index.html` is missing. A stage whose
dependency did not pass is `SKIPPED (dependency failed)`, never `FAILED`.

After every run the runner compares `git status --porcelain` before and after; changed tracked files or
new untracked non-ignored files produce a final `FAILED` pseudo-stage `tree-clean`.

## Where things go

Everything lives under `.ci/` (git-ignored):

- `.ci/runs/<UTC timestamp>/` - `<stage>.log` (combined stdout+stderr), `summary.json`, `summary.md`,
  `dist/` from `build`, eval reports, `requirements-audit.txt`.
- `.ci/venv-3.11`, `.ci/venv-3.12`, `.ci/runs/<run>/venv-smoke` - isolated environments (the repo `.venv` is not
  used), `.ci/.coverage-<ver>` - coverage data (the repo `.coverage` is untouched).
- `.ci/release/X.Y.Z/` - release artifacts.

`summary.json` also records tool versions (Python per leg, node, npm, uv, docker or `unavailable`).

## Release procedure

1. Bump the version in `pyproject.toml` and `src/kurator/__init__.py`.
2. Add `## [X.Y.Z] - YYYY-MM-DD` to `CHANGELOG.md`.
3. Commit the release on `main` or `master` and check the working tree is clean.
4. Run `uv run python scripts/ci.py release --version X.Y.Z --tag`.
   - Preconditions (each a clear error, nothing runs if one fails): clean tree, branch `master` or `main`, version
     equals `pyproject.toml` and `kurator.__version__`, CHANGELOG heading present, tag `vX.Y.Z` absent.
   - Runs the full pipeline (docker may be `SKIPPED`); any `FAILED` stage aborts.
   - Copies the wheel and sdist to `.ci/release/X.Y.Z/`, writes `SHA256SUMS` and `release.json`
     (version, commit, UTC timestamp, stage results).
   - `--tag` creates the **local** annotated tag `vX.Y.Z` (`kurator-mcp X.Y.Z`). It is never pushed.
5. Follow the [local delivery guide](delivery.md) to push the branch and tag together, then verify the GitHub Release assets.
6. Optional publication (default is to publish nothing; without `--publish-*` the command is a dry run):
   - `--publish-pypi`: requires `UV_PUBLISH_TOKEN` (checked before anything runs); prints
     `PUBLISHING TO PyPI` and runs `uv publish` on the files in `.ci/release/X.Y.Z/`.
   - `--publish-docker IMAGE`: requires a working Docker (checked up front, and the `docker` stage is
     then mandatory); builds, tags `IMAGE:X.Y.Z` and pushes it. You must be logged in (`docker login`).
