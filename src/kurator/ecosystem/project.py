"""Validated local manifest bundles and installable MCP projects."""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from kurator import __version__
from kurator.exceptions import ValidationError
from kurator.ingest import OpenAPISpecModel, is_http_url, parse_openapi
from kurator.ingest.loader import MAX_SPEC_BYTES
from kurator.manifest import Manifest, dump_manifest, load_manifest, validate_manifest


def check_name(name: str) -> None:
    if not re.fullmatch("[a-z][a-z0-9-]{0,61}[a-z0-9]", name):
        raise ValidationError("Use a 2–63 character lowercase project name, e.g. orders-mcp.")


@dataclass
class Bundle:
    manifest: Manifest
    spec: OpenAPISpecModel
    document: str

    @classmethod
    def read(cls, path: Path, *, confined: bool = False) -> Bundle:
        if confined and path.is_symlink():
            raise ValidationError("Catalog manifests must be local files.")
        manifest = load_manifest(path)
        if is_http_url(manifest.source.spec):
            raise ValidationError("Use a local OpenAPI file when packaging a project.")
        source = (path.parent / manifest.source.spec).resolve()
        if confined and not source.is_relative_to(path.parent.resolve()):
            raise ValidationError("Catalog specification must be inside its bundle.")
        if not source.is_file():
            raise ValidationError("Local OpenAPI file not found.")
        with source.open("rb") as stream:
            payload = stream.read(MAX_SPEC_BYTES + 1)
        if len(payload) > MAX_SPEC_BYTES:
            raise ValidationError("OpenAPI document exceeds the input limit.")
        document = payload.decode("utf-8")
        spec = parse_openapi(source, content=document)
        result = validate_manifest(manifest, spec, strict=True)
        if result.errors:
            raise ValidationError(
                f"Invalid project at {result.errors[0].path}. Run kurator validate --strict."
            )
        manifest.source.spec = "./openapi.yaml"
        return cls(manifest, spec, document)

    def write(self, destination: Path) -> None:
        destination.mkdir(parents=True, exist_ok=False)
        (destination / "tools.yaml").write_text(dump_manifest(self.manifest), encoding="utf-8")
        (destination / "openapi.yaml").write_text(self.document, encoding="utf-8")


def catalog_entries(root: Path | None) -> dict[str, Path]:
    """Find immediate children only. Installed packages include the bundled examples."""
    if root is None:
        root = Path(str(files("kurator").joinpath("data", "examples")))
        if not root.exists():
            root = Path(__file__).resolve().parents[3] / "examples"
    return {
        p.name: p / "tools.yaml"
        for p in sorted(root.iterdir())
        if p.is_dir() and not p.is_symlink() and (p / "tools.yaml").is_file()
    }


def integration(name: str, client: str) -> str:
    check_name(name)
    if client == "codex":
        return f'[mcp_servers.{name}]\ncommand = "{name}"\nargs = []'
    if client not in {"claude", "vscode"}:
        raise ValidationError("Choose claude, vscode or codex.")
    key = "servers" if client == "vscode" else "mcpServers"
    return json.dumps({key: {name: {"command": name, "args": []}}}, indent=2)


def generate_project(bundle: Bundle, destination: Path, name: str, wheel: Path | None = None) -> None:
    check_name(name)
    if wheel and (not wheel.is_file() or wheel.name != f"kurator_mcp-{__version__}-py3-none-any.whl"):
        raise ValidationError(f"Provide the Kurator {__version__} release wheel.")
    destination.mkdir(parents=True, exist_ok=False)
    if wheel:
        shutil.copyfile(wheel, destination / wheel.name)
    copy_wheel = f"COPY {wheel.name} ./\n" if wheel else ""
    dependency = f"./{wheel.name} " if wheel else ""
    module = name.replace("-", "_") + "_server"
    package = destination / "src" / module
    bundle.write(package)
    (package / "__init__.py").write_text(
        "from pathlib import Path\nfrom kurator.ecosystem import serve_project\n\n"
        'def main():\n    serve_project(Path(__file__).with_name("tools.yaml"))\n',
        encoding="utf-8",
    )
    (destination / "pyproject.toml").write_text(
        f"""[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "{name}"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["kurator-mcp>=0.5,<2"]

[project.scripts]
{name} = "{module}:main"

[tool.setuptools.package-data]
{module} = ["*.yaml"]
""",
        encoding="utf-8",
    )
    (destination / "Dockerfile").write_text(
        f"""FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src/ ./src/
{copy_wheel}RUN pip install --no-cache-dir {dependency}. && useradd --create-home kurator
USER kurator
ENTRYPOINT ["{name}"]
""",
        encoding="utf-8",
    )
    (destination / ".dockerignore").write_text(
        "*\n!pyproject.toml\n!src/\n!src/**\n" + (f"!{wheel.name}\n" if wheel else ""), encoding="utf-8"
    )
    for client in ("claude", "vscode", "codex"):
        extension = "toml" if client == "codex" else "json"
        (destination / f"{client}.{extension}").write_text(
            integration(name, client) + "\n", encoding="utf-8"
        )
    env = bundle.manifest.auth.env
    hint = f"Set `{env}` in the server environment. " if env else ""
    docker_env = f" -e {env}" if env else ""
    (destination / "README.md").write_text(
        f"""# {name}

{hint}Run `python -m pip install {dependency}.` then `{name}` for read-only MCP over stdio.
Merge the matching client config fragment into your MCP settings.
Keep credentials out of this project and review the bundled specification before sharing.

    docker build -t {name} .
    docker run --rm -i{docker_env} {name}
""",
        encoding="utf-8",
    )
