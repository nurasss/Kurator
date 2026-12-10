"""B-11 / FR-10: one error classification for CLI and Studio API, and explicit LLM model selection.

Contract (ТЗ 8.1, 8.2): exit 0 success, 1 validation/manifest/readonly/budget or eval threshold,
2 external service (API/LLM/network/timeout). Every Kurator error carries a stable machine-readable
``error_type`` that the CLI prints and the API returns, so automation can tell a Kurator exit 2 from
a Typer usage error (also exit 2).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from kurator import exceptions as exc
from kurator.cli import app
from kurator.curate import curate_spec
from kurator.curate.llm import DEFAULT_MODEL, has_configured_llm_key, resolve_model
from kurator.ingest import OpenAPISpecModel
from kurator.web import create_web_app
from tests.conftest import SAMPLE_SPEC_YAML, FakeLLMClient

runner = CliRunner()

KEY_VARS = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENROUTER_API_KEY",
    "MISTRAL_API_KEY",
    "KURATOR_MODEL",
)

# class -> (exit code, error_type, HTTP status)
CONTRACT = {
    exc.KuratorError: (1, "kurator_error", 400),
    exc.ValidationError: (1, "validation", 400),
    exc.SpecParseError: (1, "spec_parse", 400),
    exc.ManifestError: (1, "manifest", 400),
    exc.ReadOnlyViolationError: (1, "readonly_violation", 400),
    exc.ToolInputValidationError: (1, "tool_input", 400),
    exc.ExecutionBudgetError: (1, "execution_budget", 400),
    exc.ExternalServiceError: (2, "external_service", 502),
    exc.UpstreamTimeoutError: (2, "upstream_timeout", 502),
    exc.LLMNotConfiguredError: (2, "llm_not_configured", 400),
}


@pytest.fixture()
def no_llm_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for var in KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    return monkeypatch


@pytest.mark.parametrize("cls", list(CONTRACT))
def test_every_error_class_has_a_stable_classification(cls: type[exc.KuratorError]) -> None:
    exit_code, error_type, http_status = CONTRACT[cls]
    err = cls("boom")
    assert err.exit_code == exit_code
    assert err.error_type == error_type
    assert exc.http_status_for(err) == http_status


def test_error_types_are_unique() -> None:
    types = [cls.error_type for cls in CONTRACT]
    assert len(types) == len(set(types))


def test_model_selection_priority(no_llm_env: pytest.MonkeyPatch) -> None:
    assert resolve_model(None) == (DEFAULT_MODEL, "default")
    no_llm_env.setenv("KURATOR_MODEL", "anthropic/claude-test")
    assert resolve_model(None) == ("anthropic/claude-test", "env:KURATOR_MODEL")
    assert resolve_model("openai/gpt-test") == ("openai/gpt-test", "cli")
    no_llm_env.setenv("KURATOR_MODEL", "   ")
    assert resolve_model(None) == (DEFAULT_MODEL, "default")


@pytest.mark.parametrize(
    ("model", "env", "expected"),
    [
        ("openai/gpt-4o-mini", {"ANTHROPIC_API_KEY": "x"}, False),  # a different provider's key
        ("openai/gpt-4o-mini", {"OPENAI_API_KEY": "x"}, True),
        ("gpt-4o-mini", {"OPENAI_API_KEY": "x"}, True),
        ("anthropic/claude-test", {"OPENAI_API_KEY": "x"}, False),
        ("anthropic/claude-test", {"ANTHROPIC_API_KEY": "x"}, True),
        ("openrouter/meta/llama", {"OPENAI_API_KEY": "x"}, False),
        ("openrouter/meta/llama", {"OPENROUTER_API_KEY": "x"}, True),
        ("gemini/gemini-pro", {"GOOGLE_API_KEY": "x"}, True),
        ("mistral/mistral-small", {"MISTRAL_API_KEY": "x"}, True),
        ("mistral/mistral-small", {"OPENAI_API_KEY": "x"}, False),
        ("ollama/llama3", {}, True),
        ("openai/gpt-4o-mini", {"OPENAI_API_KEY": "   "}, False),
    ],
)
def test_llm_key_check_is_provider_specific(
    no_llm_env: pytest.MonkeyPatch, model: str, env: dict[str, str], expected: bool
) -> None:
    for k, v in env.items():
        no_llm_env.setenv(k, v)
    assert has_configured_llm_key(model) is expected


def test_cli_missing_llm_key_is_classified_and_names_the_variable(
    no_llm_env: pytest.MonkeyPatch, sample_spec_file: Path, tmp_path: Path
) -> None:
    out = tmp_path / "tools.yaml"
    no_llm_env.setenv("ANTHROPIC_API_KEY", "not-for-openai")
    res = runner.invoke(app, ["init", str(sample_spec_file), "--output", str(out)])
    assert res.exit_code == 2
    assert "[llm_not_configured]" in res.output
    assert "OPENAI_API_KEY" in res.output
    assert "not-for-openai" not in res.output
    assert not out.exists(), "no silent fallback to heuristic curation"


def test_cli_error_lines_carry_error_type(tmp_path: Path) -> None:
    res = runner.invoke(app, ["validate", "--manifest", str(tmp_path / "missing.yaml")])
    assert res.exit_code == 1
    assert "[manifest]" in res.output


def test_typer_usage_error_has_no_kurator_error_type() -> None:
    res = runner.invoke(app, ["init", "--no-such-flag"])
    assert res.exit_code == 2
    assert "[external_service]" not in res.output and "[llm_not_configured]" not in res.output


def test_api_returns_the_same_classification(no_llm_env: pytest.MonkeyPatch) -> None:
    client = TestClient(create_web_app(), base_url="http://127.0.0.1:8000")
    r = client.post(
        "/api/v1/curate",
        json={"spec_content": SAMPLE_SPEC_YAML, "source_name": "s.yaml", "mode": "llm"},
    )
    assert r.status_code == 400
    body = r.json()
    assert body["error_type"] == "llm_not_configured"
    assert body["exit_code"] == 2
    assert "OPENAI_API_KEY" in body["detail"]

    r = client.post("/api/v1/validate", json={"spec_content": "not: [valid", "manifest_yaml": "x"})
    assert r.status_code == 400
    assert r.json()["error_type"] in {"spec_parse", "manifest", "validation"}


def test_curate_stats_report_resolved_model_and_source(
    no_llm_env: pytest.MonkeyPatch, sample_spec: OpenAPISpecModel
) -> None:
    no_llm_env.setenv("KURATOR_MODEL", "anthropic/claude-test")
    client = FakeLLMClient(["not json", "still not json"])
    with pytest.raises(exc.ExternalServiceError):
        curate_spec(sample_spec, llm_client=client)

    import json

    ok = json.dumps({"tools": [], "excluded": sorted(sample_spec.operation_ids)})
    _manifest, stats = curate_spec(sample_spec, llm_client=FakeLLMClient([ok]))
    assert stats["model"] == "anthropic/claude-test"
    assert stats["model_source"] == "env:KURATOR_MODEL"
    assert stats["mode"] == "llm:anthropic/claude-test"
