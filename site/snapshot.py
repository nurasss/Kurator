"""Refresh the offline examples from the checked-in specs and manifests."""

import json
from pathlib import Path

import yaml

from kurator.curate.tokens import measure_manifest_schema_tokens
from kurator.ingest import build_raw_manifest, parse_openapi
from kurator.manifest.io import load_manifest
from kurator.manifest.validator import validate_manifest


def snapshot(slug: str) -> dict[str, object]:
    folder = Path(__file__).resolve().parents[1] / "examples" / slug
    spec = parse_openapi(str(folder / "openapi.yaml"))
    manifest = load_manifest(folder / "tools.yaml")
    validation = validate_manifest(manifest, spec, strict=True)
    if not validation.valid:
        raise ValueError(validation.errors)
    operations = {op.operation_id: f"{op.method} {op.path}" for op in spec.operations}
    tools = []
    for tool in manifest.tools:
        tools.append(
            {
                "name": tool.name,
                "description": tool.description,
                "steps": [operations[step.call] for step in tool.steps],
                "readonly": manifest.compute_effective_readonly(tool, spec),
                "yaml": yaml.safe_dump(
                    tool.model_dump(exclude_none=True, exclude_defaults=True),
                    sort_keys=False,
                    allow_unicode=True,
                ),
            }
        )
    return {
        "slug": slug,
        "operations": len(operations),
        "rawTokens": measure_manifest_schema_tokens(build_raw_manifest(spec)),
        "tokens": measure_manifest_schema_tokens(manifest),
        "tools": tools,
    }


if __name__ == "__main__":
    data = [snapshot(name) for name in ("github-dev", "kaspi-merchant-kz")]
    Path(__file__).with_name("samples.js").write_text(
        "const samples = " + json.dumps(data, ensure_ascii=False, indent=2) + ";\n",
        encoding="utf-8",
    )
