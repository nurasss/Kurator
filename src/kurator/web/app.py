"""FastAPI application for Kurator Studio & Landing Page."""

from __future__ import annotations

import hmac
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from kurator import __version__
from kurator.curate import has_configured_llm_key
from kurator.exceptions import KuratorError, http_status_for
from kurator.ingest import MAX_REMOTE_SPEC_BYTES
from kurator.security.redaction import create_default_redactor
from kurator.web import service
from kurator.web.body_limit import StudioRequestBodyLimitMiddleware
from kurator.web.schemas import (
    CurateRequest,
    EvalRequest,
    ExportRequest,
    IngestRequest,
    PlaygroundCallRequest,
    ProjectRequest,
    SyncRequest,
    ValidateRequest,
)

_DEFAULT_STUDIO_HOSTS: tuple[str, ...] = (
    "127.0.0.1",
    "127.0.0.1:*",
    "localhost",
    "localhost:*",
    "[::1]",
    "[::1]:*",
)
_DEFAULT_STUDIO_ORIGINS: tuple[str, ...] = (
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


def _matches_host_or_origin(value: str, patterns: list[str]) -> bool:
    if value in patterns:
        return True
    for pat in patterns:
        if pat.endswith(":*") and value.startswith(pat[:-1]):
            return True
    return False


def _extract_bearer_token(auth_header: str) -> str:
    stripped = auth_header.strip()
    if stripped.lower().startswith("bearer "):
        return stripped[7:].strip()
    return stripped


def create_web_app(
    *,
    studio_token: str | None = None,
    allow_llm_eval: bool = False,
    allowed_hosts: list[str] | None = None,
    allowed_origins: list[str] | None = None,
    require_studio_token: bool = False,
) -> FastAPI:
    """Construct the FastAPI app serving /api/v1/* and the static SPA bundle."""
    effective_token = (
        studio_token if studio_token is not None else os.environ.get("KURATOR_STUDIO_TOKEN")
    )
    effective_token = effective_token.strip() if effective_token else None
    studio_auth_required = require_studio_token or bool(effective_token)
    effective_allow_llm = allow_llm_eval or (
        os.environ.get("KURATOR_ALLOW_LLM_EVAL", "").strip().lower() in {"1", "true", "yes"}
    )

    host_patterns = list(_DEFAULT_STUDIO_HOSTS)
    host_patterns.extend(_split_csv_env("KURATOR_STUDIO_ALLOWED_HOSTS"))
    if allowed_hosts:
        host_patterns.extend(allowed_hosts)
    host_patterns = list(dict.fromkeys(host_patterns))

    origin_patterns = list(_DEFAULT_STUDIO_ORIGINS)
    origin_patterns.extend(_split_csv_env("KURATOR_STUDIO_ALLOWED_ORIGINS"))
    if allowed_origins:
        origin_patterns.extend(allowed_origins)
    origin_patterns = list(dict.fromkeys(origin_patterns))

    app = FastAPI(
        title="Kurator API & Studio",
        version=__version__,
        description="Open-source MCP server curator, validator, playground, and eval engine.",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(StudioRequestBodyLimitMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def host_and_origin_guard(request: Request, call_next: Any) -> Any:
        host_header = request.headers.get("host", "").strip()
        if not host_header or not _matches_host_or_origin(host_header, host_patterns):
            return JSONResponse(status_code=421, content={"detail": "Invalid Host header."})

        origin_header = request.headers.get("origin", "").strip()
        if origin_header and request.url.path.startswith("/api/"):
            forwarded_proto = (
                request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
            )
            scheme = forwarded_proto if forwarded_proto in {"http", "https"} else request.url.scheme
            expected_same_origin = f"{scheme}://{host_header}"
            if (
                origin_header != expected_same_origin
                and origin_header != f"{request.url.scheme}://{host_header}"
                and not _matches_host_or_origin(origin_header, origin_patterns)
            ):
                return JSONResponse(status_code=403, content={"detail": "Origin not allowed."})
        return await call_next(request)

    @app.middleware("http")
    async def studio_token_middleware(request: Request, call_next: Any) -> Any:
        if (
            request.method != "OPTIONS"
            and request.url.path.startswith("/api/v1/")
            and request.url.path != "/api/v1/health"
        ):
            if require_studio_token and not effective_token:
                return JSONResponse(
                    status_code=503,
                    content={
                        "detail": (
                            "Studio API authentication is required but KURATOR_STUDIO_TOKEN "
                            "is not configured."
                        )
                    },
                )
            raw_auth = request.headers.get("authorization", "")
            candidate = _extract_bearer_token(raw_auth) if raw_auth else ""
            if effective_token and (
                not candidate or not hmac.compare_digest(candidate, effective_token)
            ):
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
        safe_detail = create_default_redactor().redact_text(str(exc))
        return JSONResponse(
            status_code=http_status_for(exc),
            content={
                "detail": safe_detail,
                "error_type": getattr(exc, "error_type", "kurator_error"),
                "exit_code": getattr(exc, "exit_code", 1),
            },
        )

    @app.get("/api/v1/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "llm_configured": has_configured_llm_key(),
            "llm_eval_allowed": effective_allow_llm,
            "auth_required": studio_auth_required,
            "frontend_built": service.find_web_dist_dir() is not None,
        }

    @app.get("/api/v1/examples")
    async def get_examples() -> dict[str, Any]:
        return {"examples": await service.list_examples_with_eval()}

    @app.get("/api/v1/examples/{slug}")
    async def get_example(slug: str, readonly: bool = False) -> dict[str, Any]:
        return await service.get_example_detail(slug, readonly=readonly)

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

    @app.post("/api/v1/export/project", response_class=Response)
    def export_project_endpoint(payload: ProjectRequest) -> Response:
        return Response(
            content=service.export_project(payload.spec_content, payload.manifest_yaml),
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="kurator-project.zip"',
                "Cache-Control": "no-store",
            },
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
        dist_root = dist_dir.resolve()
        assets_dir = dist_root / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        async def spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API route not found")
            if full_path:
                candidate: Path = (dist_root / full_path).resolve()
                if candidate.is_relative_to(dist_root) and candidate.is_file():
                    return FileResponse(candidate)
            return FileResponse(dist_root / "index.html")

    return app
