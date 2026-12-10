"""SEC-01 / B-01: secrets in an OpenAPI spec must never reach the LLM provider."""

from __future__ import annotations

import json
from typing import Any

import pytest

from kurator.curate import curate_spec
from kurator.curate.llm import LiteLLMClient, LLMConfig
from kurator.exceptions import ExternalServiceError
from kurator.ingest import OpenAPISpecModel
from tests.conftest import FakeLLMClient

# Synthetic canaries only; none of these is a real credential.
CANARIES = {
    "openai": "sk-CANARYopenai0123456789abcdef",
    "github": "ghp_CANARYgithub0123456789abcdef",
    "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJjYW5hcnkifQ.c2lnbmF0dXJlY2FuYXJ5",
    "bearer": "Bearer canaryBearerValue0123456789",
    "userinfo": "canaryuser:canarypass9876",
    "query": "canaryquerysecret4321",
    "entropy": "Zk9xT3vB7nQ2mW8pL5cR1sY6dH4jX0aE",
}


def _spec_with_canaries(spec: OpenAPISpecModel) -> OpenAPISpecModel:
    c = CANARIES
    ops = [op.model_copy(deep=True) for op in spec.operations]
    first = ops[0]
    first.tags = [*first.tags, f"tag-{c['github']}"]
    first.summary = f"Summary {c['openai']}"
    first.description = f"Description {c['bearer']} and {c['entropy']}"
    first.parameters[0:0] = [
        first.parameters[0].model_copy(
            update={"name": "status_filter", "schema_def": {"type": "string", "enum": [c["jwt"], "ok"]}}
        )
    ] if first.parameters else []
    if len(ops) > 1:
        ops[1].description = f"x {c['bearer']}"
    return spec.model_copy(
        update={
            "title": f"API {c['openai']}",
            "description": f"desc {c['jwt']}",
            "base_url": f"https://{c['userinfo']}@api.example.com/v1?token={c['query']}",
            "operations": ops,
        }
    )


def _all_text(calls: list[list[dict[str, Any]]]) -> str:
    return json.dumps(calls, ensure_ascii=False)


def _assert_clean(payload_text: str) -> None:
    for name, canary in CANARIES.items():
        needle = canary.replace("Bearer ", "")
        assert needle not in payload_text, f"canary {name} leaked to LLM payload"


def test_canaries_removed_from_llm_prompt_and_repair_prompt(sample_spec: OpenAPISpecModel) -> None:
    spec = _spec_with_canaries(sample_spec)
    c = CANARIES
    # First answer is invalid AND echoes secrets, forcing the repair branch.
    leaky_bad = json.dumps({"tools": [{"name": f"x {c['openai']} {c['jwt']}"}], "excluded": []})
    client = FakeLLMClient([leaky_bad, leaky_bad])
    with pytest.raises(ExternalServiceError):
        curate_spec(spec, llm_client=client)  # semantic validation stays enabled
    assert len(client.calls) == 2, "repair branch must have been exercised"
    _assert_clean(_all_text(client.calls))


def test_litellm_client_redacts_messages_at_send_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    litellm = pytest.importorskip("litellm")
    captured: dict[str, Any] = {}

    def fake_completion(**kwargs: Any) -> Any:
        captured.update(kwargs)
        raise RuntimeError("stop after capture")

    monkeypatch.setattr(litellm, "completion", fake_completion)
    client = LiteLLMClient(LLMConfig(model="openai/test"))
    messages = [
        {"role": "system", "content": "ok"},
        {"role": "user", "content": f"key {CANARIES['openai']} {CANARIES['bearer']}"},
        {"role": "assistant", "content": f"echo {CANARIES['jwt']} {CANARIES['entropy']}"},
    ]
    with pytest.raises(ExternalServiceError):
        client.complete(messages)
    _assert_clean(json.dumps(captured["messages"]))
    assert messages[1]["content"].count(CANARIES["openai"]) == 1  # caller data untouched
