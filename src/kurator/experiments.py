"""Offline manifest search and controlled, fixed-dataset model comparisons."""

from __future__ import annotations

import hashlib
from typing import Any

import httpx

from kurator.curate import curate_spec, require_llm_key
from kurator.curate.intelligence import enhance_manifest, group_operations
from kurator.evalkit import run_eval
from kurator.evalkit.datasets import validate_dataset_against_spec
from kurator.evalkit.models import BenchmarkDataset, EvalReport
from kurator.exceptions import ExternalServiceError, ValidationError
from kurator.ingest import OpenAPISpecModel
from kurator.manifest import Manifest, validate_manifest


def discover_ollama() -> list[str]:
    """Discover installed models locally without pulling weights or changing the machine."""
    try:
        with httpx.Client(timeout=5, trust_env=False) as client:
            response = client.get("http://127.0.0.1:11434/api/tags")
            response.raise_for_status()
            models = response.json()["models"]
            return sorted({"ollama_chat/" + m["name"] for m in models if m.get("name")})
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ExternalServiceError(
            "Ollama unavailable on localhost:11434. Start ollama serve."
        ) from exc


def intelligent_manifest(spec: OpenAPISpecModel, limit: int) -> Manifest:
    """Balance domain coverage, retaining all slots if no compatible chain is found."""
    if not 1 <= limit <= 12:
        raise ValidationError("Smart mode supports 1 to 12 tools.")
    ordered = []
    for i, group in enumerate(group_operations(spec)):
        for op in group:
            ordered.append(op.model_copy(update={"tags": [f"domain_{i}", *op.tags]}))
    grouped = spec.model_copy(update={"operations": ordered})
    for budget in dict.fromkeys([max(2, limit - 1), limit] if limit > 2 else [limit]):
        candidate, _ = curate_spec(grouped, offline=True, max_tools=budget)
        extended = enhance_manifest(spec, candidate, max_tools=limit)
        if len(extended.tools) > len(candidate.tools) or budget == limit:
            _check(spec, extended)
            return extended
    raise ValidationError("No valid candidate.")


def _check(spec: OpenAPISpecModel, manifest: Manifest) -> None:
    result = validate_manifest(manifest, spec, strict=True)
    if not result.valid:
        raise ValidationError(result.errors[0].message)


def split_dataset(dataset: BenchmarkDataset) -> tuple[BenchmarkDataset, BenchmarkDataset]:
    """Keep duplicate prompts in one partition, independently of ordering and labels."""
    if len({t.id for t in dataset.tasks}) != len(dataset.tasks):
        raise ValidationError("Duplicate task identifiers are not allowed.")
    keys = [" ".join(t.prompt.casefold().split()) for t in dataset.tasks]
    distinct = sorted(set(keys), key=lambda text: hashlib.sha256(text.encode()).digest())
    if len(distinct) < 2:
        raise ValidationError("Optimization requires at least two distinct prompts.")
    held = set(distinct[: max(1, len(distinct) // 4)])

    def subset(test: bool) -> BenchmarkDataset:
        return dataset.model_copy(
            update={
                "name": dataset.name + ("-holdout" if test else "-selection"),
                "tasks": [
                    t for t, key in zip(dataset.tasks, keys, strict=True) if (key in held) == test
                ],
            }
        )

    return subset(False), subset(True)


def _summary(report: EvalReport) -> dict[str, Any]:
    return {
        "model": report.model,
        "dataset": report.dataset_name,
        "raw_full": report.raw_metrics.model_dump(),
        "raw_matched": report.raw_matched_metrics.model_dump(),
        "curated": report.curated_metrics.model_dump(),
    }


async def optimize(
    spec: OpenAPISpecModel, dataset: BenchmarkDataset, budgets: list[int]
) -> tuple[Manifest, dict[str, Any]]:
    validate_dataset_against_spec(dataset, spec)
    train, test = split_dataset(dataset)
    if not budgets or any(not 1 <= n <= 12 for n in budgets):
        raise ValidationError("Provide tool budgets between 1 and 12.")
    candidates: list[tuple[str, Manifest, EvalReport]] = []
    seen: set[str] = set()

    async def measure(manifest: Manifest, tasks: BenchmarkDataset) -> EvalReport:
        return await run_eval(
            spec,
            manifest,
            dataset=tasks,
            tasks_count=len(tasks.tasks),
            runs=1,
            offline=True,
            scope_guard=True,
        )

    async def consider(label: str, manifest: Manifest) -> None:
        key = manifest.model_dump_json()
        if (
            key in seen
            or not manifest.tools
            or not validate_manifest(manifest, spec, strict=True).valid
        ):
            return
        seen.add(key)
        candidates.append((label, manifest, await measure(manifest, train)))

    for budget in sorted(set(budgets)):
        base, _ = curate_spec(spec, max_tools=budget, offline=True)
        await consider(f"heuristic-{budget}", base)
        try:
            smart = intelligent_manifest(spec, budget)
        except ValidationError:
            continue
        await consider(f"smart-{budget}", smart)

    if not candidates:
        raise ValidationError("No valid, nonempty manifest candidates.")

    def rank(item: tuple[str, Manifest, EvalReport]) -> tuple[float, ...]:
        metrics = item[2].curated_metrics
        return (
            -metrics.unauthorized_call_rate,
            metrics.success_rate,
            metrics.task_coverage,
            metrics.argument_accuracy,
            -metrics.schema_tokens,
            -metrics.mcp_calls_per_task,
        )

    # Refine labels of missed operations using the spec only. Never copy prompts into tools.
    name, best, report = max(candidates, key=rank)
    missed = {
        op
        for t in report.traces
        if t.variant == "curated" and not t.success
        for op in t.expected_operations
        if op not in t.actual_operations
    }
    refined = best.model_copy(deep=True)
    for tool in refined.tools:
        ids = [step.call for step in tool.steps if step.call in missed]
        if ids and not tool.manual:
            tool.description = f"{', '.join(ids)}. {tool.description}"
    await consider(name + "-refined", refined)
    name, winner, _ = max(candidates, key=rank)
    final = await measure(winner, test)
    return winner, {
        "winner": name,
        "mode": "offline_synthetic",
        "scope_guard": True,
        "selection_ids": [t.id for t in train.tasks],
        "holdout_ids": [t.id for t in test.tasks],
        "candidates": [{"name": label, **_summary(r)} for label, _, r in candidates],
        "holdout": _summary(final),
    }


async def compare_models(
    spec: OpenAPISpecModel,
    manifest: Manifest,
    dataset: BenchmarkDataset,
    models: list[str],
    runs: int,
) -> list[dict[str, Any]]:
    _check(spec, manifest)
    validate_dataset_against_spec(dataset, spec)
    if not dataset.tasks or not models:
        raise ValidationError("Specify models and a nonempty dataset.")
    for model in models:
        if model != "offline":
            require_llm_key(model, purpose="Model comparison")
    results = []
    for model in dict.fromkeys(models):
        report = await run_eval(
            spec,
            manifest,
            dataset=dataset,
            tasks_count=len(dataset.tasks),
            runs=runs,
            offline=model == "offline",
            model=model,
        )
        results.append(_summary(report))
    return results
