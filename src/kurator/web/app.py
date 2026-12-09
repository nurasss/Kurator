"""FastAPI application for Kurator Studio & Landing Page."""

from __future__ import annotations

import hmac
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from kurator import __version__
from kurator.curate import has_configured_llm_key
from kurator.exceptions import KuratorError
from kurator.ingest import MAX_REMOTE_SPEC_BYTES
from kurator.web import service
from kurator.web.schemas import (
    CurateRequest,
    EvalRequest,
    ExportRequest,
    IngestRequest,
    PlaygroundCallRequest,
    SyncRequest,
    ValidateRequest,
)


def _extract_bearer_token(auth_header: str) -> str:
    stripped = auth_header.strip()
    if stripped.lower().startswith("bearer "):
        return stripped[7:].strip()
    return stripped


def create_web_app(
    *,
    studio_token: str | None = None,
    allow_llm_eval: bool = False,
) -> FastAPI:
    """Construct the FastAPI app serving /api/v1/* and the static SPA bundle."""
    effective_token = (
        studio_token if studio_token is not None else os.environ.get("KURATOR_STUDIO_TOKEN")
    )
    effective_token = effective_token.strip() if effective_token else None
    effective_allow_llm = allow_llm_eval or (
        os.environ.get("KURATOR_ALLOW_LLM_EVAL", "").strip().lower() in {"1", "true", "yes"}
    )

    app = FastAPI(
        title="Kurator API & Studio",
        version=__version__,
        description="Open-source MCP server curator, validator, playground, and eval engine.",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def studio_token_middleware(request: Request, call_next: Any) -> Any:
        if (
            effective_token
            and request.method != "OPTIONS"
            and request.url.path.startswith("/api/v1/")
            and request.url.path != "/api/v1/health"
        ):
            raw_auth = request.headers.get("authorization", "")
            candidate = _extract_bearer_token(raw_auth) if raw_auth else ""
            if not candidate or not hmac.compare_digest(candidate, effective_token):
                return JSONResponse(
                    status_code=401,
                    content={
                        "detail": "Unauthorized. Provide Authorization: Bearer <KURATOR_STUDIO_TOKEN>."
                    },
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return await call_next(request)

    @app.exception_handler(KuratorError)
    async def kurator_error_handler(_request: Any, exc: KuratorError) -> JSONResponse:
        status = 502 if getattr(exc, "exit_code", 1) == 2 else 400
        return JSONResponse(
            status_code=status,
            content={"detail": str(exc), "exit_code": getattr(exc, "exit_code", 1)},
        )

    @app.get("/api/v1/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "llm_configured": has_configured_llm_key(),
            "llm_eval_allowed": effective_allow_llm,
            "auth_required": bool(effective_token),
            "frontend_built": service.find_web_dist_dir() is not None,
        }

    @app.get("/api/v1/examples")
    async def get_examples() -> dict[str, Any]:
        return {"examples": await service.list_examples_with_eval()}

    @app.get("/api/v1/examples/{slug}")
    async def get_example(slug: str) -> dict[str, Any]:
        return await service.get_example_detail(slug)

    @app.post("/api/v1/ingest")
    async def ingest_endpoint(payload: IngestRequest) -> dict[str, Any]:
        return service.ingest_spec(payload.content, payload.url, payload.source_name)

    @app.post("/api/v1/ingest/upload")
    async def ingest_upload(file: UploadFile = File(...)) -> dict[str, Any]:
        raw_bytes = await file.read(MAX_REMOTE_SPEC_BYTES + 1)
        if len(raw_bytes) > MAX_REMOTE_SPEC_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"Uploaded OpenAPI file exceeds maximum size of {MAX_REMOTE_SPEC_BYTES} bytes.",
            )
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(
                status_code=400, detail="Uploaded OpenAPI file must be UTF-8 text."
            ) from exc
        return service.ingest_spec(text, None, file.filename or "uploaded-openapi.yaml")

    @app.post("/api/v1/curate")
    async def curate_endpoint(payload: CurateRequest) -> dict[str, Any]:
        return service.curate_from_content(
            payload.spec_content,
            payload.source_name,
            payload.max_tools,
            payload.mode,
            payload.model,
        )

    @app.post("/api/v1/validate")
    async def validate_endpoint(payload: ValidateRequest) -> dict[str, Any]:
        return service.validate_from_content(
            payload.spec_content,
            payload.manifest_yaml,
            payload.strict,
        )

    @app.post("/api/v1/sync")
    async def sync_endpoint(payload: SyncRequest) -> dict[str, Any]:
        return service.sync_from_content(
            payload.old_spec_content,
            payload.new_spec_content,
            payload.manifest_yaml,
            payload.apply,
        )

    @app.post("/api/v1/playground/call")
    async def playground_call_endpoint(payload: PlaygroundCallRequest) -> dict[str, Any]:
        return await service.execute_playground_tool(
            payload.spec_content,
            payload.manifest_yaml,
            payload.tool_name,
            payload.arguments,
            payload.readonly,
            payload.max_response_bytes,
        )

    @app.post("/api/v1/eval")
    async def eval_endpoint(payload: EvalRequest) -> dict[str, Any]:
        if payload.mode == "llm" and not effective_allow_llm:
            raise HTTPException(
                status_code=403,
                detail="Live LLM eval via /api/v1/eval is disabled. Start studio with --allow-llm-eval.",
            )
        return await service.run_studio_eval(
            payload.spec_content,
            payload.manifest_yaml,
            payload.tasks_count,
            payload.runs,
            payload.mode,
            payload.model,
            payload.readonly,
        )

    @app.post("/api/v1/export/configs")
    async def export_configs_endpoint(payload: ExportRequest) -> dict[str, Any]:
        return service.generate_export_configs(
            payload.manifest_yaml,
            payload.server_slug,
            payload.manifest_path,
            payload.readonly,
            payload.port,
        )

    @app.get("/api/v1/catalog")
    async def catalog_endpoint() -> dict[str, Any]:
        return {"items": service.CATALOG_ITEMS}

    dist_dir = service.find_web_dist_dir()
    if dist_dir is not None:
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        async def spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API route not found")
            candidate: Path = dist_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")

    return app
