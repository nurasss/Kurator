"""Environment-variable-only API authentication resolver (FR-7)."""

from __future__ import annotations

import os
from collections.abc import Mapping

from kurator.exceptions import ManifestError
from kurator.manifest.models import AuthConfig


def resolve_auth_credentials(
    auth: AuthConfig,
    environ: Mapping[str, str] | None = None,
) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """Resolve auth headers and query parameters strictly from environment variables.

    Returns (headers, query_params, secret_values_to_redact).
    Never embeds secret values into exception messages.
    """
    if auth.type == "none":
        return {}, {}, []

    env_map = environ if environ is not None else os.environ
    env_name = auth.env
    if not env_name:
        raise ManifestError(
            f"Auth configuration of type '{auth.type}' does not specify 'auth.env'."
        )

    secret_val = env_map.get(env_name)
    if not secret_val:
        raise ManifestError(
            f"Missing required environment variable '{env_name}' for auth type '{auth.type}'."
        )

    headers: dict[str, str] = {}
    query_params: dict[str, str] = {}

    if auth.type == "bearer":
        prefix = auth.prefix.strip() if auth.prefix else "Bearer"
        headers["Authorization"] = f"{prefix} {secret_val}"
    elif auth.type == "api_key":
        if auth.location == "query":
            query_params[auth.name] = secret_val
        else:
            headers[auth.name] = secret_val

    return headers, query_params, [secret_val]
