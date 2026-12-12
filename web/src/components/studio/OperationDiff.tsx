import type { OperationSpec, SyncDiffResponse, Lang } from "../../types";

interface Props {
  before: OperationSpec[];
  result: SyncDiffResponse;
  lang: Lang;
}

export function OperationDiff({ before, result, lang }: Props) {
  const old = new Map(before.map(op => [op.operation_id, op]));
  const next = new Map(result.parsed_spec.operations.map(op => [op.operation_id, op]));
  if (!result.diff.changed_operations.length) return null;
  return <details className="spec-diff">
    <summary>{lang === "ru" ? "Сравнить поля операций" : "Compare operation fields"}</summary>
    <pre>{result.diff.changed_operations.map(({ operation_id }) => {
      const left = old.get(operation_id);
      const right = next.get(operation_id);
      const fields = new Set([...Object.keys(left ?? {}), ...Object.keys(right ?? {})] as (keyof OperationSpec)[]);
      return <div key={operation_id}>
        <strong>{operation_id}</strong>
        {[...fields].map(field => {
          const a = JSON.stringify(left?.[field], null, 2);
          const b = JSON.stringify(right?.[field], null, 2);
          if (a === b) return null;
          return <div key={field}>
            {a !== undefined && <del>− {field}: {a}</del>}
            {b !== undefined && <ins>+ {field}: {b}</ins>}
          </div>;
        })}
      </div>;
    })}</pre>
  </details>;
}
