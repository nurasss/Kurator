"""Loaders and validators for independent EvalKit benchmark datasets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError as PydanticValidationError

from kurator.evalkit.models import BenchmarkDataset
from kurator.exceptions import ValidationError
from kurator.ingest.models import OpenAPISpecModel

_BUNDLED_DATASET_FILENAMES: dict[str, str] = {
    "github-dev": "github-dev.yaml",
    "kaspi-merchant-kz": "demo-marketplace-kz.yaml",
    "demo-marketplace-kz": "demo-marketplace-kz.yaml",
}


def find_bundled_dataset_path(slug: str) -> Path | None:
    """Locate a bundled benchmark dataset YAML for a known demo slug, if present."""
    filename = _BUNDLED_DATASET_FILENAMES.get(slug)
    if filename is None:
        return None
    candidates = [
        Path(__file__).resolve().parents[1] / "data" / "benchmarks" / filename,
        Path.cwd() / "benchmarks" / filename,
        Path(__file__).resolve().parents[3] / "benchmarks" / filename,
        Path("/app/benchmarks") / filename,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def load_benchmark_dataset(path: str | Path) -> BenchmarkDataset:
    """Load and validate a benchmark dataset YAML or JSON file."""
    target = Path(path)
    if not target.is_file():
        raise ValidationError(f"Benchmark dataset file not found: '{target}'.")

    raw_text = target.read_text(encoding="utf-8")
    try:
        if target.suffix.lower() == ".json":
            raw_obj: Any = json.loads(raw_text)
        else:
            raw_obj = yaml.safe_load(raw_text)
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise ValidationError(f"Failed to parse benchmark dataset '{target}': {exc}") from exc

    if not isinstance(raw_obj, dict):
        raise ValidationError(f"Benchmark dataset '{target}' must be a top-level mapping/object.")

    try:
        return BenchmarkDataset.model_validate(raw_obj)
    except PydanticValidationError as exc:
        raise ValidationError(f"Invalid benchmark dataset schema in '{target}': {exc}") from exc


def validate_dataset_against_spec(dataset: BenchmarkDataset, spec: OpenAPISpecModel) -> None:
    """Verify every expected_operations and forbidden_operations reference exists in spec."""
    known_ops = spec.operation_ids
    missing: list[str] = []
    for task in dataset.tasks:
        for op_id in (*task.expected_operations, *task.forbidden_operations):
            if op_id not in known_ops:
                missing.append(f"{task.id}: unknown operation '{op_id}'")
    if missing:
        raise ValidationError(
            f"Benchmark dataset '{dataset.name}' references operations missing from OpenAPI spec "
            f"'{spec.title}': {'; '.join(missing)}"
        )
