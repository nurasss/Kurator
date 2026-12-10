"""Redaction runs on every upstream response and LLM prompt: it must be linear-time (ReDoS)."""

from __future__ import annotations

import time

import pytest

from kurator.security.redaction import SecretRedactor

SIZE = 64 * 1024
BUDGET_SECONDS = 1.5


@pytest.mark.parametrize(
    "payload",
    [
        "x" * SIZE,
        "a1" * (SIZE // 2),
        "ab+/" * (SIZE // 4),
        "scheme" * (SIZE // 6),
        ("word " * 20 + "https:/") * (SIZE // 110),
    ],
    ids=["letters", "alnum", "base64ish", "scheme-like", "prose"],
)
def test_redact_text_is_fast_on_large_hostile_inputs(payload: str) -> None:
    redactor = SecretRedactor()
    started = time.perf_counter()
    redactor.redact_text(payload)
    redactor.redact_for_llm(payload)
    assert time.perf_counter() - started < BUDGET_SECONDS


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("see https://alice:hunter2pw@host.example/x", "hunter2pw"),
        ("see https://ghp_onlytokenuserinfo1234@host.example/x", "ghp_onlytokenuserinfo1234"),
        ("ftp://bob:p4ssw0rd@files.example", "p4ssw0rd"),
        ("postgres://svc:dbpassword9@db:5432/app", "dbpassword9"),
    ],
)
def test_url_userinfo_is_still_redacted(text: str, secret: str) -> None:
    assert secret not in SecretRedactor().redact_text(text)
