import { useState } from "react";
import { unzipSync } from "fflate";
import type { Lang } from "../../types";

export interface Project {
  name: string;
  spec: string;
  yaml: string;
}

const storageKey = "kurator.studio.projects.v1";

function readProjects(): Project[] {
  const data = JSON.parse(localStorage.getItem(storageKey) ?? "[]");
  if (!Array.isArray(data) || data.some(p => !p || typeof p.name !== "string" ||
      typeof p.spec !== "string" || typeof p.yaml !== "string")) {
    throw new Error("Invalid local project data");
  }
  return data;
}

interface Props {
  lang: Lang;
  spec: string;
  yaml: string;
  busy: boolean;
  canSave: boolean;
  onOpen: (project: Project) => Promise<void>;
}

export function Projects({ lang, spec, yaml, busy, canSave, onOpen }: Props) {
  const ru = lang === "ru";
  const [name, setName] = useState("");
  const [projects, setProjects] = useState<Project[]>(() => {
    try { return readProjects(); } catch { return []; }
  });
  const [notice, setNotice] = useState("");
  const title = name.trim();
  const current = projects.find(p => p.name === title);

  async function openZip(file?: File) {
    if (!file || (!canSave && !confirm(ru ? "Заменить черновик?" : "Replace draft?"))) return;
    try {
      const maxBytes = 10 * 1024 * 1024;
      if (file.size > maxBytes) throw new Error("ZIP > 10 MiB");
      const accepted = new Set(["openapi.yaml", "tools.yaml"]);
      const entries = unzipSync(new Uint8Array(await file.arrayBuffer()), {
        filter(entry) {
          if (!accepted.delete(entry.name)) return false;
          if (entry.originalSize > maxBytes) throw new Error(entry.name + " > 10 MiB");
          return true;
        },
      });
      if (accepted.size) throw new Error("Missing: " + [...accepted].join(", "));
      const decoder = new TextDecoder("utf-8", { fatal: true });
      const name = file.name.replace(/\.zip$/i, "");
      setNotice("");
      setName(name);
      await onOpen({ name, spec: decoder.decode(entries["openapi.yaml"]), yaml: decoder.decode(entries["tools.yaml"]) });
    } catch (e) {
      setNotice(String(e));
    }
  }

  function write(remove: boolean) {
    try {
      const list = readProjects();
      if (list.some(p => p.name === title)) {
        const action = remove ? (ru ? "Удалить" : "Delete") : (ru ? "Заменить" : "Replace");
        if (!window.confirm(action + " “" + title + "”?")) return;
      }
      const next = list.filter(p => p.name !== title);
      if (!remove) next.unshift({ name: title, spec, yaml });
      localStorage.setItem(storageKey, JSON.stringify(next));
      setProjects(next);
      setNotice(remove ? (ru ? "Удалено" : "Deleted") : (ru ? "Сохранено" : "Saved"));
      if (remove) setName("");
    } catch (e) {
      setNotice(String(e));
    }
  }

  return <details className="studio-panel local-projects">
    <summary>{ru ? "Локальные проекты" : "Local projects"} ({projects.length})</summary>
    <p>{ru ? "OpenAPI и проверенный YAML хранятся в этом браузере без шифрования. Не сохраняйте секреты." :
      "OpenAPI and validated YAML are stored unencrypted in this browser. Keep secrets out of these files."}</p>
    <div className="controls-row">
      <input className="input" id="project-name" value={name} maxLength={100}
        placeholder={ru ? "Название проекта" : "Project name"}
        onChange={e => { setName(e.target.value); setNotice(""); }} />
      <button className="btn btn-sm" id="project-save" disabled={busy || !canSave || !title}
        onClick={() => write(false)}>{ru ? "Сохранить" : "Save"}</button>
      <select className="select" id="project-select" value={current?.name ?? ""}
        aria-label={ru ? "Проекты" : "Projects"} onChange={e => { setName(e.target.value); setNotice(""); }}>
        <option value="">{ru ? "Выбрать проект" : "Select project"}</option>
        {projects.map(p => <option key={p.name}>{p.name}</option>)}
      </select>
      <button className="btn btn-sm" id="project-open" disabled={busy || !current}
        onClick={() => {
          if (!current || (!canSave && !confirm(ru ? "Заменить черновик?" : "Replace draft?"))) return;
          setNotice("");
          void onOpen(current);
        }}>{ru ? "Открыть" : "Open"}</button>
      <button className="btn btn-sm" disabled={busy || !current}
        onClick={() => write(true)}>{ru ? "Удалить" : "Delete"}</button>
      <span role="status">{notice}</span>
    </div>
    <label>{ru ? "Открыть ZIP проекта" : "Open project ZIP"}{" "}
      <input id="project-zip" type="file" accept=".zip" disabled={busy} onChange={e => {
        void openZip(e.target.files?.[0]);
        e.target.value = "";
      }} />
    </label>
  </details>;
}
