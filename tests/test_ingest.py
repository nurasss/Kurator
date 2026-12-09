"""Tests for OpenAPI 3.0/3.1 ingest, $ref resolution, URL loading, and raw mode."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from kurator.exceptions import ExternalServiceError, SpecParseError
from kurator.ingest import (
    build_raw_manifest,
    load_raw_spec,
    parse_openapi,
    resolve_refs,
)


def test_parse_openapi_31_and_quality_diagnostics(sample_spec_file: Path) -> None:
    spec = parse_openapi(sample_spec_file)
    assert spec.title == "Orders Demo API"
    assert spec.openapi_version == "3.1.0"
    assert spec.base_url == "https://api.orders.test/v1"
    assert spec.spec_hash.startswith("sha256:")
    assert len(spec.operations) == 8
    # /healthz lacked operationId and summary/description
    health = spec.get_operation("getHealthz")
    assert health is not None
    assert health.auto_generated_id is True
    assert len(spec.quality.missing_operation_ids) == 1
    assert len(spec.quality.missing_descriptions) == 1
    assert spec.quality.mutating_operations == 4
    assert spec.quality.readonly_operations == 4


def test_parse_openapi_30_json_and_allof(tmp_path: Path) -> None:
    doc = {
        "openapi": "3.0.3",
        "info": {"title": "JSON Spec", "version": "0.2.0"},
        "components": {
            "schemas": {
                "Base": {"type": "object", "properties": {"id": {"type": "string"}}},
                "Child": {
                    "allOf": [
                        {"$ref": "#/components/schemas/Base"},
                        {"type": "object", "properties": {"name": {"type": "string"}}},
                    ]
                },
            }
        },
        "paths": {
            "/items": {
                "get": {
                    "operationId": "listItems",
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Child"}
                                }
                            },
                        }
                    },
                }
            }
        },
    }
    json_path = tmp_path / "openapi.json"
    json_path.write_text(json.dumps(doc), encoding="utf-8")

    spec = parse_openapi(json_path)
    assert spec.openapi_version == "3.0.3"
    assert spec.base_url == "https://api.example.com"  # default when servers absent
    op = spec.get_operation("listItems")
    assert op is not None
    assert op.response_schema is not None
    assert set(op.response_schema["properties"].keys()) == {"id", "name"}


def test_resolve_refs_handles_cycles_and_dangling_ref() -> None:
    cyclic_doc = {
        "components": {
            "schemas": {
                "Node": {
                    "type": "object",
                    "properties": {"next": {"$ref": "#/components/schemas/Node"}},
                },
                "Tagged": {"type": "string", "description": "Original"},
            }
        },
        "root": {"$ref": "#/components/schemas/Node"},
        "overridden": {"$ref": "#/components/schemas/Tagged", "description": "Sibling override"},
        "items": [{"$ref": "#/components/schemas/Tagged"}],
    }
    resolved = resolve_refs(cyclic_doc)
    assert resolved["root"]["properties"]["next"]["type"] == "object"
    assert "Recursive reference" in resolved["root"]["properties"]["next"]["description"]
    assert resolved["overridden"]["description"] == "Sibling override"
    assert resolved["items"][0]["type"] == "string"

    with pytest.raises(SpecParseError, match="Dangling"):
        resolve_refs({"x": {"$ref": "#/components/schemas/Missing"}})

    with pytest.raises(SpecParseError, match="non-local"):
        resolve_refs({"x": {"$ref": "https://other.test/schema.json"}})


def test_reject_swagger_2_and_empty_spec(tmp_path: Path) -> None:
    sw2 = tmp_path / "swagger.yaml"
    sw2.write_text("swagger: '2.0'\ninfo:\n  title: Legacy\n  version: '1'\npaths: {}\n")
    with pytest.raises(SpecParseError, match="Swagger"):
        parse_openapi(sw2)

    empty = tmp_path / "empty.yaml"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(SpecParseError):
        parse_openapi(empty)


def test_load_raw_spec_from_url_and_network_error(sample_spec_file: Path) -> None:
    yaml_text = sample_spec_file.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/openapi.yaml":
            return httpx.Response(200, text=yaml_text)
        return httpx.Response(503, text="unavailable")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    doc, spec_hash, source = load_raw_spec("https://93.184.216.34/openapi.yaml", http_client=client)
    assert doc["info"]["title"] == "Orders Demo API"
    assert spec_hash.startswith("sha256:")
    assert source == "https://93.184.216.34/openapi.yaml"

    with pytest.raises(ExternalServiceError) as exc_info:
        load_raw_spec("https://93.184.216.34/missing.yaml", http_client=client)
    assert exc_info.value.exit_code == 2


def test_ssrf_blocks_private_loopback_link_local_redirects_and_oversized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket

    from kurator.ingest import fetch_remote_spec_text, validate_remote_url

    for blocked in (
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/openapi.yaml",
        "http://10.0.0.5/openapi.yaml",
        "http://[::1]/openapi.yaml",
        "http://[::ffff:127.0.0.1]/openapi.yaml",
        "file:///etc/passwd",
        "ftp://93.184.216.34/spec.yaml",
    ):
        with pytest.raises(SpecParseError):
            validate_remote_url(blocked)

    # DNS resolving to internal IP is blocked; DNS resolving to public IP passes
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.20.30.40", port))],
    )
    with pytest.raises(SpecParseError, match="non-public address"):
        validate_remote_url("https://internal.corp.example/openapi.yaml")

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    assert validate_remote_url("https://public.example.com/openapi.yaml") == "https://public.example.com/openapi.yaml"

    def redirect_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/secret"})
        if request.url.path == "/huge":
            return httpx.Response(200, text="x" * 2048)
        return httpx.Response(200, text="openapi: '3.1.0'")

    client = httpx.Client(transport=httpx.MockTransport(redirect_handler))
    with pytest.raises(SpecParseError, match="Blocked remote URL"):
        fetch_remote_spec_text("https://93.184.216.34/redirect", http_client=client)

    with pytest.raises(SpecParseError, match="exceeds maximum size"):
        fetch_remote_spec_text("https://93.184.216.34/huge", http_client=client, max_bytes=512)


def test_build_raw_manifest_one_tool_per_operation(sample_spec_file: Path) -> None:
    spec = parse_openapi(sample_spec_file)
    raw = build_raw_manifest(spec)
    assert len(raw.tools) == len(spec.operations)
    assert raw.excluded == []
    by_name = {t.name: t for t in raw.tools}
    assert by_name["listOrders"].readonly is True
    assert by_name["createOrder"].readonly is False
    assert by_name["deleteOrder"].readonly is False
    assert "customer_id" in by_name["listOrders"].inputs
