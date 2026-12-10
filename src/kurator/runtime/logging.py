"""Structured JSON logging strictly to stderr (safe for MCP stdio transport)."""

from __future__ import annotations

import json
import sys
from collections import deque
from datetime import UTC, datetime
from typing import Any, TextIO

from kurator.security.redaction import SecretRedactor


class StructuredLogger:
    """Emits secret-redacted structured JSON events to stderr and an optional memory buffer."""

    def __init__(
        self,
        redactor: SecretRedactor | None = None,
        *,
        stream: TextIO | None = None,
        max_buffer: int = 200,
        emit_to_stream: bool = True,
    ) -> None:
        self.redactor = redactor or SecretRedactor()
        self.stream = stream if stream is not None else sys.stderr
        self.emit_to_stream = emit_to_stream
        self._records: deque[dict[str, Any]] = deque(maxlen=max_buffer)

    def log(self, event: str, **fields: Any) -> dict[str, Any]:
        """Log a structured event with automatic secret redaction."""
        entry: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "event": event,
            **fields,
        }
        redacted_entry = self.redactor.redact_obj(entry)
        self._records.append(redacted_entry)
        if self.emit_to_stream:
            line = json.dumps(redacted_entry, ensure_ascii=False, default=str)
            self.stream.write(line + "\n")
            self.stream.flush()
        return dict(redacted_entry)

    @property
    def records(self) -> list[dict[str, Any]]:
        """Return buffered structured log entries."""
        return list(self._records)
