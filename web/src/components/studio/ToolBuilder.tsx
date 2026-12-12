import { useMemo, useState } from "react";
import { parseDocument } from "yaml";
import type { Lang, ManifestData, OperationSpec, ToolInputSpec, ToolSpec, ToolStep } from "../../types";

interface Props {
  yaml: string;
  lang: Lang;
  operations: OperationSpec[];
  onChange: (yaml: string) => void;
  busy: boolean;
}

const inputTypes = ["string", "integer", "number", "boolean", "array", "object"];

function readDraft(yaml: string) {
  try {
    const doc = parseDocument(yaml);
    if (doc.errors.length) return null;
    const data: ManifestData = doc.toJS({ maxAliasCount: 50 });
    if (!Array.isArray(data?.tools) || data.tools.some(t =>
      typeof t?.name !== "string" || typeof t.description !== "string" ||
      !Array.isArray(t.steps) || t.steps.some(s => typeof s?.call !== "string" ||
        (s.map && (typeof s.map !== "object" || Array.isArray(s.map)))) ||
      Object.values(t.inputs ?? {}).some(i => !i || typeof i !== "object")
    ) || !Array.isArray(data.excluded ?? [])) return null;
    return { data, doc };
  } catch {
    return null;
  }
}

function addStep(tool: ToolSpec, op: OperationSpec) {
  const map: Record<string, string> = Object.create(null);
  const inputs = new Map(Object.entries(tool.inputs ?? {}));
  const bind = (key: string, type: unknown, description: string) => {
    const input = key.replace(/[^a-zA-Z0-9_]/g, "_");
    const valid = inputTypes.includes(String(type)) ? type as ToolInputSpec["type"] : "string";
    if (!inputs.has(input)) inputs.set(input, { type: valid, required: true, description });
    map[key] = "$." + input;
  };
  for (const p of op.parameters) {
    if (p.required || p.location === "path") bind(p.name, p.schema_def?.type, p.description);
  }
  if (op.request_body_required) bind("body", op.request_body_schema?.type ?? "object", "Request body");
  tool.inputs = Object.fromEntries(inputs);
  let n = tool.steps.length + 1;
  while (tool.steps.some(s => s.save_as === "result_" + n)) n++;
  tool.steps.push({ call: op.operation_id, map, save_as: "result_" + n });
  if (!["GET", "HEAD", "OPTIONS"].includes(op.method)) tool.readonly = false;
}

function sources(step: ToolStep, tool: ToolSpec, index: number) {
  const refs = new Set<string>();
  function visit(value: unknown) {
    if (typeof value === "string" && value.startsWith("$")) refs.add(value);
    if (value && typeof value === "object") Object.values(value).forEach(visit);
  }
  visit(step.map);
  return [...refs].map(ref => {
    const [, alias, input] = /^\$([^.]*)\.?([^.]*)/.exec(ref)!;
    const from = tool.steps.slice(0, index).findIndex(s => s.save_as === alias);
    const valid = alias ? from >= 0 : Object.hasOwn(tool.inputs ?? {}, input);
    return <span key={ref} className={"badge " + (valid ? "badge-ok" : "badge-danger")}>
      {!valid ? "⚠ " : alias ? "#" + (from + 1) + " " : ""}{ref} → #{index + 1}
    </span>;
  });
}

export function ToolBuilder({ yaml, lang, operations, onChange, busy }: Props) {
  const [selected, setSelected] = useState(0);
  const [operationId, setOperation] = useState(operations[0]?.operation_id ?? "");
  const [error, setError] = useState("");
  const draft = useMemo(() => readDraft(yaml), [yaml]);
  const ru = lang === "ru";
  if (!draft) return <div className="alert alert-warn">{ru ?
    "Исправьте структуру YAML перед визуальным редактированием." : "Fix YAML structure before using the builder."}</div>;
  const { data, doc } = draft;
  const index = Math.max(0, Math.min(selected, data.tools.length - 1));
  const tool = data.tools[index];
  const operation = operations.find(op => op.operation_id === operationId) ?? operations[0];

  function update(change: (next: ToolSpec) => void, create = false) {
    try {
      const oldCalls = new Set(data.tools.flatMap(t => t.steps.map(s => s.call)));
      const next: ToolSpec = create ? {
        name: "tool_" + (data.tools.length + 1),
        description: operation.summary || operation.operation_id, inputs: {}, steps: [],
      } : structuredClone(tool);
      change(next);
      const target = create ? data.tools.length : index;
      const tools = [...data.tools];
      tools[target] = next;
      const calls = new Set(tools.flatMap(t => t.steps.map(s => s.call)));
      const excluded = new Set(data.excluded ?? []);
      for (const call of oldCalls) if (!calls.has(call)) excluded.add(call);
      for (const call of calls) excluded.delete(call);
      const changed = doc.clone();
      changed.setIn(["tools", target], changed.createNode(next));
      changed.set("excluded", changed.createNode([...excluded]));
      onChange(changed.toString({ lineWidth: 0 }));
      setSelected(target);
      setError("");
    } catch (err) {
      setError(String(err));
    }
  }

  function move(from: number, to: number) {
    if (from === to || !Number.isInteger(from) || from < 0 || from >= tool.steps.length) return;
    update(t => t.steps.splice(to, 0, ...t.steps.splice(from, 1)));
  }

  return <fieldset className="builder" disabled={busy}>
    <div className="controls-row">
      <select id="builder-tool" className="select" value={index} aria-label="Tool"
        onChange={e => setSelected(Number(e.target.value))}>
        {data.tools.map((t, i) => <option key={i} value={i}>{t.name}</option>)}
      </select>
      <button className="btn btn-sm" disabled={!operation} id="builder-create"
        onClick={() => update(t => addStep(t, operation), true)}>
        {ru ? "+ Инструмент" : "+ New tool"}
      </button>
    </div>
    <div className="controls-row">
      <select id="builder-operation" className="select" value={operation?.operation_id}
        aria-label="Operation" onChange={e => setOperation(e.target.value)}>
        {operations.map(op => <option key={op.operation_id} value={op.operation_id}>
          {op.method} · {op.operation_id}
        </option>)}
      </select>
      <button className="btn btn-sm" id="builder-add" disabled={!operation || !tool}
        onClick={() => update(t => addStep(t, operation))}>{ru ? "+ Шаг" : "+ Add step"}</button>
    </div>
    {operation && <div className="mono builder-path">{operation.method} {operation.path}</div>}
    {error && <div className="alert alert-error">{error}</div>}
    {tool && <>
      <label>{ru ? "Имя" : "Name"}
        <input className="input" id="builder-name" value={tool.name}
          onChange={e => update(t => { t.name = e.target.value; })} />
      </label>
      <label>{ru ? "Описание" : "Description"}
        <textarea className="textarea" rows={2} value={tool.description}
          onChange={e => update(t => { t.description = e.target.value; })} />
      </label>
      <p>{ru ? "Перетащите шаг или используйте стрелки. $.имя — параметр, $шаг.id — результат вызова." :
        "Drag steps or use the arrows. $.name reads an input, $step.id reads a saved result."}</p>
      <datalist id="builder-sources">
        {Object.keys(tool.inputs ?? {}).map(k => <option key={k} value={"$." + k} />)}
        {tool.steps.map((s, i) => s.save_as && <option key={i} value={"$" + s.save_as} />)}
      </datalist>
      {tool.steps.map((step, i) => {
        const op = operations.find(o => o.operation_id === step.call);
        const params = new Set([...Object.keys(step.map ?? {}), ...(op?.parameters ?? []).map(p => p.name)]);
        if (op?.request_body_schema) params.add("body");
        return <div key={i} className="tool-card builder-step" data-step={i}
          onDragOver={e => e.preventDefault()} onDrop={e => {
            e.preventDefault();
            const from = e.dataTransfer.getData("application/x-kurator-step");
            if (from && !busy) move(Number(from), i);
          }}>
          <div className="builder-head">
            <strong draggable={!busy} className="mono" onDragStart={e => {
              e.dataTransfer.setData("application/x-kurator-step", String(i));
              e.dataTransfer.effectAllowed = "move";
            }}>⠿ {i + 1} · {step.call}</strong>
            <button className="btn btn-sm" aria-label="Move up" disabled={!i} onClick={() => move(i, i - 1)}>↑</button>
            <button className="btn btn-sm" aria-label="Move down" disabled={i === tool.steps.length - 1}
              onClick={() => move(i, i + 1)}>↓</button>
            <button className="btn btn-sm" aria-label="Remove step" disabled={tool.steps.length < 2}
              onClick={() => update(t => t.steps.splice(i, 1))}>×</button>
          </div>
          <div className="builder-path mono">{op?.method} {op?.path}</div>
          <label>save_as<input className="input mono" value={step.save_as ?? ""}
            onChange={e => update(t => { t.steps[i].save_as = e.target.value || null; })} /></label>
          {[...params].map(key => {
            const value = Object.hasOwn(step.map ?? {}, key) ? step.map?.[key] : undefined;
            if (value !== undefined && typeof value !== "string") {
              return <code key={key}>{key} = {JSON.stringify(value)}</code>;
            }
            return <label key={key}>{key}
              <input className="input mono" data-param={key} value={value ?? ""} list="builder-sources"
                placeholder={ru ? "Не задано" : "Unmapped"} onChange={e => update(t => {
                  const entries = new Map(Object.entries(t.steps[i].map ?? {}));
                  if (e.target.value) entries.set(key, e.target.value);
                  else entries.delete(key);
                  t.steps[i].map = Object.fromEntries(entries);
                })} />
            </label>;
          })}
          <div className="builder-links">{sources(step, tool, i)}</div>
        </div>;
      })}
    </>}
  </fieldset>;
}
