"""Standalone project, private catalog, OAuth and scoped GET cache."""

from __future__ import annotations

import asyncio
import json
import tomllib
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from typer.testing import CliRunner

from kurator.ecosystem import Bundle, ClientCredentials, Metrics, app, project_runtime
from kurator.ecosystem import runtime as host
from kurator.exceptions import ExternalServiceError, ValidationError
from kurator.ingest import build_raw_manifest, parse_openapi
from kurator.manifest import AuthConfig, save_manifest

runner = CliRunner()


@pytest.fixture
def local(sample_spec_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for key in ("KURATOR_CACHE_TTL", "KURATOR_OAUTH_TOKEN_URL"):
        monkeypatch.delenv(key, raising=False)
    manifest = build_raw_manifest(parse_openapi(sample_spec_file))
    return save_manifest(manifest, tmp_path / "tools.yaml")


def test_generate(local: Path, tmp_path: Path) -> None:
    path = tmp_path / "project"
    args = ["generate", str(path), "--name", "orders-mcp", "-m", str(local)]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert runner.invoke(app, args).exit_code == 1
    packaged = path / "src/orders_mcp_server"
    assert Bundle.read(packaged / "tools.yaml", confined=True).spec.title == "Orders Demo API"
    source = (packaged / "__init__.py").read_text()
    compile(source, "__init__.py", "exec")
    project = tomllib.loads((path / "pyproject.toml").read_text())
    assert project["project"]["scripts"]["orders-mcp"] == "orders_mcp_server:main"
    assert "USER kurator" in (path / "Dockerfile").read_text()
    assert "orders-mcp" in json.loads((path / "claude.json").read_text())["mcpServers"]
    assert "orders-mcp" in json.loads((path / "vscode.json").read_text())["servers"]
    assert "orders-mcp" in tomllib.loads((path / "codex.toml").read_text())["mcp_servers"]
    assert runner.invoke(app, ["config", "../invalid"]).exit_code == 1


def test_catalog(local: Path, tmp_path: Path) -> None:
    root = ["--root", str(tmp_path / "catalog")]
    result = runner.invoke(app, ["catalog", "add", "orders", *root, "-m", str(local)])
    assert result.exit_code == 0, result.output
    search = runner.invoke(app, ["catalog", "search", "orders", *root])
    assert json.loads(search.stdout)[0]["name"] == "orders"
    assert json.loads(runner.invoke(app, ["catalog", "search", "zzzzz", *root]).stdout) == []
    assert json.loads(runner.invoke(app, ["catalog", "search", "github-dev"]).stdout)
    out = tmp_path / "copy"
    result = runner.invoke(app, ["catalog", "export", "orders", str(out), *root])
    assert result.exit_code == 0, result.output
    assert Bundle.read(out / "tools.yaml", confined=True).manifest == Bundle.read(local).manifest
    assert runner.invoke(app, ["catalog", "export", "../x", str(out), *root]).exit_code == 1


def fake_network(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> None:
    def factory(**kwargs: object) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(host, "create_ssrf_safe_async_client", factory)


async def test_oauth_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["authorization"].startswith("Basic ")
        assert request.headers["accept-encoding"] == "identity"
        assert parse_qs(request.content.decode()) == {
            "grant_type": ["client_credentials"],
            "scope": ["orders:read"],
        }
        return httpx.Response(
            200,
            json={
                "token_type": "Bearer",
                "access_token": f"test-{len(requests)}",
                "expires_in": 60,
            },
        )

    fake_network(monkeypatch, handler)
    provider = ClientCredentials("https://id.example/token", "client", "secret", "orders:read")
    assert await asyncio.gather(provider.token(), provider.token()) == ["test-1", "test-1"]
    provider._refresh_at = 0
    assert await provider.token() == "test-2"
    assert len(requests) == 2


async def test_oauth_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError):
        ClientCredentials("http://id.example/token", "client", "secret")
    fake_network(monkeypatch, lambda request: httpx.Response(401, text="secret"))
    with pytest.raises(ExternalServiceError) as error:
        await ClientCredentials("https://id.example/token", "client", "secret").token()
    assert "secret" not in str(error.value)


@pytest.mark.parametrize(
    ("ttl", "cache_control", "hits"),
    [("0", "", "0"), ("60", "no-store", "0"), ("60", "max-age=30", "1")],
)
async def test_read_cache(
    local: Path, monkeypatch: pytest.MonkeyPatch, ttl: str, cache_control: str, hits: str
) -> None:
    monkeypatch.setenv("KURATOR_CACHE_TTL", ttl)
    monkeypatch.setenv("TEST_TOKEN", "token-one")
    bundle = Bundle.read(local)
    bundle.manifest.auth = AuthConfig(type="bearer", env="TEST_TOKEN")
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers["authorization"])
        return httpx.Response(200, headers={"cache-control": cache_control}, json={"items": []})

    fake_network(monkeypatch, handler)
    metrics = Metrics()
    async with project_runtime(bundle, metrics) as runtime:
        name = next(t.name for t in runtime.list_tools() if t.steps[0].call == "listOrders")
        await runtime.call_tool(name)
        await runtime.call_tool(name)
        monkeypatch.setenv("TEST_TOKEN", "token-two")
        await runtime.call_tool(name)
        await runtime.call_tool(name, {"customer_id": "42"})
        assert runtime.call_count == 4
    assert metrics.requests == 4
    assert metrics.cache_hits == int(hits)
    assert metrics.upstream_requests == len(calls) == 4 - int(hits)
    assert calls[-2:] == ["Bearer token-two", "Bearer token-two"]


async def test_oauth_runtime(local: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bundle = Bundle.read(local)
    monkeypatch.setenv("KURATOR_OAUTH_TOKEN_URL", "https://id.example/token")
    monkeypatch.setenv("KURATOR_OAUTH_CLIENT_ID", "client")
    monkeypatch.setenv("KURATOR_OAUTH_CLIENT_SECRET", "secret")
    monkeypatch.setenv("KURATOR_OAUTH_API_BASE", bundle.manifest.source.base_url)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "id.example":
            return httpx.Response(
                200, json={"token_type": "Bearer", "access_token": "issued-token"}
            )
        assert request.headers["authorization"] == "Bearer issued-token"
        return httpx.Response(200, json={"items": ["issued-token"]})

    fake_network(monkeypatch, handler)
    async with project_runtime(bundle, Metrics()) as runtime:
        name = next(t.name for t in runtime.list_tools() if t.steps[0].call == "listOrders")
        result = await runtime.call_tool(name)
        assert "issued-token" not in str(result)
