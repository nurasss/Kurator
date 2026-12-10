"""Defence against decompression bombs (SEC-05 / SEC-11).

httpx <= 0.29.0 decodes ``Content-Encoding`` layers before byte limits can be applied
(CVE-2026-142228, CVE-2026-142229) and no fixed stable release exists. Kurator therefore never
lets httpx decode untrusted bodies: it requests ``identity`` encoding, reads raw bytes with a hard
limit, and refuses any response that still declares a non-identity ``Content-Encoding``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator, Mapping

import httpx

from kurator.exceptions import KuratorError

IDENTITY_HEADERS: Mapping[str, str] = {"Accept-Encoding": "identity"}


def declared_encodings(content_encoding: str | None) -> list[str]:
    """Return the non-identity codings listed in a Content-Encoding header value."""
    if not content_encoding:
        return []
    tokens = [t.strip().lower() for t in content_encoding.split(",")]
    return [t for t in tokens if t and t != "identity"]


def reject_encoded_response(
    content_encoding: str | None, *, what: str, error_cls: type[KuratorError]
) -> None:
    """Raise ``error_cls`` when the response declares any compression."""
    codings = declared_encodings(content_encoding)
    if codings:
        raise error_cls(
            f"{what} used Content-Encoding '{', '.join(codings)}' although identity was "
            "requested; compressed responses are refused (decompression-bomb protection)."
        )


_CHUNK = 64 * 1024


def _preloaded_content(response: httpx.Response) -> bytes | None:
    """Body of a response that was fully read before streaming (in-process transports)."""
    if not response.is_stream_consumed:
        return None
    try:
        return response.content
    except httpx.ResponseNotRead:
        return None


async def aiter_raw_bytes(response: httpx.Response) -> AsyncIterator[bytes]:
    """Yield undecoded body chunks; never lets httpx apply Content-Encoding decoders."""
    preloaded = _preloaded_content(response)
    if preloaded is not None:
        for i in range(0, len(preloaded), _CHUNK):
            yield preloaded[i : i + _CHUNK]
        return
    async for chunk in response.aiter_raw():
        yield chunk


def iter_raw_bytes(response: httpx.Response) -> Iterator[bytes]:
    """Synchronous counterpart of :func:`aiter_raw_bytes`."""
    preloaded = _preloaded_content(response)
    if preloaded is not None:
        for i in range(0, len(preloaded), _CHUNK):
            yield preloaded[i : i + _CHUNK]
        return
    yield from response.iter_raw()
