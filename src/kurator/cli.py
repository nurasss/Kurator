"""Kurator Typer CLI entrypoint (init, serve, validate, eval, sync, studio)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Literal, NoReturn

import typer
from rich.console import Console
from rich.table import Table

from kurator import __version__
from kurator.curate import curate_spec, require_llm_key
from kurator.ecosystem import app as ecosystem_app
from kurator.evalkit import (
    load_benchmark_dataset,
    render_html_report,
    render_markdown_report,
    run_eval,
)
from kurator.exceptions import KuratorError, ValidationError
from kurator.experiments import compare_models, discover_ollama, intelligent_manifest, optimize
from kurator.ingest import build_raw_manifest, is_http_url, parse_openapi
from kurator.manifest import (
    apply_sync,
    compute_sync_diff,
    load_manifest,
    save_manifest,
    validate_manifest,
)
from kurator.runtime import (
    ExecutionBudget,
    KuratorRuntime,
    run_http_server,
    run_stdio_server,
)
from kurator.runtime.server import is_loopback_host as _is_loopback_host

app = typer.Typer(
    name="kurator",
    help="Open-source curator of MCP servers from OpenAPI 3.x specifications.",
    no_args_is_help=True,
    add_completion=False,
)

stdout_console = Console()
app.add_typer(ecosystem_app, name="ecosystem")
stderr_console = Console(stderr=True)


def _exit_with_error(exc: KuratorError) -> NoReturn:
    code = getattr(exc, "exit_code", 1)
    error_type = getattr(exc, "error_type", "kurator_error")
    stderr_console.print(
        f"[bold red]Error \\[{error_type}] (exit {code}):[/bold red] {exc}", soft_wrap=True
    )
    raise typer.Exit(code=code)


def _manifest_spec_source(spec: str, manifest_path: Path) -> str:
    """Store local inputs relative to the manifest, including sibling directories."""
    if is_http_url(spec):
        return spec
    source = Path(spec).resolve()
    try:
        relative = Path(os.path.relpath(source, manifest_path.resolve().parent)).as_posix()
    except ValueError:  # Different Windows drives
        return source.as_posix()
    return relative if relative.startswith("../") else f"./{relative}"


def _resolve_spec_source(spec_override: str | None, manifest_spec: str, manifest_path: Path) -> str:
    chosen = spec_override or manifest_spec
    if is_http_url(chosen):
        return chosen
    if spec_override and Path(chosen).exists():
        return chosen
    rel = (manifest_path.resolve().parent / chosen).resolve()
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
    smart: bool = typer.Option(False, "--smart", help="Offline domain grouping and GET chains."),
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
        parsed_spec.spec_source = _manifest_spec_source(spec, output)

        for warning in parsed_spec.quality.warnings:
            stderr_console.print(f"[yellow]Warning:[/yellow] {warning}")

        if smart and (raw or model):
            raise ValidationError("--smart is an offline mode. Omit --raw and --model.")
        if smart:
            manifest = intelligent_manifest(parsed_spec, max_tools)
            stats: dict[str, object] = {"mode": "smart"}
        elif raw:
            manifest = build_raw_manifest(parsed_spec)
            stats = {
                "mode": "raw",
                "raw_tool_count": len(manifest.tools),
                "curated_tool_count": len(manifest.tools),
                "excluded_count": 0,
            }
        else:
            use_offline = offline
            if not offline:
                require_llm_key(
                    model, purpose="Live LLM curation (pass --offline or --raw instead)"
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
        curate_warnings = stats.get("warnings")
        for warning in curate_warnings if isinstance(curate_warnings, list) else []:
            stderr_console.print(f"[yellow]Warning:[/yellow] {warning}")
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
            stdout_console.print(f"WARN [{warn.path}]: {warn.message}", markup=False, style="yellow", soft_wrap=True)
        for err in result.errors:
            stderr_console.print(f"ERROR [{err.path}]: {err.message}", markup=False, style="red", soft_wrap=True)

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
        True,
        "--readonly/--no-readonly",
        help="Disable tools executing POST, PUT, PATCH, or DELETE methods (default: enabled).",
    ),
    allow_writes: bool = typer.Option(
        False,
        "--allow-writes",
        help="Explicitly permit mutating tools (POST, PUT, PATCH, DELETE).",
    ),
    strict: bool = typer.Option(
        True,
        "--strict/--no-strict",
        help="Run strict manifest validation before serving (default: enabled).",
    ),
    allow_private_urls: bool = typer.Option(
        False,
        "--allow-private-urls",
        help="Allow calling private/loopback upstream API URLs (for local sandboxes).",
    ),
    timeout: float = typer.Option(
        30.0,
        "--timeout",
        min=1.0,
        max=600.0,
        help="Total per-tool timeout in seconds.",
    ),
    step_timeout: float = typer.Option(
        15.0,
        "--step-timeout",
        min=0.5,
        max=300.0,
        help="Per-HTTP-step timeout in seconds.",
    ),
    max_http_bytes: int = typer.Option(
        1_048_576,
        "--max-http-bytes",
        min=256,
        max=50_000_000,
        help="Maximum upstream HTTP response body size before stream abort.",
    ),
    max_tool_calls: int = typer.Option(
        100,
        "--max-tool-calls",
        min=1,
        max=10000,
        help="Maximum burst size for MCP calls, replenished evenly over 60 seconds.",
    ),
    base_url: str | None = typer.Option(
        None,
        "--base-url",
        help="Override upstream API base URL.",
    ),
) -> None:
    """Start the Kurator MCP server from a validated tools.yaml manifest."""
    try:
        effective_readonly = False if allow_writes else readonly
        mcp_token = os.environ.get("KURATOR_MCP_TOKEN", "").strip() or None
        if transport == "http" and not _is_loopback_host(host) and not mcp_token:
            raise ValidationError(
                f"Refusing to bind Kurator MCP HTTP server to non-loopback host '{host}' without "
                "KURATOR_MCP_TOKEN set in the environment."
            )

        loaded_manifest = load_manifest(manifest)
        spec_source = _resolve_spec_source(spec, loaded_manifest.source.spec, manifest)
        parsed_spec = parse_openapi(spec_source)
        validation = validate_manifest(loaded_manifest, parsed_spec, strict=strict)
        if not validation.valid:
            msg = "; ".join(f"{e.path}: {e.message}" for e in validation.errors)
            stderr_console.print(f"[red]Manifest validation failed:[/red] {msg}")
            raise typer.Exit(code=1)

        budget = ExecutionBudget(
            max_http_bytes=max_http_bytes,
            step_timeout_seconds=step_timeout,
            tool_timeout_seconds=timeout,
            max_tool_calls=max_tool_calls,
        )
        runtime = KuratorRuntime(
            loaded_manifest,
            parsed_spec,
            readonly=effective_readonly,
            base_url_override=base_url,
            allow_private_urls=allow_private_urls,
            budget=budget,
        )
        stderr_console.print(
            f"[cyan]kurator serve[/cyan] transport={transport} readonly={effective_readonly} "
            f"tools={len(runtime.list_tools())}"
        )
        if transport == "stdio":
            asyncio.run(run_stdio_server(runtime))
        else:
            run_http_server(
                runtime,
                host=host,
                port=port,
                auth_token=mcp_token,
            )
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
    dataset: Path | None = typer.Option(
        None,
        "--dataset",
        "-d",
        help="Independent benchmark dataset YAML/JSON file.",
    ),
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
        help="Minimum overall curated success rate (0.0-1.0); exits with code 1 if below.",
    ),
    min_in_scope_success: float = typer.Option(
        0.0,
        "--min-in-scope-success",
        min=0.0,
        max=1.0,
        help="Minimum in-scope curated success rate (0.0-1.0); exits with code 1 if below.",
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
    scope_guard: bool = typer.Option(False, "--scope-guard", help="Offline only. Abstain on closer excluded intents."),
    allow_writes: bool = typer.Option(
        False,
        "--allow-writes",
        help="Allow mutating HTTP requests when --base-url sandbox is specified.",
    ),
    allow_private_urls: bool = typer.Option(
        False,
        "--allow-private-urls",
        help="Allow private/loopback sandbox URLs with --base-url.",
    ),
) -> None:
    """Evaluate Raw Full, Raw Matched, and Curated MCP toolsets and emit comparison reports."""
    try:
        loaded_manifest = load_manifest(manifest)
        spec_source = _resolve_spec_source(spec, loaded_manifest.source.spec, manifest)
        parsed_spec = parse_openapi(spec_source)
        loaded_dataset = load_benchmark_dataset(dataset) if dataset is not None else None
        if scope_guard and not offline:
            raise ValidationError("--scope-guard requires --offline.")

        if not offline:
            require_llm_key(model, purpose="Live eval (pass --offline instead)")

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
                allow_private_urls=allow_private_urls,
                dataset=loaded_dataset,
                scope_guard=scope_guard,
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
                f"[red]Curated overall success rate {eval_report.curated_metrics.success_rate:.2%} "
                f"is below --min-success {min_success:.2%}[/red]"
            )
            raise typer.Exit(code=1)
        if eval_report.curated_metrics.in_scope_success_rate < min_in_scope_success:
            stderr_console.print(
                f"[red]Curated in-scope success rate {eval_report.curated_metrics.in_scope_success_rate:.2%} "
                f"is below --min-in-scope-success {min_in_scope_success:.2%}[/red]"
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
        help="Previous OpenAPI path or URL for parameter, request and response schema diffs.",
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
                f"  - [{change.change_type.upper()}] {change.operation_id}: {change.details}",
                markup=False,
            )

        if apply and not dry_run:
            updated = apply_sync(loaded_manifest, new_spec_model, diff)
            updated.source.spec = _manifest_spec_source(spec, manifest)
            checked = validate_manifest(updated, new_spec_model, strict=True)
            if not checked.valid:
                for issue in checked.errors:
                    stderr_console.print(f"{issue.path}: {issue.message}", markup=False)
                raise ValidationError(
                    "Sync would leave an invalid manifest. No changes written. "
                    "Fix the affected tools before applying the update."
                )
            save_manifest(updated, manifest, force=True)
            stdout_console.print(
                f"[green]Synced[/green] {manifest} non-destructively "
                "(all existing manual tools preserved)."
            )
    except KuratorError as exc:
        _exit_with_error(exc)


@app.command("optimize")
def optimize_cmd(
    spec: str,
    dataset: Path = typer.Option(..., "--dataset"),
    output: Path = typer.Option(Path("optimized.yaml"), "--output", "-o"),
    budget: list[int] = typer.Option([3, 5, 8, 12], "--budget", min=1, max=12),
    force: bool = typer.Option(False, "--force"),
) -> None:
    """Search offline candidates and evaluate the winner on untouched prompts."""
    try:
        report = output.with_suffix(".optimization.json")
        if report.exists() and not force:
            raise ValidationError(f"Report already exists: {report}")
        if any(path.resolve() in (dataset.resolve(), Path(spec).resolve() if not is_http_url(spec) else None)
               for path in (output, report)):
            raise ValidationError("Output paths must differ from the spec and dataset.")
        parsed = parse_openapi(spec)
        parsed.spec_source = _manifest_spec_source(spec, output)
        winner, stats = asyncio.run(optimize(parsed, load_benchmark_dataset(dataset), budget))
        save_manifest(winner, output, force=force)
        report.write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
        typer.echo(f"Selected {stats['winner']}. Manifest {output}, report {report}")
    except KuratorError as exc:
        _exit_with_error(exc)


@app.command("compare")
def compare_cmd(
    dataset: Path = typer.Option(..., "--dataset"),
    models: list[str] = typer.Option(..., "--model", help="Repeat for each model, or use offline or ollama/auto."),
    manifest: Path = typer.Option(Path("tools.yaml"), "--manifest", "-m"),
    runs: int = typer.Option(1, "--runs", min=1, max=20),
) -> None:
    """Compare models against the same dataset and mock API. Emit JSON to stdout."""
    try:
        loaded = load_manifest(manifest)
        parsed = parse_openapi(_resolve_spec_source(None, loaded.source.spec, manifest))
        resolved = []
        for name in models:
            if name == "ollama/auto":
                installed = discover_ollama()
                if not installed:
                    raise ValidationError("No local models. Run ollama pull MODEL first.")
                name = installed[0]
            resolved.append(name)
        rows = asyncio.run(compare_models(parsed, loaded, load_benchmark_dataset(dataset), resolved, runs))
        typer.echo(json.dumps(rows, ensure_ascii=False, indent=2))
    except KuratorError as exc:
        _exit_with_error(exc)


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


def _make_output_encoding_safe(argv: list[str]) -> None:
    """Keep report output independent of the console code page (e.g. cp1252 on Windows).

    Redirected streams become UTF-8; interactive consoles keep their encoding. Both use
    ``errors="replace"`` so an unencodable character can never crash a command. ``serve`` is
    left alone because its stdout carries the MCP stdio protocol.
    """
    if "serve" in argv:
        return
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            if stream.isatty():
                reconfigure(errors="replace")
            else:
                reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            continue


def main() -> None:
    """CLI entrypoint."""
    _make_output_encoding_safe(sys.argv[1:])
    app()


if __name__ == "__main__":
    main()
