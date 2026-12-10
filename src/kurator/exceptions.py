"""Typed exception hierarchy carrying explicit CLI exit codes."""

from __future__ import annotations


class KuratorError(Exception):
    """Base exception for Kurator validation and runtime errors (exit code 1)."""

    exit_code: int = 1


class ValidationError(KuratorError):
    """Raised when schema, spec, or manifest validation fails (exit code 1)."""

    exit_code: int = 1


class SpecParseError(KuratorError):
    """Raised when an OpenAPI specification is invalid or unsupported (exit code 1)."""

    exit_code: int = 1


class ManifestError(KuratorError):
    """Raised when a tools.yaml manifest cannot be loaded or is malformed (exit code 1)."""

    exit_code: int = 1


class ReadOnlyViolationError(KuratorError):
    """Raised when a mutating operation is invoked while readonly mode is active (exit code 1)."""

    exit_code: int = 1


class ToolInputValidationError(KuratorError):
    """Raised when tool arguments fail JSON Schema validation prior to execution (exit code 1)."""

    exit_code: int = 1


class ExternalServiceError(KuratorError):
    """Raised on upstream API, remote spec URL, or LLM provider failures (exit code 2)."""

    exit_code: int = 2


class UpstreamTimeoutError(ExternalServiceError):
    """Raised when an upstream API request or tool execution exceeds its timeout (exit code 2)."""

    exit_code: int = 2


class ExecutionBudgetError(KuratorError):
    """Raised when a tool call exceeds configured step or call budget limits (exit code 1)."""

    exit_code: int = 1

