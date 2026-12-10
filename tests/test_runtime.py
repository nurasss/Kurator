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
    ExecutionBudgetError,
    ExternalServiceError,
    ManifestError,
    ReadOnlyViolationError,
    ToolInputValidationError,
    ValidationError,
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
    ExecutionBudget,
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
        with TestClient(asgi_app, base_url="http://127.0.0.1:8080") as test_client:
            h = test_client.get("/health")
            assert h.status_code == 200
            assert h.json()["readonly"] is True
            assert h.json()["tools_count"] == 2
            assert h.json()["auth_required"] is False


async def test_mcp_rate_limit_refills_without_consuming_runtime_lifetime_budget(
    sample_spec: OpenAPISpecModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 1_000.0
    monkeypatch.setattr("kurator.runtime.server.time.monotonic", lambda: now)

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [{"id": "ord-1", "status": "paid"}]})

    manifest = _make_runtime_manifest(sample_spec)
    async with httpx.AsyncClient(
        base_url=sample_spec.base_url,
        transport=httpx.MockTransport(handler),
    ) as client:
        runtime = KuratorRuntime(
            manifest,
            sample_spec,
            readonly=True,
            http_client=client,
            budget=ExecutionBudget(max_tool_calls=1),
            environ={"ORDERS_API_TOKEN": "tok"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        server = create_mcp_server(runtime)
        call_entry = server.get_request_handler("tools/call")
        assert call_entry is not None
        call_handler: Any = call_entry.handler

        def params() -> types.CallToolRequestParams:
            return types.CallToolRequestParams(name="list_orders", arguments={})

        first: Any = await call_handler(None, params())
        assert first.is_error is False

        limited: Any = await call_handler(None, params())
        assert limited.is_error is True
        assert "rate limit exceeded" in limited.structured_content["error"]
        assert runtime.call_count == 1

        now += 60.0
        recovered: Any = await call_handler(None, params())
        assert recovered.is_error is False
        assert runtime.call_count == 2

        with pytest.raises(ExecutionBudgetError, match="budget exhausted"):
            await runtime.call_tool("list_orders", {})


def test_streamable_http_api_refuses_non_loopback_without_token(
    sample_spec: OpenAPISpecModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest = _make_runtime_manifest(sample_spec)
    runtime = KuratorRuntime(manifest, sample_spec)

    monkeypatch.setenv("KURATOR_MCP_TOKEN", " \t\n ")
    with pytest.raises(ValidationError, match="KURATOR_MCP_TOKEN"):
        create_streamable_http_app(runtime, host="0.0.0.0")

    # Loopback remains convenient without auth, and its health endpoint stays reachable.
    app = create_streamable_http_app(runtime, host="127.0.0.1")
    with TestClient(app, base_url="http://127.0.0.1:8080") as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["auth_required"] is False


def test_runtime_defaults_readonly_true_and_allows_explicit_writes(
    sample_spec: OpenAPISpecModel,
) -> None:
    manifest = _make_runtime_manifest(sample_spec)
    rt_default = KuratorRuntime(manifest, sample_spec)
    assert rt_default.readonly is True
    assert "create_order" not in {t.name for t in rt_default.list_tools()}

    rt_writable = KuratorRuntime(manifest, sample_spec, readonly=False)
    assert rt_writable.readonly is False
    assert "create_order" in {t.name for t in rt_writable.list_tools()}


def test_mcp_http_bearer_token_enforces_401_and_allows_valid_token(
    sample_spec: OpenAPISpecModel,
) -> None:
    manifest = _make_runtime_manifest(sample_spec)
    runtime = KuratorRuntime(manifest, sample_spec, readonly=True)
    asgi_app = create_streamable_http_app(
        runtime,
        host="0.0.0.0",
        stateless_http=True,
        auth_token="mcp-secret-xyz",
    )
    with TestClient(asgi_app, base_url="http://127.0.0.1:8080") as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["auth_required"] is True

        # DNS rebinding Host and Origin validation stays active even on host=0.0.0.0
        bad_host = client.post(
            "/mcp",
            headers={
                "Host": "evil.attacker.com",
                "Authorization": "Bearer mcp-secret-xyz",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        )
        assert bad_host.status_code == 421

        bad_origin = client.post(
            "/mcp",
            headers={
                "Origin": "https://evil.attacker.com",
                "Authorization": "Bearer mcp-secret-xyz",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        )
        assert bad_origin.status_code == 403

        unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert unauth.status_code == 401

        wrong = client.post(
            "/mcp",
            headers={"Authorization": "Bearer wrong-token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        )
        assert wrong.status_code == 401

        authed = client.post(
            "/mcp",
            headers={
                "Authorization": "Bearer mcp-secret-xyz",
                "Accept": "application/json, text/event-stream",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1.0"},
                },
            },
        )
        assert authed.status_code != 401
        assert authed.status_code == 200


async def test_runtime_bounded_streaming_aborts_early_without_full_buffering(
    sample_spec: OpenAPISpecModel,
) -> None:
    chunks_yielded = 0

    class HugeStream(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[override]
            nonlocal chunks_yielded
            for _ in range(100):
                chunks_yielded += 1
                yield b"X" * 1024

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=HugeStream())

    manifest = _make_runtime_manifest(sample_spec)
    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        runtime = KuratorRuntime(
            manifest,
            sample_spec,
            http_client=client,
            max_http_bytes=3072,
            environ={"ORDERS_API_TOKEN": "tok"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        with pytest.raises(ExternalServiceError, match="exceeded maximum byte limit"):
            await runtime.call_tool("list_orders", {})

    assert chunks_yielded <= 5


async def test_runtime_ssrf_redirects_timeouts_and_budgets(
    sample_spec: OpenAPISpecModel,
) -> None:
    import asyncio

    from kurator.exceptions import ExecutionBudgetError, UpstreamTimeoutError, ValidationError
    from kurator.runtime import ExecutionBudget

    manifest = _make_runtime_manifest(sample_spec)
    private_manifest = manifest.model_copy(deep=True)
    private_manifest.source.base_url = "http://127.0.0.1:9999"

    ssrf_rt = KuratorRuntime(
        private_manifest,
        sample_spec,
        environ={"ORDERS_API_TOKEN": "tok"},
        logger=StructuredLogger(emit_to_stream=False),
    )
    with pytest.raises(ValidationError, match="Blocked upstream URL"):
        await ssrf_rt.call_tool("list_orders", {})

    async def slow_handler(_req: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.2)
        return httpx.Response(200, json={"items": []})

    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(slow_handler)
    ) as slow_client:
        timeout_rt = KuratorRuntime(
            manifest,
            sample_spec,
            http_client=slow_client,
            step_timeout_seconds=0.04,
            environ={"ORDERS_API_TOKEN": "tok"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        with pytest.raises(UpstreamTimeoutError, match="exceeded timeout"):
            await timeout_rt.call_tool("list_orders", {})

    def redirect_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/"})

    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(redirect_handler)
    ) as redir_client:
        redir_rt = KuratorRuntime(
            manifest,
            sample_spec,
            http_client=redir_client,
            environ={"ORDERS_API_TOKEN": "tok"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        with pytest.raises(ExternalServiceError, match="redirect"):
            await redir_rt.call_tool("list_orders", {})

    def ok_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [{"id": "1", "status": "paid", "total": 1}]})

    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(ok_handler)
    ) as ok_client:
        budget_rt = KuratorRuntime(
            manifest,
            sample_spec,
            http_client=ok_client,
            budget=ExecutionBudget(max_steps_per_tool=1, max_tool_calls=2),
            environ={"ORDERS_API_TOKEN": "tok"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        with pytest.raises(ExecutionBudgetError, match="max_steps_per_tool"):
            await budget_rt.call_tool("get_order_full", {"order_id": "ord-1"})

        await budget_rt.call_tool("list_orders", {})
        await budget_rt.call_tool("list_orders", {})
        assert budget_rt.call_count == 2
        with pytest.raises(ExecutionBudgetError, match="budget exhausted"):
            await budget_rt.call_tool("list_orders", {})


async def test_mcp_client_session_e2e_and_claude_cursor_config_compatibility(
    sample_spec: OpenAPISpecModel,
) -> None:
    import anyio
    from mcp.client.session import ClientSession

    from kurator.web.service import generate_export_configs

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/shipment"):
            return httpx.Response(200, json={"shipment_id": "shp-9", "carrier": "KazPost"})
        return httpx.Response(200, json={"id": "ord-77", "status": "paid", "total": 9900})

    manifest = _make_runtime_manifest(sample_spec)
    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        runtime = KuratorRuntime(
            manifest,
            sample_spec,
            http_client=client,
            environ={"ORDERS_API_TOKEN": "tok-mcp-e2e"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        assert runtime.readonly is True
        server = create_mcp_server(runtime)
        init_options = server.create_initialization_options()

        c2s_write, c2s_read = anyio.create_memory_object_stream[Any](16)
        s2c_write, s2c_read = anyio.create_memory_object_stream[Any](16)

        async with anyio.create_task_group() as tg:
            tg.start_soon(server.run, c2s_read, s2c_write, init_options)
            async with ClientSession(s2c_read, c2s_write) as session:
                init_res = await session.initialize()
                assert init_res.server_info.name.startswith("kurator-")

                tools_res = await session.list_tools()
                names = [t.name for t in tools_res.tools]
                assert "get_order_full" in names
                assert "list_orders" in names
                assert "create_order" not in names  # default readonly=True hides writes

                call_ok = await session.call_tool("get_order_full", {"order_id": "ord-77"})
                assert call_ok.is_error is False
                payload = json.loads(call_ok.content[0].text)  # type: ignore[union-attr]
                assert payload["_kurator_untrusted_data"] is True
                assert payload["data"]["order"]["id"] == "ord-77"
                assert payload["data"]["ship"]["carrier"] == "KazPost"

                call_blocked = await session.call_tool(
                    "create_order", {"customer_id": "c1", "total": 100}
                )
                assert call_blocked.is_error is True

            tg.cancel_scope.cancel()

    # Verify Claude Desktop and Cursor MCP client configurations
    configs = generate_export_configs(
        dump_manifest(manifest),
        server_slug="orders-demo",
        manifest_path="./tools.yaml",
        readonly=True,
        port=8080,
    )
    claude = json.loads(configs["claude_desktop_json"])
    cursor = json.loads(configs["cursor_mcp_json"])
    assert claude["mcpServers"]["orders-demo"]["command"] == "kurator"
    assert "--readonly" in claude["mcpServers"]["orders-demo"]["args"]
    assert claude["mcpServers"]["orders-demo"]["env"]["ORDERS_API_TOKEN"] == "<YOUR_ORDERS_API_TOKEN>"
    assert cursor["mcpServers"]["orders-demo"]["env"]["ORDERS_API_TOKEN"] == "${env:ORDERS_API_TOKEN}"
    assert "tok-mcp-e2e" not in json.dumps(configs)


async def test_runtime_dns_rebinding_path_traversal_crlf_and_redactor_sync(
    sample_spec: OpenAPISpecModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket

    import httpcore

    from kurator.exceptions import ValidationError
    from kurator.ingest.models import OperationSpec, ParameterLocation, ParameterSpec
    from kurator.security import create_default_redactor

    manifest = _make_runtime_manifest(sample_spec)

    # 1. Path traversal segments rejected cleanly
    async with httpx.AsyncClient(
        base_url=sample_spec.base_url,
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={})),
    ) as client:
        logger = StructuredLogger(redactor=SecretRedactor(), emit_to_stream=False)
        rt = KuratorRuntime(
            manifest,
            sample_spec,
            http_client=client,
            environ={"ORDERS_API_TOKEN": "custom-tok-888"},
            logger=logger,
        )
        # Verify logger & runtime share the same SecretRedactor instance
        assert rt.redactor is logger.redactor
        with pytest.raises(ToolInputValidationError, match="Invalid path parameter"):
            await rt.call_tool("get_order_full", {"order_id": ".."})
        with pytest.raises(ToolInputValidationError, match="Invalid path parameter"):
            await rt.call_tool("get_order_full", {"order_id": "."})

    # 2. Header parameter CRLF injection blocked before HTTP send
    hdr_spec = OpenAPISpecModel(
        title="Header Spec",
        openapi_version="3.1.0",
        base_url="https://api.orders.test/v1",
        spec_hash="sha256:hdr",
        operations=[
            OperationSpec(
                operation_id="getWithHeader",
                method="GET",
                path="/hdr",
                parameters=[
                    ParameterSpec(
                        name="X-Trace",
                        location=ParameterLocation.HEADER,
                        required=True,
                        schema_def={"type": "string"},
                    )
                ],
            )
        ],
    )
    hdr_manifest = Manifest(
        version=1,
        source=SourceConfig(spec="./o.yaml", spec_hash="sha256:hdr", base_url=hdr_spec.base_url),
        tools=[
            ToolSpec(
                name="hdr_tool",
                description="Header call",
                inputs={"trace": ToolInputSpec(type="string", required=True)},
                steps=[ToolStep(call="getWithHeader", map={"X-Trace": "$.trace"})],
                readonly=True,
            )
        ],
        excluded=[],
    )
    async with httpx.AsyncClient(
        base_url=hdr_spec.base_url,
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"ok": True})),
    ) as client:
        hdr_rt = KuratorRuntime(
            hdr_manifest,
            hdr_spec,
            http_client=client,
            logger=StructuredLogger(emit_to_stream=False),
        )
        with pytest.raises(ToolInputValidationError, match="control characters"):
            await hdr_rt.call_tool("hdr_tool", {"trace": "ok\r\nX-Injected: evil"})

    # 3. Simulated DNS rebinding TOCTOU inside KuratorRuntime real client stack
    public_manifest = manifest.model_copy(deep=True)
    public_manifest.source.base_url = "https://public-rebind.example.com"
    rebind_rt = KuratorRuntime(
        public_manifest,
        sample_spec,
        environ={"ORDERS_API_TOKEN": "tok-rebind"},
        logger=StructuredLogger(emit_to_stream=False),
    )
    call_stage = {"n": 0}

    def flipping_getaddrinfo(host: str, port: int, type: int = 0) -> list[Any]:
        call_stage["n"] += 1
        ip = "93.184.216.34" if call_stage["n"] <= 2 else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    monkeypatch.setattr(socket, "getaddrinfo", flipping_getaddrinfo)
    monkeypatch.setattr(
        httpcore.AnyIOBackend,
        "connect_tcp",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("Socket connected despite DNS rebind")),
    )
    with pytest.raises(ValidationError, match="non-public address"):
        await rebind_rt.call_tool("list_orders", {})

    # 4. create_default_redactor masks *_TOKEN from env and proxy-authorization while preserving schema_tokens
    monkeypatch.setenv("CUSTOM_SERVICE_TOKEN", "very-secret-env-token-99")
    default_redactor = create_default_redactor()
    out = default_redactor.redact_mapping(
        {
            "proxy-authorization": "Basic abc",
            "auth_token": "tok",
            "schema_tokens": 1500,
            "note": "leaked very-secret-env-token-99 here",
        }
    )
    assert out["proxy-authorization"] == "[REDACTED]"
    assert out["auth_token"] == "[REDACTED]"
    assert out["schema_tokens"] == 1500
    assert "very-secret-env-token-99" not in out["note"]


async def test_real_mcp_stdio_and_streamable_http_client_e2e(tmp_path: Any) -> None:
    import asyncio
    import http.server
    import socket
    import sys
    import threading
    from pathlib import Path

    import uvicorn
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    from mcp.client.streamable_http import streamable_http_client

    from kurator.ingest import parse_openapi
    from kurator.manifest import save_manifest

    # Start a real local HTTP API stub on an ephemeral port
    class StubHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = json.dumps({"items": [{"id": "ord-live-1", "status": "paid", "total": 420}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            _ = (format, args)

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    api_port = httpd.server_address[1]
    api_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    api_thread.start()

    try:
        spec_path = Path(tmp_path) / "openapi.yaml"
        from tests.conftest import SAMPLE_SPEC_YAML

        spec_path.write_text(
            SAMPLE_SPEC_YAML.replace("https://api.orders.test/v1", f"http://127.0.0.1:{api_port}"),
            encoding="utf-8",
        )
        spec = parse_openapi(spec_path)
        manifest = _make_runtime_manifest(spec)
        manifest_path = Path(tmp_path) / "tools.yaml"
        save_manifest(manifest, manifest_path, force=True)

        # 1. Real MCP stdio subprocess client via official StdioServerParameters
        server_params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "kurator.cli",
                "serve",
                "--manifest",
                str(manifest_path),
                "--spec",
                str(spec_path),
                "--transport",
                "stdio",
                "--allow-private-urls",
                "--no-strict",
            ],
            env={"ORDERS_API_TOKEN": "stdio-e2e-token", "PATH": ""},
        )
        async with stdio_client(server_params) as (read_s, write_s):
            async with ClientSession(read_s, write_s) as session:
                init = await session.initialize()
                assert init.server_info.name.startswith("kurator-")
                tools = await session.list_tools()
                tool_names = [t.name for t in tools.tools]
                assert "list_orders" in tool_names
                assert "create_order" not in tool_names

                res = await session.call_tool("list_orders", {"status": "paid"})
                assert res.is_error is False
                decoded = json.loads(res.content[0].text)  # type: ignore[union-attr]
                assert decoded["data"]["items"][0]["id"] == "ord-live-1"
                assert "stdio-e2e-token" not in res.content[0].text  # type: ignore[union-attr]

        # 2. Real MCP Streamable HTTP server + official streamable_http_client
        runtime = KuratorRuntime(
            manifest,
            spec,
            readonly=True,
            allow_private_urls=True,
            environ={"ORDERS_API_TOKEN": "http-e2e-token"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        asgi_app = create_streamable_http_app(
            runtime,
            host="127.0.0.1",
            stateless_http=True,
            auth_token="mcp-e2e-bearer-123",
        )
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        mcp_port = sock.getsockname()[1]
        sock.close()

        config = uvicorn.Config(asgi_app, host="127.0.0.1", port=mcp_port, log_level="error")
        uv_server = uvicorn.Server(config)
        uv_task = asyncio.create_task(uv_server.serve())

        try:
            for _ in range(40):
                if uv_server.started:
                    break
                await asyncio.sleep(0.05)

            mcp_url = f"http://127.0.0.1:{mcp_port}/mcp"
            async with httpx.AsyncClient() as bare_client:
                unauth = await bare_client.post(
                    mcp_url, json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}
                )
                assert unauth.status_code == 401

            async with httpx.AsyncClient(
                headers={"Authorization": "Bearer mcp-e2e-bearer-123"}
            ) as auth_client:
                async with streamable_http_client(mcp_url, http_client=auth_client) as (
                    r_stream,
                    w_stream,
                ):
                    async with ClientSession(r_stream, w_stream) as session:
                        await session.initialize()
                        tools = await session.list_tools()
                        assert "list_orders" in [t.name for t in tools.tools]
                        call_res = await session.call_tool("list_orders", {"status": "paid"})
                        assert call_res.is_error is False
                        assert "ord-live-1" in call_res.content[0].text  # type: ignore[union-attr]
        finally:
            uv_server.should_exit = True
            await uv_task
    finally:
        httpd.shutdown()
        httpd.server_close()


