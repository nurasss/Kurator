"""DATA-07 / B-13: `excluded` operations must be unreachable in validation and at runtime."""

from __future__ import annotations

from typing import Any

import httpx
import mcp.types as types
import pytest

from kurator.exceptions import ManifestError
from kurator.ingest import OpenAPISpecModel
from kurator.manifest import (
    AuthConfig,
    Manifest,
    SourceConfig,
    ToolInputSpec,
    ToolSpec,
    ToolStep,
    validate_manifest,
)
from kurator.runtime import KuratorRuntime, StructuredLogger, create_mcp_server


def _manifest(spec: OpenAPISpecModel) -> Manifest:
    all_ops = sorted(spec.operation_ids)
    return Manifest(
        version=1,
        source=SourceConfig(spec="./openapi.yaml", spec_hash=spec.spec_hash, base_url=spec.base_url),
        auth=AuthConfig(type="bearer", env="ORDERS_API_TOKEN"),
        tools=[
            ToolSpec(
                name="read_order",
                description="Reads an order",
                inputs={"order_id": ToolInputSpec(type="string", required=True)},
                steps=[ToolStep(call="getOrder", map={"order_id": "$.order_id"})],
                readonly=True,
            )
        ],
        # getOrder is BOTH called by a tool and excluded: contradictory manifest.
        excluded=[op for op in all_ops if op != "getOrder"] + ["getOrder"],
    )


@pytest.mark.parametrize("strict", [True, False])
def test_validate_rejects_excluded_and_referenced_in_any_mode(
    sample_spec: OpenAPISpecModel, strict: bool
) -> None:
    result = validate_manifest(_manifest(sample_spec), sample_spec, strict=strict)
    assert not result.valid
    assert any("both referenced" in e.message for e in result.errors)


async def test_runtime_refuses_excluded_operation_before_any_http(
    sample_spec: OpenAPISpecModel,
) -> None:
    requests: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        return httpx.Response(200, json={"id": "x"})

    # Manifest loaded around the validator (never validated).
    manifest = _manifest(sample_spec)
    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        runtime = KuratorRuntime(
            manifest,
            sample_spec,
            http_client=client,
            environ={"ORDERS_API_TOKEN": "tok"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        with pytest.raises(ManifestError, match="excluded"):
            await runtime.call_tool("read_order", {"order_id": "o1"})

        server = create_mcp_server(runtime)
        call_entry = server.get_request_handler("tools/call")
        assert call_entry is not None
        res: Any = await call_entry.handler(
            None, types.CallToolRequestParams(name="read_order", arguments={"order_id": "o1"})
        )
        assert res.is_error is True
        assert "excluded" in res.structured_content["error"]
    assert requests == []


@pytest.mark.parametrize("strict", [True, False])
def test_empty_spec_hash_rejected_only_in_strict(
    sample_spec: OpenAPISpecModel, strict: bool
) -> None:
    manifest = _manifest(sample_spec)
    manifest.excluded = [op for op in manifest.excluded if op != "getOrder"]
    manifest.source.spec_hash = ""
    result = validate_manifest(manifest, sample_spec, strict=strict)
    messages = [e.message for e in result.errors] if strict else [w.message for w in result.warnings]
    assert any("spec_hash" in m for m in messages)
    if strict:
        assert not result.valid


async def test_blocked_tool_is_hidden_from_tools_list_but_still_refuses_calls(
    sample_spec: OpenAPISpecModel,
) -> None:
    requests: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        return httpx.Response(200, json={"items": []})

    manifest = _manifest(sample_spec)
    manifest.tools.append(
        ToolSpec(
            name="list_orders",
            description="List orders",
            inputs={},
            steps=[ToolStep(call="listOrders", map={})],
            readonly=True,
        )
    )
    manifest.excluded = [op for op in manifest.excluded if op != "listOrders"]
    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        runtime = KuratorRuntime(
            manifest,
            sample_spec,
            http_client=client,
            environ={"ORDERS_API_TOKEN": "tok"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        server = create_mcp_server(runtime)
        list_entry = server.get_request_handler("tools/list")
        call_entry = server.get_request_handler("tools/call")
        assert list_entry is not None and call_entry is not None
        listed: Any = await list_entry.handler(None, None)
        names = [t.name for t in listed.tools]
        assert names == ["list_orders"], "tool calling an excluded op must not be advertised"
        assert [t["name"] for t in runtime.list_mcp_tool_definitions()] == ["list_orders"]

        res: Any = await call_entry.handler(
            None, types.CallToolRequestParams(name="read_order", arguments={"order_id": "o1"})
        )
        assert res.is_error is True
    assert requests == []
