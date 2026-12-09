# Evaluation Methodology (`kurator eval`)

`kurator eval` measures whether curating an OpenAPI specification into 5–10 task-oriented tools measurably improves agent reliability and efficiency compared to a 1:1 Raw baseline (`--raw`).

## Modes

1. **Offline Benchmark (`--offline`)**
   - Requires zero external LLM API keys and zero network calls.
   - Generates N spec-grounded tasks (`single_lookup`, `filtered_search`, `multi_step`, `mutation`).
   - Runs both the 1:1 **Raw** manifest and the **Curated** `tools.yaml` through real `KuratorRuntime` instances backed by `OpenAPIMockTransport`.
   - Uses a deterministic lexical/BM25-style tool selector inspecting *only* exposed MCP tool schemas (`name`, `description`, `inputSchema`), honestly reflecting context dilution and multi-step round-trips in large raw pools.
2. **Live LLM Mode (default when `--offline` is omitted)**
   - Runs a real multi-turn tool-calling loop via `litellm` against your chosen `--model` (e.g. `openai/gpt-4o-mini`, `anthropic/claude-3-5-sonnet`).
   - Executes every tool call through real `KuratorRuntime` against either `OpenAPIMockTransport` or an explicit `--base-url` sandbox.

## Reported Metrics

| Metric | Definition |
| --- | --- |
| **Success Rate** | Fraction of runs where all expected OpenAPI operations executed cleanly without errors. |
| **Tool-Selection Accuracy** | Step-level overlap between executed operations and expected operations. |
| **Schema Tokens** | Exact serialized token footprint of all exposed MCP tool schemas (`name`, `description`, `inputSchema`). |
| **Calls per Task** | Average number of MCP tool calls required to complete a task (chained curated tools reduce `2+` calls to `1.00`). |
| **Cost per Task** | Token consumption and estimated USD cost per task run. |

## CI Quality Gate

Use `--min-success` in CI pipelines to fail builds (`exit 1`) if curated success rate drops below threshold:

```bash
kurator eval --manifest tools.yaml --offline --tasks 30 --min-success 0.90 --report md --output eval-report.md
```
