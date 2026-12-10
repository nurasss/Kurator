"""Request-size guard for the hosted Studio HTTP API."""

from __future__ import annotations

import json
from typing import Any

from kurator.ingest import MAX_REMOTE_SPEC_BYTES

# Keep room for multipart headers and boundaries around an upload at the existing
# maximum file size. The upload endpoint still enforces MAX_REMOTE_SPEC_BYTES on
# the file itself.
MAX_STUDIO_REQUEST_BYTES = MAX_REMOTE_SPEC_BYTES + 64 * 1024


class StudioRequestBodyLimitMiddleware:
    """Bound Studio API bodies before FastAPI parses JSON or multipart data."""

    def __init__(self, app: Any, max_bytes: int = MAX_STUDIO_REQUEST_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path != "/api/v1" and not path.startswith("/api/v1/"):
            await self.app(scope, receive, send)
            return
        if scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return

        content_length = self._content_length(scope.get("headers", ()))
        if content_length is not None and content_length > self.max_bytes:
            await self._reject_too_large(send)
            return

        buffered_body = bytearray()
        while True:
            message = await receive()
            if message.get("type") == "http.disconnect":
                return
            if message.get("type") != "http.request":
                continue

            body = message.get("body", b"")
            if len(buffered_body) + len(body) > self.max_bytes:
                await self._reject_too_large(send)
                return

            buffered_body.extend(body)
            if not message.get("more_body", False):
                break

        body_sent = False

        async def replay_receive() -> dict[str, Any]:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": bytes(buffered_body), "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    @staticmethod
    def _content_length(headers: Any) -> int | None:
        for name, value in headers:
            if name.lower() == b"content-length":
                try:
                    parsed = int(value)
                except (TypeError, ValueError):
                    return None
                return parsed if parsed >= 0 else None
        return None

    async def _reject(self, detail: str, send: Any) -> None:
        body = json.dumps({"detail": detail}).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": headers,
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def _reject_too_large(self, send: Any) -> None:
        await self._reject(
            f"Request body exceeds maximum size of {self.max_bytes} bytes.",
            send,
        )
