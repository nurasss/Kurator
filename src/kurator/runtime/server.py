"""MCP Protocol Server (stdio and Streamable HTTP transports) backed by KuratorRuntime."""

from __future__ import annotations

import json
import re
from typing import Any

import mcp.types as types
import uvicorn
from mcp.server.lowlevel.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from kurator import __version__
from kurator.exceptions import KuratorError
from kurator.runtime.executor import KuratorRuntime

_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def create_mcp_server(runtime: KuratorRuntime) -> Server[Any]:
    """Create an official MCP v2 low-level Server wired to KuratorRuntime."""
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
            result = await runtime.call_tool(params.name, arguments)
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
) -> Starlette:
    """Build a Starlette ASGI app serving MCP over Streamable HTTP (/mcp) + /health."""
    server = create_mcp_server(runtime)

    async def health_endpoint(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "server": server.name,
                "version": __version__,
                "readonly": runtime.readonly,
                "tools_count": len(runtime.list_tools()),
            }
        )

    return server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=json_response,
        stateless_http=stateless_http,
        host=host,
        custom_starlette_routes=[Route("/health", endpoint=health_endpoint, methods=["GET"])],
    )


def run_http_server(
    runtime: KuratorRuntime,
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
) -> None:
    """Start Uvicorn serving MCP Streamable HTTP on /mcp."""
    app = create_streamable_http_app(runtime, host=host)
    uvicorn.run(app, host=host, port=port, log_level="warning")
