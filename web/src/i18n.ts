import type { Lang } from "./types";

export const COPY: Record<
  Lang,
  {
    nav: {
      problem: string;
      architecture: string;
      eval: string;
      cli: string;
      security: string;
      studioCta: string;
      backHome: string;
    };
    hero: {
      kicker: string;
      title: string;
      subtitle: string;
      openStudio: string;
      seeEval: string;
      copied: string;
      copy: string;
      stat1Label: string;
      stat2Label: string;
      stat3Label: string;
      compRaw: string;
      compCurated: string;
      compExcluded: string;
      compTryStudio: string;
    };
    sections: {
      s1Num: string;
      s1Title: string;
      s1Lead: string;
      rawTitle: string;
      rawBadge: string;
      rawPoints: string[];
      curTitle: string;
      curBadge: string;
      curPoints: string[];
      s2Num: string;
      s2Title: string;
      s2Lead: string;
      s3Num: string;
      s3Title: string;
      s3Lead: string;
      s4Num: string;
      s4Title: string;
      s4Lead: string;
      s5Num: string;
      s5Title: string;
      s5Lead: string;
      s6Num: string;
      s6Title: string;
      s6Lead: string;
    };
    studio: {
      title: string;
      importSpec: string;
      readonlyOn: string;
      readonlyOff: string;
      tabs: {
        ingest: string;
        curate: string;
        playground: string;
        eval: string;
        sync: string;
      };
    };
    footer: {
      license: string;
      builtFor: string;
    };
  }
> = {
  ru: {
    nav: {
      problem: "Проблема",
      architecture: "Архитектура",
      eval: "Eval-замеры",
      cli: "CLI и MCP",
      security: "Безопасность",
      studioCta: "Открыть Studio",
      backHome: "На главную",
    },
    hero: {
      kicker: "Apache-2.0 Open Source · Python 3.11+ · MCP v2",
      title: "Куратор MCP-серверов для реальных REST API",
      subtitle:
        "Превращает OpenAPI 3.0/3.1 в 5–10 осмысленных инструментов вместо сотни сырых эндпоинтов — с редактируемым манифестом tools.yaml, защитой --readonly и измеримым eval.",
      openStudio: "Открыть Web Studio",
      seeEval: "Смотреть замеры Eval",
      copied: "Скопировано",
      copy: "Копировать",
      stat1Label: "сокращение schema-токенов",
      stat2Label: "инструментов на сервер",
      stat3Label: "внешних секретов в манифесте",
      compRaw: "Raw OpenAPI (1:1)",
      compCurated: "Curated (tools.yaml)",
      compExcluded: "Явно в excluded:",
      compTryStudio: "Исследовать в Studio →",
    },
    sections: {
      s1Num: "01 / Проблема",
      s1Title: "Генераторов «OpenAPI в MCP» много. Ценность — в курировании.",
      s1Lead:
        "Когда у агента 100 тулов по одному на эндпоинт, он сжигает контекст на их схемы, путается в похожих ручках и рискует вызвать DELETE.",
      rawTitle: "Сырой генератор 1:1",
      rawBadge: "24–100+ тулов",
      rawPoints: [
        "Тысячи токенов контекста тратятся на описания и служебные параметры (page_token, debug).",
        "Агент делает 2–4 лишних вызова тулов, чтобы собрать карточку заказа и накладную.",
        "Деструктивные DELETE и внутренние admin-эндпоинты видны модели по умолчанию.",
        "Правки пропадают при следующем перегенерировании из изменившейся спеки.",
      ],
      curTitle: "Kurator",
      curBadge: "5–10 тулов",
      curPoints: [
        "Группировка в 5–10 задач агента: цепочки вызовов с save_as и $var.id внутри одного тула.",
        "Человекочитаемый tools.yaml — единственный источник правды; ручные правки сохраняются при sync.",
        "Неиспользуемые и опасные операции явно выносятся в excluded и блокируются --readonly.",
        "Встроенный Eval сравнивает Raw vs Curated по Success Rate, Accuracy, токенам и стоимости.",
      ],
      s2Num: "02 / Архитектура",
      s2Title: "От спеки до проверенного MCP-сервера за пять шагов",
      s2Lead:
        "Выберите этап пайплайна, чтобы увидеть контракты модулей и команды CLI. Манифест tools.yaml остаётся в вашем Git-репозитории.",
      s3Num: "03 / Измеримое качество",
      s3Title: "Offline Synthetic Benchmark (3 базовые линии)",
      s3Lead:
        "Реальные замеры по независимым 20-задачным датасетам (включая out-of-scope и safety-refusal) с нулевой утечкой ожидаемых аргументов и детерминированным лексическим роутером; живой LLM-замер запускается при наличии API-ключа.",
      s4Num: "04 / Интеграция",
      s4Title: "Один манифест — для CLI, Claude Desktop, Cursor и CI",
      s4Lead:
        "Запускайте stdio для локальных IDE-агентов или Streamable HTTP (/mcp с Bearer-авторизацией) для серверных интеграций. Проверяйте регрессии в GitHub Actions.",
      s5Num: "05 / Безопасность",
      s5Title: "Безопасность уровня корпоративных интеграций по умолчанию",
      s5Lead:
        "Сервер работает с живыми системами заказчика (1С, банки, маркетплейсы, CRM), поэтому --readonly, SSRF-фильтры и бюджетирование включены по умолчанию.",
      s6Num: "06 / Экосистема Senim и каталог",
      s6Title: "Открытое ядро и дорожная карта",
      s6Lead:
        "Apache-2.0 CLI и runtime бесплатны навсегда. Дальнейшее развитие — готовые манифесты для сервисов РК/СНГ и корпоративный hosted-слой.",
    },
    studio: {
      title: "Kurator Studio",
      importSpec: "Импорт OpenAPI",
      readonlyOn: "--readonly ВКЛ по умолчанию (мутации заблокированы)",
      readonlyOff: "--allow-writes (мутации разрешены)",
      tabs: {
        ingest: "1. Spec & Ingest",
        curate: "2. Curate & tools.yaml",
        playground: "3. MCP Playground",
        eval: "4. Eval Arena",
        sync: "5. Sync & Export",
      },
    },
    footer: {
      license: "Лицензия Apache-2.0 · Открытое ядро интеграций Senim",
      builtFor: "Python 3.11+ · MCP SDK v2 · FastAPI + Vite",
    },
  },
  en: {
    nav: {
      problem: "Problem",
      architecture: "Architecture",
      eval: "Eval Proof",
      cli: "CLI & MCP",
      security: "Security",
      studioCta: "Open Studio",
      backHome: "Back to Home",
    },
    hero: {
      kicker: "Apache-2.0 Open Source · Python 3.11+ · MCP v2",
      title: "An MCP Server Curator for Real-World REST APIs",
      subtitle:
        "Distills OpenAPI 3.0/3.1 specs into 5–10 task-oriented MCP tools instead of a hundred raw endpoints — backed by an editable tools.yaml manifest, default --readonly guardrails, and reproducible evals.",
      openStudio: "Launch Web Studio",
      seeEval: "Inspect Eval Benchmarks",
      copied: "Copied",
      copy: "Copy",
      stat1Label: "schema token reduction",
      stat2Label: "curated tools per server",
      stat3Label: "raw secrets in manifest",
      compRaw: "Raw Full (1:1)",
      compCurated: "Curated (tools.yaml)",
      compExcluded: "Explicitly excluded:",
      compTryStudio: "Explore in Studio →",
    },
    sections: {
      s1Num: "01 / Why Kurator",
      s1Title: "OpenAPI-to-MCP generators are everywhere. Curation is the missing layer.",
      s1Lead:
        "Handing an AI agent 100 raw endpoints floods its context window, triggers near-duplicate selection mistakes, and exposes destructive verbs.",
      rawTitle: "Raw 1:1 Generator",
      rawBadge: "24–100+ tools",
      rawPoints: [
        "Thousands of context tokens burned on bloated parameter schemas and pagination noise.",
        "Agents spend 2–4 extra round-trips fetching an order and its linked shipment.",
        "Destructive DELETE and internal admin endpoints sit right beside read endpoints.",
        "Any manual description fixes get wiped on the next OpenAPI regeneration.",
      ],
      curTitle: "Kurator",
      curBadge: "5–10 tools",
      curPoints: [
        "Groups endpoints into 5–10 agent tasks, chaining multi-step API calls with save_as & $var.id.",
        "Human-editable tools.yaml is the single source of truth; manual edits survive kurator sync.",
        "Unused and destructive routes are listed explicitly in excluded and blocked by --readonly by default.",
        "Built-in Eval compares Raw Full, Raw Matched, and Curated with zero answer leakage.",
      ],
      s2Num: "02 / Architecture",
      s2Title: "From OpenAPI spec to verified MCP server in five stages",
      s2Lead:
        "Click any pipeline stage to inspect its guarantees, data contracts, and CLI command.",
      s3Num: "03 / Measurable Quality",
      s3Title: "Offline Synthetic Benchmark (3 Baselines)",
      s3Lead:
        "Measured across independent 20-task benchmark datasets (in-scope, out-of-scope, and safety refusals) using strict prompt-only isolation and a deterministic lexical router; live LLM benchmarks require a provider API key.",
      s4Num: "04 / Integrations",
      s4Title: "One manifest for CLI, Claude Desktop, Cursor, Docker, and CI",
      s4Lead:
        "Run stdio locally for desktop IDEs or authenticated Streamable HTTP (/mcp) for agent platforms. Gate PRs in GitHub Actions with --min-in-scope-success.",
      s5Num: "05 / Security Model",
      s5Title: "Production-grade safety defaults baked into the runtime",
      s5Lead:
        "Built to connect AI agents to sensitive ERP, banking, marketplace, and enterprise REST backends with --readonly, SSRF guards, and bounded streaming ON by default.",
      s6Num: "06 / Senim Ecosystem & Catalog",
      s6Title: "Open-core architecture and roadmap",
      s6Lead:
        "Apache-2.0 CLI and runtime stay free forever. Upcoming releases expand CIS/KZ manifest packs and optional hosted governance.",
    },
    studio: {
      title: "Kurator Studio",
      importSpec: "Import OpenAPI",
      readonlyOn: "--readonly ON by default (writes blocked)",
      readonlyOff: "--allow-writes ON (all tools active)",
      tabs: {
        ingest: "1. Spec & Ingest",
        curate: "2. Curate & tools.yaml",
        playground: "3. MCP Playground",
        eval: "4. Eval Arena",
        sync: "5. Sync & Export",
      },
    },
    footer: {
      license: "Apache-2.0 License · Open integration core of Senim",
      builtFor: "Python 3.11+ · MCP SDK v2 · FastAPI + Vite",
    },
  },
};
