"""EvalKit: OpenAPI mock server, task generation, raw vs curated benchmark, and reporting."""

from kurator.evalkit.mock_server import OpenAPIMockEngine, OpenAPIMockTransport, RecordedAPICall
from kurator.evalkit.models import EvalReport, EvalTask, TaskRunTrace, VariantMetrics
from kurator.evalkit.report import render_html_report, render_markdown_report
from kurator.evalkit.runner import run_eval, score_tool_against_prompt
from kurator.evalkit.tasks import generate_eval_tasks

__all__ = [
    "EvalReport",
    "EvalTask",
    "OpenAPIMockEngine",
    "OpenAPIMockTransport",
    "RecordedAPICall",
    "TaskRunTrace",
    "VariantMetrics",
    "generate_eval_tasks",
    "render_html_report",
    "render_markdown_report",
    "run_eval",
    "score_tool_against_prompt",
]
