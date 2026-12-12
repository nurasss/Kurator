"""Benchmark the published schemas using Kurator's local mock, never the production APIs."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from kurator.evalkit import run_eval
from kurator.experiments import intelligent_manifest
from kurator.ingest import parse_openapi

REGISTRY = "https://api.apis.guru/v2/specs/"
SOURCES = {
    "petstore": "https://petstore3.swagger.io/api/v3/openapi.json",
    "books": REGISTRY + "nytimes.com/books_api/3.0.0/openapi.json",
    "popular": REGISTRY + "nytimes.com/most_popular_api/2.0.0/openapi.json",
    "reviews": REGISTRY + "nytimes.com/movie_reviews/2.0.0/openapi.json",
    "stories": REGISTRY + "nytimes.com/top_stories/2.0.0/openapi.json",
    "weather": REGISTRY + "visualcrossing.com/weather/4.6/openapi.json",
}


async def benchmark(path: Path, names: list[str]) -> None:
    results: dict[str, Any] = {}
    for name in names:
        url = SOURCES[name]
        try:
            spec = parse_openapi(url)
            manifest = intelligent_manifest(spec, 8)
            report = await run_eval(spec, manifest, offline=True, readonly=True, tasks_count=20)
            results[name] = {
                "source": url,
                "hash": spec.spec_hash,
                "title": spec.title,
                "operations": len(spec.operations),
                "tasks": report.tasks_count,
                "raw_full": report.raw_metrics.model_dump(),
                "raw_matched": report.raw_matched_metrics.model_dump(),
                "curated": report.curated_metrics.model_dump(),
            }
            print(name, len(spec.operations), report.tasks_count, flush=True)
        except Exception as exc:
            results[name] = {"source": url, "error": str(exc)}
            print(name, str(exc)[:180], flush=True)
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    if any("error" in row for row in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--api", choices=list(SOURCES), action="append")
    args = parser.parse_args()
    asyncio.run(benchmark(args.output, args.api or list(SOURCES)))
