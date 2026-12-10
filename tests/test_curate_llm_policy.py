"""LLM curation: spec identifiers survive redaction, and policy-excluded operations never ship.

- Regression of B-01: the high-entropy scrub must not mask real operationIds such as
  ``readCoreV1NamespacedPersistentVolumeClaimStatus`` (the LLM could not reference them).
- SEC-02 / FR-3 for the LLM path: operations excluded by policy (admin/debug/internal/webhook/
  audit/DELETE/deprecated) are never turned into tools, whatever the model returns.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from kurator.curate import curate_spec
from kurator.ingest import parse_openapi
from kurator.security.redaction import create_default_redactor
from tests.conftest import FakeLLMClient

LONG_IDS = [
    "readCoreV1NamespacedPersistentVolumeClaimStatus",
    "getV2OrganizationMembersByTeamId",
    "listMerchantOrderEntries2ByOrderCode",
    "list_v1_namespaced_horizontal_pod_autoscaler",
]
RANDOM_KEY = "Zk9xT3vB7nQ2mW8pL5cR1sY6dH4jX0aE"
HEX_DIGEST = "3bbde93871669186ca78bd30d364e8ba43f5bc60f3d1939325a4461188d6ce86"


def _spec_file(tmp_path: Path, ops: dict[str, str]) -> Path:
    paths = "\n".join(
        f"  {path}:\n    get:\n      operationId: {op_id}\n      summary: Get {path}\n"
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


def _tool(name: str, op_id: str) -> dict[str, Any]:
    return {
        "name": name,
        "description": f"Call {op_id}",
        "inputs": {},
        "steps": [{"call": op_id}],
        "readonly": True,
    }


def _called(manifest) -> set[str]:  # type: ignore[no-untyped-def]
    return {s.call for t in manifest.tools for s in t.steps}


def test_redaction_keeps_identifiers_but_masks_random_tokens() -> None:
    redactor = create_default_redactor()
    for op_id in LONG_IDS:
        assert redactor.redact_for_llm(f"call {op_id} now") == f"call {op_id} now"
    assert RANDOM_KEY not in redactor.redact_for_llm(f"key {RANDOM_KEY}")
    assert HEX_DIGEST not in redactor.redact_for_llm(f"digest {HEX_DIGEST}")


def test_long_operation_ids_reach_the_llm_in_prompt_and_repair(tmp_path: Path) -> None:
    ops = {op_id: f"/r{i}" for i, op_id in enumerate(LONG_IDS)}
    spec = parse_openapi(_spec_file(tmp_path, ops))
    valid = json.dumps({"tools": [_tool("read_status", LONG_IDS[0])], "excluded": LONG_IDS[1:]})
    client = FakeLLMClient(["not json at all", valid])

    manifest, _stats = curate_spec(spec, llm_client=client)

    assert len(client.calls) == 2, "repair branch must have been exercised"
    for call in client.calls:
        sent = json.dumps(call)
        for op_id in LONG_IDS:
            assert op_id in sent, f"operationId {op_id} was masked before reaching the LLM"
    assert _called(manifest) == {LONG_IDS[0]}


def test_llm_is_told_which_operations_are_forbidden(tmp_path: Path) -> None:
    spec = parse_openapi(
        _spec_file(tmp_path, {"getAdminAudit": "/admin/audit", "listItems": "/items"})
    )
    ok = json.dumps({"tools": [_tool("list_items", "listItems")], "excluded": ["getAdminAudit"]})
    client = FakeLLMClient([ok])

    manifest, stats = curate_spec(spec, llm_client=client)

    assert len(client.calls) == 1
    assert "getAdminAudit" in client.calls[0][-1]["content"].split("Forbidden operationIds")[1]
    assert _called(manifest) == {"listItems"}
    assert stats["warnings"] == []


def test_llm_policy_violation_triggers_repair(tmp_path: Path) -> None:
    spec = parse_openapi(
        _spec_file(tmp_path, {"getAdminAudit": "/admin/audit", "listItems": "/items"})
    )
    bad = json.dumps(
        {
            "tools": [_tool("admin_audit", "getAdminAudit"), _tool("list_items", "listItems")],
            "excluded": [],
        }
    )
    ok = json.dumps({"tools": [_tool("list_items", "listItems")], "excluded": ["getAdminAudit"]})
    client = FakeLLMClient([bad, ok])

    manifest, _stats = curate_spec(spec, llm_client=client)

    assert len(client.calls) == 2
    assert "getAdminAudit" in client.calls[1][-1]["content"]
    assert "getAdminAudit" not in _called(manifest)
    assert "getAdminAudit" in manifest.excluded


def test_llm_persistent_policy_violation_is_dropped_fail_closed(tmp_path: Path) -> None:
    spec = parse_openapi(
        _spec_file(tmp_path, {"getAdminAudit": "/admin/audit", "listItems": "/items"})
    )
    bad = json.dumps(
        {
            "tools": [_tool("admin_audit", "getAdminAudit"), _tool("list_items", "listItems")],
            "excluded": [],
        }
    )
    client = FakeLLMClient([bad, bad])

    manifest, stats = curate_spec(spec, llm_client=client)

    assert "getAdminAudit" not in _called(manifest)
    assert "getAdminAudit" in manifest.excluded
    assert _called(manifest) == {"listItems"}
    assert any("getAdminAudit" in w for w in stats["warnings"])
