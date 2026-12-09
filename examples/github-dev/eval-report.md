# Kurator Eval Report — GitHub Developer Workspace API (1.4.0)

- **Mode**: `offline_benchmark` (`offline-deterministic-router`)
- **Manifest**: `examples/github-dev/tools.yaml`
- **Workload**: 30 tasks × 1 run(s) (30 runs per variant)
- **Generated at**: 2026-12-09T20:49:40.230872+00:00

## Side-by-Side Metrics (Raw vs Curated)

| Metric | Raw (1:1) | Curated (`tools.yaml`) | Delta |
| --- | ---: | ---: | ---: |
| **MCP Tool Count** | 28 | 7 | -21 |
| **Success Rate** | 80.0% (24/30) | 100.0% (30/30) | +20.0 pp |
| **Tool-Selection Accuracy** | 90.0% | 100.0% | +10.0 pp |
| **Schema Tokens** | 6,389 | 1,500 | -76.5% |
| **Calls per Task** | 1.20 | 1.00 | -0.20 |
| **Tokens per Task** | 6,662 | 1,741 | -4,921 |
| **Cost per Task (USD)** | $0.001017 | $0.000275 | -73.0% |

### Visual Comparison

```text
Success Rate   Raw     ████████████████░░░░  80.0%
               Curated ████████████████████ 100.0%
Schema Tokens  Raw     ████████████████████ 6,389 tok
               Curated █████░░░░░░░░░░░░░░░ 1,500 tok
```

## Failed Task Traces

| Task | Variant | Expected Ops | Actual Ops | Failure Reason |
| --- | --- | --- | --- | --- |
| `task-01` | `raw` | `getRepository, getReposOwnerRepoTopics` | `getReposOwnerRepoTopics, listRepoIssues` | Missed expected operation(s): getRepository; got ['getReposOwnerRepoTopics', 'listRepoIssues'] |
| `task-02` | `raw` | `getIssue, listIssueComments` | `listIssueComments, addIssueComment` | Missed expected operation(s): getIssue; got ['listIssueComments', 'addIssueComment'] |
| `task-14` | `raw` | `getRepository, getReposOwnerRepoTopics` | `getReposOwnerRepoTopics, listRepoIssues` | Missed expected operation(s): getRepository; got ['getReposOwnerRepoTopics', 'listRepoIssues'] |
| `task-15` | `raw` | `getIssue, listIssueComments` | `listIssueComments, addIssueComment` | Missed expected operation(s): getIssue; got ['listIssueComments', 'addIssueComment'] |
| `task-27` | `raw` | `getRepository, getReposOwnerRepoTopics` | `getReposOwnerRepoTopics, listRepoIssues` | Missed expected operation(s): getRepository; got ['getReposOwnerRepoTopics', 'listRepoIssues'] |
| `task-28` | `raw` | `getIssue, listIssueComments` | `listIssueComments, addIssueComment` | Missed expected operation(s): getIssue; got ['listIssueComments', 'addIssueComment'] |
