"""Verify resource discovery works from an installed wheel outside the repository."""

from __future__ import annotations

from pathlib import Path

import pytest

from kurator.evalkit import datasets
from kurator.exceptions import KuratorError
from kurator.web import service


def _installed_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    site_packages = tmp_path / "site-packages"
    package_dir = site_packages / "kurator"
    (package_dir / "web").mkdir(parents=True)
    (package_dir / "evalkit").mkdir()
    (tmp_path / "working-directory").mkdir()
    monkeypatch.chdir(tmp_path / "working-directory")
    monkeypatch.setattr(service, "__file__", str(package_dir / "web" / "service.py"))
    monkeypatch.setattr(datasets, "__file__", str(package_dir / "evalkit" / "datasets.py"))
    return package_dir


def test_installed_wheel_resources_resolve_outside_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_dir = _installed_layout(tmp_path, monkeypatch)
    cwd = Path.cwd()

    static_dir = package_dir / "web" / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<main>Studio</main>", encoding="utf-8")
    cwd_static_dir = cwd / "web" / "dist"
    cwd_static_dir.mkdir(parents=True)
    (cwd_static_dir / "index.html").write_text("<main>Unrelated app</main>", encoding="utf-8")

    examples_dir = package_dir / "data" / "examples"
    cwd_examples_dir = cwd / "examples"
    for slug in service.EXAMPLE_METADATA:
        example_dir = examples_dir / slug
        example_dir.mkdir(parents=True)
        (example_dir / "openapi.yaml").write_text("openapi: 3.1.0\n", encoding="utf-8")
        (example_dir / "tools.yaml").write_text("tools: []\n", encoding="utf-8")
        cwd_example_dir = cwd_examples_dir / slug
        cwd_example_dir.mkdir(parents=True)
        (cwd_example_dir / "openapi.yaml").write_text("openapi: 3.0.0\n", encoding="utf-8")
        (cwd_example_dir / "tools.yaml").write_text("tools: []\n", encoding="utf-8")

    benchmark_dir = package_dir / "data" / "benchmarks"
    benchmark_dir.mkdir(parents=True)
    (benchmark_dir / "github-dev.yaml").write_text("name: GitHub\n", encoding="utf-8")
    (benchmark_dir / "demo-marketplace-kz.yaml").write_text(
        "name: Marketplace\n", encoding="utf-8"
    )
    cwd_benchmark_dir = cwd / "benchmarks"
    cwd_benchmark_dir.mkdir()
    (cwd_benchmark_dir / "github-dev.yaml").write_text("name: Wrong\n", encoding="utf-8")
    (cwd_benchmark_dir / "demo-marketplace-kz.yaml").write_text(
        "name: Wrong\n", encoding="utf-8"
    )

    assert service.find_web_dist_dir() == static_dir
    assert service.find_examples_dir() == examples_dir
    assert datasets.find_bundled_dataset_path("github-dev") == benchmark_dir / "github-dev.yaml"
    assert (
        datasets.find_bundled_dataset_path("kaspi-merchant-kz")
        == benchmark_dir / "demo-marketplace-kz.yaml"
    )


async def test_example_detail_rejects_unknown_slug_before_reading_paths() -> None:
    with pytest.raises(KuratorError, match="not a built-in example"):
        await service.get_example_detail("../pyproject.toml")
