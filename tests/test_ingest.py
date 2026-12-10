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
    parse_spec_text,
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

    import httpcore

    from kurator.ingest import fetch_remote_spec_text, validate_remote_url
    from kurator.security import SSRFGuardedSyncBackend

    for blocked in (
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/openapi.yaml",
        "http://10.0.0.5/openapi.yaml",
        "http://100.64.0.1/openapi.yaml",
        "http://100.100.100.200/latest/meta-data/",
        "http://[::1]/openapi.yaml",
        "http://[::ffff:127.0.0.1]/openapi.yaml",
        "http://[::ffff:100.64.0.1]/openapi.yaml",
        "http://[64:ff9b::169.254.169.254]/openapi.yaml",
        "http://224.0.0.1/openapi.yaml",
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

    # Verify httpcore backend signature parity BEFORE monkeypatching SyncBackend.connect_tcp
    import inspect

    assert list(inspect.signature(SSRFGuardedSyncBackend.connect_tcp).parameters) == list(
        inspect.signature(httpcore.SyncBackend.connect_tcp).parameters
    )

    # Simulated DNS rebinding TOCTOU: initial validate_remote_url sees public IP,
    # then attacker DNS flips to 127.0.0.1 right at TCP connect -> backend blocks without connecting
    backend = SSRFGuardedSyncBackend(error_cls=SpecParseError)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))],
    )
    tcp_called = False

    def fail_if_tcp(*_args: object, **_kwargs: object) -> object:
        nonlocal tcp_called
        tcp_called = True
        raise AssertionError("connect_tcp reached socket layer despite rebinding")

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", fail_if_tcp)
    with pytest.raises(SpecParseError, match="non-public address"):
        backend.connect_tcp("rebind.example.com", 443)
    assert tcp_called is False

    def redirect_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/secret"})
        if request.url.path == "/redirect305":
            return httpx.Response(305, text="Use Proxy")
        if request.url.path == "/secret-err":
            return httpx.Response(500, text="upstream failed")
        if request.url.path == "/huge":
            return httpx.Response(200, text="x" * 2048)
        return httpx.Response(200, text="openapi: '3.1.0'")

    client = httpx.Client(transport=httpx.MockTransport(redirect_handler))
    with pytest.raises(SpecParseError, match="Blocked remote URL"):
        fetch_remote_spec_text("https://93.184.216.34/redirect", http_client=client)

    with pytest.raises(ExternalServiceError, match="Unsupported HTTP redirect status"):
        fetch_remote_spec_text("https://93.184.216.34/redirect305", http_client=client)

    with pytest.raises(ExternalServiceError) as err_tok:
        fetch_remote_spec_text(
            "https://user:toppass@93.184.216.34/secret-err?token=topsecret99",
            http_client=client,
        )
    assert "toppass" not in str(err_tok.value)
    assert "topsecret99" not in str(err_tok.value)

    with pytest.raises(SpecParseError, match="exceeds maximum size"):
        fetch_remote_spec_text("https://93.184.216.34/huge", http_client=client, max_bytes=512)

    # Verify IP pinning + TLS SNI preservation on public resolution
    pinned_connect_hosts: list[str] = []

    class FakePublicStream(httpcore.NetworkStream):
        def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
            return b"HTTP/1.1 200 OK\r\nContent-Length: 16\r\n\r\nopenapi: '3.1.0'"

        def write(self, buffer: bytes, timeout: float | None = None) -> None:
            pass

        def close(self) -> None:
            pass

        def start_tls(
            self,
            ssl_context: object,
            server_hostname: str | None = None,
            timeout: float | None = None,
        ) -> httpcore.NetworkStream:
            assert server_hostname == "public.example.com"
            return self

        def get_extra_info(self, info: str) -> object:
            return None

    def capture_public_tcp(
        self: object,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: object = None,
    ) -> httpcore.NetworkStream:
        pinned_connect_hosts.append(host)
        return FakePublicStream()

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", capture_public_tcp)
    from kurator.security import create_ssrf_safe_sync_client

    with create_ssrf_safe_sync_client(error_cls=SpecParseError) as pinned_client:
        res_pinned = pinned_client.get("https://public.example.com/openapi.yaml")
        assert res_pinned.status_code == 200
    assert pinned_connect_hosts == ["93.184.216.34"]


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


def test_resolver_json_pointer_unescaping_list_index_and_allof_outer_overrides() -> None:
    from kurator.curate import curate_spec
    from kurator.ingest import build_raw_matched_manifest, parse_openapi

    doc = {
        "openapi": "3.1.0",
        "info": {"title": "Pointer Spec", "version": "1.0.0"},
        "components": {
            "schemas": {
                "a/b~c": {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}},
                "Extra": {"type": "object", "required": ["id", "name"], "properties": {"name": {"type": "string"}}},
                "Composed": {
                    "allOf": [
                        {"$ref": "#/components/schemas/a~1b~0c"},
                        {"$ref": "#/components/schemas/Extra"},
                    ],
                    "properties": {"extra": {"type": "boolean"}},
                    "required": ["extra"],
                },
            }
        },
        "x-list": [{"type": "string", "description": "from-list"}],
        "from_list": {"$ref": "#/x-list/0"},
        "merged": {"$ref": "#/components/schemas/Composed"},
    }
    resolved = resolve_refs(doc)
    assert resolved["from_list"]["description"] == "from-list"
    assert set(resolved["merged"]["required"]) == {"id", "name", "extra"}
    assert "extra" in resolved["merged"]["properties"]

    with pytest.raises(SpecParseError, match="invalid list index"):
        resolve_refs({"x-list": [1], "bad": {"$ref": "#/x-list/9"}})

    with pytest.raises(SpecParseError, match="object"):
        resolve_refs(["not-a-dict"])  # type: ignore[arg-type]

    # Verify build_raw_matched_manifest scopes strictly to curated operations
    spec = parse_openapi("examples/github-dev/openapi.yaml")
    manifest, _ = curate_spec(spec, max_tools=5, min_tools=4, offline=True)
    matched = build_raw_matched_manifest(spec, manifest)
    referenced = manifest.referenced_operation_ids()
    assert len(matched.tools) == len(referenced)
    assert set(matched.referenced_operation_ids()) == referenced
    assert set(matched.excluded) == spec.operation_ids - referenced


def test_ingest_rejects_small_configured_parse_and_resolution_budgets(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import kurator.ingest.loader as loader
    import kurator.ingest.resolver as resolver

    monkeypatch.setattr(loader, "MAX_SPEC_BYTES", 32)
    with pytest.raises(SpecParseError, match="maximum input size"):
        parse_spec_text('{"openapi":"3.1.0","info":{"title":"A longer sample title"}}')

    spec_path = tmp_path / "large-openapi.yaml"
    spec_path.write_text("openapi: '3.1.0'\n" + "# ordinary comment\n" * 8, encoding="utf-8")
    with pytest.raises(SpecParseError, match="maximum input size"):
        load_raw_spec(spec_path)

    monkeypatch.setattr(loader, "MAX_SPEC_BYTES", 1024)
    monkeypatch.setattr(loader, "MAX_SPEC_ALIASES", 1)
    with pytest.raises(SpecParseError, match="maximum YAML alias count"):
        parse_spec_text("base: &base {type: string}\na: *base\nb: *base\n")

    monkeypatch.setattr(loader, "MAX_SPEC_ALIASES", 256)
    monkeypatch.setattr(loader, "MAX_SPEC_CANONICAL_BYTES", 60)
    with pytest.raises(SpecParseError, match="maximum expanded parse work"):
        parse_spec_text("base: &base abcdefghij\nfirst: *base\nsecond: *base\n")

    monkeypatch.setattr(loader, "MAX_SPEC_CANONICAL_BYTES", 32 * 1024 * 1024)
    monkeypatch.setattr(loader, "MAX_SPEC_MERGE_PAIRS", 1)
    with pytest.raises(SpecParseError, match="maximum YAML merge expansion"):
        parse_spec_text("base: &base {a: one, b: two}\nmerged: {<<: *base}\n")

    monkeypatch.setattr(resolver, "MAX_RESOLUTION_NODES", 35)
    shared_schema = {
        "type": "object",
        "properties": {
            "nested": {
                "type": "object",
                "properties": {"leaf": {"type": "string"}},
            }
        },
    }
    repeated_refs = {
        "defs": {"Shared": shared_schema},
        "first": {"$ref": "#/defs/Shared"},
        "second": {"$ref": "#/defs/Shared"},
        "third": {"$ref": "#/defs/Shared"},
    }
    with pytest.raises(SpecParseError, match="Resolved OpenAPI document exceeds maximum node count"):
        resolve_refs(repeated_refs)

