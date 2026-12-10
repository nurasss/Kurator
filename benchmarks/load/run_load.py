"""Local load baseline for the Kurator MCP Streamable HTTP server (B-10).

NOT an SLO: the profile in the technical specification (section 10) is not agreed yet (DEC-06).
This is a measurement tool. Defaults follow the proposed profile: 10 concurrent clients,
60 calls/minute in total, mock upstream answering with a 16 KiB body, Streamable HTTP transport.

Scenarios
  steady   sustained rate; reports runtime-overhead p95, unhandled errors, unexpected is_error, RSS growth
  overload burst above the token-bucket limit; expects refusals, then recovery after the bucket refills

Usage (from the repository root, after `npm --prefix web run build` and `uv sync --dev --locked`)
  uv run --locked python benchmarks/load/run_load.py --duration 600
  uv run --locked python benchmarks/load/run_load.py --duration 120 --scenario steady
  uv run --locked python benchmarks/load/run_load.py --scenario overload
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import re
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

MCP_TOKEN = "load-test-token-not-a-secret"
BODY_BYTES = 16 * 1024


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# --------------------------------------------------------------------------- mock upstream
def start_mock_upstream(port: int, delay_s: float) -> tuple[uvicorn.Server, threading.Thread]:
    filler = "x" * (BODY_BYTES - 64)
    payload = {"items": [{"id": "item-1", "status": "ok", "note": filler}]}
    assert 16_000 < len(json.dumps(payload)) < 17_000

    async def items(_request: Any) -> JSONResponse:
        await asyncio.sleep(delay_s)
        return JSONResponse(payload)

    app = Starlette(routes=[Route("/items", items)])
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    if not server.started:
        raise RuntimeError("mock upstream did not start")
    return server, thread


SPEC = """openapi: 3.0.3
info: {{title: Load Mock, version: '1'}}
servers: [{{url: 'http://127.0.0.1:{port}'}}]
paths:
  /items:
    get:
      operationId: listItems
      summary: List items
      responses: {{'200': {{description: ok}}}}
"""

MANIFEST = """version: 1
source: {{spec: ./openapi.yaml, spec_hash: '{spec_hash}', base_url: 'http://127.0.0.1:{port}'}}
auth: {{type: none}}
tools:
  - name: list_items
    description: List items
    inputs: {{}}
    steps:
      - call: listItems
    readonly: true
excluded: []
"""


def write_workspace(directory: Path, upstream_port: int) -> Path:
    from kurator.ingest import parse_openapi

    spec_path = directory / "openapi.yaml"
    spec_path.write_text(SPEC.format(port=upstream_port), encoding="utf-8")
    spec_hash = parse_openapi(spec_path).spec_hash
    manifest_path = directory / "tools.yaml"
    manifest_path.write_text(
        MANIFEST.format(spec_hash=spec_hash, port=upstream_port), encoding="utf-8"
    )
    return manifest_path


# --------------------------------------------------------------------------- kurator server
def start_kurator(manifest: Path, port: int, max_tool_calls: int) -> subprocess.Popen[bytes]:
    env = {**os.environ, "KURATOR_MCP_TOKEN": MCP_TOKEN}
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "kurator.cli", "serve",
            "--manifest", str(manifest),
            "--transport", "http", "--host", "127.0.0.1", "--port", str(port),
            "--allow-private-urls", "--readonly",
            "--max-tool-calls", str(max_tool_calls),
        ],  # fmt: skip
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 40
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"kurator serve exited early with code {proc.returncode}")
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1.0).status_code == 200:
                return proc
        except httpx.HTTPError:
            time.sleep(0.2)
    proc.kill()
    raise RuntimeError("kurator serve did not become healthy")


def rss_mib(pid: int) -> float | None:
    """Resident set size in MiB (psutil, /proc, or tasklist); None if unavailable."""
    try:
        import psutil  # type: ignore[import-not-found,unused-ignore]

        return float(psutil.Process(pid).memory_info().rss) / 2**20
    except ImportError:
        pass
    status = Path(f"/proc/{pid}/status")
    if status.exists():
        match = re.search(r"VmRSS:\s+(\d+)\s+kB", status.read_text())
        return int(match.group(1)) / 1024 if match else None
    if platform.system() == "Windows":
        # The venv python.exe is a launcher stub: sum the working set of the process tree.
        script = (
            f"$ids=@({pid}); $q=@({pid}); while($q.Count){{ $h=$q[0]; $q=@($q | Select-Object -Skip 1);"
            "$c=@(Get-CimInstance Win32_Process -Filter \"ParentProcessId=$h\" | "
            "Select-Object -ExpandProperty ProcessId); foreach($x in $c){ $ids+=$x; $q+=$x } };"
            "($ids | ForEach-Object { (Get-Process -Id $_ -ErrorAction SilentlyContinue).WorkingSet64 } |"
            " Measure-Object -Sum).Sum"
        )
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        try:
            return float(out) / 2**20
        except ValueError:
            return None
    return None


# --------------------------------------------------------------------------- clients
class Client:
    def __init__(self, url: str) -> None:
        self.url = url
        self._stack: Any = None
        self.session: ClientSession | None = None

    async def __aenter__(self) -> Client:
        from contextlib import AsyncExitStack

        self._stack = AsyncExitStack()
        http = await self._stack.enter_async_context(
            httpx.AsyncClient(headers={"Authorization": f"Bearer {MCP_TOKEN}"}, timeout=30.0)
        )
        r, w, *_ = await self._stack.enter_async_context(
            streamable_http_client(self.url, http_client=http)
        )
        self.session = await self._stack.enter_async_context(ClientSession(r, w))
        await self.session.initialize()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.aclose()

    async def call(self) -> tuple[float, bool, str]:
        """Return (seconds, is_error, text); raises on transport-level failure."""
        assert self.session is not None
        started = time.perf_counter()
        res = await self.session.call_tool("list_items", {})
        elapsed = time.perf_counter() - started
        text = res.content[0].text if res.content and hasattr(res.content[0], "text") else ""  # type: ignore[union-attr]
        return elapsed, bool(res.is_error), text


def p95(values: list[float]) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]


async def steady(args: argparse.Namespace, url: str, server_pid: int) -> dict[str, Any]:
    interval = 60.0 / args.calls_per_minute
    durations: list[float] = []
    unexpected_is_error = 0
    unhandled: list[str] = []
    rss: dict[str, float | None] = {"start": await asyncio.to_thread(rss_mib, server_pid)}
    warmup_marker = False
    clients: list[Client] = []
    from contextlib import AsyncExitStack

    async with AsyncExitStack() as stack:
        for _ in range(args.clients):
            clients.append(await stack.enter_async_context(Client(url)))
        for c in clients:  # warm every session once
            await c.call()
        t0 = time.perf_counter()
        in_flight: set[asyncio.Task[None]] = set()

        async def one(client: Client) -> None:
            nonlocal unexpected_is_error
            try:
                elapsed, is_error, _text = await client.call()
                durations.append(elapsed)
                if is_error:
                    unexpected_is_error += 1
            except Exception as exc:  # transport-level / 5xx
                unhandled.append(f"{type(exc).__name__}: {exc}"[:200])

        n = 0
        while time.perf_counter() - t0 < args.duration:
            elapsed_total = time.perf_counter() - t0
            if not warmup_marker and elapsed_total >= min(60.0, args.duration / 2):
                rss["after_warmup"] = await asyncio.to_thread(rss_mib, server_pid)
                warmup_marker = True
            task = asyncio.create_task(one(clients[n % len(clients)]))
            in_flight.add(task)
            task.add_done_callback(in_flight.discard)
            n += 1
            await asyncio.sleep(max(0.0, t0 + n * interval - time.perf_counter()))
        await asyncio.gather(*in_flight)
    rss["end"] = await asyncio.to_thread(rss_mib, server_pid)
    overhead = [max(0.0, d - args.upstream_delay) for d in durations]
    growth = (
        rss["end"] - rss["after_warmup"]
        if rss.get("end") is not None and rss.get("after_warmup") is not None
        else None
    )
    return {
        "calls": n,
        "completed": len(durations),
        "upstream_delay_ms": args.upstream_delay * 1000,
        "overhead_ms": {
            "p50": round(statistics.median(overhead) * 1000, 2) if overhead else None,
            "p95": round(p95(overhead) * 1000, 2),
            "max": round(max(overhead) * 1000, 2) if overhead else None,
        },
        "unexpected_is_error": unexpected_is_error,
        "unhandled_errors": len(unhandled),
        "unhandled_samples": unhandled[:3],
        "rss_mib": {k: (round(v, 1) if v is not None else None) for k, v in rss.items()},
        "rss_growth_after_warmup_mib": round(growth, 1) if growth is not None else None,
    }


async def overload(url: str, burst: int, bucket: int, refill_wait: float) -> dict[str, Any]:
    from contextlib import AsyncExitStack

    async with AsyncExitStack() as stack:
        clients = [await stack.enter_async_context(Client(url)) for _ in range(5)]
        results = await asyncio.gather(
            *(clients[i % 5].call() for i in range(burst)), return_exceptions=True
        )
        ok = sum(1 for r in results if not isinstance(r, BaseException) and not r[1])
        limited = sum(
            1
            for r in results
            if not isinstance(r, BaseException) and r[1] and "rate limit" in r[2].lower()
        )
        other_errors = len(results) - ok - limited
        await asyncio.sleep(refill_wait)
        recovered = await clients[0].call()
    return {
        "burst": burst,
        "bucket_size": bucket,
        "ok": ok,
        "rate_limited": limited,
        "other_errors": other_errors,
        "refill_wait_s": refill_wait,
        "recovered_after_refill": (not recovered[1]),
        "expectation_met": ok >= 1 and limited >= 1 and other_errors == 0 and not recovered[1],
    }


async def amain(args: argparse.Namespace) -> dict[str, Any]:
    report: dict[str, Any] = {
        "note": "Local measurement, NOT an SLO. Profile (DEC-06) is not agreed.",
        "machine": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        "parameters": {
            k: getattr(args, k)
            for k in ("scenario", "duration", "clients", "calls_per_minute", "upstream_delay")
        },
    }
    up_port = free_port()
    mock, _thread = start_mock_upstream(up_port, args.upstream_delay)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            manifest = write_workspace(Path(tmp), up_port)
            if args.scenario in ("steady", "all"):
                port = free_port()
                proc = start_kurator(manifest, port, max_tool_calls=100)
                try:
                    report["steady"] = await steady(args, f"http://127.0.0.1:{port}/mcp", proc.pid)
                finally:
                    proc.terminate()
                    proc.wait(timeout=15)
            if args.scenario in ("overload", "all"):
                bucket = 10
                port = free_port()
                proc = start_kurator(manifest, port, max_tool_calls=bucket)
                try:
                    wait = 60.0 / bucket * 2 + 1  # two tokens at 6 s each, plus margin
                    report["overload"] = await overload(
                        f"http://127.0.0.1:{port}/mcp", burst=30, bucket=bucket, refill_wait=wait
                    )
                finally:
                    proc.terminate()
                    proc.wait(timeout=15)
    finally:
        mock.should_exit = True
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--scenario", choices=["steady", "overload", "all"], default="all")
    parser.add_argument("--duration", type=float, default=600.0, help="steady phase, seconds")
    parser.add_argument("--clients", type=int, default=10)
    parser.add_argument("--calls-per-minute", type=int, default=60)
    parser.add_argument("--upstream-delay", type=float, default=0.05, help="mock latency, seconds")
    parser.add_argument("--output", type=Path, help="write the JSON report here")
    args = parser.parse_args()
    report = asyncio.run(amain(args))
    text = json.dumps(report, indent=2)
    print(text)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    failed = report.get("steady", {}).get("unhandled_errors", 0) or report.get("steady", {}).get(
        "unexpected_is_error", 0
    )
    if "overload" in report and not report["overload"]["expectation_met"]:
        failed = 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
