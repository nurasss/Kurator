"""Tests for manifest validation, YAML IO safety, and non-destructive kurator sync."""

from __future__ import annotations

from pathlib import Path

import pytest

from kurator.curate import curate_spec
from kurator.exceptions import ManifestError
from kurator.ingest import OpenAPISpecModel, parse_openapi
from kurator.manifest import (
    apply_sync,
    compute_sync_diff,
    dump_manifest,
    load_manifest,
    loads_manifest,
    save_manifest,
    validate_manifest,
)
from tests.conftest import SAMPLE_SPEC_YAML


def test_validate_manifest_rejects_bad_op_mapping_readonly_and_secrets(
    sample_spec: OpenAPISpecModel,
) -> None:
    bad_yaml = f"""
version: 1
source:
  spec: ./openapi.yaml
  spec_hash: {sample_spec.spec_hash}
  base_url: https://api.orders.test/v1
auth:
  type: bearer
  env: not_uppercase_secret
tools:
  - name: bad_tool
    description: "Calls nonexistent op and falsely claims readonly on delete"
    inputs:
      order_id: {{ type: string, required: true }}
    steps:
      - call: deleteOrder
        map: {{ order_id: $.undeclared_input, other: $missing_alias.id }}
      - call: nonExistentOp
    readonly: true
excluded: []
"""
    manifest = loads_manifest(bad_yaml)
    res = validate_manifest(manifest, sample_spec, strict=True)
    assert res.valid is False
    messages = " | ".join(e.message for e in res.errors)
    assert "auth.env" in messages
    assert "nonExistentOp" in messages
    assert "undeclared_input" in messages
    assert "missing_alias" in messages
    assert "readonly=true" in messages
    assert "neither mapped" in messages


def test_loads_manifest_rejects_literal_secret_keys() -> None:
    secret_yaml = """
version: 1
source:
  spec: ./openapi.yaml
  spec_hash: sha256:123
  base_url: https://api.example.com
auth:
  type: bearer
  token: ghp_real_secret_token_should_fail
tools: []
excluded: []
"""
    with pytest.raises(ManifestError, match="forbidden"):
        loads_manifest(secret_yaml)

    # Also test secret pattern inside tool description
    pattern_yaml = """
version: 1
source:
  spec: ./openapi.yaml
  spec_hash: sha256:123
  base_url: https://api.example.com
auth:
  type: none
tools:
  - name: t1
    description: "Use key sk-proj-supersecret1234567890"
    inputs: {}
    steps:
      - call: listOrders
excluded: []
"""
    manifest = loads_manifest(pattern_yaml)
    # Minimal spec check for secret scan
    from kurator.ingest import OpenAPISpecModel, OperationSpec

    spec = OpenAPISpecModel(
        title="x",
        openapi_version="3.1.0",
        spec_hash="sha256:123",
        operations=[OperationSpec(operation_id="listOrders", method="GET", path="/orders")],
    )
    res = validate_manifest(manifest, spec)
    assert res.valid is False
    assert any("secret" in e.message.lower() for e in res.errors)


def test_save_manifest_refuses_overwrite_without_force(
    sample_spec: OpenAPISpecModel,
    tmp_path: Path,
) -> None:
    manifest, _ = curate_spec(sample_spec, max_tools=5, offline=True)
    out = tmp_path / "tools.yaml"
    save_manifest(manifest, out, force=False)
    assert out.exists()

    with pytest.raises(ManifestError, match="Refusing to overwrite"):
        save_manifest(manifest, out, force=False)

    save_manifest(manifest, out, force=True)
    reloaded = load_manifest(out)
    assert len(reloaded.tools) == len(manifest.tools)


def test_kurator_sync_preserves_manual_edits(sample_spec: OpenAPISpecModel) -> None:
    manifest, _ = curate_spec(sample_spec, max_tools=5, offline=True)
    # Simulate user hand-editing a tool description & adding a custom pick field
    manifest.tools[0].description = "MANUAL EDIT: Custom business wording for support team"
    manifest.tools[0].manual = True
    original_tool_names = [t.name for t in manifest.tools]

    # Create v2 spec: add /orders/export, remove /healthz
    v2_yaml = (
        SAMPLE_SPEC_YAML.replace(
            '  version: "1.0.0"',
            '  version: "1.1.0"',
        )
        + """
  /orders/export:
    get:
      operationId: exportOrdersCsv
      tags: [orders]
      summary: Export orders as CSV
      responses:
        "200":
          description: CSV
"""
    )
    new_spec = parse_openapi("openapi-v2.yaml", content=v2_yaml)
    diff = compute_sync_diff(manifest, new_spec, old_spec=sample_spec)

    assert diff.spec_hash_changed is True
    assert "exportOrdersCsv" in diff.added_operations

    synced = apply_sync(manifest, new_spec, diff)
    assert synced.source.spec_hash == new_spec.spec_hash
    assert [t.name for t in synced.tools] == original_tool_names
    assert synced.tools[0].description == "MANUAL EDIT: Custom business wording for support team"
    assert "exportOrdersCsv" in synced.excluded
    # Re-serialize and reload cleanly
    assert "MANUAL EDIT" in dump_manifest(synced)


def test_validate_manifest_rejects_bad_base_url_missing_path_param_and_max_bytes(
    sample_spec: OpenAPISpecModel,
) -> None:
    from kurator.security.redaction import create_default_redactor

    bad_yaml = f"""
version: 1
source:
  spec: ./openapi.yaml
  spec_hash: {sample_spec.spec_hash}
  base_url: ftp://invalid-scheme.example.com
auth:
  type: none
tools:
  - name: get_order_missing_path
    description: "Fails path parameter mapping validation and tiny max_bytes"
    inputs:
      anything: {{ type: string, required: false }}
    steps:
      - call: getOrder
        map: {{}}
    output:
      max_bytes: 64
excluded: []
"""
    manifest = loads_manifest(bad_yaml)
    res = validate_manifest(manifest, sample_spec, strict=True)
    assert res.valid is False
    paths = {issue.path for issue in res.errors}
    messages = " | ".join(issue.message for issue in res.errors)
    assert "source.base_url" in paths
    assert any(p.endswith(".map") for p in paths)
    assert "{order_id}" in messages
    assert any(p.endswith(".output.max_bytes") for p in paths)

    redactor = create_default_redactor(
        env={"KURATOR_STUDIO_TOKEN": "top-secret-studio-999"},
    )
    redacted = redactor.redact_mapping(
        {
            "url": "https://user:s3cr3t@example.com/api?token=abc123",
            "cookie": "session=xyz",
            "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.signaturepart123",
            "msg": "Token top-secret-studio-999 leaked",
        }
    )
    assert "s3cr3t" not in str(redacted)
    assert "abc123" not in str(redacted)
    assert redacted["cookie"] == "[REDACTED]"
    assert redacted["jwt"] == "[REDACTED]"
    assert "top-secret-studio-999" not in redacted["msg"]


def test_unmapped_required_values_respects_auth_and_body_mapping() -> None:
    """B-09: validator reports required query/header/body values a step never maps."""
    from kurator.ingest.models import OperationSpec, ParameterLocation, ParameterSpec
    from kurator.manifest.models import AuthConfig
    from kurator.manifest.validator import _unmapped_required_values

    op = OperationSpec(
        operation_id="createThing",
        method="POST",
        path="/things",
        parameters=[
            ParameterSpec(name="api_key", location=ParameterLocation.QUERY, required=True),
            ParameterSpec(name="X-Tenant", location=ParameterLocation.HEADER, required=True),
            ParameterSpec(name="Authorization", location=ParameterLocation.HEADER, required=True),
            ParameterSpec(name="trace", location=ParameterLocation.QUERY, required=False),
        ],
        request_body_schema={"type": "object", "required": ["sku"], "properties": {"sku": {}}},
    )

    none_auth = _unmapped_required_values(op, {}, None)
    assert ("query parameter", "api_key") in none_auth
    assert ("header", "X-Tenant") in none_auth
    assert ("header", "Authorization") in none_auth
    assert ("body property", "sku") in none_auth
    assert all(name != "trace" for _, name in none_auth)

    query_key = AuthConfig(type="api_key", env="K", **{"in": "query"}, name="api_key")
    gaps = _unmapped_required_values(op, {"x-tenant": "$.t", "sku": "$.s"}, query_key)
    assert gaps == [("header", "Authorization")]

    bearer = AuthConfig(type="bearer", env="T")
    gaps = _unmapped_required_values(
        op, {"api_key": "$.k", "X-Tenant": "$.t", "body": "$.b"}, bearer
    )
    assert gaps == []

    header_key = AuthConfig(type="api_key", env="K", name="X-Tenant")
    gaps = _unmapped_required_values(op, {"api_key": "$.k", "sku": "$.s"}, header_key)
    assert gaps == [("header", "Authorization")]
