# Changelog

All notable changes to **Kurator** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.1] - 2026-12-09

### Security
- **Studio network & auth hardening**: Default `kurator studio` bind host changed from `0.0.0.0` to `127.0.0.1` across CLI, `Dockerfile`, and `docker-compose.yml` (`127.0.0.1:8000:8000`). Non-loopback bindings now require `KURATOR_STUDIO_TOKEN` and verify `Authorization: Bearer <token>` on all `/api/v1/*` routes except `/api/v1/health`.
- **Live LLM API gate**: `/api/v1/eval` rejects `mode="llm"` with HTTP `403` unless `kurator studio --allow-llm-eval` (or `KURATOR_ALLOW_LLM_EVAL=true`) is explicitly enabled.
- **SSRF protection on remote OpenAPI ingest**: `validate_remote_url` and `fetch_remote_spec_text` allow only `http`/`https`, reject private, loopback, link-local (e.g., `169.254.169.254`), multicast, and reserved IP targets before requests and across redirects (`follow_redirects=False`), and enforce a 5 MB payload cap on remote fetches and uploads.
- **Safe sandbox evaluation**: `kurator eval --base-url <url>` now defaults to `readonly=True` to protect external sandboxes from accidental writes unless `--allow-writes` is explicitly passed.
- **Security contact**: Updated `SECURITY.md` to route vulnerability disclosures through GitHub Security Advisories.

### Changed
- **Fair, deterministic offline benchmark**: Removed the raw-only selection penalty in `kurator.evalkit.runner` so raw and curated toolsets share the exact same `score_tool_against_prompt` formula, and replaced non-deterministic `hash()` with `zlib.crc32` tie-breaking.
- **Example naming**: Renamed the KZ marketplace demo spec and UI references to *Demo Marketplace KZ (inspired by Kaspi)*.

## [0.1.0] - 2026-12-09

### Added
- Initial release of Kurator: OpenAPI 3.0/3.1 ingest (`$ref` + `allOf`), 1:1 `--raw` mode, LLM & offline heuristic curation (5–10 tools with `save_as` multi-step chaining), strict `tools.yaml` validator and non-destructive `kurator sync`, MCP v2 runtime (`stdio` & Streamable HTTP), `--readonly` guard, `SecretRedactor`, built-in `OpenAPIMockTransport` + EvalKit, FastAPI + React/Vanilla CSS Studio, Docker packaging, and CI workflows.
