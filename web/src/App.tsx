import { useEffect, useState } from "react";
import { SiteHeader } from "./components/SiteHeader";
import { LandingPage } from "./pages/LandingPage";
import { StudioPage } from "./pages/StudioPage";
import type { Lang, RoutePath, Theme } from "./types";

function parseRouteFromLocation(): RoutePath {
  return window.location.pathname.startsWith("/studio") ? "/studio" : "/";
}

export function App() {
  const [route, setRoute] = useState<RoutePath>(parseRouteFromLocation);
  const [studioSlug, setStudioSlug] = useState<string>("github-dev");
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

  return (
    <div>
      <SiteHeader
        route={route}
        lang={lang}
        theme={theme}
        onNavigate={(p) => navigate(p)}
        onToggleLang={setLang}
        onToggleTheme={() => setTheme((prev) => (prev === "light" ? "dark" : "light"))}
      />
      {route === "/" ? (
        <LandingPage lang={lang} onOpenStudio={(slug) => navigate("/studio", slug)} />
      ) : (
        <StudioPage lang={lang} initialSlug={studioSlug} />
      )}
    </div>
  );
}
