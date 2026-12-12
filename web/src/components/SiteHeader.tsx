import { COPY } from "../i18n";
import type { Lang, RoutePath, Theme } from "../types";
import { BrandLogo } from "./BrandLogo";

interface SiteHeaderProps {
  route: RoutePath;
  lang: Lang;
  theme: Theme;
  showLockButton?: boolean;
  onLockStudio?: () => void;
  onNavigate: (path: RoutePath) => void;
  onToggleLang: (lang: Lang) => void;
  onToggleTheme: () => void;
}

export function SiteHeader({
  route,
  lang,
  theme,
  showLockButton = false,
  onLockStudio,
  onNavigate,
  onToggleLang,
  onToggleTheme,
}: SiteHeaderProps) {
  const t = COPY[lang].nav;

  return (
    <header className="site-header">
      <div className="container header-inner">
        <a
          href="/"
          className="brand-link"
          onClick={(e) => {
            e.preventDefault();
            onNavigate("/");
          }}
        >
          <BrandLogo />
          <span>Kurator</span>
          <span className="brand-tag">v1.0.0</span>
        </a>

        {route === "/" && (
          <nav className="header-nav" aria-label="Main navigation">
            <a href="#problem">{t.problem}</a>
            <a href="#architecture">{t.architecture}</a>
            <a href="#eval">{t.eval}</a>
            <a href="#cli">{t.cli}</a>
            <a href="#security">{t.security}</a>
          </nav>
        )}

        <div className="header-actions">
          <div className="segmented" role="group" aria-label="Language switch">
            <button
              id="lang-ru-btn"
              type="button"
              className={lang === "ru" ? "active" : ""}
              onClick={() => onToggleLang("ru")}
            >
              RU
            </button>
            <button
              id="lang-en-btn"
              type="button"
              className={lang === "en" ? "active" : ""}
              onClick={() => onToggleLang("en")}
            >
              EN
            </button>
          </div>

          <button
            id="theme-toggle-btn"
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onToggleTheme}
            aria-label="Toggle color theme"
            title={theme === "light" ? "Switch to dark mode" : "Switch to light mode"}
          >
            {theme === "light" ? "Dark" : "Light"}
          </button>

          <a className="btn btn-ghost btn-sm" href="/guide.html" target="_blank" rel="noreferrer">
            {lang === "ru" ? "Справка" : "Guide"}
          </a>
          <a
            href="https://github.com/nurasss/Kurator"
            target="_blank"
            rel="noreferrer"
            className="btn btn-ghost btn-sm"
          >
            GitHub
          </a>

          {showLockButton && onLockStudio && (
            <button
              id="nav-lock-studio-btn"
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={onLockStudio}
              title={lang === "ru" ? "Очистить токен Studio" : "Clear stored Studio token"}
            >
              Lock
            </button>
          )}

          {route === "/" ? (
            <button
              id="nav-open-studio-btn"
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => onNavigate("/studio")}
            >
              {t.studioCta}
            </button>
          ) : (
            <button
              id="nav-back-home-btn"
              type="button"
              className="btn btn-sm"
              onClick={() => onNavigate("/")}
            >
              {t.backHome}
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
