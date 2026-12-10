"""Evaluation task generator grounded in OpenAPI specs and curated workflows."""

from __future__ import annotations

import json
import re
from typing import Any

from kurator.curate.llm import LLMClient
from kurator.curate.prompts import build_sanitized_spec_summary
from kurator.evalkit.models import EvalTask
from kurator.ingest.models import OpenAPISpecModel, OperationSpec, ParameterLocation
from kurator.manifest.models import Manifest


def _sample_arg_for_param(param_name: str, schema: dict[str, Any], example: Any) -> Any:
    if example is not None:
        return example
    if isinstance(schema.get("example"), (str, int, float, bool)):
        return schema["example"]
    if isinstance(schema.get("default"), (str, int, float, bool)):
        return schema["default"]
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return schema["enum"][0]

    ptype = schema.get("type", "string")
    if ptype == "array":
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            return [_sample_arg_for_param(f"{param_name}_item", item_schema, None)]
        return ["enhancement"]
    if ptype == "object":
        return {"key": "value"}
    if ptype == "integer":
        return 42 if "number" in param_name.lower() or "id" in param_name.lower() else 10
    if ptype == "number":
        return 15000.0
    if ptype == "boolean":
        return True

    lower = param_name.lower()
    if "owner" in lower or "org" in lower:
        return "kurator-org"
    if "repo" in lower:
        return "mcp-gateway"
    if "order" in lower:
        return "ORD-88421"
    if "waybill" in lower or "shipment" in lower:
        return "WB-55210"
    if "sku" in lower or "product" in lower:
        return "SKU-9021"
    if "city" in lower:
        return "Almaty"
    if "status" in lower or "state" in lower:
        return "open"
    if "id" in lower or "code" in lower:
        return "ID-1042"
    return f"sample_{param_name}"


def _build_args_for_op(op: OperationSpec) -> dict[str, Any]:
    args: dict[str, Any] = {}
    for p in op.parameters:
        if (
            p.required
            or p.location == ParameterLocation.PATH
            or (isinstance(p.schema_def.get("enum"), list) and p.schema_def["enum"])
        ):
            args[p.name] = _sample_arg_for_param(p.name, p.schema_def, p.example)
    if isinstance(op.request_body_schema, dict):
        props = op.request_body_schema.get("properties")
        req = set(op.request_body_schema.get("required") or [])
        if isinstance(props, dict):
            for k, v in props.items():
                if k in req or op.request_body_required:
                    v_dict = v if isinstance(v, dict) else {}
                    args[str(k)] = _sample_arg_for_param(str(k), v_dict, v_dict.get("example"))
    return args


def _format_human_tokens(name: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return s.replace("_", " ").replace("-", " ").strip().lower()


def generate_eval_tasks(
    spec: OpenAPISpecModel,
    manifest: Manifest,
    *,
    count: int = 30,
    offline: bool = True,
    llm_client: LLMClient | None = None,
) -> list[EvalTask]:
    """Generate N evaluation tasks comparing raw vs curated MCP tool usage."""
    if not offline and llm_client is not None:
        llm_tasks = _generate_tasks_with_llm(spec, manifest, count=count, client=llm_client)
        if llm_tasks:
            return llm_tasks[:count]

    return _generate_tasks_offline(spec, manifest, count=count)


def _generate_tasks_with_llm(
    spec: OpenAPISpecModel,
    manifest: Manifest,
    *,
    count: int,
    client: LLMClient,
) -> list[EvalTask]:
    summary = build_sanitized_spec_summary(spec)
    allowed_ops = sorted(manifest.referenced_operation_ids())
    prompt = (
        f"Generate {count} realistic user tasks for an AI agent using this API.\n"
        f"Only target operations from this curated scope: {allowed_ops}.\n"
        "Include single lookups, filtered searches, multi-step detail tasks, and safe updates.\n"
        'Return ONLY JSON: {"tasks": [{"id": "t1", "prompt": "...", "category": "single_lookup|filtered_search|multi_step|mutation", '
        '"expected_operations": ["op1"], "expected_args": {"id": "123"}}]}\n\n'
        f"Spec summary:\n{json.dumps(summary, ensure_ascii=False)[:6000]}"
    )
    resp = client.complete(
        [
            {
                "role": "system",
                "content": "You generate strict JSON evaluation benchmarks for MCP tool suites.",
            },
            {"role": "user", "content": prompt},
        ]
    )
    text = resp.content.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        return []
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return []
    tasks: list[EvalTask] = []
    valid_ids = spec.operation_ids
    for idx, item in enumerate(parsed.get("tasks", []), start=1):
        if not isinstance(item, dict):
            continue
        ops = [op for op in item.get("expected_operations", []) if op in valid_ids]
        if not ops:
            continue
        cat = item.get("category", "single_lookup")
        if cat not in {"single_lookup", "filtered_search", "multi_step", "mutation"}:
            cat = "multi_step" if len(ops) > 1 else "single_lookup"
        tasks.append(
            EvalTask(
                id=str(item.get("id") or f"task-{idx:02d}"),
                prompt=str(item.get("prompt") or f"Execute {ops[0]}"),
                category=cat,
                expected_operations=ops,
                expected_args=dict(item.get("expected_args") or {}),
            )
        )
    return tasks


def _generate_tasks_offline(
    spec: OpenAPISpecModel,
    manifest: Manifest,
    *,
    count: int,
) -> list[EvalTask]:
    """Deterministically generate realistic benchmark tasks from manifest tools & spec."""
    seed_specs: list[EvalTask] = []

    for tool in manifest.tools:
        steps_ops = [s.call for s in tool.steps if spec.get_operation(s.call) is not None]
        if not steps_ops:
            continue

        primary_op = spec.get_operation(steps_ops[0])
        assert primary_op is not None
        base_args = _build_args_for_op(primary_op)
        # Also include any required params mapped in tool.inputs
        arg_pairs = ", ".join(f"{k}={v}" for k, v in list(base_args.items())[:4])
        op_phrase = primary_op.summary or _format_human_tokens(primary_op.operation_id)

        if len(steps_ops) >= 2:
            second_op = spec.get_operation(steps_ops[1])
            second_phrase = (
                (second_op.summary or _format_human_tokens(second_op.operation_id))
                if second_op
                else ""
            )
            seed_specs.append(
                EvalTask(
                    id=f"seed-{len(seed_specs) + 1}",
                    prompt=(
                        f"{tool.description} Specifically: {op_phrase} AND also {second_phrase} "
                        f"using {arg_pairs or 'default parameters'}."
                    ),
                    category="multi_step",
                    expected_operations=steps_ops,
                    expected_args=base_args,
                    description=f"Multi-step workflow ({' -> '.join(steps_ops)})",
                )
            )
        elif primary_op.is_mutating:
            seed_specs.append(
                EvalTask(
                    id=f"seed-{len(seed_specs) + 1}",
                    prompt=f"Perform action: {tool.description} ({arg_pairs or 'valid payload'}).",
                    category="mutation",
                    expected_operations=steps_ops,
                    expected_args=base_args,
                    description=f"Mutating workflow ({primary_op.method} {primary_op.path})",
                )
            )
        else:
            # Generate both lookup and filtered variant if tool has optional filters
            seed_specs.append(
                EvalTask(
                    id=f"seed-{len(seed_specs) + 1}",
                    prompt=f"{tool.description} Request parameters: {arg_pairs or 'standard view'}.",
                    category="filtered_search"
                    if "list" in primary_op.operation_id.lower()
                    or "find" in primary_op.operation_id.lower()
                    else "single_lookup",
                    expected_operations=steps_ops,
                    expected_args=base_args,
                    description=f"Read operation ({primary_op.method} {primary_op.path})",
                )
            )

            # Add an enum/filter variation if available
            enum_params = [
                p
                for p in primary_op.parameters
                if isinstance(p.schema_def.get("enum"), list) and p.schema_def["enum"]
            ]
            if enum_params:
                ep = enum_params[0]
                for enum_val in ep.schema_def["enum"][:2]:
                    varied_args = dict(base_args)
                    varied_args[ep.name] = enum_val
                    varied_str = ", ".join(f"{k}={v}" for k, v in list(varied_args.items())[:4])
                    seed_specs.append(
                        EvalTask(
                            id=f"seed-{len(seed_specs) + 1}",
                            prompt=(
                                f"Search/filter records for {tool.description} "
                                f"where {ep.name} is '{enum_val}' ({varied_str})."
                            ),
                            category="filtered_search",
                            expected_operations=steps_ops,
                            expected_args=varied_args,
                            description=f"Filtered query ({ep.name}={enum_val})",
                        )
                    )

    if not seed_specs:
        for op in spec.operations[:count]:
            args = _build_args_for_op(op)
            seed_specs.append(
                EvalTask(
                    id=f"seed-{len(seed_specs) + 1}",
                    prompt=f"{op.summary or op.operation_id} ({args})",
                    category="mutation" if op.is_mutating else "single_lookup",
                    expected_operations=[op.operation_id],
                    expected_args=args,
                )
            )

    tasks: list[EvalTask] = []
    # Rotate seeds to build N varied natural-language tasks
    paraphrase_prefixes = (
        "",
        "Please help the user: ",
        "Agent task — ",
        "Fetch / execute for workflow: ",
        "Customer support request: ",
    )
    for idx in range(count):
        base = seed_specs[idx % len(seed_specs)]
        prefix = paraphrase_prefixes[(idx // len(seed_specs)) % len(paraphrase_prefixes)]
        tasks.append(
            EvalTask(
                id=f"task-{idx + 1:02d}",
                prompt=f"{prefix}{base.prompt}",
                category=base.category,
                expected_operations=list(base.expected_operations),
                expected_args=dict(base.expected_args),
                description=base.description,
            )
        )

    return tasks
