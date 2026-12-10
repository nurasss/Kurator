"""Kurator runtime: executes curated & raw MCP tools against upstream or mock HTTP APIs."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Mapping
from typing import Any

import httpx
from pydantic import BaseModel, Field

from kurator.exceptions import (
    ExecutionBudgetError,
    ExternalServiceError,
    ManifestError,
    ReadOnlyViolationError,
    SpecParseError,
    ToolInputValidationError,
    UpstreamTimeoutError,
    ValidationError,
)
from kurator.ingest.loader import validate_remote_url
from kurator.ingest.models import OpenAPISpecModel, OperationSpec, ParameterLocation
from kurator.manifest.models import Manifest, ToolSpec
from kurator.runtime.auth import resolve_auth_credentials
from kurator.runtime.logging import StructuredLogger
from kurator.runtime.security import (
    encode_path_param,
    sanitize_and_frame_response,
    validate_tool_arguments,
)
from kurator.security.encoding import (
    IDENTITY_HEADERS,
    aiter_raw_bytes,
    reject_encoded_response,
)
from kurator.security.network import create_ssrf_safe_async_client
from kurator.security.redaction import SecretRedactor, create_default_redactor

_PATH_PLACEHOLDER_RE = re.compile(r"\{([^}]+)\}")


class ExecutionBudget(BaseModel):
    """Per-runtime execution limits controlling timeouts, byte ceilings, and call budgets."""

    max_steps_per_tool: int = Field(default=10, ge=1, le=50)
    max_tool_calls: int = Field(default=100, ge=1, le=10000)
    max_http_bytes: int = Field(default=1_048_576, ge=256, le=50_000_000)
    step_timeout_seconds: float = Field(default=15.0, gt=0.0, le=300.0)
    tool_timeout_seconds: float = Field(default=30.0, gt=0.0, le=600.0)
    max_redirects: int = Field(default=0, ge=0, le=0)



class StepTrace(BaseModel):
    """Redacted execution trace of a single HTTP step in a tool call."""

    step_index: int
    operation_id: str
    method: str
    url: str
    status_code: int
    duration_ms: float
    request_params: dict[str, Any] = Field(default_factory=dict)
    response_preview: Any = None


class ToolExecutionResult(BaseModel):
    """Complete result and telemetry of executing an MCP tool."""

    tool_name: str
    ok: bool
    output: dict[str, Any] = Field(default_factory=dict)
    steps: list[StepTrace] = Field(default_factory=list)
    duration_ms: float
    log_entry: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


def _get_nested_path(root: Any, path_parts: list[str]) -> Any:
    current = root
    for part in path_parts:
        if isinstance(current, dict):
            if part in current:
                current = current[part]
            else:
                return None
        elif isinstance(current, list):
            try:
                idx = int(part)
                current = current[idx]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return current


def resolve_mapping(
    expr: Any,
    inputs: dict[str, Any],
    saved_context: dict[str, Any],
) -> Any:
    """Resolve $.input and $alias.field expressions recursively."""
    if isinstance(expr, dict):
        return {k: resolve_mapping(v, inputs, saved_context) for k, v in expr.items()}
    if isinstance(expr, list):
        return [resolve_mapping(item, inputs, saved_context) for item in expr]
    if not isinstance(expr, str):
        return expr

    if expr.startswith("$."):
        parts = expr[2:].split(".")
        return _get_nested_path(inputs, parts)
    if expr.startswith("$") and len(expr) > 1:
        parts = expr[1:].split(".")
        alias = parts[0]
        if alias not in saved_context:
            return None
        if len(parts) == 1:
            return saved_context[alias]
        return _get_nested_path(saved_context[alias], parts[1:])
    return expr


def _pick_from_dict(item: dict[str, Any], pick: list[str]) -> dict[str, Any]:
    projected: dict[str, Any] = {}
    for field_path in pick:
        if "." in field_path:
            val = _get_nested_path(item, field_path.split("."))
        else:
            val = item.get(field_path)
        if val is not None:
            projected[field_path] = val
    return projected if projected else item


def apply_output_pick(data: Any, pick: list[str] | None) -> Any:
    """Project selected output fields across dicts, lists, or common collection envelopes."""
    if not pick:
        return data
    if isinstance(data, list):
        return [_pick_from_dict(item, pick) if isinstance(item, dict) else item for item in data]
    if isinstance(data, dict):
        # If this is a multi-step merged context (e.g., {"order": {...}, "details": {...}})
        # and none of the picked keys exist directly at top level, preserve wrapper and pick inside primary dicts
        if not any(k.split(".", 1)[0] in data for k in pick):
            for envelope_key in ("items", "data", "results", "orders", "records"):
                inner = data.get(envelope_key)
                if isinstance(inner, list):
                    copied = dict(data)
                    copied[envelope_key] = [
                        _pick_from_dict(item, pick) if isinstance(item, dict) else item
                        for item in inner
                    ]
                    return copied
            # Check if values are sub-step dicts (from save_as)
            if all(isinstance(v, (dict, list)) for v in data.values()):
                projected_ctx: dict[str, Any] = {}
                for k, v in data.items():
                    if isinstance(v, dict):
                        picked_sub = _pick_from_dict(v, pick)
                        projected_ctx[k] = picked_sub
                    else:
                        projected_ctx[k] = v
                return projected_ctx
        return _pick_from_dict(data, pick)
    return data


def required_body_properties(op: OperationSpec) -> list[str]:
    """Top-level JSON body properties the OpenAPI operation marks as required."""
    if op.method not in {"POST", "PUT", "PATCH"} or not isinstance(op.request_body_schema, dict):
        return []
    required = op.request_body_schema.get("required")
    return [str(r) for r in required] if isinstance(required, list) else []


def _check_required_values(
    op: OperationSpec,
    query: Mapping[str, Any],
    headers: Mapping[str, str],
    json_body: Mapping[str, Any],
    unresolved: Mapping[str, Any],
) -> None:
    """B-09: refuse the request when a required query/header/body value is missing.

    Values supplied by upstream auth count as present. Optional parameters with a missing value
    are simply omitted by the caller and are not reported here.
    """
    header_names = {h.lower() for h in headers}
    missing: list[tuple[str, str]] = []
    for param in op.parameters:
        if not param.required:
            continue
        if param.location == ParameterLocation.QUERY and param.name not in query:
            missing.append(("query parameter", param.name))
        elif param.location == ParameterLocation.HEADER and param.name.lower() not in header_names:
            missing.append(("header", param.name))
    for prop in required_body_properties(op):
        if prop not in json_body:
            missing.append(("body property", prop))
    if not missing:
        return

    details = []
    for kind, name in missing:
        if name in unresolved:
            reason = f"map '{name}: {unresolved[name]}' resolved to no value"
        else:
            reason = "not mapped in the tool step"
        details.append(f"{kind} '{name}' ({reason})")
    raise ToolInputValidationError(
        f"Missing required value(s) for '{op.operation_id}': {'; '.join(details)}. "
        "No HTTP request was sent."
    )


class KuratorRuntime:
    """Runtime engine executing MCP tools defined by a Manifest against an OpenAPI spec."""

    def __init__(
        self,
        manifest: Manifest,
        spec: OpenAPISpecModel,
        *,
        readonly: bool = True,
        base_url_override: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        max_response_bytes: int = 32768,
        allow_private_urls: bool = False,
        budget: ExecutionBudget | None = None,
        max_http_bytes: int | None = None,
        timeout_seconds: float | None = None,
        step_timeout_seconds: float | None = None,
        max_tool_calls: int | None = None,
        environ: Mapping[str, str] | None = None,
        logger: StructuredLogger | None = None,
    ) -> None:
        self.manifest = manifest
        self.spec = spec
        self.readonly = readonly
        self.base_url = (base_url_override or manifest.source.base_url or spec.base_url).rstrip("/")
        self._external_client = http_client
        self.max_response_bytes = max_response_bytes
        self.allow_private_urls = allow_private_urls

        effective_budget = budget.model_copy() if budget is not None else ExecutionBudget()
        if max_http_bytes is not None:
            effective_budget.max_http_bytes = max_http_bytes
        if timeout_seconds is not None:
            effective_budget.tool_timeout_seconds = timeout_seconds
        if step_timeout_seconds is not None:
            effective_budget.step_timeout_seconds = step_timeout_seconds
        if max_tool_calls is not None:
            effective_budget.max_tool_calls = max_tool_calls
        self.budget = effective_budget
        self._call_count = 0

        self.environ = environ
        if logger is not None:
            self.logger = logger
            self.redactor: SecretRedactor = logger.redactor
        else:
            self.redactor = create_default_redactor(environ)
            self.logger = StructuredLogger(redactor=self.redactor)
        self._tools_by_name: dict[str, ToolSpec] = {t.name: t for t in manifest.tools}
        for hidden in manifest.tools:
            hits = self._excluded_hits(hidden)
            if hits:
                self.logger.log(
                    "tool_hidden_excluded",
                    tool=hidden.name,
                    operations=hits,
                    error="Tool hidden from tools/list: it calls excluded operation(s).",
                )

    @property
    def call_count(self) -> int:
        """Number of validated tool executions started in this runtime instance."""
        return self._call_count

    def reset_call_count(self) -> None:
        """Reset per-task call counter cleanly for isolated benchmark runs."""
        self._call_count = 0

    def _assert_url_allowed(self, url: str) -> None:
        if self._external_client is not None or self.allow_private_urls:
            return
        try:
            validate_remote_url(url)
        except SpecParseError as exc:
            raise ValidationError(f"Blocked upstream URL '{url}': {exc}") from exc

    def list_tools(self) -> list[ToolSpec]:
        """Return advertised tools: no tool calling an excluded op, no mutating tool if readonly."""
        visible = [t for t in self.manifest.tools if not self._excluded_hits(t)]
        if not self.readonly:
            return visible
        return [
            tool
            for tool in visible
            if self.manifest.compute_effective_readonly(tool, self.spec)
        ]

    def _excluded_hits(self, tool: ToolSpec) -> list[str]:
        """Operations called by ``tool`` that the manifest lists in ``excluded``."""
        return sorted({step.call for step in tool.steps} & set(self.manifest.excluded))

    def list_mcp_tool_definitions(self) -> list[dict[str, Any]]:
        """Return MCP-formatted tool definitions (name, description, inputSchema)."""
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "inputSchema": tool.to_input_json_schema(),
            }
            for tool in self.list_tools()
        ]

    def get_tool(self, name: str) -> ToolSpec:
        """Look up a tool by name or raise ManifestError."""
        tool = self._tools_by_name.get(name)
        if tool is None:
            raise ManifestError(f"Unknown tool '{name}'.")
        return tool

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
    ) -> ToolExecutionResult:
        """Validate inputs, enforce readonly/budgets/SSRF, stream HTTP steps, and frame output."""
        return await self._call_tool(name, arguments, enforce_lifetime_budget=True)

    async def _call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None,
        *,
        enforce_lifetime_budget: bool,
    ) -> ToolExecutionResult:
        """Execute a tool; MCP transport may rely on its replenishing request limiter."""
        started = time.perf_counter()
        args = dict(arguments or {})
        tool = self.get_tool(name)

        excluded_hits = self._excluded_hits(tool)
        if excluded_hits:
            self.logger.log(
                "tool_blocked_excluded",
                tool=name,
                operations=excluded_hits,
                error="Tool references excluded operation(s).",
            )
            raise ManifestError(
                f"Tool '{name}' is blocked: it calls operation(s) listed in 'excluded': "
                f"{', '.join(excluded_hits)}. Excluded operations are never executed."
            )

        effective_readonly = self.manifest.compute_effective_readonly(tool, self.spec)
        if self.readonly and not effective_readonly:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            self.logger.log(
                "tool_blocked_readonly",
                tool=name,
                readonly=True,
                duration_ms=duration_ms,
                error="Tool blocked by --readonly policy.",
            )
            raise ReadOnlyViolationError(
                f"Tool '{name}' is blocked because server is running in --readonly mode."
            )

        if len(tool.steps) > self.budget.max_steps_per_tool:
            raise ExecutionBudgetError(
                f"Tool '{name}' defines {len(tool.steps)} steps, exceeding "
                f"max_steps_per_tool={self.budget.max_steps_per_tool}."
            )

        if enforce_lifetime_budget and self._call_count >= self.budget.max_tool_calls:
            self.logger.log(
                "tool_budget_exceeded",
                tool=name,
                call_count=self._call_count,
                max_tool_calls=self.budget.max_tool_calls,
            )
            raise ExecutionBudgetError(
                f"Runtime call budget exhausted ({self._call_count}/{self.budget.max_tool_calls})."
            )

        try:
            validate_tool_arguments(tool, args)
        except ToolInputValidationError as exc:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            self.logger.log(
                "tool_input_invalid",
                tool=name,
                duration_ms=duration_ms,
                error=str(exc),
            )
            raise

        self._assert_url_allowed(self.base_url)

        auth_headers, auth_query, secret_values = resolve_auth_credentials(
            self.manifest.auth,
            environ=self.environ,
        )
        for sec in secret_values:
            self.redactor.add_secret(sec)

        self._call_count += 1
        saved_context: dict[str, Any] = {}
        step_traces: list[StepTrace] = []
        last_payload: Any = None

        owns_client = self._external_client is None
        if self._external_client is not None:
            client = self._external_client
        elif self.allow_private_urls:
            client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.budget.step_timeout_seconds,
                follow_redirects=False,
            )
        else:
            client = create_ssrf_safe_async_client(
                base_url=self.base_url,
                timeout=self.budget.step_timeout_seconds,
                error_cls=ValidationError,
            )

        try:
            try:
                async with asyncio.timeout(self.budget.tool_timeout_seconds):
                    for idx, step in enumerate(tool.steps):
                        op = self.spec.get_operation(step.call)
                        if op is None:
                            raise ManifestError(
                                f"Tool '{name}' step {idx} references unknown operation '{step.call}'."
                            )

                        if self.readonly and op.is_mutating:
                            raise ReadOnlyViolationError(
                                f"Step '{step.call}' ({op.method} {op.path}) blocked by --readonly mode."
                            )

                        resolved_params: dict[str, Any] = {}
                        unresolved: dict[str, Any] = {}
                        for target_key, raw_expr in step.map.items():
                            val = resolve_mapping(raw_expr, args, saved_context)
                            if val is not None:
                                resolved_params[target_key] = val
                            else:
                                unresolved[target_key] = raw_expr

                        req_details = self._build_http_request(
                            op, resolved_params, auth_headers, auth_query, unresolved=unresolved
                        )
                        self._assert_url_allowed(req_details["url"])

                        step_started = time.perf_counter()
                        try:
                            async with asyncio.timeout(self.budget.step_timeout_seconds):
                                async with client.stream(
                                    method=op.method,
                                    url=req_details["url"],
                                    params=req_details["query"] or None,
                                    headers=req_details["headers"] or None,
                                    json=req_details["json_body"],
                                ) as response:
                                    reject_encoded_response(
                                        response.headers.get("content-encoding"),
                                        what=f"Upstream response from '{step.call}'",
                                        error_cls=ExternalServiceError,
                                    )
                                    content_length_raw = response.headers.get("content-length")
                                    if content_length_raw is not None:
                                        try:
                                            declared_len = int(content_length_raw)
                                        except ValueError:
                                            declared_len = 0
                                        if declared_len > self.budget.max_http_bytes:
                                            raise ExternalServiceError(
                                                f"Upstream Content-Length ({declared_len} bytes) on "
                                                f"'{step.call}' exceeds limit ({self.budget.max_http_bytes} bytes)."
                                            )

                                    chunks: list[bytes] = []
                                    total_bytes = 0
                                    async for chunk in aiter_raw_bytes(response):
                                        total_bytes += len(chunk)
                                        if total_bytes > self.budget.max_http_bytes:
                                            raise ExternalServiceError(
                                                f"Upstream HTTP response from '{step.call}' exceeded "
                                                f"maximum byte limit ({self.budget.max_http_bytes} bytes)."
                                            )
                                        chunks.append(chunk)

                                    raw_bytes = b"".join(chunks)
                                    response_status = response.status_code
                                    response_headers = response.headers
                                    response_encoding = response.encoding or "utf-8"
                        except TimeoutError as exc:
                            duration_ms = round((time.perf_counter() - started) * 1000, 2)
                            self.logger.log(
                                "tool_step_timeout",
                                tool=name,
                                step=step.call,
                                duration_ms=duration_ms,
                                timeout_seconds=self.budget.step_timeout_seconds,
                            )
                            raise UpstreamTimeoutError(
                                f"Step '{step.call}' in tool '{name}' exceeded timeout "
                                f"({self.budget.step_timeout_seconds}s)."
                            ) from exc
                        except httpx.TimeoutException as exc:
                            duration_ms = round((time.perf_counter() - started) * 1000, 2)
                            self.logger.log(
                                "tool_step_timeout",
                                tool=name,
                                step=step.call,
                                duration_ms=duration_ms,
                                timeout_seconds=self.budget.step_timeout_seconds,
                            )
                            raise UpstreamTimeoutError(
                                f"Step '{step.call}' in tool '{name}' timed out: "
                                f"{self.redactor.redact_text(str(exc))}"
                            ) from exc
                        except httpx.HTTPError as exc:
                            safe_err = self.redactor.redact_text(str(exc))
                            duration_ms = round((time.perf_counter() - started) * 1000, 2)
                            self.logger.log(
                                "tool_http_error",
                                tool=name,
                                step=step.call,
                                duration_ms=duration_ms,
                                error=safe_err,
                            )
                            raise ExternalServiceError(
                                f"Upstream HTTP error executing '{step.call}': {safe_err}"
                            ) from exc

                        step_ms = round((time.perf_counter() - step_started) * 1000, 2)
                        if 300 <= response_status < 400:
                            raise ExternalServiceError(
                                f"Upstream HTTP redirect ({response_status}) blocked on '{step.call}'."
                            )

                        parsed_body = self._parse_response_bytes(
                            raw_bytes,
                            response_headers,
                            response_status,
                            encoding=response_encoding,
                        )
                        redacted_body = self.redactor.redact_obj(parsed_body)

                        if response_status >= 400:
                            safe_body = json.dumps(redacted_body, ensure_ascii=False, default=str)[:300]
                            duration_ms = round((time.perf_counter() - started) * 1000, 2)
                            self.logger.log(
                                "tool_upstream_error",
                                tool=name,
                                step=step.call,
                                status_code=response_status,
                                duration_ms=duration_ms,
                                error=safe_body,
                            )
                            raise ExternalServiceError(
                                f"Upstream API returned HTTP {response_status} on '{step.call}': {safe_body}"
                            )

                        if step.save_as:
                            saved_context[step.save_as] = redacted_body
                        last_payload = redacted_body

                        step_traces.append(
                            StepTrace(
                                step_index=idx,
                                operation_id=op.operation_id,
                                method=op.method,
                                url=self.redactor.redact_text(req_details["display_url"]),
                                status_code=response_status,
                                duration_ms=step_ms,
                                request_params=self.redactor.redact_obj(resolved_params),
                                response_preview=self._preview_payload(redacted_body),
                            )
                        )
            except TimeoutError as exc:
                duration_ms = round((time.perf_counter() - started) * 1000, 2)
                self.logger.log(
                    "tool_timeout",
                    tool=name,
                    duration_ms=duration_ms,
                    timeout_seconds=self.budget.tool_timeout_seconds,
                )
                raise UpstreamTimeoutError(
                    f"Tool '{name}' exceeded timeout ({self.budget.tool_timeout_seconds}s)."
                ) from exc
        finally:
            if owns_client:
                await client.aclose()

        combined_payload = self._combine_step_outputs(tool, saved_context, last_payload)
        picked_payload = apply_output_pick(
            combined_payload,
            tool.output.pick if tool.output else None,
        )
        max_bytes = (
            tool.output.max_bytes
            if tool.output and tool.output.max_bytes
            else self.max_response_bytes
        )
        framed_output = sanitize_and_frame_response(
            name,
            picked_payload,
            max_bytes=max_bytes,
            redactor=self.redactor,
        )
        total_ms = round((time.perf_counter() - started) * 1000, 2)
        log_entry = self.logger.log(
            "tool_call",
            tool=name,
            readonly=effective_readonly,
            steps=[s.operation_id for s in step_traces],
            status_codes=[s.status_code for s in step_traces],
            duration_ms=total_ms,
            truncated=framed_output["truncated"],
        )

        return ToolExecutionResult(
            tool_name=name,
            ok=True,
            output=framed_output,
            steps=step_traces,
            duration_ms=total_ms,
            log_entry=log_entry,
        )

    def _combine_step_outputs(
        self,
        tool: ToolSpec,
        saved_context: dict[str, Any],
        last_payload: Any,
    ) -> Any:
        if len(tool.steps) == 1:
            return last_payload
        if saved_context:
            combined = dict(saved_context)
            last_step = tool.steps[-1]
            if not last_step.save_as:
                combined["result"] = last_payload
            return combined
        return last_payload

    def _build_http_request(
        self,
        op: OperationSpec,
        resolved_params: dict[str, Any],
        auth_headers: dict[str, str],
        auth_query: dict[str, str],
        *,
        unresolved: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        param_loc_by_name = {p.name: p.location for p in op.parameters}
        path_placeholders = set(_PATH_PLACEHOLDER_RE.findall(op.path))

        rendered_path = op.path
        used_keys: set[str] = set()
        for placeholder in path_placeholders:
            val = resolved_params.get(placeholder)
            if val is None:
                raise ToolInputValidationError(
                    f"Missing required path parameter '{placeholder}' for '{op.operation_id}'."
                )
            rendered_path = rendered_path.replace(
                f"{{{placeholder}}}",
                encode_path_param(val),
            )
            used_keys.add(placeholder)

        query: dict[str, Any] = dict(auth_query)
        headers: dict[str, str] = {
            "Accept": "application/json",
            **auth_headers,
            **IDENTITY_HEADERS,
        }
        json_body: dict[str, Any] = {}

        body_prop_names: set[str] = set()
        if isinstance(op.request_body_schema, dict):
            props = op.request_body_schema.get("properties")
            if isinstance(props, dict):
                body_prop_names = {str(k) for k in props.keys()}

        for key, value in resolved_params.items():
            if key in used_keys:
                continue
            loc = param_loc_by_name.get(key)
            if loc == ParameterLocation.QUERY:
                query[key] = value
            elif loc == ParameterLocation.HEADER:
                header_val = str(value)
                if any(ch in header_val for ch in ("\r", "\n", "\x00")):
                    raise ToolInputValidationError(
                        f"Header parameter '{key}' contains forbidden control characters."
                    )
                headers[key] = header_val
            elif loc == ParameterLocation.PATH:
                pass
            elif key in body_prop_names or op.request_body_schema is not None:
                if key == "body" and isinstance(value, dict) and not body_prop_names:
                    json_body.update(value)
                else:
                    json_body[key] = value
            elif op.method in {"GET", "HEAD", "DELETE"}:
                query[key] = value
            else:
                json_body[key] = value

        _check_required_values(op, query, headers, json_body, unresolved or {})

        full_url = f"{self.base_url}{rendered_path}"
        return {
            "url": full_url,
            "display_url": f"{self.base_url}{rendered_path}",
            "query": query,
            "headers": headers,
            "json_body": json_body
            if (op.method in {"POST", "PUT", "PATCH"} and json_body)
            else None,
        }

    @staticmethod
    def _parse_response_bytes(
        raw_bytes: bytes,
        headers: httpx.Headers | Mapping[str, str],
        status_code: int,
        *,
        encoding: str = "utf-8",
    ) -> Any:
        content_type = str(headers.get("content-type", "")).lower()
        if not raw_bytes:
            return {"status": status_code}
        text = raw_bytes.decode(encoding or "utf-8", errors="replace")
        if "json" in content_type or text.lstrip().startswith(("{", "[")):
            try:
                return json.loads(text)
            except ValueError:
                return text
        return text

    @staticmethod
    def _parse_response_body(response: httpx.Response) -> Any:
        return KuratorRuntime._parse_response_bytes(
            response.content,
            response.headers,
            response.status_code,
            encoding=response.encoding or "utf-8",
        )

    @staticmethod
    def _preview_payload(payload: Any) -> Any:
        text = json.dumps(payload, ensure_ascii=False, default=str)
        if len(text) <= 400:
            return payload
        return text[:400] + "..."
