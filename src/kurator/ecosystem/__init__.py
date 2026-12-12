"""Project generation, integrations, local catalog and standalone stdio hosting."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import typer

from kurator.ecosystem.project import (
    Bundle,
    catalog_entries,
    check_name,
    generate_project,
    integration,
)
from kurator.ecosystem.runtime import ClientCredentials, Metrics, project_runtime, serve_project
from kurator.exceptions import KuratorError, ValidationError

__all__ = [
    "Bundle",
    "ClientCredentials",
    "Metrics",
    "app",
    "generate_project",
    "project_runtime",
    "serve_project",
]

app = typer.Typer(help="Package, discover and run standalone MCP projects.", no_args_is_help=True)
catalog = typer.Typer(help="Search and reuse local manifest bundles.", no_args_is_help=True)
app.add_typer(catalog, name="catalog")


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except KuratorError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(exc.exit_code) from exc
    except (OSError, UnicodeError) as exc:
        typer.echo(
            f"File error: {type(exc).__name__}. Check paths and use a new output directory.",
            err=True,
        )
        raise typer.Exit(1) from exc


@app.command()
def generate(
    destination: Path,
    name: str = typer.Option(..., "--name"),
    manifest: Path = typer.Option(Path("tools.yaml"), "--manifest", "-m"),
    wheel: Path | None = typer.Option(None, "--wheel", help="Bundle a trusted Kurator release wheel."),
) -> None:
    """Generate a self-contained project directory from a local manifest."""
    with _errors():
        generate_project(Bundle.read(manifest), destination, name, wheel)
        typer.echo(f"Generated {destination}")


@app.command()
def config(name: str, client: str = typer.Option("claude", "--client")) -> None:
    """Print configuration for an installed project (claude, vscode, codex)."""
    with _errors():
        typer.echo(integration(name, client))


@app.command()
def serve(manifest: Path = typer.Option(Path("tools.yaml"), "--manifest", "-m")) -> None:
    """Serve a validated local project on stdio in read-only mode."""
    with _errors():
        serve_project(manifest)


@catalog.command()
def search(query: str = typer.Argument(""), root: Path | None = None) -> None:
    """Search names, descriptions and tools. Defaults to packaged examples."""
    with _errors():
        matches = []
        for name, path in catalog_entries(root).items():
            try:
                check_name(name)
                bundle = Bundle.read(path, confined=True)
            except (KuratorError, OSError, UnicodeError):
                typer.echo(f"Skipping invalid bundle {name!r}", err=True)
                continue
            tools = bundle.manifest.tools
            fields = [name, bundle.spec.title, bundle.spec.description]
            fields.extend(f"{tool.name} {tool.description}" for tool in tools)
            if query.casefold() in " ".join(fields).casefold():
                matches.append(
                    {"name": name, "title": bundle.spec.title, "tools": [t.name for t in tools]}
                )
        typer.echo(json.dumps(matches, indent=2))


@catalog.command()
def add(
    name: str,
    root: Path = typer.Option(..., "--root"),
    manifest: Path = typer.Option(Path("tools.yaml"), "--manifest", "-m"),
) -> None:
    """Copy an inspected local bundle to a private catalog."""
    with _errors():
        check_name(name)
        Bundle.read(manifest).write(root / name)
        typer.echo(f"Added {name}")


@catalog.command()
def export(name: str, destination: Path, root: Path | None = None) -> None:
    """Copy a catalog bundle into a new working directory."""
    with _errors():
        check_name(name)
        path = catalog_entries(root).get(name)
        if not path:
            raise ValidationError("Catalog entry not found.")
        Bundle.read(path, confined=True).write(destination)
        typer.echo(f"Exported {name} to {destination}")
