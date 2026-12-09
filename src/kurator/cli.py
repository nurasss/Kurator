"""Kurator Typer CLI entrypoint (init, serve, validate, eval, sync, studio)."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
from pathlib import Path
from typing import Literal, NoReturn

import typer
from rich.console import Console
from rich.table import Table

from kurator import __version__
from kurator.curate import curate_spec, has_configured_llm_key
from kurator.evalkit import render_html_report, render_markdown_report, run_eval
from kurator.exceptions import ExternalServiceError, KuratorError, ValidationError
from kurator.ingest import build_raw_manifest, is_http_url, parse_openapi
from kurator.manifest import (
    apply_sync,
    compute_sync_diff,
    load_manifest,
    save_manifest,
    validate_manifest,
)
from kurator.runtime import KuratorRuntime, run_http_server, run_stdio_server

app = typer.Typer(
    name="kurator",
    help="Open-source curator of MCP servers from OpenAPI 3.x specifications.",
    no_args_is_help=True,
    add_completion=False,
)

stdout_console = Console()
stderr_console = Console(stderr=True)


def _exit_with_error(exc: KuratorError) -> NoReturn:
    code = getattr(exc, "exit_code", 1)
    stderr_console.print(f"[bold red]Error (exit {code}):[/bold red] {exc}")
    raise typer.Exit(code=code)


def _resolve_spec_source(spec_override: str | None, manifest_spec: str, manifest_path: Path) -> str:
    chosen = spec_override or manifest_spec
    if is_http_url(chosen):
        return chosen
    candidate = Path(chosen)
    if candidate.exists():
        return str(candidate)
    rel = (manifest_path.parent / chosen).resolve()
    if rel.exists():
        return str(rel)
    return chosen


def _version_callback(value: bool) -> None:
    if value:
        stdout_console.print(f"kurator {__version__}")
        raise typer.Exit()


@app.callback()
def main_callback(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show Kurator version and exit.",
    ),
) -> None:
    """Kurator CLI root callback."""
    _ = version


@app.command("init")
def init_cmd(
    spec: str = typer.Argument(..., help="Path or URL to an OpenAPI 3.0 / 3.1 spec (YAML/JSON)."),
    raw: bool = typer.Option(
        False, "--raw", help="Generate 1:1 raw manifest without LLM curation."
    ),
    model: str | None = typer.Option(None, "--model", help="LLM model identifier (via litellm)."),
    max_tools: int = typer.Option(
        8, "--max-tools", min=1, max=25, help="Target max curated tools."
    ),
    output: Path = typer.Option(Path("tools.yaml"), "--output", "-o", help="Output manifest path."),
    offline: bool = typer.Option(
        False,
        "--offline",
        help="Use deterministic offline heuristic curation (no LLM API calls).",
    ),
    force: bool = typer.Option(False, "--force", help="Overwrite existing tools.yaml if present."),
) -> None:
    """Ingest an OpenAPI spec, curate MCP tools, and write tools.yaml."""
    try:
        parsed_spec = parse_openapi(spec)
        if not is_http_url(spec):
            # Store clean relative spec path if possible
            try:
                rel_spec = str(Path(spec).resolve().relative_to(output.resolve().parent))
                parsed_spec.spec_source = rel_spec if rel_spec.startswith(".") else f"./{rel_spec}"
            except ValueError:
                parsed_spec.spec_source = str(spec)

        for warning in parsed_spec.quality.warnings:
            stderr_console.print(f"[yellow]Warning:[/yellow] {warning}")

        if raw:
            manifest = build_raw_manifest(parsed_spec)
            stats: dict[str, object] = {
                "mode": "raw",
                "raw_tool_count": len(manifest.tools),
                "curated_tool_count": len(manifest.tools),
                "excluded_count": 0,
            }
        else:
            use_offline = offline
            if not offline and not has_configured_llm_key(model):
                raise ExternalServiceError(
                    "No LLM API key configured (e.g., OPENAI_API_KEY / ANTHROPIC_API_KEY). "
                    "Pass --offline for deterministic heuristic curation or --raw for 1:1 mode."
                )
            manifest, stats = curate_spec(
                parsed_spec,
                max_tools=max_tools,
                model=model,
                offline=use_offline,
            )

        written_path = save_manifest(manifest, output, force=force)
        stdout_console.print(
            f"[green]Created[/green] {written_path} "
            f"(mode={stats.get('mode')}, tools={len(manifest.tools)}, excluded={len(manifest.excluded)})"
        )
    except KuratorError as exc:
        _exit_with_error(exc)


@app.command("validate")
def validate_cmd(
    manifest: Path = typer.Option(
        Path("tools.yaml"),
        "--manifest",
        "-m",
        help="Path to tools.yaml manifest.",
    ),
    spec: str | None = typer.Option(None, "--spec", "-s", help="Override OpenAPI spec path/URL."),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Fail on uncovered operations, unknown excluded IDs, and spec_hash drift.",
    ),
) -> None:
    """Validate tools.yaml against the OpenAPI specification and security rules."""
    try:
        loaded_manifest = load_manifest(manifest)
        spec_source = _resolve_spec_source(spec, loaded_manifest.source.spec, manifest)
        parsed_spec = parse_openapi(spec_source)
        result = validate_manifest(loaded_manifest, parsed_spec, strict=strict)

        for warn in result.warnings:
            stdout_console.print(f"[yellow]WARN[/yellow] [{warn.path}]: {warn.message}")
        for err in result.errors:
            stderr_console.print(f"[red]ERROR[/red] [{err.path}]: {err.message}")

        if not result.valid:
            raise typer.Exit(code=1)

        stdout_console.print(
            f"[green]VALID[/green] {manifest} "
            f"(tools={len(loaded_manifest.tools)}, excluded={len(loaded_manifest.excluded)}, "
            f"spec_coverage={result.coverage_ratio * 100:.1f}%)"
        )
    except KuratorError as exc:
        _exit_with_error(exc)


@app.command("serve")
def serve_cmd(
    manifest: Path = typer.Option(
        Path("tools.yaml"),
        "--manifest",
        "-m",
        help="Path to tools.yaml manifest.",
    ),
    spec: str | None = typer.Option(None, "--spec", "-s", help="Override OpenAPI spec path/URL."),
    transport: Literal["stdio", "http"] = typer.Option(
        "stdio",
        "--transport",
        "-t",
        help="MCP transport mode: stdio or http (Streamable HTTP).",
    ),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host for HTTP transport."),
    port: int = typer.Option(8080, "--port", help="Bind port for HTTP transport."),
    readonly: bool = typer.Option(
        False,
        "--readonly",
        help="Disable all tools executing POST, PUT, PATCH, or DELETE methods.",
    ),
    base_url: str | None = typer.Option(
        None,
        "--base-url",
        help="Override upstream API base URL.",
    ),
) -> None:
    """Start the Kurator MCP server from a validated tools.yaml manifest."""
    try:
        loaded_manifest = load_manifest(manifest)
        spec_source = _resolve_spec_source(spec, loaded_manifest.source.spec, manifest)
        parsed_spec = parse_openapi(spec_source)
        validation = validate_manifest(loaded_manifest, parsed_spec, strict=False)
        if not validation.valid:
            msg = "; ".join(f"{e.path}: {e.message}" for e in validation.errors)
            stderr_console.print(f"[red]Manifest validation failed:[/red] {msg}")
            raise typer.Exit(code=1)

        runtime = KuratorRuntime(
            loaded_manifest,
            parsed_spec,
            readonly=readonly,
            base_url_override=base_url,
        )
        stderr_console.print(
            f"[cyan]kurator serve[/cyan] transport={transport} readonly={readonly} "
            f"tools={len(runtime.list_tools())}"
        )
        if transport == "stdio":
            asyncio.run(run_stdio_server(runtime))
        else:
            run_http_server(runtime, host=host, port=port)
    except KuratorError as exc:
        _exit_with_error(exc)


@app.command("eval")
def eval_cmd(
    manifest: Path = typer.Option(
        Path("tools.yaml"),
        "--manifest",
        "-m",
        help="Path to tools.yaml manifest.",
    ),
    spec: str | None = typer.Option(None, "--spec", "-s", help="Override OpenAPI spec path/URL."),
    tasks: int = typer.Option(30, "--tasks", min=1, max=200, help="Number of tasks to evaluate."),
    runs: int = typer.Option(1, "--runs", min=1, max=10, help="Runs per task."),
    report: Literal["md", "html"] = typer.Option(
        "md",
        "--report",
        help="Report format: md or html.",
    ),
    output: Path | None = typer.Option(None, "--output", "-o", help="Write report to file path."),
    json_out: Path | None = typer.Option(None, "--json-out", help="Write raw JSON metrics report."),
    model: str | None = typer.Option(None, "--model", help="LLM model for live eval."),
    min_success: float = typer.Option(
        0.0,
        "--min-success",
        min=0.0,
        max=1.0,
        help="Minimum curated success rate (0.0-1.0); exits with code 1 if below.",
    ),
    base_url: str | None = typer.Option(
        None,
        "--base-url",
        help="Explicit sandbox API URL (default uses built-in OpenAPI mock).",
    ),
    offline: bool = typer.Option(
        False,
        "--offline",
        help="Run deterministic offline benchmark without calling external LLMs.",
    ),
    readonly: bool = typer.Option(False, "--readonly", help="Run eval in readonly mode."),
    allow_writes: bool = typer.Option(
        False,
        "--allow-writes",
        help="Allow mutating HTTP requests when --base-url sandbox is specified.",
    ),
) -> None:
    """Evaluate Raw vs Curated MCP toolsets and emit Markdown or HTML comparison reports."""
    try:
        loaded_manifest = load_manifest(manifest)
        spec_source = _resolve_spec_source(spec, loaded_manifest.source.spec, manifest)
        parsed_spec = parse_openapi(spec_source)

        if not offline and not has_configured_llm_key(model):
            raise ExternalServiceError(
                "No LLM API key configured for live eval. Pass --offline for deterministic "
                "offline benchmarking, or configure OPENAI_API_KEY / ANTHROPIC_API_KEY."
            )

        eval_report = asyncio.run(
            run_eval(
                parsed_spec,
                loaded_manifest,
                manifest_path=str(manifest),
                tasks_count=tasks,
                runs=runs,
                model=model,
                offline=offline,
                base_url=base_url,
                readonly=readonly,
                allow_writes=allow_writes,
            )
        )

        rendered = (
            render_html_report(eval_report)
            if report == "html"
            else render_markdown_report(eval_report)
        )

        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
            stdout_console.print(f"[green]Wrote eval report[/green] -> {output}")
        else:
            stdout_console.print(rendered)

        if json_out is not None:
            json_out.parent.mkdir(parents=True, exist_ok=True)
            json_out.write_text(
                json.dumps(eval_report.model_dump(), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

        if eval_report.curated_metrics.success_rate < min_success:
            stderr_console.print(
                f"[red]Curated success rate {eval_report.curated_metrics.success_rate:.2%} "
                f"is below --min-success {min_success:.2%}[/red]"
            )
            raise typer.Exit(code=1)
    except KuratorError as exc:
        _exit_with_error(exc)


@app.command("sync")
def sync_cmd(
    spec: str = typer.Argument(..., help="Path or URL to the updated OpenAPI specification."),
    manifest: Path = typer.Option(
        Path("tools.yaml"),
        "--manifest",
        "-m",
        help="Path to existing tools.yaml manifest.",
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Apply non-destructive updates to tools.yaml while preserving manual tool edits.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Print proposed diff without modifying tools.yaml (default unless --apply).",
    ),
    old_spec: str | None = typer.Option(
        None,
        "--old-spec",
        help="Optional previous OpenAPI spec path for granular parameter signature diffs.",
    ),
) -> None:
    """Compare an updated OpenAPI spec against tools.yaml and safely reconcile changes."""
    try:
        loaded_manifest = load_manifest(manifest)
        new_spec_model = parse_openapi(spec)
        old_spec_model = parse_openapi(old_spec) if old_spec else None
        diff = compute_sync_diff(loaded_manifest, new_spec_model, old_spec_model)

        table = Table(title=f"Kurator Sync Diff ({manifest})")
        table.add_column("Aspect", style="bold")
        table.add_column("Details")
        table.add_row("Spec Hash Changed", "Yes" if diff.spec_hash_changed else "No")
        table.add_row("Added Operations", ", ".join(diff.added_operations) or "—")
        table.add_row("Removed Operations", ", ".join(diff.removed_operations) or "—")
        table.add_row("Affected Tools", ", ".join(diff.affected_tools) or "None")
        table.add_row("Preserved Tools", ", ".join(diff.unchanged_tools) or "None")
        stdout_console.print(table)

        for change in diff.changed_operations:
            stdout_console.print(
                f"  - [{change.change_type.upper()}] {change.operation_id}: {change.details}"
            )

        if apply and not dry_run:
            updated = apply_sync(loaded_manifest, new_spec_model, diff)
            save_manifest(updated, manifest, force=True)
            stdout_console.print(
                f"[green]Synced[/green] {manifest} non-destructively "
                "(all existing manual tools preserved)."
            )
    except KuratorError as exc:
        _exit_with_error(exc)


def _is_loopback_host(host: str) -> bool:
    cleaned = host.strip().lower()
    if cleaned == "localhost":
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


@app.command("studio")
def studio_cmd(
    host: str = typer.Option(
        "127.0.0.1",
        "--host",
        help="Bind host for Kurator Studio web server (non-loopback requires KURATOR_STUDIO_TOKEN).",
    ),
    port: int = typer.Option(8000, "--port", help="Bind port for Kurator Studio web server."),
    allow_llm_eval: bool = typer.Option(
        False,
        "--allow-llm-eval",
        help="Enable live LLM evaluation mode on /api/v1/eval.",
    ),
) -> None:
    """Start the Kurator Web Studio & Editorial Landing server."""
    import uvicorn

    from kurator.web.app import create_web_app

    try:
        studio_token = os.environ.get("KURATOR_STUDIO_TOKEN", "").strip() or None
        if not _is_loopback_host(host) and not studio_token:
            raise ValidationError(
                f"Refusing to bind Kurator Studio to non-loopback host '{host}' without "
                "KURATOR_STUDIO_TOKEN set in the environment."
            )

        web_app = create_web_app(studio_token=studio_token, allow_llm_eval=allow_llm_eval)
        stderr_console.print(f"[cyan]Kurator Studio[/cyan] listening on http://{host}:{port}")
        uvicorn.run(web_app, host=host, port=port, log_level="info")
    except KuratorError as exc:
        _exit_with_error(exc)


def main() -> None:
    """CLI entrypoint."""
    app()


if __name__ == "__main__":
    main()
