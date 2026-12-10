"""Unified LLM client abstraction backed by litellm (FR-10)."""

from __future__ import annotations

import os
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from kurator.exceptions import ExternalServiceError, LLMNotConfiguredError
from kurator.security.redaction import SecretRedactor, create_default_redactor

DEFAULT_MODEL = "openai/gpt-4o-mini"


class LLMConfig(BaseModel):
    """Configuration for LLM provider and model selection."""

    model: str = Field(default_factory=lambda: resolve_model(None)[0])
    temperature: float = 0.1
    timeout: float = 60.0
    max_tokens: int = 4096


class LLMResponse(BaseModel):
    """Normalized LLM completion response."""

    content: str = ""
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    usage_source: Literal["provider_reported", "estimated", "unavailable"] = "provider_reported"
    cost_source: Literal["provider_reported", "litellm_pricing", "estimated", "unavailable"] = (
        "provider_reported"
    )
    model: str = ""


class LLMClient(Protocol):
    """Protocol implemented by LLM clients and test doubles."""

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> LLMResponse:
        """Run a single chat completion call."""
        ...


def redact_messages(
    messages: list[dict[str, Any]], redactor: SecretRedactor | None = None
) -> list[dict[str, Any]]:
    """Return a deep-redacted copy of chat messages (SEC-01: redact at the send boundary)."""
    active = redactor or create_default_redactor()
    redacted: list[dict[str, Any]] = active.redact_llm_payload(messages)
    return redacted


class RedactingLLMClient:
    """Wraps any LLMClient so every outgoing message is redacted before it is sent."""

    def __init__(self, inner: LLMClient, redactor: SecretRedactor | None = None) -> None:
        self._inner = inner
        self._redactor = redactor or create_default_redactor()

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> LLMResponse:
        return self._inner.complete(
            redact_messages(messages, self._redactor),
            tools=tools,
            response_format=response_format,
        )


MODEL_ENV_VAR = "KURATOR_MODEL"

# litellm provider prefix -> environment variables that hold its key (any one is enough).
_PROVIDER_KEY_ENVS: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openrouter": ("OPENROUTER_API_KEY",),
}
_KEYLESS_PROVIDERS = frozenset({"ollama", "ollama_chat", "lm_studio"})


def resolve_model(cli_model: str | None = None) -> tuple[str, str]:
    """Return ``(model, source)``: ``--model`` first, then ``KURATOR_MODEL``, then the default."""
    if cli_model and cli_model.strip():
        return cli_model.strip(), "cli"
    env_model = os.environ.get(MODEL_ENV_VAR, "").strip()
    if env_model:
        return env_model, f"env:{MODEL_ENV_VAR}"
    return DEFAULT_MODEL, "default"


def _provider(model: str) -> str:
    if "/" in model:
        return model.split("/", 1)[0].lower()
    lowered = model.lower()
    if lowered.startswith("claude"):
        return "anthropic"
    if lowered.startswith("gemini"):
        return "gemini"
    return "openai"  # litellm treats bare names such as gpt-4o-mini as OpenAI


def expected_key_envs(model: str | None = None) -> tuple[str, ...]:
    """Environment variables that can hold the provider key for ``model`` (empty if keyless)."""
    provider = _provider(resolve_model(model)[0])
    if provider in _KEYLESS_PROVIDERS:
        return ()
    return _PROVIDER_KEY_ENVS.get(provider, (f"{provider.upper()}_API_KEY",))


def has_configured_llm_key(model: str | None = None) -> bool:
    """True when a key for the selected model's own provider is set (another provider's key does not count)."""
    envs = expected_key_envs(model)
    return not envs or any(os.environ.get(name, "").strip() for name in envs)


def require_llm_key(model: str | None = None, *, purpose: str = "LLM curation") -> str:
    """Return the resolved model or raise LLMNotConfiguredError naming the expected variable(s).

    Never falls back to offline/heuristic mode silently (FR-10); values are never printed.
    """
    resolved, source = resolve_model(model)
    if has_configured_llm_key(resolved):
        return resolved
    envs = " or ".join(expected_key_envs(resolved))
    raise LLMNotConfiguredError(
        f"{purpose} with model '{resolved}' (from {source}) needs {envs} to be set. "
        "Set the key, choose another model with --model / KURATOR_MODEL, or use the "
        "offline mode explicitly."
    )


class LiteLLMClient:
    """LiteLLM-backed multi-provider LLM client with secret-safe error reporting."""

    def __init__(self, config: LLMConfig | None = None) -> None:
        self.config = config or LLMConfig()
        self._redactor: SecretRedactor = create_default_redactor()

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> LLMResponse:
        try:
            import litellm
        except ImportError as exc:
            raise ExternalServiceError("litellm package is required for live LLM calls.") from exc

        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": redact_messages(messages, self._redactor),
            "temperature": self.config.temperature,
            "timeout": self.config.timeout,
            "max_tokens": self.config.max_tokens,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if response_format is not None:
            kwargs["response_format"] = response_format

        try:
            resp = litellm.completion(**kwargs)
        except Exception as exc:
            safe_msg = self._redactor.redact_text(str(exc))
            raise ExternalServiceError(
                f"LLM provider error for model '{self.config.model}': {safe_msg}"
            ) from exc

        choice = resp.choices[0]
        message = choice.message
        content = getattr(message, "content", None) or ""
        raw_tool_calls = getattr(message, "tool_calls", None) or []
        parsed_calls: list[dict[str, Any]] = []
        for tc in raw_tool_calls:
            fn = getattr(tc, "function", None)
            if fn is not None:
                parsed_calls.append(
                    {
                        "id": getattr(tc, "id", ""),
                        "name": getattr(fn, "name", ""),
                        "arguments": getattr(fn, "arguments", "{}"),
                    }
                )

        usage = getattr(resp, "usage", None)
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        usage_source: Literal["provider_reported", "estimated", "unavailable"] = (
            "provider_reported"
            if usage is not None and (prompt_tokens > 0 or completion_tokens > 0)
            else "unavailable"
        )

        cost_usd = 0.0
        cost_source: Literal["provider_reported", "litellm_pricing", "estimated", "unavailable"] = (
            "unavailable"
        )
        raw_usage_cost = getattr(usage, "cost", None) if usage is not None else None
        hidden = getattr(resp, "_hidden_params", None)
        hidden_cost = hidden.get("response_cost") if isinstance(hidden, dict) else None
        if raw_usage_cost is not None and float(raw_usage_cost) > 0:
            cost_usd = float(raw_usage_cost)
            cost_source = "provider_reported"
        elif hidden_cost is not None and float(hidden_cost) > 0:
            cost_usd = float(hidden_cost)
            cost_source = "provider_reported"
        else:
            try:
                computed = float(litellm.completion_cost(completion_response=resp) or 0.0)
                if computed > 0:
                    cost_usd = computed
                    cost_source = "litellm_pricing"
            except Exception:
                cost_usd = 0.0
                cost_source = "unavailable"

        return LLMResponse(
            content=content,
            tool_calls=parsed_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            usage_source=usage_source,
            cost_source=cost_source,
            model=str(getattr(resp, "model", self.config.model)),
        )
