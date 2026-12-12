"""Deterministic token estimation for MCP tool schemas and prompts."""

from __future__ import annotations

import json
import re
from typing import Any

from kurator.manifest.models import Manifest

_TOKEN_CHUNK_RE = re.compile(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]")


def estimate_tokens(text: str) -> int:
    """Estimate BPE token count deterministically without network model downloads."""
    if not text:
        return 0
    chunks = _TOKEN_CHUNK_RE.findall(text)
    total = 0
    for chunk in chunks:
        if len(chunk) <= 4:
            total += 1
        else:
            total += max(1, (len(chunk) + 3) // 4)
    return max(1, total)


def measure_manifest_schema_tokens(manifest: Manifest) -> int:
    """Measure total schema tokens exposed to an LLM agent by a manifest's MCP tools."""
    mcp_tools = [
        {
            "name": tool.name,
            "description": tool.description,
            "inputSchema": tool.to_input_json_schema(),
        }
        for tool in manifest.tools
    ]
    return measure_mcp_schema_tokens(mcp_tools)


def measure_mcp_schema_tokens(mcp_tools: list[dict[str, Any]]) -> int:
    """Estimate the compact JSON size of the advertised MCP tool definitions in tokens."""
    serialized = json.dumps(mcp_tools, separators=(",", ":"), ensure_ascii=False)
    return estimate_tokens(serialized)
