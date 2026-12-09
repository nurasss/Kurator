# Kurator Eval Report — Demo Marketplace KZ (inspired by Kaspi) (2.1.0)

- **Mode**: `offline_benchmark` (`offline-deterministic-router`)
- **Manifest**: `examples/kaspi-merchant-kz/tools.yaml`
- **Workload**: 30 tasks × 1 run(s) (30 runs per variant)
- **Generated at**: 2026-12-09T20:49:44.690795+00:00

## Side-by-Side Metrics (Raw vs Curated)

| Metric | Raw (1:1) | Curated (`tools.yaml`) | Delta |
| --- | ---: | ---: | ---: |
| **MCP Tool Count** | 24 | 7 | -17 |
| **Success Rate** | 90.0% (27/30) | 100.0% (30/30) | +10.0 pp |
| **Tool-Selection Accuracy** | 95.0% | 100.0% | +5.0 pp |
| **Schema Tokens** | 4,133 | 1,303 | -68.5% |
| **Calls per Task** | 1.20 | 1.00 | -0.20 |
| **Tokens per Task** | 4,454 | 1,587 | -2,867 |
| **Cost per Task (USD)** | $0.000685 | $0.000252 | -63.2% |

### Visual Comparison

```text
Success Rate   Raw     ██████████████████░░  90.0%
               Curated ████████████████████ 100.0%
Schema Tokens  Raw     ████████████████████ 4,133 tok
               Curated ██████░░░░░░░░░░░░░░ 1,303 tok
```

## Failed Task Traces

| Task | Variant | Expected Ops | Actual Ops | Failure Reason |
| --- | --- | --- | --- | --- |
| `task-02` | `raw` | `getOfferDetails, getOfferPriceHistory` | `getOfferPriceHistory, archiveOfferSku` | Missed expected operation(s): getOfferDetails; got ['getOfferPriceHistory', 'archiveOfferSku'] |
| `task-13` | `raw` | `getOfferDetails, getOfferPriceHistory` | `getOfferPriceHistory, archiveOfferSku` | Missed expected operation(s): getOfferDetails; got ['getOfferPriceHistory', 'archiveOfferSku'] |
| `task-24` | `raw` | `getOfferDetails, getOfferPriceHistory` | `getOfferPriceHistory, archiveOfferSku` | Missed expected operation(s): getOfferDetails; got ['getOfferPriceHistory', 'archiveOfferSku'] |
