#!/usr/bin/env python3
"""Local CI/CD pipeline for Kurator (stdlib only, Python >= 3.11).

Builds, tests, audits and packages releases entirely on the developer machine.
Run ``uv run python scripts/ci.py --help`` (or plain ``python scripts/ci.py --help``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import time
import tomllib
import traceback
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

ROOT = Path(__file__).resolve().parent.parent

PASS = "PASS"
FAIL = "FAIL"
SKIPPED = "SKIPPED"

# Execution order. Dependencies always precede dependents in this list.
STAGES: tuple[str, ...] = (
    "web",
    "lint",
    "types",
    "tests",
    "validate",
    "eval",
    "build",
    "audit",
    "e2e",
    "smoke",
    "docker",
)
FAST_STAGES: tuple[str, ...] = ("lint", "types", "tests", "validate")
DEFAULT_PYTHONS: tuple[str, ...] = ("3.11", "3.12")
PRIMARY_PYTHON = "3.12"

# Stages that need a freshly built Studio bundle no matter what.
HARD_DEPS: dict[str, tuple[str, ...]] = {
    "build": ("web",),
    "smoke": ("web", "build"),
    "e2e": ("web",),
}
# Stages that sync the project into a venv; hatch force-includes web/dist, so the bundle must
# exist. They only pull in the `web` stage when web/dist is not built yet.
NEEDS_BUNDLE: frozenset[str] = frozenset({"lint", "types", "tests", "validate", "eval", "e2e"})

LINT_TARGETS = ["src", "tests", "scripts"]
TYPE_TARGETS = ["src/kurator", "scripts/ci.py", "scripts/deliver.py", "scripts/public_bench.py"]
EXAMPLE_MANIFESTS = ["examples/github-dev/tools.yaml", "examples/kaspi-merchant-kz/tools.yaml"]
EVAL_RUNS = [
    ("gh-eval.md", "examples/github-dev/tools.yaml", "benchmarks/github-dev.yaml"),
    ("kz-eval.md", "examples/kaspi-merchant-kz/tools.yaml", "benchmarks/demo-marketplace-kz.yaml"),
]
HOOK_MARKER = "# kurator-ci-hook"
DOCKER_TAG = "kurator:local"
LOG_TAIL_LINES = 40


class StageError(Exception):
    """A stage failed (reported as FAIL)."""


class SkipStage(Exception):  # noqa: N818 - control-flow signal, not an error
    """A stage cannot run here (reported as SKIPPED with the reason)."""


# ---------------------------------------------------------------------------
# Process helpers (single choke point; monkeypatch `run_subprocess` in tests)
# ---------------------------------------------------------------------------


def run_subprocess(
    cmd: Sequence[str],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    sink: TextIO | None = None,
) -> tuple[int, str]:
    """Run ``cmd`` (no shell), stream combined stdout+stderr to ``sink``; return (rc, output)."""
    try:
        proc = subprocess.Popen(
            list(cmd),
            cwd=str(cwd) if cwd else None,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        msg = f"cannot start {cmd[0]!r}: {exc}\n"
        if sink:
            sink.write(msg)
            sink.flush()
        return 127, msg
    chunks: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        chunks.append(line)
        if sink:
            sink.write(line)
            sink.flush()
    return proc.wait(), "".join(chunks)


def find_tool(name: str) -> str | None:
    return shutil.which(name)


def require_tool(name: str) -> str:
    path = find_tool(name)
    if not path:
        raise StageError(f"required tool not found on PATH: {name}")
    return path


def git(root: Path, *args: str) -> tuple[int, str]:
    git_exe = find_tool("git") or "git"
    rc, out = run_subprocess([git_exe, "-C", str(root), *args])
    return rc, out.strip()


def terminate_tree(proc: subprocess.Popen[Any]) -> None:
    """Stop a process we started together with its children."""
    if proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    finally:
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_get(
    url: str, headers: dict[str, str] | None = None, timeout: float = 5.0
) -> tuple[int, str]:
    """GET without proxies; returns (status, body). HTTP errors are returned, not raised."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with opener.open(request, timeout=timeout) as resp:
            return int(resp.status), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read().decode("utf-8", errors="replace")


def wait_until(check: Callable[[], bool], timeout: float, interval: float = 0.5) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        try:
            if check():
                return True
        except (OSError, urllib.error.URLError, ValueError):
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


# ---------------------------------------------------------------------------
# Pure planning logic
# ---------------------------------------------------------------------------


def _deps_of(name: str, web_built: bool) -> list[str]:
    deps = list(HARD_DEPS.get(name, ()))
    if name in NEEDS_BUNDLE and not web_built and "web" not in deps:
        deps.append("web")
    return deps


def expand_stages(selected: Iterable[str], web_built: bool = False) -> list[str]:
    """Return the ordered stage list including automatically added dependencies."""
    wanted: set[str] = set()
    for name in selected:
        if name not in STAGES:
            raise ValueError(f"unknown stage: {name!r} (choose from {', '.join(STAGES)})")
        wanted.add(name)
    changed = True
    while changed:
        changed = False
        for name in list(wanted):
            for dep in _deps_of(name, web_built):
                if dep not in wanted:
                    wanted.add(dep)
                    changed = True
    return [s for s in STAGES if s in wanted]


def stage_dependencies(name: str, plan: Sequence[str], web_built: bool = False) -> list[str]:
    """Dependencies of ``name`` that are part of ``plan`` (``web`` counts whenever it runs)."""
    return [d for d in _deps_of(name, False) if d in plan]


def current_minor() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def resolve_python_versions(python_arg: str | None, fast: bool) -> list[str]:
    if python_arg:
        versions = [v.strip() for v in python_arg.split(",") if v.strip()]
        for v in versions:
            if not re.fullmatch(r"\d+\.\d+", v):
                raise ValueError(f"invalid --python value {v!r}; expected MAJOR.MINOR such as 3.12")
        if not versions:
            raise ValueError("--python is empty")
        return versions
    if fast:
        return [current_minor()]
    return list(DEFAULT_PYTHONS)


def primary_python(versions: Sequence[str]) -> str:
    return max(versions, key=lambda v: tuple(int(p) for p in v.split(".")))


def select_stages(stages_arg: str | None, fast: bool, web_built: bool = False) -> list[str]:
    if stages_arg:
        names = [s.strip() for s in stages_arg.split(",") if s.strip()]
        if not names:
            raise ValueError("--stages is empty")
        return expand_stages(names, web_built)
    if fast:
        return expand_stages(FAST_STAGES, web_built)
    return expand_stages(STAGES, web_built)


@dataclass
class StageResult:
    name: str
    status: str
    duration: float = 0.0
    log: str | None = None
    note: str = ""


def exit_code(results: Iterable[StageResult]) -> int:
    return 1 if any(r.status == FAIL for r in results) else 0


def render_table(results: Sequence[StageResult]) -> str:
    headers = ["stage", "status", "time", "note"]
    rows = [[r.name, r.status, f"{r.duration:.1f}s", r.note.replace("\n", " ")] for r in results]
    widths = [max(len(h), *(len(row[i]) for row in rows)) for i, h in enumerate(headers)]

    def fmt(cells: Sequence[str]) -> str:
        return "|".join(f" {c.ljust(w)} " for c, w in zip(cells, widths, strict=True))

    line = "+".join("-" * (w + 2) for w in widths)
    return "\n".join([fmt(headers), line, *(fmt(row) for row in rows)])


def render_markdown(
    results: Sequence[StageResult], meta: dict[str, Any], tool_versions: dict[str, Any]
) -> str:
    lines = [
        "# Kurator local CI summary",
        "",
        f"- Started (UTC): {meta.get('started', '')}",
        f"- Git commit: {meta.get('commit', '')}",
        f"- Profile: {meta.get('profile', '')}",
        f"- Result: {'FAILED' if exit_code(results) else 'OK'}",
        "",
        "| Stage | Status | Duration | Log | Note |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in results:
        note = r.note.replace("\n", " ").replace("|", "/")
        lines.append(f"| {r.name} | {r.status} | {r.duration:.1f}s | {r.log or '-'} | {note} |")
    lines += ["", "## Tool versions", ""]
    for key, value in tool_versions.items():
        lines.append(f"- {key}: {json.dumps(value) if isinstance(value, dict) else value}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Tree cleanliness
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TreeSnapshot:
    lines: frozenset[str]
    diff_hash: str


def tree_snapshot(root: Path) -> TreeSnapshot | None:
    rc, out = git(root, "status", "--porcelain", "--untracked-files=all")
    if rc != 0:
        return None
    _, diff = git(root, "diff", "HEAD")
    return TreeSnapshot(
        frozenset(line for line in out.splitlines() if line.strip()),
        hashlib.sha256(diff.encode("utf-8", errors="replace")).hexdigest(),
    )


def tree_changes(before: TreeSnapshot, after: TreeSnapshot) -> list[str]:
    changes = sorted(after.lines - before.lines)
    if before.diff_hash != after.diff_hash:
        changes.append("(contents of tracked files changed during the run)")
    return changes


# ---------------------------------------------------------------------------
# Run context
# ---------------------------------------------------------------------------


def venv_dir(root: Path, version: str) -> Path:
    return root / ".ci" / f"venv-{version}"


def venv_bin(venv: Path, name: str) -> Path:
    if os.name == "nt":
        return venv / "Scripts" / f"{name}.exe"
    return venv / "bin" / name


class Context:
    def __init__(
        self,
        root: Path,
        run_dir: Path,
        python_versions: Sequence[str],
        require_docker: bool = False,
    ) -> None:
        self.root = root
        self.run_dir = run_dir
        self.python_versions = list(python_versions)
        self.primary = primary_python(self.python_versions)
        self.require_docker = require_docker
        self.tool_versions: dict[str, Any] = {}
        self.synced: set[str] = set()
        self.stage = ""
        self.log_fh: TextIO | None = None
        run_dir.mkdir(parents=True, exist_ok=True)

    # -- logging -----------------------------------------------------------------------------
    def log_path(self, stage: str) -> Path:
        return self.run_dir / f"{stage}.log"

    def begin_stage(self, stage: str) -> None:
        self.stage = stage
        self.log_fh = self.log_path(stage).open("w", encoding="utf-8", errors="replace")

    def end_stage(self) -> None:
        if self.log_fh:
            self.log_fh.close()
        self.log_fh = None

    def log(self, text: str) -> None:
        if self.log_fh:
            self.log_fh.write(text + "\n")
            self.log_fh.flush()

    # -- commands ----------------------------------------------------------------------------
    def base_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.pop("VIRTUAL_ENV", None)
        return env

    def uv_env(self, version: str) -> dict[str, str]:
        env = self.base_env()
        env["UV_PROJECT_ENVIRONMENT"] = str(venv_dir(self.root, version))
        return env

    def run(
        self, cmd: Sequence[str], env: dict[str, str] | None = None, cwd: Path | None = None
    ) -> tuple[int, str]:
        self.log("$ " + " ".join(cmd))
        rc, out = run_subprocess(cmd, cwd or self.root, env or self.base_env(), self.log_fh)
        self.log(f"[exit {rc}]")
        return rc, out

    def check(
        self, cmd: Sequence[str], env: dict[str, str] | None = None, cwd: Path | None = None
    ) -> str:
        rc, out = self.run(cmd, env, cwd)
        if rc != 0:
            raise StageError(f"command failed (exit {rc}): {' '.join(cmd[:6])}")
        return out

    def uv(self) -> str:
        return require_tool("uv")

    def ensure_env(self, version: str) -> None:
        """Sync the dev environment for ``version`` into .ci/venv-<version> (once per run)."""
        if version in self.synced:
            return
        self.check(
            [self.uv(), "sync", "--dev", "--locked", "--python", version], self.uv_env(version)
        )
        self.synced.add(version)
        py = venv_bin(venv_dir(self.root, version), "python")
        rc, out = run_subprocess([str(py), "--version"], self.root)
        self.tool_versions.setdefault("python", {})[version] = out.strip() if rc == 0 else "unknown"

    def uv_run(self, version: str, *args: str) -> list[str]:
        return [self.uv(), "run", "--locked", "--python", version, *args]


# ---------------------------------------------------------------------------
# Stages
# ---------------------------------------------------------------------------


def stage_web(ctx: Context) -> str | None:
    npm = require_tool("npm")
    ctx.check([npm, "--prefix", "web", "ci", "--no-audit", "--no-fund"])
    ctx.check([npm, "--prefix", "web", "run", "build"])
    if not (ctx.root / "web" / "dist" / "index.html").is_file():
        raise StageError("web/dist/index.html missing after build")
    return None


def stage_lint(ctx: Context) -> str | None:
    ctx.ensure_env(ctx.primary)
    ctx.check(ctx.uv_run(ctx.primary, "ruff", "check", *LINT_TARGETS), ctx.uv_env(ctx.primary))
    return None


def stage_types(ctx: Context) -> str | None:
    ctx.ensure_env(ctx.primary)
    ctx.check(ctx.uv_run(ctx.primary, "mypy", *TYPE_TARGETS), ctx.uv_env(ctx.primary))
    return None


def pytest_commands() -> list[list[str]]:
    gate = ["--cov-report=term-missing", "--cov-fail-under=80"]
    return [
        ["pytest", "--cov=kurator", *gate],
        ["pytest", "--cov=kurator.ingest", *gate, "tests/test_ingest.py"],
        ["pytest", "--cov=kurator.manifest", *gate, "tests/test_manifest.py", "tests/test_sync.py"],
        ["pytest", "--cov=kurator.runtime", *gate, "tests/test_runtime.py"],
    ]


def stage_tests(ctx: Context) -> str | None:
    failures = []
    (ctx.root / ".ci").mkdir(exist_ok=True)
    for version in ctx.python_versions:
        ctx.log(f"=== python {version} ===")
        try:
            ctx.ensure_env(version)
            env = ctx.uv_env(version)
            env["COVERAGE_FILE"] = str(ctx.root / ".ci" / f".coverage-{version}")
            for pytest_cmd in pytest_commands():
                ctx.check(ctx.uv_run(version, *pytest_cmd), env)
        except StageError as exc:
            failures.append(f"py{version}: {exc}")
    if failures:
        raise StageError("; ".join(failures))
    return "python " + ", ".join(ctx.python_versions)


def stage_validate(ctx: Context) -> str | None:
    ctx.ensure_env(ctx.primary)
    for manifest in EXAMPLE_MANIFESTS:
        ctx.check(
            ctx.uv_run(ctx.primary, "kurator", "validate", "--manifest", manifest, "--strict"),
            ctx.uv_env(ctx.primary),
        )
    return None


def stage_eval(ctx: Context) -> str | None:
    ctx.ensure_env(ctx.primary)
    for report, manifest, dataset in EVAL_RUNS:
        ctx.check(
            ctx.uv_run(
                ctx.primary, "kurator", "eval", "--manifest", manifest, "--dataset", dataset,
                "--offline", "--min-success", "0.75", "--min-in-scope-success", "0.95",
                "--report", "md", "--output", str(ctx.run_dir / report),
            ),
            ctx.uv_env(ctx.primary),
        )
    return "reports in run dir"


def source_date_epoch(root: Path) -> str:
    rc, out = git(root, "log", "-1", "--format=%ct")
    if rc != 0 or not out.isdigit():
        raise StageError("cannot determine SOURCE_DATE_EPOCH from git log")
    return out


def verify_dist(dist: Path) -> list[str]:
    """Port of the release.yml check: wheel and sdist must contain the Studio bundle."""
    wheels = list(dist.glob("*.whl"))
    sdists = list(dist.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        return [f"Expected exactly one wheel and sdist; found {wheels!r}, {sdists!r}"]
    errors = []
    with zipfile.ZipFile(wheels[0]) as wheel:
        if "kurator/web/static/index.html" not in wheel.namelist():
            errors.append("Wheel is missing kurator/web/static/index.html")
    with tarfile.open(sdists[0], "r:gz") as sdist:
        members = sdist.getnames()
        if not any(name.endswith("/web/dist/index.html") for name in members):
            errors.append("Sdist is missing web/dist/index.html")
        for name in members:
            if "node_modules" in name.split("/") or name.endswith(".vsix"):
                errors.append(f"Sdist contains local editor artifacts: {name}")
                break
    return errors


def stage_build(ctx: Context) -> str | None:
    dist = ctx.run_dir / "dist"
    if dist.exists():
        shutil.rmtree(dist)
    env = ctx.base_env()
    env["SOURCE_DATE_EPOCH"] = source_date_epoch(ctx.root)
    ctx.check([ctx.uv(), "build", "-o", str(dist)], env)
    errors = verify_dist(dist)
    for err in errors:
        ctx.log("ERROR: " + err)
    if errors:
        raise StageError("; ".join(errors))
    return ", ".join(p.name for p in sorted(dist.iterdir()) if p.suffix in (".whl", ".gz"))


def stage_audit(ctx: Context) -> str | None:
    uv = ctx.uv()
    req = ctx.run_dir / "requirements-audit.txt"
    ctx.check(
        [uv, "export", "--locked", "--no-emit-project", "--no-hashes", "--no-dev", "-o", str(req)]
    )
    uvx = find_tool("uvx")
    runner = [uvx] if uvx else [uv, "tool", "run"]
    for source in ("osv", "pypi"):
        ctx.check(
            [*runner, "pip-audit", "-s", source, "-r", str(req), "--no-deps", "--disable-pip"]
        )
    ctx.check([require_tool("npm"), "--prefix", "web", "audit", "--omit=dev"])
    ctx.check([require_tool("npm"), "--prefix", "editors/vscode", "audit", "--omit=dev"])
    return None


def stage_e2e(ctx: Context) -> str | None:
    version = PRIMARY_PYTHON if PRIMARY_PYTHON in ctx.python_versions else ctx.primary
    ctx.ensure_env(version)
    env = ctx.uv_env(version)
    install = [require_tool("npx"), "--prefix", "web", "playwright", "install"]
    if sys.platform.startswith("linux"):
        install.append("--with-deps")
    install.append("chromium")
    ctx.check(install, env)
    ctx.check([require_tool("npm"), "--prefix", "web", "run", "e2e"], env)
    env["KURATOR_TEST_CLI"] = str(venv_bin(venv_dir(ctx.root, version), "kurator"))
    ctx.check([require_tool("npm"), "--prefix", "editors/vscode", "ci", "--no-audit", "--no-fund"], env)
    ctx.check([require_tool("npm"), "--prefix", "editors/vscode", "test"], env)
    return None


def project_version(root: Path) -> str:
    with (root / "pyproject.toml").open("rb") as fh:
        return str(tomllib.load(fh)["project"]["version"])


def check_studio(base_url: str, token: str) -> list[str]:
    """Return a list of problems with a running Studio (empty = healthy)."""
    problems = []
    status, body = http_get(f"{base_url}/api/v1/health")
    if status != 200:
        problems.append(f"/api/v1/health returned {status}")
    else:
        try:
            health = json.loads(body)
        except ValueError:
            health = {}
        if not isinstance(health, dict) or health.get("status") != "ok":
            problems.append(f"unexpected health payload: {body[:200]}")
    status, _ = http_get(f"{base_url}/")
    if status != 200:
        problems.append(f"/ returned {status}")
    status, _ = http_get(f"{base_url}/api/v1/catalog")
    if status != 401:
        problems.append(f"/api/v1/catalog without token returned {status}, expected 401")
    status, _ = http_get(f"{base_url}/api/v1/catalog", {"Authorization": f"Bearer {token}"})
    if status != 200:
        problems.append(f"/api/v1/catalog with token returned {status}, expected 200")
    return problems


def stage_smoke(ctx: Context) -> str | None:
    dist = ctx.run_dir / "dist"
    wheels = list(dist.glob("*.whl"))
    if len(wheels) != 1:
        raise StageError(f"expected one wheel in {dist}, found {len(wheels)}")
    # A previous Windows session can still have a native library mapped. Each
    # release gets an independent installation and never deletes a live environment.
    venv = ctx.run_dir / "venv-smoke"
    uv = ctx.uv()
    ctx.check([uv, "venv", "--python", ctx.primary, str(venv)])
    ctx.check([uv, "pip", "install", "--link-mode", "copy", "--python", str(venv_bin(venv, "python")), str(wheels[0])])
    exe = str(venv_bin(venv, "kurator"))
    expected = project_version(ctx.root)
    out = ctx.check([exe, "--version"])
    if expected not in out:
        raise StageError(f"kurator --version printed {out.strip()!r}, expected {expected}")
    token = secrets.token_urlsafe(24)
    port = free_port()
    env = ctx.base_env()
    env["KURATOR_STUDIO_TOKEN"] = token
    workdir = ctx.run_dir / "smoke-cwd"
    workdir.mkdir(exist_ok=True)
    cmd = [exe, "studio", "--port", str(port)]
    ctx.log("$ " + " ".join(cmd))
    popen_kwargs: dict[str, Any] = {}
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(
        cmd,
        cwd=str(workdir),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=ctx.log_fh,
        stderr=subprocess.STDOUT,
        **popen_kwargs,
    )
    try:
        base = f"http://127.0.0.1:{port}"
        ready = wait_until(
            lambda: proc.poll() is None and http_get(f"{base}/api/v1/health", timeout=2)[0] == 200,
            timeout=60,
        )
        if not ready:
            raise StageError("Studio did not become ready within 60s")
        problems = check_studio(base, token)
        for p in problems:
            ctx.log("ERROR: " + p)
        if problems:
            raise StageError("; ".join(problems))
    finally:
        terminate_tree(proc)
    return f"kurator {expected}, port {port}"


def docker_available() -> tuple[bool, str]:
    docker = find_tool("docker")
    if not docker:
        return False, "docker executable not found"
    rc, out = run_subprocess([docker, "info"])
    if rc != 0:
        last = (out.strip().splitlines() or ["docker info failed"])[-1]
        return False, f"docker info failed: {last[:160]}"
    return True, ""


def stage_docker(ctx: Context) -> str | None:
    ok, reason = docker_available()
    if not ok:
        if ctx.require_docker:
            raise StageError(reason)
        raise SkipStage(reason)
    docker = require_tool("docker")
    epoch = source_date_epoch(ctx.root)
    ctx.check(
        [docker, "build", "--pull", "--build-arg", f"SOURCE_DATE_EPOCH={epoch}",
         "--tag", DOCKER_TAG, "."]
    )
    token = secrets.token_urlsafe(24)
    port = free_port()
    rc, out = ctx.run(
        [docker, "run", "--detach", "--rm", "--publish", f"127.0.0.1:{port}:8000",
         "--env", f"KURATOR_STUDIO_TOKEN={token}", DOCKER_TAG]
    )
    if rc != 0:
        raise StageError("docker run failed")
    container = out.strip().splitlines()[-1]
    try:
        base = f"http://127.0.0.1:{port}"
        if not wait_until(lambda: http_get(f"{base}/api/v1/health", timeout=2)[0] == 200, 60, 1.0):
            raise StageError("container did not become healthy within 60s")
        problems = check_studio(base, token)
        for p in problems:
            ctx.log("ERROR: " + p)
        if problems:
            raise StageError("; ".join(problems))
    finally:
        ctx.run([docker, "rm", "--force", container])
    return f"image {DOCKER_TAG}"


STAGE_FUNCS: dict[str, Callable[[Context], str | None]] = {
    "web": stage_web,
    "lint": stage_lint,
    "types": stage_types,
    "tests": stage_tests,
    "validate": stage_validate,
    "eval": stage_eval,
    "build": stage_build,
    "audit": stage_audit,
    "e2e": stage_e2e,
    "smoke": stage_smoke,
    "docker": stage_docker,
}


# ---------------------------------------------------------------------------
# Pipeline execution
# ---------------------------------------------------------------------------


def say(text: str = "") -> None:
    print(text, flush=True)


def tail_lines(path: Path, count: int = LOG_TAIL_LINES) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-count:]
    except OSError:
        return []


def run_stages(
    plan: Sequence[str],
    ctx: Context,
    funcs: dict[str, Callable[[Context], str | None]],
    fail_fast: bool = False,
    web_built: bool = False,
) -> list[StageResult]:
    results: dict[str, StageResult] = {}
    ordered: list[StageResult] = []
    for name in plan:
        blockers = [
            d
            for d in stage_dependencies(name, plan, web_built)
            if results.get(d) is None or results[d].status != PASS
        ]
        if blockers:
            result = StageResult(name, SKIPPED, 0.0, None, f"dependency failed: {', '.join(blockers)}")
            say(f"> {name} ... SKIPPED ({result.note})")
        elif fail_fast and any(r.status == FAIL for r in ordered):
            result = StageResult(name, SKIPPED, 0.0, None, "skipped by --fail-fast")
            say(f"> {name} ... SKIPPED ({result.note})")
        else:
            result = _run_one(name, ctx, funcs[name])
        results[name] = result
        ordered.append(result)
    return ordered


def _run_one(name: str, ctx: Context, func: Callable[[Context], str | None]) -> StageResult:
    say(f"> {name} ...")
    ctx.begin_stage(name)
    started = time.monotonic()
    status, note = PASS, ""
    try:
        note = func(ctx) or ""
    except SkipStage as exc:
        status, note = SKIPPED, str(exc)
    except StageError as exc:
        status, note = FAIL, str(exc)
    except Exception as exc:  # noqa: BLE001 - a crashing stage must not stop the report
        status, note = FAIL, f"internal error: {exc!r}"
        ctx.log(traceback.format_exc())
    finally:
        ctx.end_stage()
    duration = time.monotonic() - started
    log_file = ctx.log_path(name)
    try:
        log = log_file.relative_to(ctx.root).as_posix()
    except ValueError:
        log = str(log_file)
    say(f"  {name} {status} {duration:.1f}s" + (f" ({note})" if note and status != PASS else ""))
    if status == FAIL:
        say(f"  --- last {LOG_TAIL_LINES} lines of {log} ---")
        for line in tail_lines(log_file):
            say("  | " + line)
    return StageResult(name, status, duration, log, note)


def collect_tool_versions(ctx: Context) -> None:
    for name in ("node", "npm", "uv", "docker"):
        exe = find_tool(name)
        if not exe:
            ctx.tool_versions[name] = "unavailable"
            continue
        rc, out = run_subprocess([exe, "--version"], ctx.root)
        ok = rc == 0 and out.strip()
        ctx.tool_versions[name] = out.strip().splitlines()[0] if ok else "unavailable"
    ctx.tool_versions["ci_python"] = sys.version.split()[0]
    ctx.tool_versions.setdefault("python", {})


@dataclass
class Outcome:
    results: list[StageResult] = field(default_factory=list)
    run_dir: Path = Path(".")
    code: int = 0


def execute_pipeline(
    root: Path,
    plan: Sequence[str],
    python_versions: Sequence[str],
    fail_fast: bool,
    require_docker: bool,
    profile: str,
    web_built: bool = False,
    funcs: dict[str, Callable[[Context], str | None]] | None = None,
) -> Outcome:
    started = datetime.now(UTC)
    run_dir = root / ".ci" / "runs" / started.strftime("%Y%m%dT%H%M%SZ")
    ctx = Context(root, run_dir, python_versions, require_docker)
    collect_tool_versions(ctx)
    say(f"Kurator local CI: stages = {', '.join(plan)}")
    say(f"Run directory: {run_dir}")
    before = tree_snapshot(root)
    results = run_stages(plan, ctx, funcs or STAGE_FUNCS, fail_fast, web_built)
    after = tree_snapshot(root)
    if before is not None and after is not None:
        changes = tree_changes(before, after)
        if changes:
            note = "working tree changed: " + "; ".join(changes)
            results.append(StageResult("tree-clean", FAIL, 0.0, None, note))
    rc, commit = git(root, "rev-parse", "HEAD")
    meta = {
        "started": started.isoformat(timespec="seconds"),
        "commit": commit if rc == 0 else "unknown",
        "profile": profile,
        "stages": list(plan),
        "python_versions": list(python_versions),
    }
    summary = {
        **meta,
        "exit_code": exit_code(results),
        "tool_versions": ctx.tool_versions,
        "results": [r.__dict__ for r in results],
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (run_dir / "summary.md").write_text(
        render_markdown(results, meta, ctx.tool_versions), encoding="utf-8"
    )
    say()
    say(render_table(results))
    say()
    say(f"Summary: {run_dir / 'summary.md'}")
    return Outcome(results, run_dir, exit_code(results))


# ---------------------------------------------------------------------------
# Release (CD)
# ---------------------------------------------------------------------------

SEMVER = re.compile(r"\d+\.\d+\.\d+")


def package_version(root: Path) -> str | None:
    text = (root / "src" / "kurator" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r"""^__version__\s*=\s*["']([^"']+)["']""", text, re.MULTILINE)
    return m.group(1) if m else None


def changelog_has_heading(root: Path, version: str) -> bool:
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    pattern = rf"^## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}[ \t]*$"
    return re.search(pattern, text, re.MULTILINE) is not None


def release_preconditions(root: Path, version: str) -> list[str]:
    errors: list[str] = []
    if not SEMVER.fullmatch(version):
        return [f"version {version!r} is not MAJOR.MINOR.PATCH"]
    try:
        proj = project_version(root)
        if proj != version:
            errors.append(f"pyproject.toml version is {proj}, not {version}")
    except (OSError, KeyError, ValueError) as exc:
        errors.append(f"cannot read pyproject.toml version: {exc}")
    try:
        pkg = package_version(root)
        if pkg != version:
            errors.append(f"kurator.__version__ is {pkg}, not {version}")
    except OSError as exc:
        errors.append(f"cannot read src/kurator/__init__.py: {exc}")
    try:
        if not changelog_has_heading(root, version):
            errors.append(f"CHANGELOG.md has no heading '## [{version}] - YYYY-MM-DD'")
    except OSError as exc:
        errors.append(f"cannot read CHANGELOG.md: {exc}")
    rc, branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if rc != 0:
        errors.append("not a git repository (or no commits yet)")
    elif branch not in {"main", "master"}:
        errors.append(f"current branch is {branch!r}, releases are made from 'main' or 'master'")
    rc, porcelain = git(root, "status", "--porcelain")
    if rc == 0 and porcelain:
        count = len(porcelain.splitlines())
        errors.append(
            f"working tree is not clean ({count} changed/untracked path(s)); commit or stash first"
        )
    rc, _ = git(root, "rev-parse", "-q", "--verify", f"refs/tags/v{version}")
    if rc == 0:
        errors.append(f"tag v{version} already exists")
    return errors


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_release_artifacts(
    root: Path, version: str, dist: Path, results: Sequence[StageResult], commit: str
) -> Path:
    out = root / ".ci" / "release" / version
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    files = sorted([*dist.glob("*.whl"), *dist.glob("*.tar.gz")])
    if not files:
        raise StageError(f"no wheel/sdist found in {dist}")
    for f in files:
        shutil.copy2(f, out / f.name)
    (out / "SHA256SUMS").write_text(
        "".join(f"{sha256_file(out / f.name)}  {f.name}\n" for f in files),
        encoding="utf-8",
        newline="\n",  # sha256sum -c rejects CRLF entries written by Windows text mode
    )
    (out / "release.json").write_text(
        json.dumps(
            {
                "version": version,
                "git_commit": commit,
                "timestamp_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                "files": [f.name for f in files],
                "stages": {r.name: r.status for r in results},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return out


def cmd_release(args: argparse.Namespace) -> int:
    root = ROOT
    version: str = args.version
    errors = release_preconditions(root, version)
    if args.publish_pypi and not os.environ.get("UV_PUBLISH_TOKEN"):
        errors.append("--publish-pypi requires the UV_PUBLISH_TOKEN environment variable")
    if args.publish_docker:
        ok, reason = docker_available()
        if not ok:
            errors.append(f"--publish-docker requires a working docker: {reason}")
    if errors:
        say("Release preconditions failed:")
        for e in errors:
            say(f"  - {e}")
        return 1
    outcome = execute_pipeline(
        root,
        expand_stages(STAGES),
        list(DEFAULT_PYTHONS),
        fail_fast=False,
        require_docker=bool(args.publish_docker),
        profile="release",
    )
    if outcome.code != 0:
        say("Release aborted: the pipeline has FAILED stages.")
        return 1
    _, commit = git(root, "rev-parse", "HEAD")
    release_dir = write_release_artifacts(
        root, version, outcome.run_dir / "dist", outcome.results, commit
    )
    say(f"Release artifacts: {release_dir}")
    if args.tag:
        rc, out = git(root, "tag", "-a", f"v{version}", "-m", f"kurator-mcp {version}")
        if rc != 0:
            say(f"Creating tag failed: {out}")
            return 1
        say(f"Created local annotated tag v{version} (not pushed). To publish it run:")
        say(f"  git push origin v{version}")
    if args.publish_pypi:
        files = [str(p) for p in sorted(release_dir.glob("*.whl"))]
        files += [str(p) for p in sorted(release_dir.glob("*.tar.gz"))]
        say(f"PUBLISHING TO PyPI: kurator-mcp {version} ({len(files)} files)")
        if subprocess.run([require_tool("uv"), "publish", *files], cwd=str(root)).returncode:
            say("uv publish failed")
            return 1
    if args.publish_docker:
        image = f"{args.publish_docker}:{version}"
        say(f"PUBLISHING DOCKER IMAGE: {image}")
        docker = require_tool("docker")
        epoch = source_date_epoch(root)
        steps = [
            [docker, "build", "--pull", "--build-arg", f"SOURCE_DATE_EPOCH={epoch}",
             "--tag", image, "."],
            [docker, "push", image],
        ]
        for step in steps:
            if subprocess.run(step, cwd=str(root)).returncode:
                say(f"command failed: {' '.join(step[:3])}")
                return 1
    if not (args.publish_pypi or args.publish_docker):
        say("Dry run: nothing was published.")
    return 0


# ---------------------------------------------------------------------------
# Git hook
# ---------------------------------------------------------------------------

HOOK_BODY = f"""#!/bin/sh
{HOOK_MARKER} (installed by scripts/ci.py install-hook; remove with uninstall-hook)
cd "$(git rev-parse --show-toplevel)" || exit 1
if command -v uv >/dev/null 2>&1; then
  exec uv run python scripts/ci.py ci --fast
fi
if command -v python3 >/dev/null 2>&1; then
  exec python3 scripts/ci.py ci --fast
fi
exec python scripts/ci.py ci --fast
"""


def hook_path(root: Path) -> Path:
    rc, out = git(root, "rev-parse", "--git-path", "hooks")
    hooks = Path(out) if rc == 0 and out else Path(".git") / "hooks"
    if not hooks.is_absolute():
        hooks = root / hooks
    return hooks / "pre-push"


def install_hook(root: Path, force: bool = False) -> tuple[bool, str]:
    path = hook_path(root)
    if path.exists():
        existing = path.read_text(encoding="utf-8", errors="replace")
        if HOOK_MARKER not in existing and not force:
            return False, f"{path} exists and is not ours; use --force to overwrite"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HOOK_BODY, encoding="utf-8", newline="\n")
    path.chmod(0o755)
    return True, f"installed {path}"


def uninstall_hook(root: Path) -> tuple[bool, str]:
    path = hook_path(root)
    if not path.exists():
        return True, "no pre-push hook installed"
    if HOOK_MARKER not in path.read_text(encoding="utf-8", errors="replace"):
        return False, f"{path} is not ours; refusing to remove"
    path.unlink()
    return True, f"removed {path}"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ci.py", description="Kurator local CI/CD pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    ci = sub.add_parser("ci", help="run the pipeline")
    ci.add_argument(
        "--fast", action="store_true", help="lint, types, tests (current Python), validate"
    )
    ci.add_argument("--stages", help=f"comma-separated stages: {','.join(STAGES)}")
    ci.add_argument("--python", help="restrict the test matrix, e.g. 3.12 or 3.11,3.12")
    mode = ci.add_mutually_exclusive_group()
    mode.add_argument(
        "--keep-going", dest="fail_fast", action="store_false", default=False,
        help="run every stage even after a failure (default)",
    )
    mode.add_argument(
        "--fail-fast", dest="fail_fast", action="store_true",
        help="skip the remaining stages after the first failure",
    )
    ci.add_argument("--require-docker", action="store_true", help="fail (not skip) without docker")

    rel = sub.add_parser("release", help="verify and package a release (dry run by default)")
    rel.add_argument("--version", required=True, help="X.Y.Z")
    rel.add_argument("--tag", action="store_true", help="create a local annotated tag vX.Y.Z")
    rel.add_argument("--publish-pypi", action="store_true", help="uv publish (UV_PUBLISH_TOKEN)")
    rel.add_argument("--publish-docker", metavar="IMAGE", help="build, tag IMAGE:X.Y.Z and push")

    hook = sub.add_parser("install-hook", help="install the pre-push hook")
    hook.add_argument("--force", action="store_true")
    sub.add_parser("uninstall-hook", help="remove the pre-push hook if it is ours")
    return parser


def cmd_ci(args: argparse.Namespace) -> int:
    web_built = (ROOT / "web" / "dist" / "index.html").is_file()
    try:
        versions = resolve_python_versions(args.python, args.fast)
        plan = select_stages(args.stages, args.fast, web_built)
    except ValueError as exc:
        say(f"error: {exc}")
        return 2
    if args.stages:
        profile = "stages"
    else:
        profile = "fast" if args.fast else "full"
    outcome = execute_pipeline(
        ROOT, plan, versions, args.fail_fast, args.require_docker, profile, web_built
    )
    return outcome.code


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    if args.command == "ci":
        return cmd_ci(args)
    if args.command == "release":
        return cmd_release(args)
    if args.command == "install-hook":
        ok, msg = install_hook(ROOT, args.force)
    else:
        ok, msg = uninstall_hook(ROOT)
    say(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
