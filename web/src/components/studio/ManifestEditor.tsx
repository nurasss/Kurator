/// <reference types="vite/client" />
import { useEffect, useRef } from "react";
import * as monaco from "monaco-editor/esm/vs/editor/editor.api";
import "monaco-editor/esm/vs/basic-languages/yaml/yaml.contribution";
import "monaco-editor/esm/vs/editor/contrib/suggest/browser/suggestController";
import EditorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";
import { parseDocument } from "yaml";
import type { OperationSpec, Lang } from "../../types";

self.MonacoEnvironment = { getWorker: () => new EditorWorker() };

// Keys follow the Kurator v1 manifest models. Values for call come from the active OpenAPI file.
const keys: Record<string, string[]> = {
  root: ["version", "source", "auth", "tools", "excluded", "operation_aliases"],
  source: ["spec", "spec_hash", "base_url"],
  auth: ["type", "env", "in", "name", "prefix"],
  tools: ["name", "description", "inputs", "steps", "output", "readonly", "manual"],
  inputs: ["type", "required", "description", "enum", "default", "items", "properties", "minimum", "maximum"],
  steps: ["call", "map", "save_as"],
  output: ["pick", "max_bytes"],
};

function options(lines: string[], prefix: string, operations: OperationSpec[]) {
  if (/\bcall:\s*[\w-]*$/.test(prefix)) return operations.map(op => op.operation_id);
  if (/\b(required|readonly|manual):\s*\w*$/.test(prefix)) return ["true", "false"];
  let section = "root";
  let indent = prefix.match(/^\s*/)?.[0].length ?? 0;
  if (prefix.trimStart().startsWith("-")) indent += 2;
  for (let i = lines.length - 1; i >= 0 && indent > 0; i--) {
    const match = /^(\s*)(?:-\s*)?(\w+):/.exec(lines[i]);
    if (match && match[1].length < indent && Object.hasOwn(keys, match[2])) {
      section = match[2];
      break;
    }
  }
  if (/\btype:\s*\w*$/.test(prefix)) {
    return section === "auth" ? ["none", "bearer", "api_key"] :
      ["string", "number", "integer", "boolean", "object", "array"];
  }
  return keys[section].map(k => k + ": ");
}

interface Props {
  yaml: string;
  busy: boolean;
  lang: Lang;
  operations: OperationSpec[];
  onChange: (value: string) => void;
}

export default function ManifestEditor({ yaml, busy, lang, operations, onChange }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const editor = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  const change = useRef(onChange);
  change.current = onChange;

  useEffect(() => {
    const instance = monaco.editor.create(container.current!, {
      value: yaml, language: "yaml", automaticLayout: true, minimap: { enabled: false },
      theme: document.documentElement.dataset.theme === "dark" ? "vs-dark" : "vs",
      tabSize: 2, fontSize: 13, wordWrap: "on", scrollBeyondLastLine: false,
      readOnly: busy, ariaLabel: "tools.yaml", wordBasedSuggestions: "off",
    });
    editor.current = instance;
    const model = instance.getModel()!;
    const provider = monaco.languages.registerCompletionItemProvider("yaml", {
      triggerCharacters: [":", " "],
      provideCompletionItems(current, position) {
        const word = current.getWordUntilPosition(position);
        const prefix = current.getLineContent(position.lineNumber).slice(0, position.column - 1);
        const values = options(current.getLinesContent().slice(0, position.lineNumber - 1), prefix, operations);
        return {
          suggestions: values.map(value => ({
            label: value.trim(), insertText: value, detail: "Kurator v1",
            kind: monaco.languages.CompletionItemKind.Property,
            range: new monaco.Range(position.lineNumber, word.startColumn, position.lineNumber, position.column),
          })),
        };
      },
    });
    let timer: number;
    function check() {
      const doc = parseDocument(model.getValue());
      monaco.editor.setModelMarkers(model, "yaml", doc.errors.map(error => {
        const pos = model.getPositionAt(error.pos[0]);
        return {
          severity: monaco.MarkerSeverity.Error, message: error.message, startLineNumber: pos.lineNumber,
          startColumn: pos.column, endLineNumber: pos.lineNumber, endColumn: pos.column + 1,
        };
      }));
    }
    check();
    const listener = instance.onDidChangeModelContent(event => {
      if (!event.isFlush) change.current(model.getValue());
      window.clearTimeout(timer);
      timer = window.setTimeout(check, 300);
    });
    return () => {
      window.clearTimeout(timer);
      provider.dispose();
      listener.dispose();
      instance.dispose();
      model.dispose();
      editor.current = null;
    };
  }, [operations]);

  useEffect(() => {
    if (editor.current && editor.current.getValue() !== yaml) editor.current.setValue(yaml);
    editor.current?.updateOptions({ readOnly: busy });
  }, [yaml, busy]);

  return <>
    <button id="yaml-suggest" className="btn btn-sm" onClick={() => {
      editor.current?.focus();
      editor.current?.trigger("keyboard", "editor.action.triggerSuggest", {});
    }}>{lang === "ru" ? "Подсказки" : "Suggest"} · Ctrl+Space</button>
    <div ref={container} id="monaco-yaml" style={{ height: 640, marginTop: 8 }} />
  </>;
}
