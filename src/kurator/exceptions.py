"""Typed exception hierarchy: one error classification for the CLI and the Studio API (B-11).

Each class carries:

- ``exit_code`` for the CLI: 1 validation/manifest/readonly/budget, 2 external service
  (upstream API, remote spec URL, LLM provider, network, timeout) or an unconfigured LLM;
- ``error_type``, a stable machine-readable name printed by the CLI as ``Error [type] (exit N)``
  and returned by the API as ``error_type`` (Typer usage errors also exit 2 but have no type);
- ``http_status`` for the Studio API.
"""

from __future__ import annotations


class KuratorError(Exception):
    """Base exception for Kurator validation and runtime errors (exit code 1)."""

    exit_code: int = 1
    error_type: str = "kurator_error"
    http_status: int = 400


class ValidationError(KuratorError):
    """Raised when schema, spec, or manifest validation fails (exit code 1)."""

    error_type = "validation"


class SpecParseError(KuratorError):
    """Raised when an OpenAPI specification is invalid or unsupported (exit code 1)."""

    error_type = "spec_parse"


class ManifestError(KuratorError):
    """Raised when a tools.yaml manifest cannot be loaded or is malformed (exit code 1)."""

    error_type = "manifest"


class ReadOnlyViolationError(KuratorError):
    """Raised when a mutating operation is invoked while readonly mode is active (exit code 1)."""

    error_type = "readonly_violation"


class ToolInputValidationError(KuratorError):
    """Raised when tool arguments fail JSON Schema validation prior to execution (exit code 1)."""

    error_type = "tool_input"


class ExternalServiceError(KuratorError):
    """Raised on upstream API, remote spec URL, or LLM provider failures (exit code 2)."""

    exit_code = 2
    error_type = "external_service"
    http_status = 502


class UpstreamTimeoutError(ExternalServiceError):
    """Raised when an upstream API request or tool execution exceeds its timeout (exit code 2)."""

    error_type = "upstream_timeout"


class LLMNotConfiguredError(ExternalServiceError):
    """Raised before any LLM call when the selected model's provider key is not set.

    Exit code 2 keeps the established CLI contract for "LLM unavailable"; the API answers 400
    because the request cannot succeed until the operator configures a key.
    """

    error_type = "llm_not_configured"
    http_status = 400


class ExecutionBudgetError(KuratorError):
    """Raised when a tool call exceeds configured step or call budget limits (exit code 1)."""

    error_type = "execution_budget"


def http_status_for(exc: KuratorError) -> int:
    """HTTP status the Studio API uses for a Kurator error."""
    return int(getattr(exc, "http_status", 400))
