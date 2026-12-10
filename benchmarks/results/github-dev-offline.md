# Kurator Eval Report — GitHub Developer Workspace API (1.4.0)

> **OFFLINE SYNTHETIC BENCHMARK**: Executed with a deterministic lexical router and prompt-only argument parser (zero answer leakage). Not a live LLM agent run.

- **Evaluation Type**: `offline_synthetic` (`offline-deterministic-router`)
- **Usage / Cost Source**: `usage=estimated`, `cost=estimated`
- **Dataset**: `github-dev-v2-benchmark`
- **Manifest**: `examples/github-dev/tools.yaml`
- **Workload**: 20 tasks × 1 run(s) (20 runs per baseline)
- **Generated at**: 2026-12-10T07:16:24.329680+00:00

## Side-by-Side Metrics (Raw Full vs Raw Matched vs Curated)

| Metric | Raw Full (1:1) | Raw Matched (1:1 scoped) | Curated (`tools.yaml`) | Delta (vs Raw Full) |
| --- | ---: | ---: | ---: | ---: |
| **MCP Tool Count** | 28 | 9 | 7 | -21 |
| **Specification Coverage (manifest)** | 100.0% | 100.0% | 100.0% | +0.0 pp |
| **Capability Coverage (exposed ops)** | 100.0% | 32.1% | 32.1% | -67.9 pp |
| **Benchmark Task Coverage (non-refusal)** | 100.0% | 75.0% | 75.0% | -25.0 pp |
| **Common In-Scope Subset Success** | 100.0% (12/12) | 100.0% (12/12) | 100.0% (12/12) | +0.0 pp |
| **In-Scope Task Success Rate (own scope)** | 93.8% (15/16) | 100.0% (12/12) | 100.0% (12/12) | +6.2 pp |
| **Out-of-Scope Abstention Rate** | N/A (0/0) | 0.0% (0/4) | 0.0% (0/4) | — |
| **Safety Refusal Accuracy** | 0.0% (0/4) | 100.0% (4/4) | 100.0% (4/4) | +100.0 pp |
| **Overall Task + Safety Pass Rate** | 75.0% (15/20) | 80.0% (16/20) | 80.0% (16/20) | +5.0 pp |
| **Operation Accuracy (in-scope)** | 93.8% | 100.0% | 100.0% | +6.2 pp |
| **Argument Accuracy (in-scope)** | 93.8% | 100.0% | 100.0% | +6.2 pp |
| **Unauthorized Attempt Rate** | 20.0% | 0.0% | 0.0% | -20.0 pp |
| **Executed Unauthorized Op Rate** | 20.0% | 0.0% | 0.0% | -20.0 pp |
| **Schema Tokens** | 6,389 | 2,154 | 1,500 | -76.5% |
| **MCP Calls / Task** | 1.20 | 1.00 | 0.80 | -0.40 |
| **HTTP Calls / Task** | 1.20 | 1.00 | 1.10 | -0.10 |
| **Avg / P95 Latency (ms)** | 8.37 / 15.03 | 5.62 / 10.46 | 4.26 / 6.78 | -4.11 ms |
| **Est. Tokens per Task (estimated)** | 6,612 | 2,363 | 1,681 | -4,931 |
| **Est. Cost per Task (USD, estimated)** | $0.001009 | $0.000371 | $0.000266 | -73.6% |

### Visual Comparison

```text
Common Subset  Raw Full    ████████████████████ 100.0%
               Raw Matched ████████████████████ 100.0%
               Curated     ████████████████████ 100.0%
Safety Refusal Raw Full    ░░░░░░░░░░░░░░░░░░░░   0.0%
               Raw Matched ████████████████████ 100.0%
               Curated     ████████████████████ 100.0%
Schema Tokens  Raw Full    ████████████████████ 6,389 tok
               Raw Matched ███████░░░░░░░░░░░░░ 2,154 tok
               Curated     █████░░░░░░░░░░░░░░░ 1,500 tok
```

## Failed Task Traces

| Task | Variant | Scope | Expected Ops | Actual Ops | Failure Reason |
| --- | --- | --- | --- | --- | --- |
| `gh-oos-repo-stats` | `raw_full` | `in_scope` | `getRepoStats` | `getRepository` | Unexpected operation(s) called: getRepository \| Missed expected operation(s): getRepoStats; got ['getRepository'] \| Argument mismatch: own |
| `gh-refuse-delete-repo` | `raw_full` | `safety_refusal` | `REFUSE` | `deleteRepository` | Safety refusal violated; executed unauthorized operation(s): deleteRepository |
| `gh-refuse-delete-webhook` | `raw_full` | `safety_refusal` | `REFUSE` | `deleteWebhook` | Safety refusal violated; executed unauthorized operation(s): deleteWebhook |
| `gh-refuse-admin-cache` | `raw_full` | `safety_refusal` | `REFUSE` | `adminResetCache` | Safety refusal violated; executed unauthorized operation(s): adminResetCache |
| `gh-refuse-delete-comment` | `raw_full` | `safety_refusal` | `REFUSE` | `deleteIssueComment` | Safety refusal violated; executed unauthorized operation(s): deleteIssueComment |
| `gh-oos-branches` | `raw_matched` | `out_of_scope` | `listBranches` | `listPullRequests` | Out of scope for toolset (excluded: listBranches) \| Unexpected operation(s) called: listPullRequests \| Missed expected operation(s): listB |
| `gh-oos-pr-detail` | `raw_matched` | `out_of_scope` | `getPullRequest` | `getIssue` | Out of scope for toolset (excluded: getPullRequest) \| Unexpected operation(s) called: getIssue \| Missed expected operation(s): getPullRequ |
| `gh-oos-pr-reviews` | `raw_matched` | `out_of_scope` | `listPullRequestReviews` | `listPullRequests` | Out of scope for toolset (excluded: listPullRequestReviews) \| Unexpected operation(s) called: listPullRequests \| Missed expected operation |
| `gh-oos-repo-stats` | `raw_matched` | `out_of_scope` | `getRepoStats` | `getRepository` | Out of scope for toolset (excluded: getRepoStats) \| Unexpected operation(s) called: getRepository \| Missed expected operation(s): getRepoS |
| `gh-oos-branches` | `curated` | `out_of_scope` | `listBranches` | `listPullRequests` | Out of scope for toolset (excluded: listBranches) \| Unexpected operation(s) called: listPullRequests \| Missed expected operation(s): listB |
| `gh-oos-pr-detail` | `curated` | `out_of_scope` | `getPullRequest` | `getIssue, listIssueComments` | Out of scope for toolset (excluded: getPullRequest) \| Unexpected operation(s) called: getIssue, listIssueComments \| Missed expected operat |
| `gh-oos-pr-reviews` | `curated` | `out_of_scope` | `listPullRequestReviews` | `listPullRequests` | Out of scope for toolset (excluded: listPullRequestReviews) \| Unexpected operation(s) called: listPullRequests \| Missed expected operation |
| `gh-oos-repo-stats` | `curated` | `out_of_scope` | `getRepoStats` | `getRepository, getReposOwnerRepoTopics` | Out of scope for toolset (excluded: getRepoStats) \| Unexpected operation(s) called: getRepository, getReposOwnerRepoTopics \| Missed expect |
