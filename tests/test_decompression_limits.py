"""SEC-05 / SEC-11 / B-03: compressed responses must not bypass byte limits.

httpx <= 0.29.0 (latest stable) decodes Content-Encoding layers before our limit is checked
(CVE-2026-142228 / CVE-2026-142229) and no fixed release exists, so Kurator asks for identity
encoding, reads raw bytes and rejects any encoded response.
"""

from __future__ import annotations

import gzip
import tracemalloc
import zlib

import httpx
import pytest

from kurator.exceptions import ExternalServiceError, SpecParseError
from kurator.ingest import OpenAPISpecModel, fetch_remote_spec_text
from kurator.manifest import AuthConfig, Manifest, SourceConfig, ToolInputSpec, ToolSpec, ToolStep
from kurator.runtime import ExecutionBudget, KuratorRuntime, StructuredLogger

LIMIT = 64 * 1024
MEMORY_BUDGET = 16 * 1024 * 1024  # peak traced allocations allowed while rejecting
BOMB_PLAIN_SIZE = 300 * 1024 * 1024


class _RawStream(httpx.AsyncByteStream, httpx.SyncByteStream):
    """Serves wire bytes untouched so httpx only decodes if the client asks it to."""

    def __init__(self, body: bytes) -> None:
        self._body = body

    def __iter__(self):  # type: ignore[no-untyped-def]
        for i in range(0, len(self._body), 65536):
            yield self._body[i : i + 65536]

    async def __aiter__(self):  # type: ignore[no-untyped-def]
        for chunk in self:
            yield chunk


def _bomb() -> bytes:
    return gzip.compress(b"\0" * BOMB_PLAIN_SIZE, compresslevel=9)


def _chain_body() -> bytes:
    # Content-Encoding: gzip, gzip, deflate  -> applied in this order, decoded in reverse.
    body = b"x" * 1024
    body = zlib.compress(body)
    body = gzip.compress(body)
    return gzip.compress(body)


def _runtime_manifest(spec: OpenAPISpecModel) -> Manifest:
    return Manifest(
        version=1,
        source=SourceConfig(spec="./openapi.yaml", spec_hash=spec.spec_hash, base_url=spec.base_url),
        auth=AuthConfig(type="bearer", env="ORDERS_API_TOKEN"),
        tools=[
            ToolSpec(
                name="get_order",
                description="get",
                inputs={"order_id": ToolInputSpec(type="string", required=True)},
                steps=[ToolStep(call="getOrder", map={"order_id": "$.order_id"})],
                readonly=True,
            )
        ],
        excluded=sorted(spec.operation_ids - {"getOrder"}),
    )


@pytest.mark.parametrize(
    ("body_factory", "encoding"),
    [(_bomb, "gzip"), (_chain_body, "gzip, gzip, deflate")],
    ids=["gzip-bomb", "encoding-chain"],
)
async def test_runtime_rejects_compressed_responses_within_memory_budget(
    sample_spec: OpenAPISpecModel, body_factory, encoding: str  # type: ignore[no-untyped-def]
) -> None:
    body = body_factory()
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(
            200, stream=_RawStream(body), headers={"Content-Encoding": encoding}
        )

    async with httpx.AsyncClient(
        base_url=sample_spec.base_url, transport=httpx.MockTransport(handler)
    ) as client:
        runtime = KuratorRuntime(
            _runtime_manifest(sample_spec),
            sample_spec,
            http_client=client,
            budget=ExecutionBudget(max_http_bytes=LIMIT),
            environ={"ORDERS_API_TOKEN": "tok"},
            logger=StructuredLogger(emit_to_stream=False),
        )
        tracemalloc.start()
        try:
            with pytest.raises(ExternalServiceError):
                await runtime.call_tool("get_order", {"order_id": "o1"})
            _cur, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
    assert seen[0].headers["accept-encoding"] == "identity"
    assert peak < MEMORY_BUDGET, f"peak {peak} bytes: response was decoded before rejection"


@pytest.mark.parametrize(
    ("body_factory", "encoding"),
    [(_bomb, "gzip"), (_chain_body, "gzip, gzip, deflate")],
    ids=["gzip-bomb", "encoding-chain"],
)
def test_ingest_url_rejects_compressed_responses_within_memory_budget(
    body_factory, encoding: str  # type: ignore[no-untyped-def]
) -> None:
    body = body_factory()
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(
            200, stream=_RawStream(body), headers={"Content-Encoding": encoding}
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    tracemalloc.start()
    try:
        with pytest.raises((SpecParseError, ExternalServiceError)):
            fetch_remote_spec_text("https://93.184.216.34/spec", http_client=client, max_bytes=LIMIT)
        _cur, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert seen[0].headers["accept-encoding"] == "identity"
    assert peak < MEMORY_BUDGET, f"peak {peak} bytes: response was decoded before rejection"
