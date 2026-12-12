"""Regression tests for operation signatures and offline mapping checks."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from kurator.cli import app
from kurator.ingest import OpenAPISpecModel, build_raw_manifest
from kurator.ingest.models import ParameterLocation, ParameterSpec
from kurator.manifest import AuthConfig, compute_sync_diff, load_manifest, save_manifest


@pytest.mark.parametrize(
    "change", ["body_type", "required_fields", "required_body", "response", "parameter_enum"]
)
def test_schema_changes(sample_spec: OpenAPISpecModel, change: str) -> None:
    manifest = build_raw_manifest(sample_spec)
    updated = sample_spec.model_copy(deep=True)
    op = updated.get_operation("listOrders" if change == "parameter_enum" else "createOrder")
    assert op
    if change == "parameter_enum":
        op.parameters[1].schema_def["enum"].append("cancelled")
    elif change == "required_body":
        op.request_body_required = False
    elif change == "response":
        assert op.response_schema
        op.response_schema["properties"]["total"]["type"] = "string"
    else:
        assert op.request_body_schema
        if change == "required_fields":
            op.request_body_schema["required"] = ["total"]
        else:
            op.request_body_schema["properties"]["total"]["type"] = "string"
    diff = compute_sync_diff(manifest, updated, sample_spec)
    assert op.operation_id in {c.operation_id for c in diff.changed_operations}
    assert diff.affected_tools


def test_mapping_gaps_and_auth(sample_spec: OpenAPISpecModel) -> None:
    manifest = build_raw_manifest(sample_spec)
    manifest.auth = AuthConfig(type="bearer", env="TOKEN")
    op = sample_spec.get_operation("listOrders")
    assert op
    op.parameters.append(
        ParameterSpec(name="Authorization", location=ParameterLocation.HEADER, required=True)
    )
    assert not compute_sync_diff(manifest, sample_spec).affected_tools
    op.parameters.append(
        ParameterSpec(name="tenant", location=ParameterLocation.QUERY, required=True)
    )
    create = sample_spec.get_operation("createOrder")
    assert create and create.request_body_schema
    create.request_body_schema["required"].append("region")
    detail = sample_spec.get_operation("getOrder")
    assert detail
    detail.path = "/tenants/{tenant_id}" + detail.path
    diff = compute_sync_diff(manifest, sample_spec)
    issues = {c.operation_id: c.details for c in diff.changed_operations}
    assert "query parameter 'tenant'" in issues["listOrders"]
    assert "body property 'region'" in issues["createOrder"]
    assert "path parameter 'tenant_id'" in issues["getOrder"]


def test_sync_url(
    tmp_path: Path, sample_spec: OpenAPISpecModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = save_manifest(build_raw_manifest(sample_spec), tmp_path / "tools.yaml")
    url = "https://api.example.test/v2/openapi.yaml"
    monkeypatch.setattr("kurator.cli.parse_openapi", lambda source: sample_spec)
    result = CliRunner().invoke(app, ["sync", url, "-m", str(path), "--apply"])
    assert result.exit_code == 0, result.output
    assert load_manifest(path).source.spec == url


def test_sync_keeps_original_when_a_referenced_operation_disappears(
    tmp_path: Path, sample_spec: OpenAPISpecModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = save_manifest(build_raw_manifest(sample_spec), tmp_path / "tools.yaml")
    before = path.read_bytes()
    updated = sample_spec.model_copy(deep=True)
    updated.operations = [op for op in updated.operations if op.operation_id != "getOrder"]
    monkeypatch.setattr("kurator.cli.parse_openapi", lambda source: updated)
    result = CliRunner().invoke(app, ["sync", "v2.yaml", "-m", str(path), "--apply"])
    assert result.exit_code == 1, result.output
    assert "No changes written" in result.output
    assert path.read_bytes() == before
