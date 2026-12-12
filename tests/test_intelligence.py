"""Behavior checks for optional semantic curation."""

from __future__ import annotations

import httpx
import pytest

from kurator.curate.intelligence import enhance_manifest, filter_out_of_scope, group_operations
from kurator.ingest.models import OpenAPISpecModel, OperationSpec, ParameterLocation, ParameterSpec
from kurator.ingest.raw import build_raw_manifest
from kurator.manifest.validator import validate_manifest
from kurator.runtime.executor import KuratorRuntime


def _spec() -> OpenAPISpecModel:
    return OpenAPISpecModel(
        title="Inventory",
        openapi_version="3.0.3",
        operations=[
            OperationSpec(
                operation_id="getParcel",
                method="GET",
                path="/parcels/{parcel}",
                parameters=[
                    ParameterSpec(
                        name="parcel",
                        location=ParameterLocation.PATH,
                        required=True,
                        schema_def={"type": "string"},
                    )
                ],
                response_schema={
                    "type": "object",
                    "properties": {"warehouseId": {"type": "integer"}},
                },
            ),
            OperationSpec(
                operation_id="getWarehouse",
                method="GET",
                path="/warehouses/{warehouse_id}",
                parameters=[
                    ParameterSpec(
                        name="warehouse_id",
                        location=ParameterLocation.PATH,
                        required=True,
                        schema_def={"type": "integer"},
                    )
                ],
                response_schema={"type": "object", "properties": {"address": {"type": "string"}}},
            ),
        ],
    )


async def test_chain_runs_with_field_from_first_response() -> None:
    spec = _spec()
    original = build_raw_manifest(spec)
    enhanced = enhance_manifest(spec, original, max_tools=3)
    assert validate_manifest(enhanced, spec, strict=True).valid
    assert len(enhanced.tools) == 3
    assert original == build_raw_manifest(spec)
    assert enhance_manifest(spec, enhanced, max_tools=4) == enhanced
    chain = enhanced.tools[-1]
    assert list(chain.inputs) == ["parcel"]
    assert chain.steps[1].map == {"warehouse_id": "$source.warehouseId"}
    paths = []

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(
            200, json={"warehouseId": 42} if len(paths) == 1 else {"address": "west"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        runtime = KuratorRuntime(enhanced, spec, readonly=True, http_client=client)
        await runtime.call_tool(chain.name, {"parcel": "P7"})
    assert paths == ["/parcels/P7", "/warehouses/42"]


@pytest.mark.parametrize(
    "reason",
    [
        "full",
        "manual",
        "mutating",
        "deprecated",
        "policy",
        "hidden",
        "optional",
        "header",
        "type",
        "ambiguous",
        "array",
        "unknown",
        "collision",
        "readonly",
    ],
)
def test_no_chain_for_unsafe_or_unproven_link(reason: str) -> None:
    spec = _spec()
    parent, child = spec.operations
    param = child.parameters[0]
    if reason == "mutating":
        child.method = "POST"
    elif reason == "deprecated":
        parent.deprecated = True
    elif reason == "policy":
        child.tags = ["admin"]
    elif reason == "optional":
        param.required = False
        child.path = "/warehouses"
        param.location = ParameterLocation.QUERY
    elif reason == "header":
        param.location = ParameterLocation.HEADER
        child.path = "/warehouses"
    elif reason == "type":
        param.schema_def = {"type": "string"}
    elif reason == "ambiguous":
        parent.response_schema = {
            "properties": {"warehouse_id": {"type": "integer"}, "warehouseId": {"type": "integer"}}
        }
    elif reason == "array":
        parent.response_schema = {"type": "array", "items": parent.response_schema}
    elif reason == "unknown":
        parent.response_schema = {"properties": {"id": {"type": "integer"}}}
    elif reason == "collision":
        child.parameters.append(ParameterSpec(name="parcel", location=ParameterLocation.QUERY))
    manifest = build_raw_manifest(spec)
    if reason == "manual":
        manifest.tools[0].manual = True
    elif reason == "hidden":
        manifest.excluded.append(manifest.tools.pop().steps[0].call)
    elif reason == "readonly":
        manifest.tools[0].readonly = False
    assert enhance_manifest(spec, manifest, max_tools=2 if reason == "full" else 3) == manifest


def test_domain_groups_are_stable_and_keep_schema_evidence() -> None:
    spec = _spec()
    spec.operations.extend(
        [
            OperationSpec(
                operation_id="getInvoice", method="GET", path="/billing", tags=["Accounting"]
            ),
            OperationSpec(
                operation_id="listDebts", method="GET", path="/debts", tags=["Accounting"]
            ),
            OperationSpec(
                operation_id="inspect",
                method="GET",
                path="/check",
                response_schema={"properties": {"warehouseId": {}, "warehouseLocation": {}}},
                summary="Warehouse",
            ),
        ]
    )
    groups = group_operations(spec)
    spec.operations.reverse()
    assert group_operations(spec) == groups
    ids = [{op.operation_id for op in group} for group in groups]
    assert {"getInvoice", "listDebts"} in ids
    assert {"getWarehouse", "inspect"} in ids
    assert {"getParcel"} in ids


def test_router_abstains_only_on_stronger_excluded_intent() -> None:
    spec = _spec()
    spec.operations.append(
        OperationSpec(operation_id="deleteParcel", method="DELETE", path="/parcels/{parcel}")
    )
    manifest = build_raw_manifest(spec)
    manifest.tools = manifest.tools[:1]
    manifest.excluded = ["deleteParcel", "getWarehouse"]
    for prompt in ["Remove the parcel", "Show warehouses", "deleteParcel"]:
        assert filter_out_of_scope(prompt, manifest.tools, spec, manifest) == []
    for prompt in ["Get a parcel", "Please show parcels", "parcel", ""]:
        assert filter_out_of_scope(prompt, manifest.tools, spec, manifest) == manifest.tools
    assert filter_out_of_scope("anything", [], spec, manifest) == []
