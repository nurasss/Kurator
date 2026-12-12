"""Deterministic, opt-in semantic grouping, read dependencies and scope checks."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from kurator.curate.heuristic import is_excluded_by_policy
from kurator.ingest.models import OpenAPISpecModel, OperationSpec, ParameterLocation
from kurator.manifest.models import Manifest, ToolSpec
from kurator.manifest.validator import validate_manifest

_ACTIONS = {
    "fetch": "get",
    "retrieve": "get",
    "show": "get",
    "read": "get",
    "view": "get",
    "remove": "delete",
    "destroy": "delete",
    "erase": "delete",
    "add": "create",
    "register": "create",
    "edit": "update",
    "modify": "update",
    "change": "update",
    "find": "search",
    "browse": "list",
}
_GENERIC = set(
    "get list create delete update search put post patch by for from with of the and to all "
    "api public private default data item result object record resource response request "
    "detail information info id uuid key name description status type value code date time "
    "page size limit offset count total created updated at is on in a an this that".split()
)


def _words(text: str, *, literal: bool = False) -> tuple[str, ...]:
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    tokens = re.findall(r"[^\W_]+", text.casefold())
    if literal:
        return tuple(tokens)
    words = []
    for word in tokens:
        if word.endswith("ies") and len(word) > 4:
            word = word[:-3] + "y"
        elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
            word = word[:-1]
        words.append(_ACTIONS.get(word, word))
    return tuple(words)


def _path(op: OperationSpec) -> str:
    return re.sub(r"\{[^}]+\}", "", op.path)


def _properties(op: OperationSpec) -> dict[str, Any]:
    schema = op.response_schema or {}
    props = schema.get("properties")
    return props if isinstance(props, dict) and schema.get("type", "object") == "object" else {}


def _profile(op: OperationSpec) -> Counter[str]:
    profile: Counter[str] = Counter()
    for weight, text in (
        (4, " ".join(op.tags)),
        (3, _path(op)),
        (3, op.operation_id),
        (2, " ".join(_properties(op))),
        (2, " ".join(p.name for p in op.parameters)),
        (1, op.summary),
    ):
        for term in set(_words(text)) - _GENERIC:
            if len(term) > 1 and not re.fullmatch(r"v?\d+", term):
                profile[term] += weight
    return profile


def group_operations(spec: OpenAPISpecModel) -> list[list[OperationSpec]]:
    """Partition the spec by weighted domain overlap with stable group anchors."""
    groups: list[list[OperationSpec]] = []
    anchors: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for op in sorted(spec.operations, key=lambda item: item.operation_id):
        profile = _profile(op)
        scores: Counter[int] = Counter()
        for term, weight in profile.items():
            for index, anchor_weight in anchors[term]:
                scores[index] += min(weight, anchor_weight)
        # Prefer the earliest anchor on ties, independently of Python hash order.
        best = max(scores, key=lambda i: (scores[i], -i), default=-1)
        if scores[best] >= 3:
            groups[best].append(op)
        else:
            for term, weight in profile.items():
                anchors[term].append((len(groups), weight))
            groups.append([op])
    return groups


def _compatible(source: Any, target: dict[str, Any]) -> bool:
    if not isinstance(source, dict) or source.get("type") not in ("integer", "string"):
        return False
    if source.get("nullable") or source.get("writeOnly") or source.get("format") == "password":
        return False
    if not target.get("type") or source.get("type") != target["type"]:
        return False
    # Avoid forwarding values to a stricter parameter without evidence of compatibility.
    return all(
        source.get(key) == target[key]
        for key in ("format", "enum", "pattern", "minimum", "maximum", "minLength", "maxLength")
        if key in target
    )


def _dependency(parent: OperationSpec, child: OperationSpec) -> tuple[str, str] | None:
    """Return an unambiguous scalar response field and required parameter."""
    matches = []
    parent_resource = _words(_path(parent).rstrip("/").split("/")[-1])
    child_resource = _words(_path(child).rstrip("/").split("/")[-1])
    for param in child.parameters:
        if not param.required or param.location not in (
            ParameterLocation.PATH,
            ParameterLocation.QUERY,
        ):
            continue
        target = _words(param.name, literal=True)
        if not target or target[-1] not in ("id", "uuid"):
            continue
        for field, schema in _properties(parent).items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", field):
                continue
            if not _compatible(schema, param.schema_def):
                continue
            source = _words(field, literal=True)
            if set(source) & {"secret", "password", "session", "token", "credential", "auth"}:
                continue
            if source == target and len(source) > 1:
                matches.append((field, param.name))
            elif source == ("id",) and parent_resource and target == (*parent_resource, "id"):
                matches.append((field, param.name))
            elif target == ("id",) and child_resource and source == (*child_resource, "id"):
                matches.append((field, param.name))
    return matches[0] if len(matches) == 1 else None


def _chain(first: ToolSpec, second: ToolSpec, field: str, target: str) -> ToolSpec | None:
    parent = first.model_copy(deep=True)
    child = second.model_copy(deep=True)
    mapping = child.steps[0].map
    expr = mapping.get(target)
    if not isinstance(expr, str) or not expr.startswith("$.") or expr[2:] not in child.inputs:
        return None
    if list(mapping.values()).count(expr) != 1:
        return None
    del child.inputs[expr[2:]]
    if parent.inputs.keys() & child.inputs.keys():
        return None
    parent.steps[0].save_as = "source"
    mapping[target] = f"$source.{field}"
    return ToolSpec(
        name=f"{parent.name[:29]}_then_{child.name[:29]}",
        description=f"Run {parent.name} then {child.name} using the returned {field}.",
        readonly=True,
        inputs={**parent.inputs, **child.inputs},
        steps=[parent.steps[0], child.steps[0]],
        output=child.output,
    )


def enhance_manifest(spec: OpenAPISpecModel, manifest: Manifest, *, max_tools: int) -> Manifest:
    """Append validated read workflows within spare capacity, preserving all existing tools."""
    result = manifest.model_copy(deep=True)
    if len(result.tools) >= max_tools or not validate_manifest(result, spec).valid:
        return result
    singles = {
        tool.steps[0].call: tool
        for tool in result.tools
        if len(tool.steps) == 1 and not tool.manual and tool.readonly is not False
    }
    existing = {tuple(step.call for step in tool.steps) for tool in result.tools}
    allowed = [
        op
        for op in spec.operations
        if op.operation_id in singles
        and op.operation_id not in result.excluded
        and op.method == "GET"
        and not op.request_body_required
        and not is_excluded_by_policy(op)
    ]
    # Prefer relationships within a domain, then explicit foreign keys across domains.
    groups = group_operations(spec.model_copy(update={"operations": allowed}))
    domains = {op.operation_id: i for i, group in enumerate(groups) for op in group}
    for first in allowed:
        if not _properties(first):
            continue
        children = sorted(
            allowed, key=lambda op: domains[op.operation_id] != domains[first.operation_id]
        )
        for second in children:
            pair = first.operation_id, second.operation_id
            if first is second or pair in existing:
                continue
            link = _dependency(first, second)
            if link is None:
                continue
            tool = _chain(singles[pair[0]], singles[pair[1]], *link)
            if tool is None:
                continue
            result.tools.append(tool)
            if not validate_manifest(result, spec).valid:
                result.tools.pop()
                continue
            if len(result.tools) >= max_tools:
                return result
    return result


def filter_out_of_scope(
    prompt: str, selected: list[ToolSpec], spec: OpenAPISpecModel, manifest: Manifest
) -> list[ToolSpec]:
    """Abstain if an excluded operation explains the intent better than the selection."""
    excluded = set(manifest.excluded)
    if not selected or not excluded:
        return selected
    chosen = {step.call for tool in selected for step in tool.steps}
    if chosen & excluded:
        return []
    query = set(_words(prompt))
    if not query:
        return selected

    def score(op: OperationSpec) -> int:
        terms = set(_words(op.operation_id))
        context = set(_words(f"{_path(op)} {' '.join(op.tags)} {op.summary}"))
        action = {"DELETE": "delete", "POST": "create", "PATCH": "update", "PUT": "update"}
        if op.method in action:
            terms.add(action[op.method])
        overlap = query & (terms | context)
        if not overlap - _GENERIC:
            return 0
        return 3 * len(terms & query) + len((context - terms - _GENERIC) & query)

    visible = max((score(op) for op in spec.operations if op.operation_id in chosen), default=0)
    hidden = max((score(op) for op in spec.operations if op.operation_id in excluded), default=0)
    return [] if hidden >= 4 and hidden > visible else selected
