"""MCP Protocol Server (stdio and Streamable HTTP transports) backed by KuratorRuntime."""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import math
import os
import re
import time
from typing import Any

import mcp.types as types
import uvicorn
from mcp.server.lowlevel.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from kurator import __version__
from kurator.exceptions import ExecutionBudgetError, KuratorError, ValidationError
from kurator.runtime.executor import KuratorRuntime

_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_DEFAULT_ALLOWED_HOSTS: tuple[str, ...] = (
    "127.0.0.1",
    "127.0.0.1:*",
    "localhost",
    "localhost:*",
    "[::1]",
    "[::1]:*",
)
_DEFAULT_ALLOWED_ORIGINS: tuple[str, ...] = (
    "http://127.0.0.1",
    "http://127.0.0.1:*",
    "http://localhost",
    "http://localhost:*",
    "http://[::1]",
    "http://[::1]:*",
)


def _split_csv_env(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


def _build_transport_security(
    allowed_hosts: list[str] | None,
    allowed_origins: list[str] | None,
) -> TransportSecuritySettings:
    hosts = list(_DEFAULT_ALLOWED_HOSTS)
    hosts.extend(_split_csv_env("KURATOR_MCP_ALLOWED_HOSTS"))
    if allowed_hosts:
        hosts.extend(allowed_hosts)

    origins = list(_DEFAULT_ALLOWED_ORIGINS)
    origins.extend(_split_csv_env("KURATOR_MCP_ALLOWED_ORIGINS"))
    if allowed_origins:
        origins.extend(allowed_origins)

    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(dict.fromkeys(hosts)),
        allowed_origins=list(dict.fromkeys(origins)),
    )


def _extract_bearer_token(header_value: str) -> str:
    stripped = header_value.strip()
    if stripped.lower().startswith("bearer "):
        return stripped[7:].strip()
    return stripped


def is_loopback_host(host: str) -> bool:
    cleaned = host.strip().lower()
    if cleaned == "localhost":
        return True
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


class _TokenBucketRateLimiter:
    """A concurrency-safe, continuously replenishing token bucket for MCP calls."""

    def __init__(self, max_calls: int = 100, period_seconds: float = 60.0) -> None:
        if isinstance(max_calls, bool) or not isinstance(max_calls, int) or max_calls < 1:
            raise ValueError("max_calls must be a positive integer.")
        if not math.isfinite(period_seconds) or period_seconds <= 0:
            raise ValueError("period_seconds must be finite and greater than zero.")
        self.max_calls = max_calls
        self.period_seconds = period_seconds
        self._refill_rate = max_calls / period_seconds
        self._tokens = float(max_calls)
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Consume one token or raise a retryable execution-budget error."""
        async with self._lock:
            now = time.monotonic()
            elapsed = max(0.0, now - self._last_refill)
            self._tokens = min(float(self.max_calls), self._tokens + elapsed * self._refill_rate)
            self._last_refill = now
            if self._tokens < 1.0:
                retry_after = (1.0 - self._tokens) / self._refill_rate
                raise ExecutionBudgetError(
                    "MCP tool call rate limit exceeded. Retry after "
                    f"{max(0.01, retry_after):.2f} seconds."
                )
            self._tokens -= 1.0


class _BearerTokenASGIMiddleware:
    """Pure ASGI Bearer auth middleware guarding /mcp without buffering SSE streams."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") == "http":
            path = str(scope.get("path", ""))
            method = str(scope.get("method", "GET")).upper()
            if path.startswith("/mcp") and method != "OPTIONS":
                auth_header = ""
                for key_bytes, val_bytes in scope.get("headers", []):
                    if key_bytes.lower() == b"authorization":
                        auth_header = val_bytes.decode("latin-1")
                        break
                candidate = _extract_bearer_token(auth_header) if auth_header else ""
                if not candidate or not hmac.compare_digest(candidate, self.token):
                    resp = JSONResponse(
                        status_code=401,
                        content={"detail": "Unauthorized. Provide Authorization: Bearer <KURATOR_MCP_TOKEN>."},
                        headers={"WWW-Authenticate": "Bearer"},
                    )
                    await resp(scope, receive, send)
                    return
        await self.app(scope, receive, send)


def create_mcp_server(runtime: KuratorRuntime) -> Server[Any]:
    """Create an official MCP v2 low-level Server wired to KuratorRuntime."""
    rate_limiter = _TokenBucketRateLimiter(
        max_calls=runtime.budget.max_tool_calls,
        period_seconds=60.0,
    )
    slug = _SLUG_RE.sub("-", runtime.spec.title.lower()).strip("-") or "api"
    server_name = f"kurator-{slug}"

    async def handle_list_tools(
        _ctx: ServerRequestContext[Any],
        _params: types.PaginatedRequestParams | None,
    ) -> types.ListToolsResult:
        mcp_tools = [
            types.Tool(
                name=tool_def["name"],
                description=tool_def["description"],
                input_schema=tool_def["inputSchema"],
            )
            for tool_def in runtime.list_mcp_tool_definitions()
        ]
        return types.ListToolsResult(tools=mcp_tools)

    async def handle_call_tool(
        _ctx: ServerRequestContext[Any],
        params: types.CallToolRequestParams,
    ) -> types.CallToolResult:
        arguments = dict(params.arguments or {})
        try:
            await rate_limiter.acquire()
            result = await runtime._call_tool(
                params.name,
                arguments,
                enforce_lifetime_budget=False,
            )
            payload_text = json.dumps(result.output, ensure_ascii=False, indent=2, default=str)
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=payload_text)],
                structured_content=result.output,
                is_error=False,
            )
        except KuratorError as exc:
            safe_error = runtime.redactor.redact_text(str(exc))
            error_payload = {"ok": False, "error": safe_error, "tool": params.name}
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=json.dumps(error_payload))],
                structured_content=error_payload,
                is_error=True,
            )

    return Server(
        server_name,
        version=__version__,
        title=f"Kurator MCP ({runtime.spec.title})",
        description=f"Curated MCP server for {runtime.spec.title}",
        on_list_tools=handle_list_tools,
        on_call_tool=handle_call_tool,
    )


async def run_stdio_server(runtime: KuratorRuntime) -> None:
    """Run the MCP server over stdio transport (strictly keeping stdout clean for JSON-RPC)."""
    server = create_mcp_server(runtime)
    init_options = server.create_initialization_options()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, init_options)


def create_streamable_http_app(
    runtime: KuratorRuntime,
    *,
    host: str = "127.0.0.1",
    json_response: bool = False,
    stateless_http: bool = False,
    auth_token: str | None = None,
    allowed_hosts: list[str] | None = None,
    allowed_origins: list[str] | None = None,
) -> ASGIApp:
    """Build an ASGI app serving MCP over Streamable HTTP (/mcp) + /health with Host/Origin & Bearer auth."""
    effective_token = (
        auth_token if auth_token is not None else os.environ.get("KURATOR_MCP_TOKEN")
    )
    effective_token = effective_token.strip() if effective_token else None
    if not is_loopback_host(host) and not effective_token:
        raise ValidationError(
            f"Refusing to bind Kurator MCP HTTP server to non-loopback host '{host}' without "
            "KURATOR_MCP_TOKEN set in the environment."
        )
    server = create_mcp_server(runtime)
    transport_security = _build_transport_security(allowed_hosts, allowed_origins)

    async def health_endpoint(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "server": server.name,
                "version": __version__,
                "readonly": runtime.readonly,
                "tools_count": len(runtime.list_tools()),
                "auth_required": bool(effective_token),
            }
        )

    app: ASGIApp = server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=json_response,
        stateless_http=stateless_http,
        transport_security=transport_security,
        host=host,
        custom_starlette_routes=[Route("/health", endpoint=health_endpoint, methods=["GET"])],
    )
    if effective_token:
        return _BearerTokenASGIMiddleware(app, effective_token)
    return app


def run_http_server(
    runtime: KuratorRuntime,
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
    auth_token: str | None = None,
) -> None:
    """Start Uvicorn serving MCP Streamable HTTP on /mcp."""
    app = create_streamable_http_app(
        runtime,
        host=host,
        auth_token=auth_token,
    )
    uvicorn.run(app, host=host, port=port, log_level="warning")

