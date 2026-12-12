"""Integration tests for Kurator FastAPI Web Studio backend and SPA serving."""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kurator.web import create_web_app
from tests.conftest import SAMPLE_SPEC_YAML


def test_web_api_end_to_end() -> None:
    app = create_web_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    # 1. Health & Catalog
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_cat = client.get("/api/v1/catalog")
    assert r_cat.status_code == 200
    assert len(r_cat.json()["items"]) >= 4

    # 2. Examples & Example Detail
    r_ex = client.get("/api/v1/examples")
    assert r_ex.status_code == 200
    examples = r_ex.json()["examples"]
    slugs = [e["slug"] for e in examples]
    assert "github-dev" in slugs
    assert "kaspi-merchant-kz" in slugs
    assert "raw_matched" in examples[0]["eval_summary"]

    r_detail = client.get("/api/v1/examples/kaspi-merchant-kz")
    assert r_detail.status_code == 200
    detail = r_detail.json()
    assert detail["validation"]["valid"] is True
    locked = client.get("/api/v1/examples/kaspi-merchant-kz?readonly=true").json()
    assert locked["manifest_schema_tokens"] == detail["manifest_schema_tokens"]
    assert locked["eval_report"]["raw_metrics"]["tool_count"] == 16
    assert detail["eval_report"]["raw_metrics"]["tool_count"] == 24

    # 3. Ingest (JSON + Multipart upload)
    r_ing = client.post(
        "/api/v1/ingest",
        json={"content": SAMPLE_SPEC_YAML, "source_name": "orders.yaml"},
    )
    assert r_ing.status_code == 200
    assert len(r_ing.json()["parsed_spec"]["operations"]) == 8

    r_up = client.post(
        "/api/v1/ingest/upload",
        files={"file": ("orders.yaml", SAMPLE_SPEC_YAML.encode("utf-8"), "text/yaml")},
    )
    assert r_up.status_code == 200

    # 4. Curate (heuristic & raw) + Validate
    r_cur = client.post(
        "/api/v1/curate",
        json={"spec_content": SAMPLE_SPEC_YAML, "max_tools": 5, "mode": "heuristic"},
    )
    assert r_cur.status_code == 200
    manifest_yaml = r_cur.json()["manifest_yaml"]

    r_val = client.post(
        "/api/v1/validate",
        json={"spec_content": SAMPLE_SPEC_YAML, "manifest_yaml": manifest_yaml, "strict": True},
    )
    assert r_val.status_code == 200
    assert r_val.json()["validation"]["valid"] is True

    # 5. Playground call (normal + default readonly blocks mutation even without passing readonly field)
    r_pg = client.post(
        "/api/v1/playground/call",
        json={
            "spec_content": detail["spec_yaml"],
            "manifest_yaml": detail["manifest_yaml"],
            "tool_name": "get_order_context",
            "arguments": {"order_id": "ORD-KZ-90412"},
        },
    )
    assert r_pg.status_code == 200
    pg_data = r_pg.json()
    assert pg_data["result"]["ok"] is True
    assert len(pg_data["result"]["steps"]) == 2
    assert "kurator-demo-secret-token" not in str(pg_data)

    # Trigger readonly block on a mutating tool in github-dev by omitting readonly (defaults True!)
    gh_detail = client.get("/api/v1/examples/github-dev").json()
    mutating_tool = next(
        t["name"] for t in gh_detail["manifest"]["tools"] if t.get("readonly") is False
    )
    r_blocked = client.post(
        "/api/v1/playground/call",
        json={
            "spec_content": gh_detail["spec_yaml"],
            "manifest_yaml": gh_detail["manifest_yaml"],
            "tool_name": mutating_tool,
            "arguments": {"owner": "kurator-org", "repo": "mcp-gateway", "title": "Test"},
        },
    )
    assert r_blocked.status_code == 400
    assert "readonly" in r_blocked.json()["detail"].lower()

    # 6. Eval + Sync + Export Configs
    r_eval = client.post(
        "/api/v1/eval",
        json={
            "spec_content": SAMPLE_SPEC_YAML,
            "manifest_yaml": manifest_yaml,
            "tasks_count": 6,
            "runs": 1,
            "mode": "offline",
        },
    )
    assert r_eval.status_code == 200
    assert "markdown_report" in r_eval.json()
    assert "html_report" in r_eval.json()

    r_sync = client.post(
        "/api/v1/sync",
        json={
            "old_spec_content": detail["spec_yaml"],
            "new_spec_content": detail["spec_v2_yaml"],
            "manifest_yaml": detail["manifest_yaml"],
            "apply": True,
        },
    )
    assert r_sync.status_code == 200
    assert r_sync.json()["applied"] is True
    assert len(r_sync.json()["diff"]["added_operations"]) >= 1

    r_exp = client.post(
        "/api/v1/export/configs",
        json={
            "manifest_yaml": detail["manifest_yaml"],
            "server_slug": "kaspi-kz",
            "manifest_path": "./tools.yaml",
            "readonly": True,
            "port": 8080,
        },
    )
    assert r_exp.status_code == 200
    assert "claude_desktop_json" in r_exp.json()

    # 7. SPA Serving check if web/dist exists (including path traversal protection)
    if (Path.cwd() / "web" / "dist" / "index.html").is_file():
        assert client.get("/").status_code == 200
        assert client.get("/studio").status_code == 200
        assert client.get("/api/v1/nonexistent").status_code == 404
        r_trav = client.get("/%2e%2e/%2e%2e/pyproject.toml")
        assert "kurator-mcp" not in r_trav.text
        assert "[build-system]" not in r_trav.text

    # 8. SSRF protection on ingest URL (metadata endpoint -> 400)
    r_ssrf = client.post(
        "/api/v1/ingest",
        json={"url": "http://169.254.169.254/latest/meta-data/"},
    )
    assert r_ssrf.status_code == 400
    assert "Blocked remote URL" in r_ssrf.json()["detail"]

    # 9. LLM eval disabled by default -> 403
    r_llm_blocked = client.post(
        "/api/v1/eval",
        json={
            "spec_content": SAMPLE_SPEC_YAML,
            "manifest_yaml": manifest_yaml,
            "tasks_count": 5,
            "runs": 1,
            "mode": "llm",
        },
    )
    assert r_llm_blocked.status_code == 403


def test_studio_token_auth_and_host_origin_guards() -> None:
    app = create_web_app(studio_token="secret-studio-token-123")
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    # Health endpoint stays accessible without token on valid loopback host
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert r_health.json()["auth_required"] is True

    # DNS rebinding untrusted Host header rejected (421)
    r_bad_host = client.get("/api/v1/health", headers={"Host": "evil.attacker.com"})
    assert r_bad_host.status_code == 421

    # Untrusted Origin on /api/* rejected (403)
    r_bad_origin = client.get(
        "/api/v1/catalog",
        headers={
            "Authorization": "Bearer secret-studio-token-123",
            "Origin": "https://evil.attacker.com",
        },
    )
    assert r_bad_origin.status_code == 403

    # Other /api/v1/* endpoints require Authorization header
    r_unauth = client.get("/api/v1/examples")
    assert r_unauth.status_code == 401

    r_wrong = client.get("/api/v1/catalog", headers={"Authorization": "Bearer wrong"})
    assert r_wrong.status_code == 401

    r_ok = client.get(
        "/api/v1/catalog",
        headers={
            "Authorization": "Bearer secret-studio-token-123",
            "Origin": "http://127.0.0.1:8000",
        },
    )
    assert r_ok.status_code == 200


def test_hosted_studio_fails_closed_when_token_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("KURATOR_STUDIO_TOKEN", raising=False)
    app = create_web_app(
        require_studio_token=True,
        allowed_hosts=["kurator-mcp.vercel.app"],
    )
    client = TestClient(app, base_url="https://kurator-mcp.vercel.app")

    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["auth_required"] is True

    catalog = client.get("/api/v1/catalog")
    assert catalog.status_code == 503
    assert "KURATOR_STUDIO_TOKEN" in catalog.json()["detail"]


def test_hosted_studio_requires_configured_token_and_local_studio_stays_open() -> None:
    protected = TestClient(
        create_web_app(
            studio_token="hosted-studio-secret",
            require_studio_token=True,
            allowed_hosts=["kurator-mcp.vercel.app"],
        ),
        base_url="https://kurator-mcp.vercel.app",
    )
    assert protected.get("/api/v1/health").status_code == 200
    assert protected.get("/api/v1/catalog").status_code == 401
    authorized = protected.get(
        "/api/v1/catalog",
        headers={"Authorization": "Bearer hosted-studio-secret"},
    )
    assert authorized.status_code == 200

    local = TestClient(create_web_app(), base_url="http://127.0.0.1:8000")
    assert local.get("/api/v1/catalog").status_code == 200


def test_vercel_entrypoint_keeps_api_closed_without_studio_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KURATOR_STUDIO_TOKEN", " \t\n ")
    monkeypatch.setenv("VERCEL_URL", "kurator-mcp.vercel.app")
    vercel_index = importlib.reload(importlib.import_module("api.index"))
    client = TestClient(vercel_index.app, base_url="https://kurator-mcp.vercel.app")

    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["auth_required"] is True
    assert client.get("/api/v1/catalog").status_code == 503
