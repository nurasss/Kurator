"""Built-in stateful OpenAPI mock HTTP transport for zero-network runtime & eval."""

from __future__ import annotations

import copy
import json
import re
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

from kurator.ingest.models import OpenAPISpecModel, OperationSpec

_PARAM_PATTERN = re.compile(r"\{([^}]+)\}")


class RecordedAPICall(BaseModel):
    """Single HTTP call captured by the OpenAPI mock server."""

    operation_id: str
    method: str
    path: str
    path_params: dict[str, str] = Field(default_factory=dict)
    query_params: dict[str, Any] = Field(default_factory=dict)
    body_params: dict[str, Any] = Field(default_factory=dict)
    status_code: int


class _CompiledRoute:
    def __init__(self, op: OperationSpec) -> None:
        self.op = op
        segments = [s for s in op.path.strip("/").split("/") if s]
        self.literal_count = sum(1 for s in segments if not (s.startswith("{") and s.endswith("}")))
        self.param_names: list[str] = []
        regex_parts: list[str] = ["^"]
        if not segments:
            regex_parts.append("/")
        else:
            for seg in segments:
                regex_parts.append("/")
                offset = 0
                for match in _PARAM_PATTERN.finditer(seg):
                    regex_parts.append(re.escape(seg[offset:match.start()]))
                    self.param_names.append(match.group(1))
                    regex_parts.append("([^/]+?)")
                    offset = match.end()
                regex_parts.append(re.escape(seg[offset:]))
        regex_parts.append("$")
        self.pattern = re.compile("".join(regex_parts))


def _synthesize_from_schema(
    schema: dict[str, Any] | None,
    *,
    field_name: str = "",
    path_params: dict[str, str] | None = None,
    query_params: dict[str, Any] | None = None,
    depth: int = 0,
) -> Any:
    if depth > 4:
        return {}
    if not isinstance(schema, dict):
        return {"ok": True}

    if "example" in schema:
        return copy.deepcopy(schema["example"])
    if "default" in schema:
        return copy.deepcopy(schema["default"])
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return schema["enum"][0]

    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        non_null = [t for t in schema_type if t != "null"]
        schema_type = non_null[0] if non_null else "string"
    if not schema_type and "properties" in schema:
        schema_type = "object"

    if schema_type == "object":
        props = schema.get("properties")
        if not isinstance(props, dict):
            return {"status": "ok"}
        obj: dict[str, Any] = {}
        for k, prop_schema in props.items():
            key_str = str(k)
            # Propagate matched path/query params into matching response fields
            if path_params and key_str in path_params:
                obj[key_str] = path_params[key_str]
                continue
            if path_params and key_str == "id":
                for pk, pv in path_params.items():
                    if pk == "id" or pk.endswith("_id") or pk.endswith("Id"):
                        obj[key_str] = pv
                        break
                if key_str in obj:
                    continue
            if query_params and key_str in query_params:
                obj[key_str] = query_params[key_str]
                continue
            obj[key_str] = _synthesize_from_schema(
                prop_schema if isinstance(prop_schema, dict) else {},
                field_name=key_str,
                path_params=path_params,
                query_params=query_params,
                depth=depth + 1,
            )
        return obj

    if schema_type == "array":
        items = schema.get("items")
        first_item = _synthesize_from_schema(
            items if isinstance(items, dict) else {"type": "object"},
            field_name=field_name,
            path_params=path_params,
            query_params=query_params,
            depth=depth + 1,
        )
        return [first_item]

    if schema_type == "integer":
        if "number" in field_name.lower() or "id" in field_name.lower():
            return 101
        if "total" in field_name.lower() or "price" in field_name.lower():
            return 25900
        return 1

    if schema_type == "number":
        return 19500.0 if "price" in field_name.lower() or "total" in field_name.lower() else 1.0

    if schema_type == "boolean":
        return True

    # String defaults
    lower = field_name.lower()
    if "status" in lower or "state" in lower:
        return "active"
    if "date" in lower or "at" in lower:
        return "2026-12-09T12:00:00Z"
    if "url" in lower:
        return "https://api.example.com/resource/101"
    if "id" in lower or "code" in lower:
        return "ID-101"
    return f"sample_{field_name or 'value'}"


class OpenAPIMockEngine:
    """In-memory mock responder driven directly by an OpenAPISpecModel."""

    def __init__(self, spec: OpenAPISpecModel) -> None:
        self.spec = spec
        parsed_base = urlparse(spec.base_url or "")
        self.base_path = parsed_base.path.rstrip("/")
        self.routes = [_CompiledRoute(op) for op in spec.operations]
        # Prefer routes with more literal segments and exact matches
        self.routes.sort(key=lambda r: (r.literal_count, len(r.op.path)), reverse=True)
        self.recorded_calls: list[RecordedAPICall] = []
        self._store: dict[str, dict[str, Any]] = {}
        self._deleted_paths: set[str] = set()

    def reset(self) -> None:
        """Reset recorded calls and mutable store state between evaluation tasks."""
        self.recorded_calls.clear()
        self._store.clear()
        self._deleted_paths.clear()

    def state_snapshot(self) -> dict[str, Any]:
        """Return a deep-copied snapshot of the mock store and deleted paths."""
        return {
            "store": copy.deepcopy(self._store),
            "deleted": sorted(self._deleted_paths),
        }

    def _normalize_path(self, path: str) -> str:
        if self.base_path and path.startswith(self.base_path):
            stripped = path[len(self.base_path) :]
            return stripped if stripped.startswith("/") else f"/{stripped}"
        return path

    def match(self, method: str, path: str) -> tuple[OperationSpec, dict[str, str]] | None:
        method_upper = method.upper()
        norm_path = self._normalize_path(path)
        for route in self.routes:
            if route.op.method != method_upper:
                continue
            m = route.pattern.match(norm_path)
            if m:
                return route.op, dict(zip(route.param_names, m.groups(), strict=True))
        return None

    def handle_request(
        self,
        method: str,
        path: str,
        query_params: dict[str, Any],
        body: Any = None,
    ) -> tuple[int, Any]:
        matched = self.match(method, path)
        if matched is None:
            return 404, {"error": "Not Found", "method": method, "path": path}

        op, path_params = matched
        norm_path = self._normalize_path(path)
        status_code = 201 if op.method == "POST" else (204 if op.method == "DELETE" else 200)

        payload: Any
        if op.response_example is not None:
            payload = copy.deepcopy(op.response_example)
            if isinstance(payload, dict):
                for pk, pv in path_params.items():
                    if pk in payload:
                        payload[pk] = pv
                    elif "id" in payload and (
                        pk == "id" or pk.endswith("_id") or pk.endswith("Id")
                    ):
                        payload["id"] = pv
        elif op.response_schema is not None:
            payload = _synthesize_from_schema(
                op.response_schema,
                path_params=path_params,
                query_params=query_params,
            )
        else:
            payload = {"ok": True, "operation": op.operation_id, **path_params}

        if op.method == "POST" and isinstance(payload, dict):
            if isinstance(body, dict):
                for k, v in body.items():
                    if v is not None:
                        payload[k] = v
            item_id = str(payload.get("id") or payload.get("number") or "new-101")
            self._store[f"{norm_path}/{item_id}"] = copy.deepcopy(payload)
            if path_params:
                self._store[norm_path] = copy.deepcopy(payload)
        elif op.method == "GET" and norm_path in self._store and isinstance(payload, dict):
            payload.update(copy.deepcopy(self._store[norm_path]))
        elif op.method in {"PATCH", "PUT"} and isinstance(payload, dict):
            if isinstance(body, dict):
                payload.update({k: v for k, v in body.items() if v is not None})
            self._store[norm_path] = copy.deepcopy(payload)
        elif op.method == "DELETE":
            self._deleted_paths.add(norm_path)
            self._store.pop(norm_path, None)

        self.recorded_calls.append(
            RecordedAPICall(
                operation_id=op.operation_id,
                method=op.method,
                path=path,
                path_params=path_params,
                query_params=dict(query_params),
                body_params=dict(body) if isinstance(body, dict) else {},
                status_code=status_code,
            )
        )
        return status_code, payload


class OpenAPIMockTransport(httpx.AsyncBaseTransport):
    """httpx AsyncBaseTransport backed by OpenAPIMockEngine."""

    def __init__(self, spec: OpenAPISpecModel) -> None:
        self.engine = OpenAPIMockEngine(spec)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        query_params = dict(request.url.params.items())
        body: Any = None
        if request.content:
            try:
                body = json.loads(request.content.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                body = None

        status_code, payload = self.engine.handle_request(
            request.method,
            path,
            query_params,
            body=body,
        )
        if status_code == 204:
            return httpx.Response(status_code=204)
        return httpx.Response(
            status_code=status_code,
            json=payload,
            headers={"content-type": "application/json"},
        )
