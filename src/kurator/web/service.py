"""Service layer bridging Kurator core engine to the Web Studio HTTP API."""

from __future__ import annotations

import json
import re
import shlex
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

import httpx
import yaml

from kurator import __version__
from kurator.curate import curate_spec, measure_manifest_schema_tokens, require_llm_key
from kurator.evalkit import (
    EvalReport,
    OpenAPIMockTransport,
    find_bundled_dataset_path,
    load_benchmark_dataset,
    render_html_report,
    render_markdown_report,
    run_eval,
)
from kurator.exceptions import KuratorError, ValidationError
from kurator.ingest import (
    OpenAPISpecModel,
    build_raw_manifest,
    fetch_remote_spec_text,
    parse_openapi,
)
from kurator.manifest import (
    apply_sync,
    compute_sync_diff,
    dump_manifest,
    loads_manifest,
    validate_manifest,
)
from kurator.runtime import KuratorRuntime, StructuredLogger
from kurator.security.redaction import SecretRedactor

_SLUG_RE = re.compile(r"[^a-z0-9-]+")
_ENV_VAR_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")

EXAMPLE_METADATA: dict[str, dict[str, str]] = {
    "github-dev": {
        "slug": "github-dev",
        "title": "GitHub Developer Workspace API",
        "subtitle_ru": "Репозитории, Issues, Pull Requests, Code Reviews и релизы (28 операций)",
        "subtitle_en": "Repositories, Issues, Pull Requests, Code Reviews & Releases (28 endpoints)",
        "region": "Global OSS",
        "auth_env": "GITHUB_TOKEN",
    },
    "kaspi-merchant-kz": {
        "slug": "kaspi-merchant-kz",
        "title": "Demo Marketplace KZ (inspired by Kaspi)",
        "subtitle_ru": "Демо-API маркетплейса РК: заказы, накладные доставки, ПВЗ, остатки SKU, возвраты и выплаты KZT (24 операции)",
        "subtitle_en": "KZ marketplace demo API: orders, delivery waybills, pickup points, SKU stock & KZT payouts (24 endpoints)",
        "region": "Kazakhstan / CIS",
        "auth_env": "KASPI_MERCHANT_TOKEN",
    },
}

CATALOG_ITEMS: list[dict[str, Any]] = [
    {
        "slug": "github-dev",
        "name": "GitHub Developer Workspace",
        "category": "Developer Tools",
        "region": "Global",
        "status": "ready",
        "endpoints": 28,
        "curated_tools": 7,
        "auth": "Bearer Token (env)",
        "description_ru": "Готовый curated-манифест для работы с репозиториями, issues и PR без админ-ручек.",
        "description_en": "Production-ready curated manifest for repos, issues, and PR reviews with admin endpoints excluded.",
    },
    {
        "slug": "kaspi-merchant-kz",
        "name": "Demo Marketplace KZ (inspired by Kaspi)",
        "category": "E-Commerce & Logistics",
        "region": "KZ / CIS",
        "status": "ready",
        "endpoints": 24,
        "curated_tools": 7,
        "auth": "Bearer Token (env)",
        "description_ru": "Управление заказами, сборкой, накладными, ПВЗ, ценами SKU и возвратами в KZT.",
        "description_en": "Order search, fulfillment chaining, pickup points, SKU pricing, and returns in KZT.",
    },
    {
        "slug": "1c-enterprise-odata",
        "name": "1C:Enterprise / ERP OData Bridge",
        "category": "ERP / Accounting",
        "region": "KZ / CIS",
        "status": "roadmap",
        "endpoints": 64,
        "curated_tools": 8,
        "auth": "API Key / Basic (env)",
        "description_ru": "Контрагенты, счета на оплату, остатки складов, отгрузки и акты сверки.",
        "description_en": "Counterparties, invoices, warehouse balances, and reconciliation acts.",
    },
    {
        "slug": "egov-business-kz",
        "name": "eGov / SmartBridge Business Services",
        "category": "GovTech / Compliance",
        "region": "KZ",
        "status": "roadmap",
        "endpoints": 38,
        "curated_tools": 6,
        "auth": "API Key (env)",
        "description_ru": "Проверка БИН/ИИН, статус налоговой задолженности, регистрационные данные юрлиц.",
        "description_en": "BIN/IIN verification, tax clearance checks, and corporate registry lookups.",
    },
    {
        "slug": "bcc-halyk-business-api",
        "name": "KZ Corporate Banking (Payments & Statements)",
        "category": "FinTech",
        "region": "KZ",
        "status": "roadmap",
        "endpoints": 42,
        "curated_tools": 7,
        "auth": "Bearer / mTLS",
        "description_ru": "Выписки по счетам, курсы валют, проверка статуса платежей (strict readonly).",
        "description_en": "Account statements, FX rates, and payment status tracking with strict readonly mode.",
    },
    {
        "slug": "telegram-bot-ops",
        "name": "Telegram Bot Operations Gateway",
        "category": "Messaging",
        "region": "Global / CIS",
        "status": "roadmap",
        "endpoints": 45,
        "curated_tools": 8,
        "auth": "Bot Token (env)",
        "description_ru": "Отправка уведомлений, управление темами форумов и модерация чатов.",
        "description_en": "Support alerts, forum topic management, and moderated channel operations.",
    },
]


def find_examples_dir() -> Path:
    """Locate the built-in examples in a checkout, Docker image, or installed wheel."""
    package_examples = Path(__file__).resolve().parents[1] / "data" / "examples"
    checkout_examples = Path(__file__).resolve().parents[3] / "examples"
    candidates = [
        package_examples,
        Path.cwd() / "examples",
        checkout_examples,
        Path("/app/examples"),
    ]
    for path in candidates:
        if path.is_dir() and all(
            (path / slug / "openapi.yaml").is_file()
            and (path / slug / "tools.yaml").is_file()
            for slug in EXAMPLE_METADATA
        ):
            return path
    return checkout_examples


def find_web_dist_dir() -> Path | None:
    """Locate built frontend assets from repo web/dist, wheel static/, or Docker /app/web/dist."""
    candidates = [
        Path(__file__).resolve().parent / "static",
        Path.cwd() / "web" / "dist",
        Path(__file__).resolve().parents[3] / "web" / "dist",
        Path("/app/web/dist"),
    ]
    for path in candidates:
        if path.exists() and (path / "index.html").is_file():
            return path
    return None


def _serialize_spec(spec: OpenAPISpecModel) -> dict[str, Any]:
    raw_manifest = build_raw_manifest(spec)
    return {
        "title": spec.title,
        "version": spec.version,
        "openapi_version": spec.openapi_version,
        "description": spec.description,
        "base_url": spec.base_url,
        "spec_hash": spec.spec_hash,
        "raw_schema_tokens": measure_manifest_schema_tokens(raw_manifest),
        "quality": spec.quality.model_dump(),
        "operations": [op.model_dump() for op in spec.operations],
    }


async def list_examples_with_eval() -> list[dict[str, Any]]:
    """Return metadata and real eval comparison metrics for all bundled examples."""
    examples_dir = find_examples_dir()
    bundles: list[dict[str, Any]] = []
    for slug, meta in EXAMPLE_METADATA.items():
        ex_dir = examples_dir / slug
        spec_path = ex_dir / "openapi.yaml"
        manifest_path = ex_dir / "tools.yaml"
        if not spec_path.is_file() or not manifest_path.is_file():
            continue

        spec = parse_openapi(spec_path)
        manifest_yaml = manifest_path.read_text(encoding="utf-8")
        manifest = loads_manifest(manifest_yaml)
        ds_path = find_bundled_dataset_path(slug)
        loaded_ds = load_benchmark_dataset(ds_path) if ds_path else None
        report: EvalReport = await run_eval(
            spec,
            manifest,
            manifest_path=f"examples/{slug}/tools.yaml",
            tasks_count=30,
            runs=1,
            offline=True,
            dataset=loaded_ds,
        )
        bundles.append(
            {
                **meta,
                "raw_tool_count": report.raw_metrics.tool_count,
                "curated_tool_count": report.curated_metrics.tool_count,
                "excluded_count": len(manifest.excluded),
                "eval_summary": {
                    "mode": report.mode,
                    "evaluation_type": report.evaluation_type,
                    "dataset_name": report.dataset_name,
                    "tasks_count": report.tasks_count,
                    "raw": report.raw_metrics.model_dump(),
                    "raw_matched": report.raw_matched_metrics.model_dump(),
                    "curated": report.curated_metrics.model_dump(),
                    "deltas": report.deltas,
                },
                "tools_preview": [
                    {
                        "name": t.name,
                        "description": t.description,
                        "readonly": manifest.compute_effective_readonly(t, spec),
                        "steps": [s.model_dump() for s in t.steps],
                        "inputs": list(t.inputs.keys()),
                        "pick": t.output.pick if t.output else None,
                    }
                    for t in manifest.tools
                ],
                "excluded_preview": manifest.excluded,
                "tools_yaml_preview": manifest_yaml,
            }
        )
    return bundles


async def get_example_detail(slug: str, *, readonly: bool = False) -> dict[str, Any]:
    """Return full spec, v2 spec, manifest YAML, parsed spec, validation, and eval for one demo."""
    if slug not in EXAMPLE_METADATA:
        raise KuratorError(f"Example '{slug}' is not a built-in example.")

    examples_dir = find_examples_dir()
    ex_dir = examples_dir / slug
    spec_path = ex_dir / "openapi.yaml"
    v2_path = ex_dir / "openapi-v2.yaml"
    manifest_path = ex_dir / "tools.yaml"

    if not spec_path.is_file() or not manifest_path.is_file():
        raise KuratorError(f"Example '{slug}' not found in {examples_dir}.")

    spec_yaml = spec_path.read_text(encoding="utf-8")
    v2_yaml = v2_path.read_text(encoding="utf-8") if v2_path.is_file() else ""
    manifest_yaml = manifest_path.read_text(encoding="utf-8")

    spec = parse_openapi(f"examples/{slug}/openapi.yaml", content=spec_yaml)
    manifest = loads_manifest(manifest_yaml)
    validation = validate_manifest(manifest, spec, strict=True)
    ds_path = find_bundled_dataset_path(slug)
    loaded_ds = load_benchmark_dataset(ds_path) if ds_path else None
    report = await run_eval(
        spec,
        manifest,
        manifest_path=f"examples/{slug}/tools.yaml",
        tasks_count=30,
        runs=1,
        offline=True,
        readonly=readonly,
        dataset=loaded_ds,
    )

    return {
        **EXAMPLE_METADATA.get(slug, {"slug": slug, "title": spec.title}),
        "spec_yaml": spec_yaml,
        "spec_v2_yaml": v2_yaml,
        "manifest_schema_tokens": measure_manifest_schema_tokens(manifest),
        "manifest_yaml": manifest_yaml,
        "parsed_spec": _serialize_spec(spec),
        "manifest": manifest.model_dump(by_alias=True),
        "validation": validation.model_dump(),
        "eval_report": report.model_dump(),
        "markdown_report": render_markdown_report(report),
        "html_report": render_html_report(report),
    }


def ingest_spec(content: str | None, url: str | None, source_name: str) -> dict[str, Any]:
    """Ingest and normalize an OpenAPI specification from text or SSRF-validated URL."""
    if url:
        raw_text = fetch_remote_spec_text(url)
        spec = parse_openapi(url, content=raw_text)
    elif content:
        spec = parse_openapi(source_name, content=content)
        raw_text = content
    else:
        raise KuratorError("Provide either OpenAPI 'content' or 'url'.")

    return {
        "spec_content": raw_text,
        "parsed_spec": _serialize_spec(spec),
    }


def curate_from_content(
    spec_content: str,
    source_name: str,
    max_tools: int,
    mode: str,
    model: str | None,
) -> dict[str, Any]:
    """Run raw, heuristic, or LLM curation on an OpenAPI spec string."""
    spec = parse_openapi(source_name, content=spec_content)
    if mode == "raw":
        manifest = build_raw_manifest(spec)
        stats: dict[str, Any] = {
            "mode": "raw",
            "raw_tool_count": len(manifest.tools),
            "curated_tool_count": len(manifest.tools),
            "excluded_count": 0,
            "raw_schema_tokens": measure_manifest_schema_tokens(manifest),
            "curated_schema_tokens": measure_manifest_schema_tokens(manifest),
            "token_reduction_pct": 0.0,
        }
    elif mode == "llm":
        require_llm_key(model, purpose="Live LLM curation (or use 'Offline Heuristic' mode)")
        manifest, stats = curate_spec(spec, max_tools=max_tools, model=model, offline=False)
    else:
        manifest, stats = curate_spec(spec, max_tools=max_tools, offline=True)

    validation = validate_manifest(manifest, spec, strict=True)
    return {
        "manifest_yaml": dump_manifest(manifest),
        "manifest": manifest.model_dump(by_alias=True),
        "validation": validation.model_dump(),
        "stats": stats,
    }


def export_project(spec_content: str, manifest_yaml: str) -> bytes:
    """Package a strictly validated workspace without following paths in the manifest."""
    spec = parse_openapi("openapi.yaml", content=spec_content)
    manifest = loads_manifest(manifest_yaml)
    manifest.source.spec = "./openapi.yaml"
    validation = validate_manifest(manifest, spec, strict=True)
    if not validation.valid:
        raise ValidationError(
            "Project failed strict validation. " + validation.errors[0].message
        )
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("openapi.yaml", spec_content)
        archive.writestr("tools.yaml", dump_manifest(manifest))
    return buffer.getvalue()


def validate_from_content(spec_content: str, manifest_yaml: str, strict: bool) -> dict[str, Any]:
    """Validate tools.yaml string against OpenAPI spec string."""
    spec = parse_openapi("openapi.yaml", content=spec_content)
    manifest = loads_manifest(manifest_yaml)
    result = validate_manifest(manifest, spec, strict=strict)
    enriched_tools = [
        {
            **t.model_dump(),
            "effective_readonly": manifest.compute_effective_readonly(t, spec),
            "input_json_schema": t.to_input_json_schema(),
        }
        for t in manifest.tools
    ]
    return {
        "validation": result.model_dump(),
        "manifest": manifest.model_dump(by_alias=True),
        "tools": enriched_tools,
        "schema_tokens": measure_manifest_schema_tokens(manifest),
    }


def sync_from_content(
    old_spec_content: str | None,
    new_spec_content: str,
    manifest_yaml: str,
    apply: bool,
) -> dict[str, Any]:
    """Compute spec sync diff and optionally apply non-destructive updates."""
    manifest = loads_manifest(manifest_yaml)
    new_spec = parse_openapi("openapi-v2.yaml", content=new_spec_content)
    old_spec = (
        parse_openapi("openapi.yaml", content=old_spec_content)
        if old_spec_content and old_spec_content.strip()
        else None
    )
    diff = compute_sync_diff(manifest, new_spec, old_spec)
    updated_yaml = manifest_yaml
    validation = validate_manifest(manifest, new_spec, strict=False)
    if apply:
        updated_manifest = apply_sync(manifest, new_spec, diff)
        updated_yaml = dump_manifest(updated_manifest)
        validation = validate_manifest(updated_manifest, new_spec, strict=False)

    return {
        "diff": diff.model_dump(),
        "applied": apply,
        "manifest_yaml": updated_yaml,
        "validation": validation.model_dump(),
        "spec_hash": new_spec.spec_hash,
        "parsed_spec": _serialize_spec(new_spec),
    }


async def execute_playground_tool(
    spec_content: str,
    manifest_yaml: str,
    tool_name: str,
    arguments: dict[str, Any],
    readonly: bool,
    max_response_bytes: int,
) -> dict[str, Any]:
    """Execute one MCP tool safely against the built-in OpenAPI Mock transport."""
    spec = parse_openapi("openapi.yaml", content=spec_content)
    manifest = loads_manifest(manifest_yaml)
    validation = validate_manifest(manifest, spec, strict=False)
    if not validation.valid:
        raise KuratorError(
            "Manifest validation failed: "
            + "; ".join(f"{e.path}: {e.message}" for e in validation.errors)
        )

    transport = OpenAPIMockTransport(spec)
    redactor = SecretRedactor()
    logger = StructuredLogger(redactor=redactor, emit_to_stream=False)
    # Inject a synthetic demo token into mock runtime env so we prove redaction works
    demo_env = (
        {manifest.auth.env: "kurator-demo-secret-token-never-exposed"} if manifest.auth.env else {}
    )
    async with httpx.AsyncClient(base_url=spec.base_url.rstrip("/"), transport=transport) as client:
        runtime = KuratorRuntime(
            manifest,
            spec,
            readonly=readonly,
            http_client=client,
            max_response_bytes=max_response_bytes,
            environ=demo_env,
            logger=logger,
        )
        result = await runtime.call_tool(tool_name, arguments)
        return {
            "result": result.model_dump(),
            "logs": logger.records,
            "active_tools": [t["name"] for t in runtime.list_mcp_tool_definitions()],
        }


async def run_studio_eval(
    spec_content: str,
    manifest_yaml: str,
    tasks_count: int,
    runs: int,
    mode: str,
    model: str | None,
    readonly: bool,
) -> dict[str, Any]:
    """Run Raw vs Curated evaluation benchmark from Web Studio."""
    spec = parse_openapi("openapi.yaml", content=spec_content)
    manifest = loads_manifest(manifest_yaml)
    offline = mode != "llm"
    if not offline:
        require_llm_key(model, purpose="Live LLM eval (or switch to 'Offline Benchmark')")

    report = await run_eval(
        spec,
        manifest,
        manifest_path="tools.yaml",
        tasks_count=tasks_count,
        runs=runs,
        model=model,
        offline=offline,
        readonly=readonly,
    )
    return {
        "report": report.model_dump(),
        "markdown_report": render_markdown_report(report),
        "html_report": render_html_report(report),
    }


def _container_manifest_path(manifest_path: str) -> str:
    """Map the user's manifest path to its location under the read-only ``/work`` mount."""
    normalized = manifest_path.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if normalized.startswith("/") or ".." in parts or ":" in (parts[0] if parts else ""):
        parts = parts[-1:]  # cannot be expressed relative to $PWD; fall back to the file name
    return "/work/" + "/".join(parts or ["tools.yaml"])


def generate_export_configs(
    manifest_yaml: str,
    server_slug: str,
    manifest_path: str,
    readonly: bool,
    port: int,
) -> dict[str, Any]:
    """Generate ready-to-paste MCP client configs and CI/Docker commands."""
    if "\x00" in manifest_path:
        raise KuratorError("Manifest path cannot contain a NUL character.")
    if "${{" in manifest_path:
        raise KuratorError("Manifest path cannot contain GitHub Actions expression syntax.")

    manifest = loads_manifest(manifest_yaml)

    slug = _SLUG_RE.sub("-", server_slug.lower()).strip("-") or "kurator-api"
    env_block: dict[str, str] = {}
    auth_env = manifest.auth.env
    if (
        manifest.auth.type in {"bearer", "api_key"}
        and auth_env
        and _ENV_VAR_RE.fullmatch(auth_env)
    ):
        env_block[auth_env] = f"<YOUR_{auth_env}>"

    args_stdio = ["serve", "--manifest", manifest_path, "--transport", "stdio"]
    if readonly:
        args_stdio.append("--readonly")
    else:
        args_stdio.append("--allow-writes")

    claude_cfg = {
        "mcpServers": {
            slug: {
                "command": "kurator",
                "args": args_stdio,
                **({"env": env_block} if env_block else {}),
            }
        }
    }
    cursor_env = {k: f"${{env:{k}}}" for k in env_block} if env_block else {}
    cursor_cfg = {
        "mcpServers": {
            slug: {
                "command": "kurator",
                "args": args_stdio,
                **({"env": cursor_env} if cursor_env else {}),
            }
        }
    }

    access_flag = "--readonly" if readonly else "--allow-writes"
    docker_env_flag = (
        f' -e {auth_env}="${{{auth_env}}}"' if env_block and auth_env else ""
    )
    docker_cmd = (
        "# No image is published yet: build one from a repository checkout first.\n"
        "docker build -t kurator:local .\n"
        f'docker run --rm -p {shlex.quote(f"127.0.0.1:{port}:{port}")} '
        f'-v "$PWD:/work:ro"{docker_env_flag} '
        f'-e KURATOR_MCP_TOKEN="$KURATOR_MCP_TOKEN" '
        + shlex.join(
            [
                "kurator:local",
                "serve",
                "--manifest",
                _container_manifest_path(manifest_path),
                "--transport",
                "http",
                "--host",
                "0.0.0.0",
                "--port",
                str(port),
                access_flag,
            ]
        )
    )
    cli_serve_stdio = shlex.join(
        ["kurator", "serve", "--manifest", manifest_path, "--transport", "stdio", access_flag]
    )
    cli_serve_http = shlex.join(
        [
            "kurator",
            "serve",
            "--manifest",
            manifest_path,
            "--transport",
            "http",
            "--port",
            str(port),
            access_flag,
        ]
    )
    # The release wheel can be vendored in the consumer repository before PyPI publication.
    wheel = f"./.github/kurator/kurator_mcp-{__version__}-py3-none-any.whl"
    ci_workflow = f"# Copy the built Kurator wheel to {wheel} before running this workflow.\n"
    ci_workflow += yaml.safe_dump(
        {
            "name": "Kurator MCP Gate",
            "on": ["push", "pull_request"],
            "permissions": {"contents": "read"},
            "jobs": {
                "kurator-check": {
                    "runs-on": "ubuntu-latest",
                    "steps": [
                        {"uses": "actions/checkout@11d5960a326750d5838078e36cf38b85af677262"},
                        {"uses": "astral-sh/setup-uv@d4b2f3b6ecc6e67c4457f6d3e41ec42d3d0fcb86"},
                        {
                            "run": shlex.join(
                                [
                                    "uvx",
                                    "--from",
                                    wheel,
                                    "kurator",
                                    "validate",
                                    "--manifest",
                                    manifest_path,
                                    "--strict",
                                ]
                            )
                        },
                        {
                            "run": shlex.join(
                                [
                                    "uvx",
                                    "--from",
                                    wheel,
                                    "kurator",
                                    "eval",
                                    "--manifest",
                                    manifest_path,
                                    "--offline",
                                    "--min-in-scope-success",
                                    "0.90",
                                    "--report",
                                    "md",
                                    "--output",
                                    "eval-report.md",
                                ]
                            )
                        },
                    ],
                }
            },
        },
        sort_keys=False,
    )
    return {
        "version": __version__,
        "claude_desktop_json": json.dumps(claude_cfg, indent=2),
        "cursor_mcp_json": json.dumps(cursor_cfg, indent=2),
        "docker_command": docker_cmd,
        "cli_serve_stdio": cli_serve_stdio,
        "cli_serve_http": cli_serve_http,
        "github_actions_yaml": ci_workflow,
    }
