"""B-04 / B-08: Studio sync applies the user's spec; exports honour the chosen manifest path."""

from __future__ import annotations

import json
import shlex
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from kurator.cli import app
from kurator.web import create_web_app
from kurator.web.service import generate_export_configs

SPEC_V1 = """
openapi: 3.0.3
info: {title: Custom Pets, version: '1'}
servers: [{url: 'https://api.pets.test/v1'}]
paths:
  /pets:
    get:
      operationId: listPets
      summary: List pets
      responses: {'200': {description: ok}}
"""
SPEC_V2 = SPEC_V1 + """
  /pets/{petId}:
    get:
      operationId: getPet
      summary: Get one pet
      parameters:
        - {name: petId, in: path, required: true, schema: {type: string}}
      responses: {'200': {description: ok}}
"""


def _client() -> TestClient:
    return TestClient(create_web_app(), base_url="http://127.0.0.1:8000")


def test_export_project_can_be_validated_from_another_directory(tmp_path: Path) -> None:
    client = _client()
    manifest = client.post(
        "/api/v1/curate", json={"spec_content": SPEC_V1, "source_name": "pasted-api.yaml"}
    ).json()["manifest_yaml"]
    payload = {"manifest_yaml": manifest, "spec_content": SPEC_V1}
    response = client.post("/api/v1/export/project", json=payload)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["cache-control"] == "no-store"
    with ZipFile(BytesIO(response.content)) as archive:
        assert sorted(archive.namelist()) == ["openapi.yaml", "tools.yaml"]
        assert archive.read("openapi.yaml").decode() == SPEC_V1
        assert yaml.safe_load(archive.read("tools.yaml"))["source"]["spec"] == "./openapi.yaml"
        archive.extractall(tmp_path)
    result = CliRunner().invoke(app, ["validate", "-m", str(tmp_path / "tools.yaml"), "--strict"])
    assert result.exit_code == 0, result.output

    stale = client.post("/api/v1/export/project", json={**payload, "spec_content": SPEC_V2})
    assert stale.status_code == 400
    assert stale.json()["error_type"] == "validation"


def test_custom_v1_to_v2_sync_returns_and_persists_the_users_new_spec() -> None:
    client = _client()
    curated = client.post(
        "/api/v1/curate",
        json={"spec_content": SPEC_V1, "source_name": "pets", "max_tools": 5, "mode": "heuristic"},
    ).json()
    manifest_yaml = curated["manifest_yaml"]

    res = client.post(
        "/api/v1/sync",
        json={
            "old_spec_content": SPEC_V1,
            "new_spec_content": SPEC_V2,
            "manifest_yaml": manifest_yaml,
            "apply": True,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()

    # The response carries everything the UI needs to adopt the *new* spec.
    assert body["spec_hash"] == body["diff"]["new_hash"] != body["diff"]["old_hash"]
    assert "getPet" in {op["operation_id"] for op in body["parsed_spec"]["operations"]}
    assert yaml.safe_load(body["manifest_yaml"])["source"]["spec_hash"] == body["spec_hash"]

    # Re-validation against the NEW spec (strict) passes; against the OLD spec it must not.
    ok = client.post(
        "/api/v1/validate",
        json={"spec_content": SPEC_V2, "manifest_yaml": body["manifest_yaml"], "strict": True},
    ).json()
    assert ok["validation"]["valid"], ok["validation"]
    stale = client.post(
        "/api/v1/validate",
        json={"spec_content": SPEC_V1, "manifest_yaml": body["manifest_yaml"], "strict": True},
    ).json()
    assert not stale["validation"]["valid"]


def test_export_uses_chosen_manifest_path_in_every_command() -> None:
    manifest_yaml = yaml.safe_dump(
        {
            "version": 1,
            "source": {"spec": "openapi.yaml", "spec_hash": "sha256:x", "base_url": "https://a.test"},
            "auth": {"type": "none"},
            "tools": [],
            "excluded": [],
        }
    )
    path = "./my apis/team's $(id); tools.yaml"
    cfg = generate_export_configs(manifest_yaml, "pets", path, True, 8080)

    claude_args = json.loads(cfg["claude_desktop_json"])["mcpServers"]["pets"]["args"]
    assert claude_args[claude_args.index("--manifest") + 1] == path
    docker = shlex.split(cfg["docker_command"])
    assert docker[docker.index("--manifest") + 1] == "/work/my apis/team's $(id); tools.yaml"
    assert "/work/tools.yaml" not in cfg["docker_command"]


def test_export_docker_command_uses_local_image_not_unpublished_latest() -> None:
    manifest_yaml = yaml.safe_dump(
        {
            "version": 1,
            "source": {"spec": "openapi.yaml", "spec_hash": "sha256:x", "base_url": "https://a.test"},
            "auth": {"type": "none"},
            "tools": [],
            "excluded": [],
        }
    )
    cfg = generate_export_configs(manifest_yaml, "pets", "./tools.yaml", True, 8080)
    cmd = cfg["docker_command"]
    assert "ghcr.io" not in cmd and ":latest" not in cmd
    assert "docker build -t kurator:local ." in cmd
    run_lines = [ln for ln in cmd.splitlines() if ln.startswith("docker run")]
    assert len(run_lines) == 1 and " kurator:local " in run_lines[0]
    assert "no image is published yet" in cmd.lower()
