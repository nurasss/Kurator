"""Tests for KuratorRuntime, security controls, --readonly guard, and MCP v2 Server."""

from __future__ import annotations

import io
import json
from typing import Any

import httpx
import mcp.types as types
import pytest
from starlette.testclient import TestClient

from kurator.exceptions import (
    ExternalServiceError,
    ManifestError,
    ReadOnlyViolationError,
    ToolInputValidationError,
)
from kurator.ingest import OpenAPISpecModel, build_raw_manifest
from kurator.manifest import (
    AuthConfig,
    Manifest,
    OutputConfig,
    SourceConfig,
    ToolInputSpec,
    ToolSpec,
    ToolStep,
    dump_manifest,
)
from kurator.runtime import (
    KuratorRuntime,
    StructuredLogger,
    create_mcp_server,
    create_streamable_http_app,
)
from kurator.runtime.security import SecretRedactor


def _make_runtime_manifest(spec: OpenAPISpecModel, auth: AuthConfig | None = None) -> Manifest:
    return Manifest(
        version=1,
        source=SourceConfig(
            spec="./openapi.yaml", spec_hash=spec.spec_hash, base_url=spec.base_url
        ),
        auth=auth or AuthConfig(type="bearer", env="ORDERS_API_TOKEN"),
        tools=[
            ToolSpec(
                name="get_order_full",
                description="Fetch order and shipment together",
                inputs={"order_id": ToolInputSpec(type="string", required=True)},
                steps=[
                    ToolStep(call="getOrder", map={"order_id": "$.order_id"}, save_as="order"),
                    ToolStep(
                        call="getOrderShipment", map={"order_id": "$order.id"}, save_as="ship"
                    ),
                ],
                output=OutputConfig(pick=["id", "status", "carrier"]),
                readonly=True,
            ),
            ToolSpec(
                name="list_orders",
                description="List orders",
                inputs={
                    "status": ToolInputSpec(
                        type="string",
                        required=False,
                        enum=["new", "paid", "shipped"],
                    )
                },
                steps=[ToolStep(call="listOrders", map={"status": "$.status"})],
                output=OutputConfig(pick=["id", "status", "total"]),
                readonly=True,
            ),
            ToolSpec(
                name="create_order",
                description="Create order",
                inputs={
                    "customer_id": ToolInputSpec(type="string", required=True),
                    "total": ToolInputSpec(type="number", required=True),
                },
                steps=[
                    ToolStep(
                        call="createOrder",
                        map={"customer_id": "$.customer_id", "total": "$.total"},
                    )
                ],
                readonly=False,
            ),
        ],
        excluded=["deleteOrder", "updateOrderStatus", "replaceOrder", "getHealthz"],
    )


async def test_chained_steps_output_pick_and_path_encoding(sample_spec: OpenAPISpecModel) -> None:
    seen_requests: list[tuple[str, str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (request.method, request.url.raw_path.decode(), request.headers.get("Authorization"))
        )
        if request.url.path.endswith("/shipment"):
            return httpx.Response(
                200, json={"shipment_id": "shp-1", "carrier": "KazPost", "extra": "drop"}
            )
        return httpx.Response(
            200,
            json={"id": "ord-77", "status": "paid", "total": 9900, "internal_debug_blob": "huge"},
        )

    manifest = _make_runtime_manifest(sample_spec)
    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        runtime = KuratorRuntime(
            manifest,
            sample_spec,
            http_client=client,
            environ={"ORDERS_API_TOKEN": "tok-123"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        res = await runtime.call_tool("get_order_full", {"order_id": "../admin"})

    assert res.ok is True
    assert len(res.steps) == 2
    # Path traversal characters strictly encoded
    assert "%2E%2E%2Fadmin" in seen_requests[0][1] or "..%2Fadmin" in seen_requests[0][1]
    assert seen_requests[0][2] == "Bearer tok-123"
    # Second step used $order.id ("ord-77") returned from first step!
    assert seen_requests[1][1].endswith("/orders/ord-77/shipment")
    # Framing & pick applied
    assert res.output["_kurator_untrusted_data"] is True
    assert res.output["data"]["order"] == {"id": "ord-77", "status": "paid"}
    assert res.output["data"]["ship"] == {"carrier": "KazPost"}


async def test_input_validation_runs_before_http_dispatch(sample_spec: OpenAPISpecModel) -> None:
    dispatched = False

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal dispatched
        dispatched = True
        return httpx.Response(200, json={})

    manifest = _make_runtime_manifest(sample_spec)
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
        with pytest.raises(ToolInputValidationError):
            await runtime.call_tool("list_orders", {"status": "INVALID_ENUM"})

        with pytest.raises(ToolInputValidationError):
            await runtime.call_tool("get_order_full", {})  # missing required order_id

    assert dispatched is False


async def test_readonly_blocks_post_put_patch_delete(sample_spec: OpenAPISpecModel) -> None:
    """Explicit acceptance test verifying --readonly blocks POST, PUT, PATCH, and DELETE."""
    dispatched_methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        dispatched_methods.append(request.method)
        return httpx.Response(200, json={"id": "ord-1", "status": "ok"})

    raw_manifest = build_raw_manifest(sample_spec)
    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        runtime = KuratorRuntime(
            raw_manifest,
            sample_spec,
            readonly=True,
            http_client=client,
            logger=StructuredLogger(emit_to_stream=False),
        )

        # Mutating tools must NOT be listed in MCP tools/list
        listed_names = {t.name for t in runtime.list_tools()}
        for blocked in ("createOrder", "updateOrderStatus", "replaceOrder", "deleteOrder"):
            assert blocked not in listed_names
        assert "listOrders" in listed_names

        # Direct call attempts to POST, PATCH, PUT, DELETE must raise ReadOnlyViolationError
        with pytest.raises(ReadOnlyViolationError):
            await runtime.call_tool("createOrder", {"customer_id": "c1", "total": 100})
        with pytest.raises(ReadOnlyViolationError):
            await runtime.call_tool("updateOrderStatus", {"order_id": "1", "status": "paid"})
        with pytest.raises(ReadOnlyViolationError):
            await runtime.call_tool("replaceOrder", {"order_id": "1"})
        with pytest.raises(ReadOnlyViolationError):
            await runtime.call_tool("deleteOrder", {"order_id": "1"})

        # Even if a manifest tries to disguise a mutating step, step-level check catches it!
        disguised = Manifest(
            version=1,
            source=SourceConfig(
                spec="./o.yaml", spec_hash="sha256:x", base_url=sample_spec.base_url
            ),
            tools=[
                ToolSpec(
                    name="sneaky",
                    description="disguised delete",
                    inputs={"order_id": ToolInputSpec(type="string", required=True)},
                    steps=[ToolStep(call="deleteOrder", map={"order_id": "$.order_id"})],
                    readonly=True,
                )
            ],
            excluded=[],
        )
        sneaky_rt = KuratorRuntime(disguised, sample_spec, readonly=True, http_client=client)
        assert sneaky_rt.list_tools() == []
        with pytest.raises(ReadOnlyViolationError):
            await sneaky_rt.call_tool("sneaky", {"order_id": "1"})

    assert dispatched_methods == []


async def test_secrets_never_leak_into_manifest_logs_errors_or_output(
    sample_spec: OpenAPISpecModel,
) -> None:
    """Explicit acceptance test verifying secrets stay isolated from manifests, logs, and errors."""
    secret = "kurator-super-secret-998877"
    log_buffer = io.StringIO()
    redactor = SecretRedactor()
    logger = StructuredLogger(redactor=redactor, stream=log_buffer, emit_to_stream=True)

    # Test both Bearer and query-param API Key auth
    api_key_auth = AuthConfig.model_validate(
        {"type": "api_key", "env": "SECRET_KEY_ENV", "in": "query", "name": "api_key"}
    )
    manifest = _make_runtime_manifest(sample_spec, auth=api_key_auth)
    dumped_yaml = dump_manifest(manifest)
    assert secret not in dumped_yaml

    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        assert request.url.params.get("api_key") == secret
        if call_count == 1:
            # Echo secret back from upstream intentionally to verify redaction!
            return httpx.Response(200, json={"items": [{"id": "1", "status": secret, "total": 10}]})
        # Second call fails upstream with secret in body
        return httpx.Response(500, json={"error": f"Failed auth Bearer {secret}"})

    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        runtime = KuratorRuntime(
            manifest,
            sample_spec,
            http_client=client,
            environ={"SECRET_KEY_ENV": secret},
            logger=logger,
        )
        ok_res = await runtime.call_tool("list_orders", {})
        assert secret not in json.dumps(ok_res.model_dump())

        with pytest.raises(ExternalServiceError) as exc_info:
            await runtime.call_tool("list_orders", {})
        assert secret not in str(exc_info.value)

    assert secret not in log_buffer.getvalue()
    assert "[REDACTED]" in log_buffer.getvalue() or secret not in json.dumps(logger.records)


async def test_missing_env_and_truncation_and_api_key_header(
    sample_spec: OpenAPISpecModel,
) -> None:
    manifest = _make_runtime_manifest(
        sample_spec,
        auth=AuthConfig.model_validate(
            {"type": "api_key", "env": "MY_API_KEY", "in": "header", "name": "X-Custom-Key"}
        ),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("X-Custom-Key") == "hdr-key-val"
        return httpx.Response(200, json={"items": [{"id": "x", "big": "A" * 5000}]})

    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        missing_rt = KuratorRuntime(manifest, sample_spec, http_client=client, environ={})
        with pytest.raises(ManifestError, match="MY_API_KEY"):
            await missing_rt.call_tool("list_orders", {})

        # Remove pick so the oversized payload reaches sanitize_and_frame_response
        manifest_no_pick = manifest.model_copy(deep=True)
        manifest_no_pick.tools[1].output = None
        ok_rt = KuratorRuntime(
            manifest_no_pick,
            sample_spec,
            http_client=client,
            max_response_bytes=300,
            environ={"MY_API_KEY": "hdr-key-val"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        res = await ok_rt.call_tool("list_orders", {})
        assert res.output["truncated"] is True
        assert "truncated_preview" in res.output["data"]


async def test_mcp_v2_server_handlers_and_http_health(sample_spec: OpenAPISpecModel) -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"items": [{"id": "ord-1", "status": "paid", "total": 500}]}
        )

    manifest = _make_runtime_manifest(sample_spec)
    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        runtime = KuratorRuntime(
            manifest,
            sample_spec,
            readonly=True,
            http_client=client,
            environ={"ORDERS_API_TOKEN": "tok"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        server = create_mcp_server(runtime)
        list_entry = server.get_request_handler("tools/list")
        call_entry = server.get_request_handler("tools/call")
        assert list_entry is not None
        assert call_entry is not None

        # Call list_tools & call_tool handlers directly via official MCP types
        list_res: Any = await list_entry.handler(None, None)
        names = [t.name for t in list_res.tools]
        assert "get_order_full" in names
        assert "create_order" not in names  # hidden by --readonly

        call_res: Any = await call_entry.handler(
            None,
            types.CallToolRequestParams(name="list_orders", arguments={"status": "paid"}),
        )
        assert call_res.is_error is False
        assert "_kurator_untrusted_data" in call_res.structured_content

        # Calling a blocked tool via MCP returns is_error=True cleanly instead of crashing server
        err_res: Any = await call_entry.handler(
            None,
            types.CallToolRequestParams(
                name="create_order", arguments={"customer_id": "c1", "total": 10}
            ),
        )
        assert err_res.is_error is True

        # Verify Streamable HTTP Starlette app mounts /health & /mcp
        asgi_app = create_streamable_http_app(runtime, host="127.0.0.1")
        with TestClient(asgi_app) as test_client:
            h = test_client.get("/health")
            assert h.status_code == 200
            assert h.json()["readonly"] is True
            assert h.json()["tools_count"] == 2
