"""Read-only, single-principal MCP hosts with optional OAuth and private GET caching."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote_plus

import httpx

from kurator.ecosystem.project import Bundle
from kurator.exceptions import ExternalServiceError, ValidationError
from kurator.manifest import AuthConfig
from kurator.runtime import ExecutionBudget, KuratorRuntime, run_stdio_server
from kurator.security.encoding import IDENTITY_HEADERS, aiter_raw_bytes, reject_encoded_response
from kurator.security.network import create_ssrf_safe_async_client
from kurator.security.redaction import SecretRedactor


def _https(value: str) -> httpx.URL:
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        raise ValidationError("Invalid HTTPS URL.") from None
    if url.scheme != "https" or not url.host or url.userinfo or url.fragment or url.query:
        raise ValidationError("Use HTTPS URLs without credentials, query or fragment.")
    return url


async def _bounded_read(response: httpx.Response, limit: int) -> bytes:
    reject_encoded_response(
        response.headers.get("content-encoding"), what="Upstream", error_cls=ExternalServiceError
    )
    result = bytearray()
    async for chunk in aiter_raw_bytes(response):
        if len(result) + len(chunk) > limit:
            raise ExternalServiceError("Upstream response exceeded the byte limit.")
        result.extend(chunk)
    return bytes(result)


class ClientCredentials:
    """OAuth client_secret_basic. Never persist credentials or tokens to disk."""

    def __init__(self, endpoint: str, client_id: str, secret: str, scope: str = "") -> None:
        self.endpoint = _https(endpoint)
        if not client_id or not secret:
            raise ValidationError("Missing OAuth client ID or client secret.")
        self._auth = httpx.BasicAuth(quote_plus(client_id), quote_plus(secret))
        self._scope = scope
        self._lock = asyncio.Lock()
        self._token = ""
        self._refresh_at = 0.0

    async def token(self) -> str:
        async with self._lock:
            start = time.monotonic()
            if self._token and start < self._refresh_at:
                return self._token
            form = {"grant_type": "client_credentials"}
            if self._scope:
                form["scope"] = self._scope
            try:
                async with (
                    asyncio.timeout(10),
                    create_ssrf_safe_async_client(
                        base_url=str(self.endpoint), timeout=10, error_cls=ExternalServiceError
                    ) as client,
                    client.stream(
                        "POST", self.endpoint, auth=self._auth, data=form, headers=IDENTITY_HEADERS
                    ) as response,
                ):
                    if response.status_code != 200:
                        raise ExternalServiceError("OAuth token request failed.")
                    payload = json.loads(await _bounded_read(response, 65536))
                if not isinstance(payload, dict):
                    raise ValueError
                token = payload.get("access_token")
                expires = payload.get("expires_in")
                if (
                    str(payload.get("token_type")).lower() != "bearer"
                    or not isinstance(token, str)
                    or not re.fullmatch(r"[A-Za-z0-9._~+/-]{4,8192}=*", token)
                    or (expires is not None and (type(expires) is not int or expires <= 0))
                ):
                    raise ValueError
            except (
                ExternalServiceError,
                httpx.HTTPError,
                TimeoutError,
                ValueError,
                RecursionError,
            ):
                raise ExternalServiceError("Unable to obtain an OAuth bearer token.") from None
            ttl = min(expires or 0, 86400)
            self._token = token
            self._refresh_at = start + ttl - min(30, ttl / 10)
            return token


@dataclass
class Metrics:
    requests: int = 0
    upstream_requests: int = 0
    cache_hits: int = 0
    errors: int = 0


def _ttl(headers: httpx.Headers, configured: int) -> int:
    if "set-cookie" in headers or "*" in headers.get("vary", ""):
        return 0
    for directive in headers.get("cache-control", "").lower().split(","):
        key, _, value = directive.strip().partition("=")
        if key in {"no-store", "no-cache", "private", "must-revalidate"}:
            return 0
        if key == "max-age":
            if not re.fullmatch(r"[0-9]{1,10}", value):
                return 0
            configured = min(configured, int(value))
    age = headers.get("age", "0")
    return max(0, configured - int(age)) if re.fullmatch(r"[0-9]{1,10}", age) else 0


class ReadTransport(httpx.AsyncBaseTransport):
    """Keep cached bytes local to one server, keyed by URL and all request headers."""

    def __init__(
        self, base_url: str, *, ttl: int, oauth: ClientCredentials | None, metrics: Metrics
    ) -> None:
        self.base = _https(base_url)
        self.ttl = ttl
        self.oauth = oauth
        self.metrics = metrics
        self.redactor = SecretRedactor()
        self.cache: OrderedDict[bytes, tuple[float, bytes, str]] = OrderedDict()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.metrics.requests += 1
        try:
            response = await self._read(request)
        except Exception:
            self.metrics.errors += 1
            raise
        if response.status_code >= 400:
            self.metrics.errors += 1
        return response

    async def _read(self, request: httpx.Request) -> httpx.Response:
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            or request.url.scheme != self.base.scheme
            or request.url.netloc != self.base.netloc
            or request.headers.get("host") != self.base.netloc.decode("ascii")
            or request.url.userinfo
        ):
            raise ValidationError("Request outside the read-only API origin.")
        if self.oauth:
            token = await self.oauth.token()
            self.redactor.add_secret(token)
            request.headers["Authorization"] = f"Bearer {token}"
        request.headers.update(IDENTITY_HEADERS)
        key = hashlib.sha256(repr((str(request.url), request.headers.raw)).encode()).digest()
        cacheable = (
            request.method == "GET"
            and self.ttl > 0
            and not request.content
            and not {"cookie", "range", "cache-control", "pragma"}.intersection(request.headers)
        )
        if cacheable and key in self.cache:
            deadline, data, mime = self.cache.pop(key)
            if time.monotonic() < deadline:
                self.cache[key] = deadline, data, mime
                self.metrics.cache_hits += 1
                return httpx.Response(200, content=data, headers={"content-type": mime})

        self.metrics.upstream_requests += 1
        async with create_ssrf_safe_async_client(
            base_url=str(self.base), error_cls=ValidationError
        ) as client:
            raw = await client.send(request, stream=True)
            try:
                body = await _bounded_read(raw, ExecutionBudget().max_http_bytes)
            finally:
                await raw.aclose()
        mime = raw.headers.get("content-type", "application/octet-stream")
        if cacheable and raw.status_code == 200 and len(body) <= 131072:
            ttl = _ttl(raw.headers, self.ttl)
            if ttl > 0:
                self.cache[key] = (time.monotonic() + ttl, body, mime)
                if len(self.cache) > 64:
                    self.cache.popitem(last=False)
        return httpx.Response(raw.status_code, content=body, headers={"content-type": mime})


@asynccontextmanager
async def project_runtime(bundle: Bundle, metrics: Metrics) -> AsyncIterator[KuratorRuntime]:
    """Create an isolated runtime for one stdio process."""
    manifest = bundle.manifest.model_copy(deep=True)
    raw_ttl = os.getenv("KURATOR_CACHE_TTL", "0")
    if not re.fullmatch("[0-9]{1,4}", raw_ttl) or int(raw_ttl) > 3600:
        raise ValidationError("KURATOR_CACHE_TTL must be an integer from 0 to 3600.")
    oauth = None
    endpoint = os.getenv("KURATOR_OAUTH_TOKEN_URL")
    if endpoint:
        if manifest.auth.type == "api_key":
            raise ValidationError("OAuth cannot replace an API key.")
        if os.getenv("KURATOR_OAUTH_API_BASE") != manifest.source.base_url:
            raise ValidationError(
                "Set KURATOR_OAUTH_API_BASE to the trusted manifest API base URL."
            )
        oauth = ClientCredentials(
            endpoint,
            os.getenv("KURATOR_OAUTH_CLIENT_ID", ""),
            os.getenv("KURATOR_OAUTH_CLIENT_SECRET", ""),
            os.getenv("KURATOR_OAUTH_SCOPE", ""),
        )
        manifest.auth = AuthConfig(type="none")
    transport = ReadTransport(
        manifest.source.base_url, ttl=int(raw_ttl), oauth=oauth, metrics=metrics
    )
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        runtime = KuratorRuntime(manifest, bundle.spec, readonly=True, http_client=client)
        transport.redactor = runtime.redactor
        yield runtime


def serve_project(manifest: Path) -> None:
    bundle = Bundle.read(manifest)
    metrics = Metrics()

    async def run() -> None:
        async with project_runtime(bundle, metrics) as runtime:
            await run_stdio_server(runtime)

    try:
        asyncio.run(run())
    finally:
        if os.getenv("KURATOR_METRICS") == "1":
            print(json.dumps(asdict(metrics)), file=sys.stderr)
