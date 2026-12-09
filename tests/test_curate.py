"""Tests for offline heuristic curation, LLM curation, self-repair, and schema token metrics."""

from __future__ import annotations

import json

import pytest

from kurator.curate import curate_spec, measure_manifest_schema_tokens
from kurator.exceptions import ExternalServiceError
from kurator.ingest import OpenAPISpecModel, build_raw_manifest
from kurator.manifest import validate_manifest
from tests.conftest import FakeLLMClient


def test_offline_heuristic_curation_groups_and_chains(sample_spec: OpenAPISpecModel) -> None:
    manifest, stats = curate_spec(sample_spec, max_tools=6, min_tools=4, offline=True)
    assert 4 <= len(manifest.tools) <= 6
    assert "deleteOrder" in manifest.excluded

    # Should detect getOrder + getOrderShipment chain!
    chained = [t for t in manifest.tools if len(t.steps) >= 2]
    assert len(chained) >= 1
    assert any(s.call == "getOrder" and s.save_as for s in chained[0].steps)
    assert any(s.call == "getOrderShipment" for s in chained[0].steps)

    # Should pass strict validation with 100% coverage
    res = validate_manifest(manifest, sample_spec, strict=True)
    assert res.valid is True
    assert res.coverage_ratio == 1.0

    # Schema tokens should shrink vs raw
    raw = build_raw_manifest(sample_spec)
    assert measure_manifest_schema_tokens(manifest) < measure_manifest_schema_tokens(raw)
    assert stats["mode"] == "offline_heuristic"


def test_llm_curation_with_automatic_repair_pass(sample_spec: OpenAPISpecModel) -> None:
    # First response hallucinates an invalid operationId; second repairs it cleanly
    bad_json = json.dumps(
        {
            "tools": [
                {
                    "name": "find_orders",
                    "description": "Find orders",
                    "inputs": {"status": {"type": "string", "required": False}},
                    "steps": [{"call": "inventedEndpoint", "map": {"status": "$.status"}}],
                    "readonly": True,
                }
            ],
            "excluded": ["deleteOrder"],
        }
    )
    fixed_json = json.dumps(
        {
            "tools": [
                {
                    "name": "find_orders",
                    "description": "Find orders by status",
                    "inputs": {"status": {"type": "string", "required": False}},
                    "steps": [{"call": "listOrders", "map": {"status": "$.status"}}],
                    "readonly": True,
                },
                {
                    "name": "get_order_full",
                    "description": "Get order and shipment",
                    "inputs": {"order_id": {"type": "string", "required": True}},
                    "steps": [
                        {"call": "getOrder", "map": {"order_id": "$.order_id"}, "save_as": "ord"},
                        {"call": "getOrderShipment", "map": {"order_id": "$ord.id"}},
                    ],
                    "readonly": True,
                },
            ],
            "excluded": ["deleteOrder"],
        }
    )
    fake_llm = FakeLLMClient([bad_json, fixed_json])
    manifest, stats = curate_spec(sample_spec, llm_client=fake_llm, offline=False)

    assert len(fake_llm.calls) == 2  # Repair turn fired!
    assert [t.name for t in manifest.tools] == ["find_orders", "get_order_full"]
    assert "createOrder" in manifest.excluded  # auto-populated uncovered ops
    assert str(stats["mode"]).startswith("llm:")


def test_llm_curation_failure_raises_exit_code_2(sample_spec: OpenAPISpecModel) -> None:
    failing_llm = FakeLLMClient(error=ExternalServiceError("LLM quota exceeded"))
    with pytest.raises(ExternalServiceError) as exc_info:
        curate_spec(sample_spec, llm_client=failing_llm, offline=False)
    assert exc_info.value.exit_code == 2

    invalid_twice = FakeLLMClient(["not json", "still not json"])
    with pytest.raises(ExternalServiceError) as exc_info2:
        curate_spec(sample_spec, llm_client=invalid_twice, offline=False)
    assert exc_info2.value.exit_code == 2
