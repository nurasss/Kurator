"""EvalKit: OpenAPI mock server, datasets, grading, 3-baseline benchmark, and reporting."""

from kurator.evalkit.datasets import (
    find_bundled_dataset_path,
    load_benchmark_dataset,
    validate_dataset_against_spec,
)
from kurator.evalkit.grader import GradeResult, grade_task_execution
from kurator.evalkit.mock_server import OpenAPIMockEngine, OpenAPIMockTransport, RecordedAPICall
from kurator.evalkit.models import (
    AgentPromptView,
    BenchmarkDataset,
    EvalReport,
    EvalTask,
    TaskRunTrace,
    VariantMetrics,
)
from kurator.evalkit.report import render_html_report, render_markdown_report
from kurator.evalkit.runner import run_eval, score_tool_against_prompt
from kurator.evalkit.tasks import generate_eval_tasks

__all__ = [
    "AgentPromptView",
    "BenchmarkDataset",
    "EvalReport",
    "EvalTask",
    "GradeResult",
    "OpenAPIMockEngine",
    "OpenAPIMockTransport",
    "RecordedAPICall",
    "TaskRunTrace",
    "VariantMetrics",
    "find_bundled_dataset_path",
    "generate_eval_tasks",
    "grade_task_execution",
    "load_benchmark_dataset",
    "render_html_report",
    "render_markdown_report",
    "run_eval",
    "score_tool_against_prompt",
    "validate_dataset_against_spec",
]
