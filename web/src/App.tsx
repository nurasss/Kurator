import { useEffect, useState } from "react";
import {
  clearStoredStudioToken,
  fetchHealth,
  getStoredStudioToken,
} from "./api";
import { SiteHeader } from "./components/SiteHeader";
import { StudioAuthModal } from "./components/StudioAuthModal";
import { LandingPage } from "./pages/LandingPage";
import { StudioPage } from "./pages/StudioPage";
import type { Lang, RoutePath, Theme } from "./types";

function parseRouteFromLocation(): RoutePath {
  return window.location.pathname.startsWith("/studio") ? "/studio" : "/";
}

export function App() {
  const [route, setRoute] = useState<RoutePath>(parseRouteFromLocation);
  const [studioSlug, setStudioSlug] = useState<string>("github-dev");
  const [authRequired, setAuthRequired] = useState<boolean>(false);
  const [showAuthModal, setShowAuthModal] = useState<boolean>(false);
  const [hasToken, setHasToken] = useState<boolean>(() => Boolean(getStoredStudioToken()));
  const [authVersion, setAuthVersion] = useState<number>(0);

  const [lang, setLang] = useState<Lang>(() => {
    const saved = window.localStorage.getItem("kurator_lang");
    return saved === "en" ? "en" : "ru";
  });
  const [theme, setTheme] = useState<Theme>(() => {
    const saved = window.localStorage.getItem("kurator_theme");
    return saved === "dark" ? "dark" : "light";
  });

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    window.localStorage.setItem("kurator_theme", theme);
  }, [theme]);

  useEffect(() => {
    document.documentElement.lang = lang;
    window.localStorage.setItem("kurator_lang", lang);
  }, [lang]);

  useEffect(() => {
    fetchHealth()
      .then((h) => {
        setAuthRequired(Boolean(h.auth_required));
        if (h.auth_required && !getStoredStudioToken()) {
          setShowAuthModal(true);
        }
      })
      .catch(() => {});

    const onUnauthorized = () => {
      clearStoredStudioToken();
      setHasToken(false);
      setAuthRequired(true);
      setShowAuthModal(true);
    };
    window.addEventListener("kurator:unauthorized", onUnauthorized);
    return () => window.removeEventListener("kurator:unauthorized", onUnauthorized);
  }, []);

  useEffect(() => {
    const onPop = () => setRoute(parseRouteFromLocation());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const navigate = (nextPath: RoutePath, slug?: string) => {
    if (slug) setStudioSlug(slug);
    if (window.location.pathname !== nextPath) {
      window.history.pushState({}, "", nextPath);
    }
    setRoute(nextPath);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const handleAuthenticated = () => {
    setHasToken(Boolean(getStoredStudioToken()));
    setShowAuthModal(false);
    setAuthVersion((v) => v + 1);
  };

  const handleLock = () => {
    clearStoredStudioToken();
    setHasToken(false);
    if (authRequired) {
      setShowAuthModal(true);
    }
  };

  return (
    <div>
      <SiteHeader
        route={route}
        lang={lang}
        theme={theme}
        showLockButton={authRequired && hasToken}
        onLockStudio={handleLock}
        onNavigate={(p) => navigate(p)}
        onToggleLang={setLang}
        onToggleTheme={() => setTheme((prev) => (prev === "light" ? "dark" : "light"))}
      />
      {route === "/" ? (
        <LandingPage
          lang={lang}
          authVersion={authVersion}
          onOpenStudio={(slug) => navigate("/studio", slug)}
        />
      ) : (
        <StudioPage lang={lang} initialSlug={studioSlug} authVersion={authVersion} />
      )}

      {showAuthModal && (
        <StudioAuthModal
          lang={lang}
          onAuthenticated={handleAuthenticated}
          onClose={hasToken ? () => setShowAuthModal(false) : undefined}
        />
      )}
    </div>
  );
}
