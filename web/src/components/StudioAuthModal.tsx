import { useState } from "react";
import { fetchCatalog, setStoredStudioToken } from "../api";
import type { Lang } from "../types";

interface StudioAuthModalProps {
  lang: Lang;
  onAuthenticated: () => void;
  onClose?: () => void;
}

export function StudioAuthModal({ lang, onAuthenticated, onClose }: StudioAuthModalProps) {
  const [token, setToken] = useState("");
  const [checking, setChecking] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = token.trim();
    if (!cleaned) return;
    setChecking(true);
    setErrorMsg(null);
    setStoredStudioToken(cleaned);
    try {
      await fetchCatalog();
      onAuthenticated();
    } catch (err) {
      window.sessionStorage.removeItem("kurator_studio_token");
      setErrorMsg(
        err instanceof Error
          ? err.message
          : lang === "ru"
            ? "Неверный токен"
            : "Invalid token"
      );
    } finally {
      setChecking(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Kurator Studio Authentication"
    >
      <div className="modal-sheet" style={{ maxWidth: 460 }}>
        <div className="modal-header">
          <h3>
            {lang === "ru" ? "Требуется токен Kurator Studio" : "Kurator Studio Token Required"}
          </h3>
          {onClose && (
            <button type="button" className="btn btn-sm btn-ghost" onClick={onClose}>
              ✕
            </button>
          )}
        </div>
        <p style={{ fontSize: 13.5, color: "var(--ink-secondary)", marginBottom: 14 }}>
          {lang === "ru"
            ? "Сервер Studio защищён KURATOR_STUDIO_TOKEN. Введите Bearer-токен (сохраняется только в sessionStorage текущей вкладки)."
            : "This Studio server is protected with KURATOR_STUDIO_TOKEN. Enter the Bearer token (stored only in this tab's sessionStorage)."}
        </p>

        {errorMsg && (
          <div className="alert alert-error" style={{ marginBottom: 12 }}>
            {errorMsg}
          </div>
        )}

        <form onSubmit={handleVerify} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <input
            id="studio-token-input"
            type="password"
            className="input"
            placeholder="KURATOR_STUDIO_TOKEN"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            autoFocus
          />
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
            <button
              id="studio-token-submit"
              type="submit"
              className="btn btn-primary"
              disabled={checking || !token.trim()}
            >
              {checking
                ? lang === "ru"
                  ? "Проверка…"
                  : "Verifying…"
                : lang === "ru"
                  ? "Войти в Studio"
                  : "Unlock Studio"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
