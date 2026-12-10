"""SEC-02 / B-02: the offline heuristic must never emit policy-excluded operations."""

from __future__ import annotations

from pathlib import Path

from kurator.curate import curate_spec
from kurator.curate.heuristic import curate_spec_heuristic
from kurator.ingest import parse_openapi


def _spec(tmp_path: Path, ops: dict[str, str]) -> Path:
    paths = "\n".join(
        f"  {path}:\n    get:\n      operationId: {op_id}\n      summary: {op_id}\n"
        "      responses:\n        '200':\n          description: ok\n"
        for op_id, path in ops.items()
    )
    p = tmp_path / "spec.yaml"
    p.write_text(
        "openapi: 3.0.3\ninfo:\n  title: T\n  version: '1'\n"
        "servers:\n  - url: https://api.example.com\npaths:\n" + paths,
        encoding="utf-8",
    )
    return p


def _called(manifest) -> set[str]:  # type: ignore[no-untyped-def]
    return {s.call for t in manifest.tools for s in t.steps}


def test_only_admin_get_is_never_exposed(tmp_path: Path) -> None:
    spec = parse_openapi(_spec(tmp_path, {"getAdminAudit": "/admin/audit"}))
    manifest, stats = curate_spec(spec, offline=True)
    assert "getAdminAudit" not in _called(manifest)
    assert "getAdminAudit" in manifest.excluded
    assert stats["warnings"], "a smaller-than-minimum toolset must be explained"


def test_admin_get_next_to_regular_get_is_excluded(tmp_path: Path) -> None:
    spec = parse_openapi(_spec(tmp_path, {"getAdminAudit": "/admin/audit", "listItems": "/items"}))
    manifest, stats = curate_spec(spec, offline=True, min_tools=5)
    assert "getAdminAudit" not in _called(manifest)
    assert "getAdminAudit" in manifest.excluded
    assert "listItems" in _called(manifest)
    assert stats["warnings"]


def test_max_tools_above_cap_is_not_silently_truncated(tmp_path: Path) -> None:
    ops = {f"listThing{i}": f"/thing{i}" for i in range(20)}
    spec = parse_openapi(_spec(tmp_path, ops))
    manifest, stats = curate_spec(spec, offline=True, max_tools=20)
    if len(manifest.tools) < 20:
        assert any("max_tools" in w for w in stats["warnings"])


def test_heuristic_public_function_still_returns_manifest(tmp_path: Path) -> None:
    spec = parse_openapi(_spec(tmp_path, {"getAdminAudit": "/admin/audit"}))
    assert curate_spec_heuristic(spec).tools == []
