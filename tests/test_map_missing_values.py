"""B-09 / DATA-06 / FR-4: a missing value for a required API parameter fails before any HTTP request.

Optional parameters with a missing value are still omitted (no ``null`` is sent).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from kurator.exceptions import ToolInputValidationError
from kurator.ingest import OpenAPISpecModel, parse_openapi
from kurator.manifest import (
    AuthConfig,
    Manifest,
    SourceConfig,
    ToolInputSpec,
    ToolSpec,
    ToolStep,
    validate_manifest,
)
from kurator.runtime import KuratorRuntime, StructuredLogger

SPEC = """\
openapi: 3.0.3
info: {title: T, version: '1'}
servers: [{url: 'https://api.example.com'}]
paths:
  /items:
    get:
      operationId: listItems
      parameters:
        - {name: status, in: query, required: true, schema: {type: string}}
        - {name: limit, in: query, required: false, schema: {type: integer}}
        - {name: X-Tenant, in: header, required: true, schema: {type: string}}
        - {name: api_key, in: query, required: true, schema: {type: string}}
      responses: {'200': {description: ok}}
  /orders:
    post:
      operationId: createOrder
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [sku, qty]
              properties:
                sku: {type: string}
                qty: {type: integer}
                note: {type: string}
      responses: {'201': {description: created}}
  /carts/{cart_id}:
    get:
      operationId: getCart
      parameters:
        - {name: cart_id, in: path, required: true, schema: {type: string}}
      responses: {'200': {description: ok}}
"""

ALL_OPS = ["createOrder", "getCart", "listItems"]


@pytest.fixture()
def spec(tmp_path: Path) -> OpenAPISpecModel:
    p = tmp_path / "spec.yaml"
    p.write_text(SPEC, encoding="utf-8")
    return parse_openapi(p)


def _manifest(spec: OpenAPISpecModel, tool: ToolSpec) -> Manifest:
    called = {s.call for s in tool.steps}
    return Manifest(
        version=1,
        source=SourceConfig(spec="./spec.yaml", spec_hash=spec.spec_hash, base_url=spec.base_url),
        # api_key is supplied by auth, so the spec's required `api_key` query parameter is satisfied.
        auth=AuthConfig(type="api_key", env="ITEMS_KEY", **{"in": "query"}, name="api_key"),
        tools=[tool],
        excluded=[op for op in ALL_OPS if op not in called],
    )


def _list_items_tool() -> ToolSpec:
    return ToolSpec(
        name="list_items",
        description="List items",
        inputs={
            "status": ToolInputSpec(type="string"),
            "limit": ToolInputSpec(type="integer"),
            "tenant": ToolInputSpec(type="string"),
        },
        steps=[
            ToolStep(
                call="listItems",
                map={"status": "$.status", "limit": "$.limit", "X-Tenant": "$.tenant"},
            )
        ],
        readonly=True,
    )


async def _run(
    spec: OpenAPISpecModel, tool: ToolSpec, args: dict[str, Any], responses: list[Any] | None = None
) -> tuple[list[httpx.Request], Any]:
    requests: list[httpx.Request] = []
    queue = list(responses or [])

    def handler(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        return httpx.Response(200, json=queue.pop(0) if queue else {"ok": True})

    async with httpx.AsyncClient(
        base_url=spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        runtime = KuratorRuntime(
            _manifest(spec, tool),
            spec,
            http_client=client,
            readonly=False,
            environ={"ITEMS_KEY": "k"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        try:
            result: Any = await runtime.call_tool(tool.name, args)
        except ToolInputValidationError as exc:
            result = exc
    return requests, result


async def test_missing_required_query_parameter_fails_before_http(spec: OpenAPISpecModel) -> None:
    requests, result = await _run(spec, _list_items_tool(), {"tenant": "t1"})
    assert requests == []
    assert isinstance(result, ToolInputValidationError)
    assert "status" in str(result) and "listItems" in str(result)


async def test_missing_required_header_fails_before_http(spec: OpenAPISpecModel) -> None:
    requests, result = await _run(spec, _list_items_tool(), {"status": "open"})
    assert requests == []
    assert isinstance(result, ToolInputValidationError)
    assert "X-Tenant" in str(result)


async def test_optional_parameter_is_omitted_and_auth_satisfies_required(
    spec: OpenAPISpecModel,
) -> None:
    requests, result = await _run(spec, _list_items_tool(), {"status": "open", "tenant": "t1"})
    assert not isinstance(result, ToolInputValidationError), result
    assert len(requests) == 1
    assert requests[0].url.params.get("status") == "open"
    assert "limit" not in requests[0].url.params  # optional + missing -> omitted, no null
    assert requests[0].url.params.get("api_key") == "k"  # required, provided by auth
    assert requests[0].headers["x-tenant"] == "t1"


async def test_missing_required_body_property_fails_before_http(spec: OpenAPISpecModel) -> None:
    tool = ToolSpec(
        name="create_order",
        description="Create order",
        inputs={"sku": ToolInputSpec(type="string"), "qty": ToolInputSpec(type="integer")},
        steps=[ToolStep(call="createOrder", map={"sku": "$.sku", "qty": "$.qty"})],
        readonly=False,
    )
    requests, result = await _run(spec, tool, {"sku": "A1"})
    assert requests == []
    assert isinstance(result, ToolInputValidationError)
    assert "qty" in str(result)


async def test_missing_alias_field_in_chain_stops_before_next_request(
    spec: OpenAPISpecModel,
) -> None:
    tool = ToolSpec(
        name="items_then_order",
        description="Chain",
        inputs={"status": ToolInputSpec(type="string", required=True)},
        steps=[
            ToolStep(
                call="listItems",
                map={"status": "$.status", "X-Tenant": "acme"},
                save_as="items",
            ),
            ToolStep(call="createOrder", map={"sku": "$items.first_sku", "qty": 1}),
        ],
        readonly=False,
    )
    # First response has no `first_sku`: the second (mutating) request must not be sent.
    requests, result = await _run(spec, tool, {"status": "open"}, responses=[{"items": []}])
    assert len(requests) == 1
    assert isinstance(result, ToolInputValidationError)
    assert "sku" in str(result) and "$items.first_sku" in str(result)


def test_validator_warns_when_required_parameter_is_not_mapped(spec: OpenAPISpecModel) -> None:
    tool = ToolSpec(
        name="list_items",
        description="List items",
        inputs={"status": ToolInputSpec(type="string", required=True)},
        steps=[ToolStep(call="listItems", map={"status": "$.status"})],
        readonly=True,
    )
    result = validate_manifest(_manifest(spec, tool), spec, strict=True)
    messages = [w.message for w in result.warnings]
    assert any("X-Tenant" in m for m in messages), messages
    assert not any("api_key" in m for m in messages), "auth-provided parameter is not a gap"
