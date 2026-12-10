"""Vercel Python Serverless ASGI entrypoint for Kurator Studio."""

from __future__ import annotations

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from kurator.web.app import create_web_app  # noqa: E402

_allowed_hosts: list[str] = ["kurator-mcp.vercel.app"]
for _env_name in (
    "VERCEL_URL",
    "VERCEL_BRANCH_URL",
    "VERCEL_PROJECT_PRODUCTION_URL",
):
    _val = os.environ.get(_env_name, "").strip()
    if _val:
        _allowed_hosts.append(_val)

app = create_web_app(allowed_hosts=_allowed_hosts, require_studio_token=True)
