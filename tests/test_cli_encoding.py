"""CLI output must not depend on the console encoding (Windows cp1252 redirects)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _run(*args: str, encoding: str = "cp1252") -> subprocess.CompletedProcess[bytes]:
    env = {**os.environ, "PYTHONIOENCODING": encoding, "PYTHONUTF8": "0"}
    return subprocess.run(
        [sys.executable, "-m", "kurator.cli", *args],
        capture_output=True,
        cwd=ROOT,
        env=env,
        timeout=180,
    )


def test_eval_report_to_redirected_stdout_survives_cp1252() -> None:
    proc = _run(
        "eval",
        "--manifest", "examples/github-dev/tools.yaml",
        "--dataset", "benchmarks/github-dev.yaml",
        "--offline",
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-600:]
    assert b"UnicodeEncodeError" not in proc.stderr
    assert len(proc.stdout) > 200, "the report must be printed"


@pytest.mark.parametrize(
    "manifest", ["examples/github-dev/tools.yaml", "examples/kaspi-merchant-kz/tools.yaml"]
)
def test_validate_survives_cp1252(manifest: str) -> None:
    proc = _run("validate", "--manifest", manifest, "--strict")
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-600:]
    assert b"VALID" in proc.stdout


def test_sync_dry_run_and_init_survive_cp1252(tmp_path: Path) -> None:
    spec = ROOT / "examples" / "kaspi-merchant-kz" / "openapi.yaml"
    out = tmp_path / "tools.yaml"
    init = _run("init", str(spec), "--offline", "--output", str(out))
    assert init.returncode == 0, init.stderr.decode("utf-8", "replace")[-600:]
    sync = _run("sync", str(spec), "--manifest", str(out), "--dry-run")
    assert sync.returncode == 0, sync.stderr.decode("utf-8", "replace")[-600:]
