from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from kurator.cli import app
from kurator.evalkit.mock_server import _CompiledRoute
from kurator.evalkit.models import BenchmarkDataset, EvalTask
from kurator.exceptions import ValidationError
from kurator.experiments import discover_ollama, split_dataset
from kurator.ingest import parse_openapi


def test_relative_server_and_compound_path() -> None:
    spec = parse_openapi("https://demo.example/specs/v1.json", content="""
openapi: 3.0.3
info: {title: Library, version: "1"}
servers: [{url: /api/v3}]
paths:
  /stories/{section-name}.{format}:
    get:
      operationId: stories
      responses: {'200': {description: OK}}
""")
    assert spec.base_url == "https://demo.example/api/v3"
    route = _CompiledRoute(spec.operations[0])
    match = route.pattern.match("/stories/science.json")
    assert match and match.groups() == ("science", "json")
    assert route.param_names == ["section-name", "format"]


def test_holdout_does_not_split_equivalent_prompts() -> None:
    dataset = BenchmarkDataset(
        name="demo",
        spec="x",
        tasks=[
            EvalTask(id=str(i), prompt=p)
            for i, p in enumerate(["List Orders", "list   ORDERS", "get pet"])
        ],
    )
    train, test = split_dataset(dataset)
    assert bool(train.tasks) and bool(test.tasks)
    assert len(train.tasks) + len(test.tasks) == 3
    assert any({t.id for t in part.tasks} == {"0", "1"} for part in (train, test))
    dataset.tasks.reverse()
    assert {t.id for t in split_dataset(dataset)[1].tasks} == {t.id for t in test.tasks}
    dataset.tasks.append(dataset.tasks[0])
    with pytest.raises(ValidationError, match="Duplicate"):
        split_dataset(dataset)


def test_local_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    def get(client: httpx.Client, url: str) -> httpx.Response:
        assert url == "http://127.0.0.1:11434/api/tags"
        return httpx.Response(
            200, request=httpx.Request("GET", url), json={"models": [{"name": "demo:latest"}]}
        )

    monkeypatch.setattr(httpx.Client, "get", get)
    assert discover_ollama() == ["ollama_chat/demo:latest"]


def test_optimizer_cli_and_comparison(tmp_path: Path, sample_spec_file: Path) -> None:
    ds = tmp_path / "tasks.json"
    ds.write_text(
        json.dumps(
            {
                "name": "test",
                "spec": "orders",
                "tasks": [
                    {"id": "one", "prompt": "List orders", "expected_operations": ["listOrders"]},
                    {
                        "id": "two",
                        "prompt": "List orders with status paid",
                        "expected_operations": ["listOrders"],
                    },
                    {"id": "three", "prompt": "Get order 42", "expected_operations": ["getOrder"]},
                ],
            }
        ),
        encoding="utf-8",
    )
    cli = CliRunner()
    out = tmp_path / "out.yaml"
    args = [
        "optimize",
        str(sample_spec_file),
        "--dataset",
        str(ds),
        "-o",
        str(out),
        "--budget",
        "2",
        "--budget",
        "5",
    ]
    result = cli.invoke(app, args)
    assert result.exit_code == 0, (result.output, result.exception)
    report = json.loads(out.with_suffix(".optimization.json").read_text(encoding="utf-8"))
    assert len(report["candidates"]) >= 2
    assert len(report["holdout_ids"]) == 1
    assert not set(report["holdout_ids"]).intersection(report["selection_ids"])
    assert cli.invoke(app, ["validate", "-m", str(out), "--strict"]).exit_code == 0
    assert cli.invoke(app, args).exit_code == 1
    result = cli.invoke(
        app, ["compare", "-m", str(out), "--dataset", str(ds), "--model", "offline"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)[0]["curated"]["total_runs"] == 3
    result = cli.invoke(
        app, ["init", str(sample_spec_file), "--smart", "-o", str(tmp_path / "smart.yaml")]
    )
    assert result.exit_code == 0, result.output
