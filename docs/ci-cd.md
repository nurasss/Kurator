# Local CI/CD

## Why

GitHub Actions cannot run for this project at the moment (the account is billing-locked). The
source of truth for "is this change good" and "is this release shippable" is therefore a pipeline that
runs **on the developer machine**: `scripts/ci.py` (Python standard library only).

The files in `.github/workflows/` (`ci.yml`, `release.yml`) are kept **unchanged** as a reference and
for the day Actions is available again. `scripts/ci.py` mirrors their commands and thresholds; if you
change one, change the other.

Nothing in this pipeline pushes, tags remotely or publishes unless you pass an explicit `--publish-*`
flag to `release`.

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

| Stage | What it does | Origin |
| --- | --- | --- |
| `web` | `npm --prefix web ci --no-audit --no-fund`, `npm --prefix web run build` | ci.yml `frontend-build` / "Build Studio SPA bundle" |
| `lint` | `ruff check src tests scripts` | ci.yml "Lint (ruff)" (+ `scripts`) |
| `types` | `mypy src/kurator scripts/ci.py` | ci.yml "Typecheck (mypy)" (+ the runner itself) |
| `tests` | matrix 3.11 and 3.12, each in `.ci/venv-<ver>`: total, `ingest`, `manifest`, `runtime` pytest runs with `--cov-fail-under=80` | ci.yml `python-tests`, release.yml quality gates |
| `validate` | `kurator validate --strict` for both example manifests | ci.yml "Validate demo manifests strictly" |
| `eval` | offline eval gates (`--min-success 0.75 --min-in-scope-success 0.95`) for both datasets; reports in the run directory | ci.yml "Eval CI Gate" |
| `build` | `uv build -o <run>/dist` (not the repo `dist/`), then verifies that the wheel contains `kurator/web/static/index.html` and the sdist `web/dist/index.html` | ci.yml "Build package distribution", release.yml "Verify wheel and sdist include the Studio bundle" |
| `audit` | `uv export --locked --no-emit-project --no-hashes --no-dev`, `uvx pip-audit -s osv` and `-s pypi`, `npm --prefix web audit --omit=dev` | ci.yml `dependency-audit` |
| `e2e` | `npx --prefix web playwright install chromium` (`--with-deps` on Linux only), `npm --prefix web run e2e` | ci.yml `studio-e2e` |
| `smoke` | installs the built wheel in a fresh venv (`.ci/venv-smoke`), checks `kurator --version` equals the pyproject version, starts `kurator studio` on a free port with a random token and checks `/api/v1/health`, `/`, `/api/v1/catalog` (401 without token, 200 with) | release.yml container smoke, applied to the wheel |
| `docker` | `docker build` (tag `kurator:local`, `SOURCE_DATE_EPOCH` from the last commit), runs the container and performs the same smoke checks; the container is always removed. `SKIPPED` when `docker info` fails | release.yml "Build and smoke-test Docker image" |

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
- `.ci/venv-3.11`, `.ci/venv-3.12`, `.ci/venv-smoke` - isolated environments (the repo `.venv` is not
  used), `.ci/.coverage-<ver>` - coverage data (the repo `.coverage` is untouched).
- `.ci/release/X.Y.Z/` - release artifacts.

`summary.json` also records tool versions (Python per leg, node, npm, uv, docker or `unavailable`).

## Release procedure

1. Bump the version in `pyproject.toml` and `src/kurator/__init__.py`.
2. Add `## [X.Y.Z] - YYYY-MM-DD` to `CHANGELOG.md`.
3. Commit everything on `master`; the working tree must be clean.
4. Run `uv run python scripts/ci.py release --version X.Y.Z --tag`.
   - Preconditions (each a clear error, nothing runs if one fails): clean tree, branch `master`, version
     equals `pyproject.toml` and `kurator.__version__`, CHANGELOG heading present, tag `vX.Y.Z` absent.
   - Runs the full pipeline (docker may be `SKIPPED`); any `FAILED` stage aborts.
   - Copies the wheel and sdist to `.ci/release/X.Y.Z/`, writes `SHA256SUMS` and `release.json`
     (version, commit, UTC timestamp, stage results).
   - `--tag` creates the **local** annotated tag `vX.Y.Z` (`kurator-mcp X.Y.Z`). It is never pushed.
5. Push by hand when satisfied: `git push origin master` and `git push origin vX.Y.Z`.
6. Optional publication (default is to publish nothing; without `--publish-*` the command is a dry run):
   - `--publish-pypi`: requires `UV_PUBLISH_TOKEN` (checked before anything runs); prints
     `PUBLISHING TO PyPI` and runs `uv publish` on the files in `.ci/release/X.Y.Z/`.
   - `--publish-docker IMAGE`: requires a working Docker (checked up front, and the `docker` stage is
     then mandatory); builds, tags `IMAGE:X.Y.Z` and pushes it. You must be logged in (`docker login`).

## Differences from GitHub runners

- OS: the pipeline runs on your machine (Windows, macOS or Linux), not on `ubuntu-latest`. The
  Playwright `--with-deps` step is only used on Linux.
- Node and Python: the versions installed locally (see `summary.json`), not the pinned
  `22.24.0` / `3.12.16` / uv `0.13.13`. The Python legs are `3.11` and `3.12` (latest patch uv finds).
- No fresh checkout: stages run in your working tree (hence the `tree-clean` check) and reuse caches.
- Docker is optional and skipped when the daemon is not running.
- `release` does not use GitHub Environments or trusted publishing; PyPI uploads use a token.
