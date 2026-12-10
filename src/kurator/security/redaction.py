"""Centralized secret detection and redaction across runtime, manifest, curate, and web layers."""

from __future__ import annotations

import math
import os
import re
from collections.abc import Iterable, Mapping
from typing import Any

SECRET_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[a-zA-Z0-9_-]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{12,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}\b", re.IGNORECASE),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
)

SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]{6,}", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(
            r"([?&;](?:api[_-]?key|token|access[_-]?token|refresh[_-]?token|id[_-]?token|"
            r"secret|client[_-]?secret|key|auth|password|passwd|pwd|signature|sig|"
            r"x-amz-signature|x-amz-credential|session|sessionid)=)[^&\s\"'<>]+",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    # Scheme and userinfo lengths are bounded so the scan stays linear on long alphanumeric runs.
    (re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]{1,15}://)[^/\s@\"'<>]{1,512}@"), r"\1[REDACTED]@"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"), "[REDACTED]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"), "[REDACTED]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"), "[REDACTED]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{16,}\b"), "[REDACTED]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED]"),
    (re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{12,}\b"), "[REDACTED]"),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "[REDACTED]",
    ),
)

SENSITIVE_KEY_NAMES: frozenset[str] = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "api_key",
        "apikey",
        "token",
        "access_token",
        "refresh_token",
        "auth_token",
        "id_token",
        "csrf_token",
        "session_token",
        "bearer_token",
        "secret",
        "api_secret",
        "secret_key",
        "access_key",
        "signing_secret",
        "password",
        "client_secret",
        "private_key",
        "cookie",
        "set-cookie",
        "x-auth-token",
        "x-access-token",
        "bearer",
    }
)

DEFAULT_SECRET_ENV_VARS: tuple[str, ...] = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENROUTER_API_KEY",
    "AZURE_API_KEY",
    "KURATOR_STUDIO_TOKEN",
    "KURATOR_MCP_TOKEN",
    "GITHUB_TOKEN",
    "KASPI_MERCHANT_TOKEN",
)


_HIGH_ENTROPY_CANDIDATE = re.compile(r"[A-Za-z0-9_+=-]{32,}")


def _shannon_entropy(value: str) -> float:
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    total = len(value)
    return -sum((n / total) * math.log2(n / total) for n in counts.values())


# camelCase / PascalCase / snake / kebab segments: "readCoreV1Namespaced" -> read, Core, V, 1, Namespaced
_IDENTIFIER_SEGMENT = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")
_MIN_WORD_SEGMENT = 3
_IDENTIFIER_WORD_SHARE = 0.75
_VOWELS = re.compile(r"[aeiouyAEIOUY]")


def looks_like_identifier(token: str) -> bool:
    """True for code identifiers built from words (operationIds, field names), not random keys.

    A token counts as an identifier when word-like segments (three or more letters, lowercase
    after an optional capital, containing a vowel) cover most of it. Random keys and hex digests
    fragment into short letter runs, ALLCAPS runs and digits.
    """
    word_chars = sum(
        len(seg)
        for seg in _IDENTIFIER_SEGMENT.findall(token)
        if len(seg) >= _MIN_WORD_SEGMENT
        and seg[1:].islower()  # ALLCAPS runs (AKIA..., EXAMPLEKEY) are typical of keys
        and _VOWELS.search(seg) is not None
    )
    return word_chars / len(token) >= _IDENTIFIER_WORD_SHARE


def _mask_high_entropy(match: re.Match[str]) -> str:
    token = match.group(0)
    has_digit = any(c.isdigit() for c in token)
    has_alpha = any(c.isalpha() for c in token)
    if looks_like_identifier(token):
        return token
    if has_digit and has_alpha and _shannon_entropy(token) >= 3.5:
        return "[REDACTED]"
    return token


def scrub_high_entropy(text: str) -> str:
    """Mask long random-looking tokens (keys, hashes with mixed classes) in free text."""
    return _HIGH_ENTROPY_CANDIDATE.sub(_mask_high_entropy, text)


def contains_secret_pattern(text: str) -> bool:
    """Return True when text contains a pattern matching a literal credential or token."""
    return any(pattern.search(text) for pattern in SECRET_VALUE_PATTERNS)


class SecretRedactor:
    """Redacts known secret values and secret-like header/query/URL/token patterns."""

    def __init__(self, secrets: Iterable[str] | None = None) -> None:
        self._secrets: list[str] = []
        if secrets:
            for s in secrets:
                self.add_secret(s)

    def add_secret(self, secret: str | None) -> None:
        """Register a literal secret value for exact masking."""
        if secret and len(secret) >= 4 and secret not in self._secrets:
            self._secrets.append(secret)
            self._secrets.sort(key=len, reverse=True)

    def redact_text(self, text: str) -> str:
        """Replace all registered secrets and secret patterns in a string."""
        result = text
        for secret in self._secrets:
            if secret in result:
                result = result.replace(secret, "[REDACTED]")
        for pattern, replacement in SECRET_PATTERNS:
            result = pattern.sub(replacement, result)
        return result

    def redact_for_llm(self, text: str) -> str:
        """Stricter redaction for text leaving the process toward an LLM provider."""
        return scrub_high_entropy(self.redact_text(text))

    def redact_llm_payload(self, value: Any, *, key_hint: str | None = None) -> Any:
        """Recursively apply LLM-grade redaction to strings inside any JSON-like value."""
        if key_hint and key_hint.lower() in SENSITIVE_KEY_NAMES and value is not None:
            return "[REDACTED]"
        if isinstance(value, str):
            return self.redact_for_llm(value)
        if isinstance(value, Mapping):
            return {k: self.redact_llm_payload(v, key_hint=str(k)) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [self.redact_llm_payload(item) for item in value]
        return value

    def redact_mapping(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Return a redacted deep copy of a key-value mapping."""
        return {str(k): self.redact_obj(v, key_hint=str(k)) for k, v in data.items()}

    def redact_obj(self, value: Any, *, key_hint: str | None = None) -> Any:
        """Recursively redact secrets inside dictionaries, lists, tuples, and strings."""
        if key_hint and key_hint.lower() in SENSITIVE_KEY_NAMES and value is not None:
            return "[REDACTED]"
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, Mapping):
            return {k: self.redact_obj(v, key_hint=str(k)) for k, v in value.items()}
        if isinstance(value, list):
            return [self.redact_obj(item) for item in value]
        if isinstance(value, tuple):
            return [self.redact_obj(item) for item in value]
        return value


def create_default_redactor(
    env: Mapping[str, str] | None = None,
    extra_secrets: Iterable[str] | None = None,
) -> SecretRedactor:
    """Construct a SecretRedactor pre-seeded from environment credential variables."""
    source = env if env is not None else os.environ
    redactor = SecretRedactor(secrets=extra_secrets)
    for var_name in DEFAULT_SECRET_ENV_VARS:
        val = source.get(var_name)
        if val:
            redactor.add_secret(val)

    min_len = 4 if env is not None else 8
    for key, val in source.items():
        upper = key.upper()
        if not val or len(val) < min_len:
            continue
        if (
            upper.endswith("_TOKEN")
            or upper.endswith("_SECRET")
            or upper.endswith("_API_KEY")
            or upper.endswith("_PASSWORD")
            or (env is not None and upper.endswith("_KEY"))
        ):
            redactor.add_secret(val)
    return redactor
