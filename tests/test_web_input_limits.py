"""Tests for bounded Studio request bodies and safe generated commands."""

from __future__ import annotations

import json
import shlex
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from kurator import __version__
from kurator.exceptions import KuratorError
from kurator.ingest import MAX_REMOTE_SPEC_BYTES
from kurator.web import create_web_app
from kurator.web.body_limit import MAX_STUDIO_REQUEST_BYTES, StudioRequestBodyLimitMiddleware
from kurator.web.service import generate_export_configs


@pytest.mark.asyncio
async def test_body_limit_rejects_chunked_body_without_content_length() -> None:
    body_messages = iter(
        [
            {"type": "http.request", "body": b"12345", "more_body": True},
            {"type": "http.request", "body": b"6789", "more_body": False},
        ]
    )
    received = 0
    downstream_called = False
    responses: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        nonlocal received
        received += 1
        return next(body_messages)

    async def downstream(scope: Any, _receive: Any, _send: Any) -> None:
        nonlocal downstream_called
        downstream_called = True

    async def send(message: dict[str, Any]) -> None:
        responses.append(message)

    middleware = StudioRequestBodyLimitMiddleware(downstream, max_bytes=8)
    await middleware(
        {"type": "http", "path": "/api/v1/curate", "method": "POST", "headers": []},
        receive,
        send,
    )

    assert received == 2
    assert downstream_called is False
    assert responses[0]["status"] == 413
    assert json.loads(responses[1]["body"])["detail"] == (
        "Request body exceeds maximum size of 8 bytes."
    )


@pytest.mark.asyncio
async def test_body_limit_rejects_oversized_content_length_without_reading_body() -> None:
    downstream_called = False
    responses: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        raise AssertionError("Oversized declared body should be rejected before reading.")

    async def downstream(scope: Any, _receive: Any, _send: Any) -> None:
        nonlocal downstream_called
        downstream_called = True

    async def send(message: dict[str, Any]) -> None:
        responses.append(message)

    middleware = StudioRequestBodyLimitMiddleware(downstream, max_bytes=8)
    await middleware(
        {
            "type": "http",
            "path": "/api/v1/validate",
            "method": "POST",
            "headers": [(b"content-length", b"9")],
        },
        receive,
        send,
    )

    assert downstream_called is False
    assert responses[0]["status"] == 413


@pytest.mark.asyncio
async def test_body_limit_replays_an_in_limit_request_unchanged() -> None:
    body_messages = iter(
        [
            {"type": "http.request", "body": b"abc", "more_body": True},
            {"type": "http.request", "body": b"def", "more_body": False},
            {"type": "http.disconnect"},
        ]
    )
    seen = bytearray()
    responses: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return next(body_messages)

    async def downstream(scope: Any, replay_receive: Any, send: Any) -> None:
        while True:
            message = await replay_receive()
            if message["type"] == "http.disconnect":
                break
            seen.extend(message.get("body", b""))

    async def send(message: dict[str, Any]) -> None:
        responses.append(message)

    middleware = StudioRequestBodyLimitMiddleware(downstream, max_bytes=8)
    await middleware(
        {"type": "http", "path": "/api/v1/ingest", "method": "POST", "headers": []},
        receive,
        send,
    )

    assert bytes(seen) == b"abcdef"
    assert responses == []


def test_studio_request_limit_keeps_existing_upload_size_available() -> None:
    assert MAX_STUDIO_REQUEST_BYTES > MAX_REMOTE_SPEC_BYTES
    assert MAX_STUDIO_REQUEST_BYTES - MAX_REMOTE_SPEC_BYTES == 64 * 1024


def test_oversized_studio_body_is_rejected_before_fastapi_parsing() -> None:
    client = TestClient(create_web_app(), base_url="http://127.0.0.1:8000")
    response = client.post(
        "/api/v1/ingest",
        content=b" " * (MAX_STUDIO_REQUEST_BYTES + 1),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 413
    assert f"{MAX_STUDIO_REQUEST_BYTES} bytes" in response.json()["detail"]


def test_export_commands_keep_untrusted_manifest_path_as_one_argument() -> None:
    manifest_yaml = yaml.safe_dump(
        {
            "version": 1,
            "source": {
                "spec": "openapi.yaml",
                "spec_hash": "sha256:example",
                "base_url": "https://example.test",
            },
            "auth": {"type": "none"},
            "tools": [],
        },
        sort_keys=False,
    )
    manifest_path = "./manifest files/team's tools.yaml"

    configs = generate_export_configs(
        manifest_yaml,
        server_slug="team tools",
        manifest_path=manifest_path,
        readonly=True,
        port=8080,
    )

    for key in ("cli_serve_stdio", "cli_serve_http"):
        args = shlex.split(configs[key])
        assert args[args.index("--manifest") + 1] == manifest_path

    workflow = yaml.safe_load(configs["github_actions_yaml"])
    assert workflow["on"] == ["push", "pull_request"]
    steps = workflow["jobs"]["kurator-check"]["steps"]
    run_steps = [step["run"] for step in steps if "run" in step]
    assert len(run_steps) == 2
    for command in run_steps:
        args = shlex.split(command)
        assert args[:4] == [
            "uvx",
            "--from",
            f"./.github/kurator/kurator_mcp-{__version__}-py3-none-any.whl",
            "kurator",
        ]
        assert args[args.index("--manifest") + 1] == manifest_path

    assert "team-tools" in json.loads(configs["claude_desktop_json"])["mcpServers"]


def test_export_does_not_interpolate_invalid_manifest_env_name_into_shell() -> None:
    manifest_yaml = yaml.safe_dump(
        {
            "version": 1,
            "source": {
                "spec": "openapi.yaml",
                "spec_hash": "sha256:example",
                "base_url": "https://example.test",
            },
            "auth": {"type": "bearer", "env": "TOKEN WITH SPACES"},
            "tools": [],
        },
        sort_keys=False,
    )

    configs = generate_export_configs(
        manifest_yaml,
        server_slug="safe-name",
        manifest_path="./tools.yaml",
        readonly=True,
        port=8080,
    )

    assert "TOKEN WITH SPACES" not in configs["docker_command"]
    assert "TOKEN WITH SPACES" not in configs["claude_desktop_json"]
    assert "TOKEN WITH SPACES" not in configs["cursor_mcp_json"]
    json.loads(configs["claude_desktop_json"])
    json.loads(configs["cursor_mcp_json"])


def test_export_rejects_github_actions_expression_in_manifest_path() -> None:
    manifest_yaml = yaml.safe_dump(
        {
            "version": 1,
            "source": {
                "spec": "openapi.yaml",
                "spec_hash": "sha256:example",
                "base_url": "https://example.test",
            },
            "auth": {"type": "none"},
            "tools": [],
        },
        sort_keys=False,
    )

    with pytest.raises(KuratorError, match="GitHub Actions expression"):
        generate_export_configs(
            manifest_yaml,
            server_slug="safe-name",
            manifest_path="./manifests/$" + "{{ github.actor }}.yaml",
            readonly=True,
            port=8080,
        )
