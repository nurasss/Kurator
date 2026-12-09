import { useState } from "react";
import { ingestSpec, uploadSpecFile } from "../../api";
import type { Lang, ParsedSpec } from "../../types";

interface ImportSpecModalProps {
  lang: Lang;
  onClose: () => void;
  onImported: (specContent: string, parsedSpec: ParsedSpec, label: string) => Promise<void>;
}

export function ImportSpecModal({ lang, onClose, onImported }: ImportSpecModalProps) {
  const [mode, setMode] = useState<"paste" | "url" | "file">("paste");
  const [text, setText] = useState("");
  const [url, setUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const handleSubmitTextOrUrl = async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await ingestSpec(
        mode === "url" ? { url, source_name: url } : { content: text, source_name: "pasted-openapi.yaml" }
      );
      await onImported(res.spec_content, res.parsed_spec, res.parsed_spec.title);
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    setLoading(true);
    setErr(null);
    try {
      const res = await uploadSpecFile(file);
      await onImported(res.spec_content, res.parsed_spec, file.name);
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Import OpenAPI Specification">
      <div className="modal-sheet">
        <div className="modal-header">
          <h3>{lang === "ru" ? "Импорт OpenAPI 3.0 / 3.1" : "Import OpenAPI 3.0 / 3.1"}</h3>
          <button type="button" className="btn btn-sm btn-ghost" onClick={onClose}>
            ✕
          </button>
        </div>

        <div className="segmented" style={{ marginBottom: 16 }}>
          <button type="button" className={mode === "paste" ? "active" : ""} onClick={() => setMode("paste")}>
            YAML / JSON
          </button>
          <button type="button" className={mode === "file" ? "active" : ""} onClick={() => setMode("file")}>
            {lang === "ru" ? "Файл" : "Upload File"}
          </button>
          <button type="button" className={mode === "url" ? "active" : ""} onClick={() => setMode("url")}>
            URL
          </button>
        </div>

        {err && (
          <div className="alert alert-error" style={{ marginBottom: 12 }}>
            {err}
          </div>
        )}

        {mode === "paste" && (
          <div>
            <textarea
              id="import-spec-textarea"
              className="textarea"
              rows={12}
              placeholder="openapi: '3.1.0'\ninfo:\n  title: My API\n..."
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <div style={{ marginTop: 14, display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn" onClick={onClose}>
                Cancel
              </button>
              <button
                id="import-submit-btn"
                type="button"
                className="btn btn-primary"
                disabled={loading || !text.trim()}
                onClick={handleSubmitTextOrUrl}
              >
                {loading ? "Importing…" : "Ingest & Curate"}
              </button>
            </div>
          </div>
        )}

        {mode === "url" && (
          <div>
            <input
              id="import-spec-url"
              className="input"
              placeholder="https://api.example.com/openapi.yaml"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
            />
            <div style={{ marginTop: 14, display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn" onClick={onClose}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={loading || !url.trim()}
                onClick={handleSubmitTextOrUrl}
              >
                {loading ? "Fetching…" : "Fetch & Curate"}
              </button>
            </div>
          </div>
        )}

        {mode === "file" && (
          <div>
            <input
              id="import-spec-file"
              type="file"
              accept=".yaml,.yml,.json"
              onChange={(e) => handleFile(e.target.files?.[0])}
            />
          </div>
        )}
      </div>
    </div>
  );
}
