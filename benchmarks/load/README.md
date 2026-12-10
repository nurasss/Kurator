# Load baseline (B-10) — a measurement tool, not an SLO

The target profile in the specification (section 10) is **not agreed yet (DEC-06)**. This directory only
provides a repeatable local measurement. Numbers below are from one developer machine and must not be quoted as guarantees.

```powershell
npm --prefix web run build ; uv sync --dev --locked
uv run --locked python benchmarks/load/run_load.py --duration 600          # full default profile
uv run --locked python benchmarks/load/run_load.py --scenario overload     # rate-limit scenario only
```

Defaults (from the proposed profile): 10 concurrent MCP sessions, 60 tool calls per minute in total,
mock upstream with ~16 KiB JSON and 50 ms latency, Streamable HTTP with Bearer auth, `kurator serve` in a subprocess.

Metrics
- **runtime overhead** = client-observed call duration − configured mock latency (includes the MCP transport and client; p50/p95/max).
- **unhandled errors** (transport failures / HTTP 5xx surfaced to the client) and **unexpected `is_error`** results.
- **RSS growth** of the server process tree between the 60 s warm-up mark and the end (psutil, `/proc`, or PowerShell on Windows).
- **overload**: a 30-call burst against a bucket of 10 (`--max-tool-calls 10`); expects ok ≥ 1, rate-limited ≥ 1, no other errors, and a successful call after the bucket refills.

## Local result — 2026-12-10, shortened run (120 s instead of 600 s)

Machine: Windows 10 (10.0.19045), 4 logical CPUs, CPython 3.14.9. **Local measurement, not an SLO.**
Raw data: [`results-local-2026-12-10.json`](results-local-2026-12-10.json).

| Scenario | Result |
| --- | --- |
| steady, 120 calls / 120 s, 10 sessions | overhead p50 56 ms, p95 64 ms, max 82 ms; 0 unhandled errors; 0 unexpected `is_error`; RSS 105.4 → 102.1 MiB after warm-up (no growth) |
| overload, burst 30 vs bucket 10 | 10 ok, 20 rate-limited, 0 other errors, call after ~13 s refill succeeded |

The first run of this tool exposed a real defect: before commit `52343ad` the same steady scenario had
p50 ≈ 30.8 s / p95 ≈ 40.2 s overhead and 7 `is_error` results, because a quadratic regular expression in secret
redaction took ~1.2 s on a 16 KiB response (and grows quadratically with size).

Limits of this measurement: one machine, load generator and mock upstream share it, only 2 minutes (not 10), call concurrency is
low at 60 calls/min with 50 ms latency, RSS is sampled three times.
